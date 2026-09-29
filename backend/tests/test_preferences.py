from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlmodel import Session

from jobfinder.models import Seniority
from jobfinder.scoring.preferences import (
    Preferences,
    geocode_locations,
    load_preferences,
    save_preferences,
)
from tests.conftest import FakeGeocoder

NOW = datetime(2026, 9, 29, tzinfo=UTC)
EXAMPLE = Path(__file__).parents[1] / "preferences.example.json"


def test_defaults_accept_everything() -> None:
    prefs = Preferences()
    assert prefs.locations == []
    assert len(prefs.accepted_remote_policies) == 4
    assert prefs.salary_floor is None


def test_tech_aliases_are_canonicalised_and_deduplicated() -> None:
    prefs = Preferences(must_have_tech=["python", "golang", "Go", "k8s", "COBOL"])
    assert prefs.must_have_tech == ["Python", "Go", "Kubernetes", "COBOL"]


@pytest.mark.parametrize(
    "fields",
    [
        {"seniority_min": "lead", "seniority_max": "junior"},
        {"salary_floor": 80_000, "salary_target": 60_000},
        {"weights": {"tech": -1}},
        {"locations": [{"name": "London", "max_commute_miles": 0}]},
        {"not_a_field": True},
    ],
)
def test_invalid_preferences_rejected(fields: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Preferences.model_validate(fields)


def test_example_file_is_valid() -> None:
    prefs = Preferences.model_validate_json(EXAMPLE.read_text(encoding="utf-8"))
    assert prefs.seniority_min is Seniority.mid


def test_save_and_load_round_trip(session: Session) -> None:
    assert load_preferences(session) == Preferences()

    prefs = Preferences(salary_floor=55_000, must_have_tech=["Python"], seniority_max="lead")
    save_preferences(session, prefs, NOW)
    save_preferences(session, prefs, NOW)  # upsert, not a second row

    assert load_preferences(session) == prefs


@pytest.mark.anyio
async def test_geocode_locations_fills_coordinates() -> None:
    prefs = Preferences.model_validate(
        {"locations": [{"name": "London"}, {"name": "Home", "latitude": 1.0, "longitude": 2.0}]}
    )

    located = await geocode_locations(prefs, FakeGeocoder())

    assert (located.locations[0].latitude, located.locations[0].longitude) == (51.50732, -0.12765)
    assert (located.locations[1].latitude, located.locations[1].longitude) == (1.0, 2.0)


@pytest.mark.anyio
async def test_geocode_locations_rejects_unknown_place() -> None:
    prefs = Preferences.model_validate({"locations": [{"name": "Atlantis"}]})

    with pytest.raises(ValueError, match="Atlantis"):
        await geocode_locations(prefs, FakeGeocoder())
