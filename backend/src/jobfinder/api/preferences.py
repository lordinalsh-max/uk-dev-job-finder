from fastapi import APIRouter, HTTPException
from sqlmodel import col, func, select

from jobfinder.api.deps import GeocoderDep, SessionDep
from jobfinder.api.schemas import PreferencesSaved, PreviewResult, TechNames
from jobfinder.enrichment.keywords import known_tech, unknown_tech
from jobfinder.models import Job
from jobfinder.pipeline.ingest import utcnow
from jobfinder.scoring.apply import preview, update_preferences
from jobfinder.scoring.preferences import Preferences, geocode_locations, load_preferences

router = APIRouter(tags=["preferences"])


def _unknown_tech(prefs: Preferences) -> list[str]:
    return unknown_tech([*prefs.must_have_tech, *prefs.nice_to_have_tech, *prefs.avoid_tech])


@router.get("/preferences", operation_id="getPreferences")
def get_preferences(session: SessionDep) -> Preferences:
    return load_preferences(session)


@router.put("/preferences", operation_id="putPreferences")
async def put_preferences(
    prefs: Preferences, session: SessionDep, geocoder: GeocoderDep
) -> PreferencesSaved:
    """Save preferences (geocoding new locations) and rescore every job."""
    try:
        _, result = await update_preferences(session, prefs, geocoder, utcnow())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return PreferencesSaved(
        scored=result.scored, passed=result.passed, unknown_tech=_unknown_tech(prefs)
    )


@router.post("/preferences/preview", operation_id="previewPreferences")
async def preview_preferences(
    prefs: Preferences, session: SessionDep, geocoder: GeocoderDep
) -> PreviewResult:
    """How many current jobs would pass these preferences. Nothing is saved."""
    try:
        located = await geocode_locations(prefs, geocoder)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    result = preview(session.exec(select(Job)).all(), located, utcnow())
    currently = session.exec(
        select(func.count()).select_from(Job).where(col(Job.filtered_out).is_(False))
    ).one()
    return PreviewResult(
        total=result.scored,
        passed=result.passed,
        currently_passing=currently,
        unknown_tech=_unknown_tech(prefs),
    )


@router.get("/preferences/tech", operation_id="listTechNames")
def list_tech_names() -> TechNames:
    """Tech names the scorer recognises (aliases such as "k8s" are accepted too)."""
    return TechNames(names=known_tech())


@router.post("/preferences/validate", operation_id="validatePreferences")
def validate_preferences(prefs: Preferences) -> Preferences:
    """Check a preferences document (e.g. an imported preferences.json) and return it with
    defaults filled in and tech aliases normalised. Nothing is saved or geocoded."""
    return prefs
