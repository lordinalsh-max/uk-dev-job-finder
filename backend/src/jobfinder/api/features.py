from fastapi import APIRouter
from httpx import AsyncClient

from jobfinder.api.schemas import Features
from jobfinder.core.config import get_settings
from jobfinder.enrichment.run import llm_configured
from jobfinder.sources.registry import SOURCE_NAMES, SourceNotConfiguredError, build_source

router = APIRouter(tags=["features"])


@router.get("/features", operation_id="getFeatures")
async def get_features() -> Features:
    """Which optional integrations have credentials configured (nothing is called)."""
    settings = get_settings()
    configured = []
    async with AsyncClient() as client:
        for name in SOURCE_NAMES:
            try:
                build_source(name, settings, client)
            except SourceNotConfiguredError:
                continue
            configured.append(name)
    ch_key = settings.companies_house_api_key
    topic = settings.ntfy_topic
    return Features(
        sources=configured,
        companies_house=bool(ch_key and ch_key.get_secret_value()),
        llm=llm_configured(settings),
        notifications=bool(topic and topic.get_secret_value()),
        scheduler=settings.enable_scheduler,
    )
