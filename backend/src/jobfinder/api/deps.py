from collections.abc import AsyncIterator, Iterator
from typing import Annotated

from fastapi import Depends
from sqlmodel import Session

from jobfinder.core.config import get_settings
from jobfinder.core.db import get_engine
from jobfinder.enrichment.llm import LlmClient
from jobfinder.enrichment.run import build_llm_client
from jobfinder.pipeline.location import CachedGeocoder, Geocoder, PostcodesIoGeocoder
from jobfinder.pipeline.runner import http_client


def get_session() -> Iterator[Session]:
    with Session(get_engine()) as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


async def get_geocoder(session: SessionDep) -> AsyncIterator[Geocoder]:
    async with http_client() as client:
        yield CachedGeocoder(session, PostcodesIoGeocoder(client))


GeocoderDep = Annotated[Geocoder, Depends(get_geocoder)]


def get_llm_client() -> LlmClient | None:
    """The configured LLM client, or None when LLM features are off. Tests override this."""
    return build_llm_client(get_settings())


LlmClientDep = Annotated[LlmClient | None, Depends(get_llm_client)]
