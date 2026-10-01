import os

# Before any jobfinder import: never start the scheduler or reach ntfy in tests,
# whatever the developer's .env says.
os.environ["ENABLE_SCHEDULER"] = "false"
os.environ["NTFY_TOPIC"] = ""
os.environ["ENABLE_LLM"] = "false"
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["COMPANIES_HOUSE_API_KEY"] = ""
os.environ["IMAP_HOST"] = ""  # never log in to the developer's real mailbox
os.environ["REED_API_KEY"] = ""  # tests that need a source set its key themselves
os.environ["ADZUNA_APP_ID"] = ""
os.environ["ADZUNA_APP_KEY"] = ""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any, ClassVar

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel

import jobfinder.models  # noqa: F401  (registers tables)
from jobfinder.core.db import create_db_engine
from jobfinder.pipeline.location import Place

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(relative_path: str) -> Any:
    return json.loads((FIXTURES / relative_path).read_text(encoding="utf-8"))


class FakeGeocoder:
    """Resolves a fixed set of place names; everything else is unknown."""

    PLACES: ClassVar[dict[str, Place]] = {
        "london": Place("London", "London", 51.50732, -0.12765),
        "manchester": Place("Manchester", "North West", 53.47962, -2.24455),
        "leeds": Place("Leeds", "Yorkshire and The Humber", 53.79648, -1.54785),
    }

    async def lookup(self, query: str) -> Place | None:
        return self.PLACES.get(query.strip().lower())


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_db_engine("sqlite://", poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session
    engine.dispose()
