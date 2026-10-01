"""Run every enrichment step whose credentials are configured. Called after each ingest."""

import logging
from dataclasses import dataclass, field
from datetime import datetime

import httpx
from sqlmodel import Session

from jobfinder.core.config import Settings
from jobfinder.enrichment.companies import ensure_companies, lookup_companies
from jobfinder.enrichment.companies_house import CompaniesHouseClient
from jobfinder.enrichment.extract import extract_jobs, summarise_companies
from jobfinder.enrichment.llm import AnthropicLlmClient, LlmClient, LlmService

logger = logging.getLogger(__name__)


@dataclass
class EnrichSummary:
    companies_created: int = 0
    companies_looked_up: int = 0
    jobs_extracted: int = 0
    companies_summarised: int = 0
    llm_calls: int = 0
    llm_spent_this_month_usd: float = 0.0
    notes: list[str] = field(default_factory=list)


def _secret(value: object) -> str | None:
    getter = getattr(value, "get_secret_value", None)
    raw = getter() if getter else None
    return raw or None


def llm_configured(settings: Settings) -> bool:
    return settings.enable_llm and _secret(settings.anthropic_api_key) is not None


def build_llm_client(settings: Settings) -> LlmClient | None:
    key = _secret(settings.anthropic_api_key)
    if not settings.enable_llm or key is None:
        return None
    return AnthropicLlmClient(key, settings.llm_model)


async def enrich_all(
    session: Session,
    client: httpx.AsyncClient,
    settings: Settings,
    now: datetime,
    *,
    llm_client: LlmClient | None = None,
    companies_house: CompaniesHouseClient | None = None,
) -> EnrichSummary:
    summary = EnrichSummary(companies_created=ensure_companies(session))

    ch_key = _secret(settings.companies_house_api_key)
    if companies_house is None and ch_key:
        companies_house = CompaniesHouseClient(ch_key, client)
    if companies_house is not None:
        summary.companies_looked_up = await lookup_companies(session, companies_house, now)
    else:
        summary.notes.append("Companies House lookups off: COMPANIES_HOUSE_API_KEY not set")

    llm = llm_client or build_llm_client(settings)
    if llm is None:
        summary.notes.append("LLM enrichment off: set ENABLE_LLM=true and ANTHROPIC_API_KEY")
        return summary

    service = LlmService(
        session,
        llm,
        model=settings.llm_model,
        monthly_budget_usd=settings.llm_monthly_budget_usd,
        max_calls=settings.llm_max_calls_per_run,
        now=now,
    )
    summary.jobs_extracted = await extract_jobs(session, service)
    summary.companies_summarised = await summarise_companies(session, service, now)
    summary.llm_calls = service.calls
    summary.llm_spent_this_month_usd = service.spent_usd
    if service.stopped_reason:
        summary.notes.append(f"LLM enrichment paused: {service.stopped_reason}")
    logger.info("enrichment: %s", summary)
    return summary
