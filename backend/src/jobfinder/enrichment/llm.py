"""LLM calls with caching, spend tracking and a monthly budget.

`LlmClient` is a small interface so tests use a fake. `AnthropicLlmClient` is the real
one, using the Anthropic SDK's structured outputs (`beta.messages.parse` with
`output_format=<Pydantic model>`) and server-side refusal fallbacks.
"""

import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol, TypeVar, cast

import anthropic
from pydantic import BaseModel
from sqlalchemy import func
from sqlmodel import Session, col, select

from jobfinder.models import LlmCache, LlmCall

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

# USD per million tokens: (input, output, cache read, cache write at 5-minute TTL).
PRICES: dict[str, tuple[float, float, float, float]] = {
    "claude-opus-5-5": (4.00, 20.00, 0.20, 5.00),
    "claude-sonnet-5-5": (2.00, 10.00, 0.20, 2.50),
    "claude-haiku-4-5": (1.00, 5.00, 0.10, 1.25),
    "claude-opus-5": (5.00, 25.00, 0.50, 6.25),
    "claude-fable-5-1": (10.00, 50.00, 0.25, 12.50),
}
# Unknown models are costed at the most expensive rate, so the budget errs on the safe side.
_FALLBACK_PRICE = max(PRICES.values())


def price_for(model: str) -> tuple[float, float, float, float]:
    """Prices for a model ID. Responses report dated snapshot IDs, e.g. "claude-haiku-4-5"
    comes back as "claude-haiku-4-5-20251001", so match the longest known prefix."""
    if model in PRICES:
        return PRICES[model]
    matches = [name for name in PRICES if model.startswith(f"{name}-")]
    return PRICES[max(matches, key=len)] if matches else _FALLBACK_PRICE


@dataclass(frozen=True)
class Usage:
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def cost_usd(self) -> float:
        price_in, price_out, price_read, price_write = price_for(self.model)
        return (
            self.input_tokens * price_in
            + self.output_tokens * price_out
            + self.cache_read_tokens * price_read
            + self.cache_write_tokens * price_write
        ) / 1_000_000


@dataclass(frozen=True)
class Completion[M: BaseModel]:
    value: M | None  # None when the model declined (stop_reason "refusal")
    usage: Usage


class LlmClient(Protocol):
    async def complete(
        self, *, system: str, prompt: str, schema: type[T], max_tokens: int
    ) -> Completion[T]: ...


# Models that take `output_config.effort` and server-side refusal fallbacks. Haiku 4.5
# (the cheap default) rejects `effort` and gets a plain structured-output request.
_EFFORT_AND_FALLBACK_MODELS = {
    "claude-fable-5-1",
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-sonnet-5-5",
}


class AnthropicLlmClient:
    """Claude via the Anthropic SDK's structured outputs. On models that support it, effort
    is low (extraction doesn't need deep reasoning, and it keeps billed thinking tokens down)
    and server-side refusal fallbacks are on."""

    def __init__(self, api_key: str, model: str, *, effort: str = "low") -> None:
        self._client = anthropic.AsyncAnthropic(api_key=api_key, max_retries=3, timeout=120.0)
        self._model = model
        self._effort = effort

    async def complete(
        self, *, system: str, prompt: str, schema: type[T], max_tokens: int
    ) -> Completion[T]:
        messages: list[Any] = [{"role": "user", "content": prompt}]
        if self._model in _EFFORT_AND_FALLBACK_MODELS:
            response: Any = await self._client.beta.messages.parse(
                model=self._model,
                max_tokens=max_tokens,
                # If a safety classifier declines, the API retries on a suitable model
                # within the same call.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks=cast(Any, "default"),
                output_config={"effort": cast(Any, self._effort)},
                system=system,
                messages=messages,
                output_format=schema,
            )
        else:
            response = await self._client.messages.parse(
                model=self._model,
                max_tokens=max_tokens,
                system=system,
                messages=messages,
                output_format=schema,
            )
        usage = response.usage
        return Completion(
            value=None if response.stop_reason == "refusal" else response.parsed_output,
            usage=Usage(
                model=response.model,  # the model that actually served it (after any fallback)
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cache_read_tokens=usage.cache_read_input_tokens or 0,
                cache_write_tokens=usage.cache_creation_input_tokens or 0,
            ),
        )


def month_start(now: datetime) -> datetime:
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def spent_this_month(session: Session, now: datetime) -> float:
    total = session.exec(
        select(func.coalesce(func.sum(LlmCall.cost_usd), 0.0)).where(
            col(LlmCall.created_at) >= month_start(now)
        )
    ).one()
    return float(total)


class LlmService:
    """Cached, budgeted structured calls. `run` returns None rather than raising when the
    budget or per-run cap is reached, the model declines, or the API fails."""

    def __init__(
        self,
        session: Session,
        client: LlmClient,
        *,
        model: str,
        monthly_budget_usd: float,
        max_calls: int,
        now: datetime,
    ) -> None:
        self._session = session
        self._client = client
        self._model = model
        self._budget = monthly_budget_usd
        self._max_calls = max_calls
        self._now = now
        self.calls = 0
        self.spent_usd = spent_this_month(session, now)
        self.stopped_reason: str | None = None

    def _cache_key(self, purpose: str, version: str, prompt: str) -> str:
        material = "\x1f".join((purpose, version, self._model, prompt))
        return hashlib.sha256(material.encode()).hexdigest()

    def _may_call(self) -> bool:
        if self.calls >= self._max_calls:
            self.stopped_reason = f"per-run limit of {self._max_calls} calls reached"
        elif self.spent_usd >= self._budget:
            self.stopped_reason = (
                f"monthly budget of ${self._budget:.2f} reached (${self.spent_usd:.2f} spent)"
            )
        else:
            return True
        return False

    async def run(
        self,
        *,
        purpose: str,
        version: str,
        system: str,
        prompt: str,
        schema: type[T],
        max_tokens: int,
    ) -> T | None:
        key = self._cache_key(purpose, version, f"{system}\n\n{prompt}")
        cached = self._session.get(LlmCache, key)
        if cached is not None:
            return schema.model_validate(cached.response)
        if not self._may_call():
            return None

        self.calls += 1
        try:
            completion = await self._client.complete(
                system=system, prompt=prompt, schema=schema, max_tokens=max_tokens
            )
        except Exception as exc:
            logger.warning("LLM %s call failed: %s", purpose, exc)
            self._log(purpose, Usage(model=self._model), "error")
            return None

        self._log(purpose, completion.usage, "ok" if completion.value is not None else "refused")
        if completion.value is None:
            return None
        self._session.add(
            LlmCache(
                key=key,
                purpose=purpose,
                response=completion.value.model_dump(mode="json"),
                created_at=self._now,
            )
        )
        self._session.commit()
        return completion.value

    def _log(self, purpose: str, usage: Usage, outcome: str) -> None:
        cost = usage.cost_usd()
        self.spent_usd += cost
        self._session.add(
            LlmCall(
                purpose=purpose,
                model=usage.model,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cache_read_tokens=usage.cache_read_tokens,
                cache_write_tokens=usage.cache_write_tokens,
                cost_usd=cost,
                outcome=outcome,
                created_at=self._now,
            )
        )
        self._session.commit()
