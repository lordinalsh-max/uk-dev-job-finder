"""User preferences: every scoring input, including the weights. Stored as one JSON row."""

from datetime import datetime
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlmodel import Session

from jobfinder.enrichment.keywords import canonical_tech
from jobfinder.models import ContractType, RemotePolicy, Seniority, UserPreferences
from jobfinder.pipeline.location import Geocoder


class PreferredLocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    # Filled in by geocoding `name` when loading preferences.
    latitude: float | None = None
    longitude: float | None = None
    max_commute_miles: float = Field(default=20, gt=0)
    # Only count this location for these work patterns, e.g. London for hybrid only.
    # None means any. Remote jobs never need a location.
    remote_policies: list[RemotePolicy] | None = None

    def accepts(self, policy: RemotePolicy) -> bool:
        return self.remote_policies is None or policy in self.remote_policies


class ScoringWeights(BaseModel):
    """Relative weights (any scale). A factor with nothing configured drops out."""

    model_config = ConfigDict(extra="forbid")

    tech: float = Field(default=35, ge=0)
    salary: float = Field(default=25, ge=0)
    commute: float = Field(default=15, ge=0)
    recency: float = Field(default=10, ge=0)
    remote: float = Field(default=15, ge=0)


class SavedSearch(BaseModel):
    """A query the scheduler runs against each source. `name` keys its fetch window."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=50, pattern=r"^[\w-]+$")
    keywords: str = Field(min_length=1)
    location: str | None = None
    distance_miles: int | None = Field(default=None, ge=0)
    min_salary: int | None = Field(default=None, ge=0)
    sources: list[str] | None = Field(default=None, description="Default: every source")


def _default_searches() -> list[SavedSearch]:
    return [SavedSearch(name="default", keywords="software developer")]


def _default_remote_scores() -> dict[RemotePolicy, float]:
    return {
        RemotePolicy.remote: 1.0,
        RemotePolicy.hybrid: 0.7,
        RemotePolicy.onsite: 0.3,
        RemotePolicy.unknown: 0.5,
    }


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # What to fetch. The scheduler and "Fetch now" run each search against each source.
    searches: list[SavedSearch] = Field(default_factory=_default_searches, min_length=1)

    # Location. Non-remote jobs further than every location's radius are filtered out.
    locations: list[PreferredLocation] = Field(default_factory=list)
    accepted_remote_policies: list[RemotePolicy] = Field(default_factory=lambda: list(RemotePolicy))
    remote_scores: dict[RemotePolicy, float] = Field(default_factory=_default_remote_scores)

    # Salary in annual GBP. Day-rate jobs are checked against day_rate_floor when it is set.
    salary_floor: float | None = Field(default=None, ge=0)
    salary_target: float | None = Field(default=None, ge=0)
    day_rate_floor: float | None = Field(default=None, ge=0)
    accepted_contract_types: list[ContractType] = Field(default_factory=lambda: list(ContractType))

    # Tech, as canonical names (aliases like "k8s" and "golang" are normalised on load).
    must_have_tech: list[str] = Field(default_factory=list)
    nice_to_have_tech: list[str] = Field(default_factory=list)
    avoid_tech: list[str] = Field(default_factory=list)

    seniority_min: Seniority | None = None
    seniority_max: Seniority | None = None

    excluded_companies: list[str] = Field(default_factory=list)
    excluded_title_keywords: list[str] = Field(default_factory=list)
    # Matched anywhere in title or description, e.g. "SC clearance", "security clearance".
    excluded_phrases: list[str] = Field(default_factory=list)

    # A few paragraphs about you (experience, highlights, what you want next). Only used
    # for the optional LLM cover-letter plan; never sent anywhere else.
    profile: str = Field(default="", max_length=8000)

    recency_half_life_days: float = Field(default=7, gt=0)
    unknown_salary_score: float = Field(default=0.5, ge=0, le=1)
    unknown_location_score: float = Field(default=0.5, ge=0, le=1)
    weights: ScoringWeights = Field(default_factory=ScoringWeights)

    @field_validator("must_have_tech", "nice_to_have_tech", "avoid_tech")
    @classmethod
    def _canonicalise_tech(cls, names: list[str]) -> list[str]:
        """Map aliases to canonical names. Unknown names are kept, so `unknown_tech` can warn."""
        seen: list[str] = []
        for name in names:
            canonical = canonical_tech(name) or name.strip()
            if canonical and canonical not in seen:
                seen.append(canonical)
        return seen

    @model_validator(mode="after")
    def _check_ranges(self) -> Self:
        names = [search.name for search in self.searches]
        if len(names) != len(set(names)):
            raise ValueError("search names must be unique")
        if (
            self.seniority_min is not None
            and self.seniority_max is not None
            and self.seniority_min.rank > self.seniority_max.rank
        ):
            raise ValueError("seniority_min is above seniority_max")
        if (
            self.salary_floor is not None
            and self.salary_target is not None
            and self.salary_target < self.salary_floor
        ):
            raise ValueError("salary_target is below salary_floor")
        return self


async def geocode_locations(prefs: Preferences, geocoder: Geocoder) -> Preferences:
    """Fill in coordinates for locations given by name only. Raises if a name isn't found."""
    located: list[PreferredLocation] = []
    for location in prefs.locations:
        if location.latitude is None or location.longitude is None:
            place = await geocoder.lookup(location.name)
            if place is None:
                raise ValueError(f"could not find location {location.name!r}")
            location = location.model_copy(
                update={"latitude": place.latitude, "longitude": place.longitude}
            )
        located.append(location)
    return prefs.model_copy(update={"locations": located})


def load_preferences(session: Session) -> Preferences:
    row = session.get(UserPreferences, 1)
    return Preferences.model_validate(row.data) if row is not None else Preferences()


def save_preferences(session: Session, preferences: Preferences, now: datetime) -> None:
    row = session.get(UserPreferences, 1) or UserPreferences(id=1, updated_at=now)
    row.data = preferences.model_dump(mode="json")
    row.updated_at = now
    session.add(row)
    session.commit()
