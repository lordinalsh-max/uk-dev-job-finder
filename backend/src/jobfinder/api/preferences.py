from fastapi import APIRouter, HTTPException
from sqlmodel import select

from jobfinder.api.deps import GeocoderDep, SessionDep
from jobfinder.api.schemas import PreferencesSaved, PreviewResult
from jobfinder.models import Job
from jobfinder.pipeline.ingest import utcnow
from jobfinder.scoring.apply import preview, update_preferences
from jobfinder.scoring.preferences import Preferences, geocode_locations, load_preferences

router = APIRouter(tags=["preferences"])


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
    return PreferencesSaved(scored=result.scored, passed=result.passed)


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
    return PreviewResult(total=result.scored, passed=result.passed)
