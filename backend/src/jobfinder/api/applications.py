"""Tracker (applications) and application aids."""

from fastapi import APIRouter, HTTPException
from sqlmodel import Session, col, select

from jobfinder.api.deps import SessionDep
from jobfinder.api.jobs import application_out, job_summary
from jobfinder.api.schemas import (
    ApplicationAids,
    ApplicationCreate,
    ApplicationUpdate,
    PointerOut,
    RequirementChecks,
    RequirementOut,
    TrackerCard,
)
from jobfinder.applications.aids import (
    PLAN_PROMPT_VERSION,
    PLAN_SYSTEM,
    CoverLetterPlan,
    plan_prompt,
    pointers,
    requirements,
)
from jobfinder.applications.workflow import move_application, start_application
from jobfinder.core.config import get_settings
from jobfinder.enrichment.llm import LlmService
from jobfinder.enrichment.run import build_llm_client, llm_configured
from jobfinder.models import Application, Company, Job
from jobfinder.pipeline.ingest import utcnow
from jobfinder.scoring.preferences import load_preferences

router = APIRouter(tags=["applications"])


def _card(session: Session, app: Application) -> TrackerCard:
    job = session.get_one(Job, app.job_id)
    return TrackerCard(application=application_out(session, app), job=job_summary(session, job))


def _get_job(session: Session, job_id: int) -> Job:
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@router.get("/applications", operation_id="listApplications")
def list_applications(session: SessionDep) -> list[TrackerCard]:
    apps = session.exec(select(Application).order_by(col(Application.updated_at).desc())).all()
    return [_card(session, app) for app in apps]


@router.post("/applications", operation_id="createApplication", status_code=201)
def create_application(body: ApplicationCreate, session: SessionDep) -> TrackerCard:
    """Put a job on the tracker (as shortlisted). Idempotent."""
    app = start_application(session, _get_job(session, body.job_id), utcnow())
    session.commit()
    return _card(session, app)


@router.patch("/applications/{application_id}", operation_id="updateApplication")
def update_application(
    application_id: int, update: ApplicationUpdate, session: SessionDep
) -> TrackerCard:
    app = session.get(Application, application_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    now = utcnow()
    if update.status is not None:
        try:
            move_application(session, app, update.status, now)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    if update.cv_version is not None:
        app.cv_version = update.cv_version or None
    if update.clear_next_action:
        app.next_action, app.next_action_on = None, None
    else:
        if update.next_action is not None:
            app.next_action = update.next_action or None
        if update.next_action_on is not None:
            app.next_action_on = update.next_action_on
    app.updated_at = now
    session.add(app)
    session.commit()
    return _card(session, app)


def _aids(session: Session, job: Job) -> ApplicationAids:
    reqs, source = requirements(job)
    prefs = load_preferences(session)
    company = session.get(Company, job.company_id) if job.company_id else None
    wanted = [*prefs.must_have_tech, *prefs.nice_to_have_tech]
    return ApplicationAids(
        requirements=[RequirementOut(text=r.text, met=r.met) for r in reqs],
        requirements_source=source,
        pointers=[
            PointerOut(kind=p.kind, text=p.text) for p in pointers(job, reqs, wanted, company)
        ],
        plan=CoverLetterPlan.model_validate(job.cover_letter_plan)
        if job.cover_letter_plan
        else None,
        llm_available=llm_configured(get_settings()),
        profile_set=bool(prefs.profile.strip()),
    )


@router.get("/jobs/{job_id}/aids", operation_id="getApplicationAids")
def get_aids(job_id: int, session: SessionDep) -> ApplicationAids:
    return _aids(session, _get_job(session, job_id))


@router.put("/jobs/{job_id}/requirement-checks", operation_id="setRequirementChecks")
def set_requirement_checks(
    job_id: int, body: RequirementChecks, session: SessionDep
) -> ApplicationAids:
    job = _get_job(session, job_id)
    job.requirement_checks = dict(body.checks)
    session.add(job)
    session.commit()
    return _aids(session, job)


@router.post("/jobs/{job_id}/cover-letter-plan", operation_id="generateCoverLetterPlan")
async def generate_cover_letter_plan(job_id: int, session: SessionDep) -> ApplicationAids:
    """Optional LLM plan from your profile and this advert. Costs one LLM call (cached)."""
    job = _get_job(session, job_id)
    settings = get_settings()
    client = build_llm_client(settings)
    if client is None:
        raise HTTPException(409, "LLM features are off: set ENABLE_LLM=true and ANTHROPIC_API_KEY")
    profile = load_preferences(session).profile
    if not profile.strip():
        raise HTTPException(400, "Add a short profile (your background) to preferences first")

    service = LlmService(
        session,
        client,
        model=settings.llm_model,
        monthly_budget_usd=settings.llm_monthly_budget_usd,
        max_calls=1,
        now=utcnow(),
    )
    reqs, _ = requirements(job)
    plan = await service.run(
        purpose="cover_letter_plan",
        version=PLAN_PROMPT_VERSION,
        system=PLAN_SYSTEM,
        prompt=plan_prompt(job, profile, reqs),
        schema=CoverLetterPlan,
        max_tokens=4000,
    )
    if plan is None:
        reason = service.stopped_reason or "the model declined or the API failed"
        raise HTTPException(503, f"Couldn't generate a plan: {reason}")
    job.cover_letter_plan = plan.model_dump(mode="json")
    session.add(job)
    session.commit()
    return _aids(session, job)
