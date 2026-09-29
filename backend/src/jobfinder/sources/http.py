"""Polite HTTP for external APIs: per-client throttling plus retries on 429/5xx/transport errors."""

import asyncio
import time
from collections.abc import Mapping
from typing import Any

import httpx
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential
from tenacity.wait import wait_base

QueryParams = Mapping[str, str | int | float]


def is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        return status == 429 or status >= 500
    return isinstance(exc, httpx.TransportError)


class PoliteHttp:
    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        min_interval: float,
        max_attempts: int = 4,
        retry_wait: wait_base | None = None,
    ) -> None:
        self._client = client
        self._min_interval = min_interval
        self._max_attempts = max_attempts
        self._retry_wait = retry_wait or wait_exponential(multiplier=1, min=1, max=30)
        self._last_request = 0.0

    async def get_json(
        self, url: str, *, params: QueryParams | None = None, auth: httpx.Auth | None = None
    ) -> Any:
        """GET and decode JSON. Raises httpx errors once retries are exhausted."""
        retrying = AsyncRetrying(
            retry=retry_if_exception(is_retryable),
            wait=self._retry_wait,
            stop=stop_after_attempt(self._max_attempts),
            reraise=True,
        )
        async for attempt in retrying:
            with attempt:
                await self._throttle()
                response = await self._client.get(url, params=params, auth=auth)
                response.raise_for_status()
                return response.json()
        raise AssertionError("unreachable: tenacity reraises on the final attempt")

    async def _throttle(self) -> None:
        delay = self._last_request + self._min_interval - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
        self._last_request = time.monotonic()
