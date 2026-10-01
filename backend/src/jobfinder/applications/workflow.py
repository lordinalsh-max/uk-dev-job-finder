"""Application status workflow, keeping Job.status (dashboard triage) and Application.status
(tracker stage) consistent.

Tracker stages: shortlisted -> applied -> interviewing -> offer, or rejected / withdrawn.
- Shortlisting a job creates its application. Marking it applied creates or advances it.
- Un-shortlisting or dismissing a job removes an application still at "shortlisted" (no
  history worth keeping). Once you've applied, the application stays, and only the
  tracker changes its stage.
- Moving an application updates the job: shortlisted -> job shortlisted; any later stage
  -> job applied (or dismissed, if you withdrew before ever applying).
"""

from datetime import datetime

from sqlmodel import Session, col, delete, select

from jobfinder.models import Application, ApplicationEvent, ApplicationStatus, Job, JobStatus

TRACKER_STAGES = (
    ApplicationStatus.shortlisted,
    ApplicationStatus.applied,
    ApplicationStatus.interviewing,
    ApplicationStatus.offer,
    ApplicationStatus.rejected,
    ApplicationStatus.withdrawn,
)
_PRE_APPLICATION = {ApplicationStatus.new, ApplicationStatus.shortlisted}


def application_for(session: Session, job: Job) -> Application | None:
    return session.exec(select(Application).where(col(Application.job_id) == job.id)).first()


def _record(session: Session, app: Application, to: ApplicationStatus, now: datetime) -> None:
    assert app.id is not None
    session.add(
        ApplicationEvent(application_id=app.id, from_status=app.status, to_status=to, at=now)
    )


def _create(session: Session, job: Job, status: ApplicationStatus, now: datetime) -> Application:
    assert job.id is not None
    app = Application(job_id=job.id, status=status, created_at=now, updated_at=now)
    if status is ApplicationStatus.applied:
        app.applied_at = now
    session.add(app)
    session.flush()
    assert app.id is not None
    session.add(ApplicationEvent(application_id=app.id, from_status=None, to_status=status, at=now))
    return app


def _job_status_for(app: Application) -> JobStatus:
    if app.status in _PRE_APPLICATION:
        return JobStatus.shortlisted
    if app.status is ApplicationStatus.withdrawn and app.applied_at is None:
        return JobStatus.dismissed
    return JobStatus.applied


def move_application(
    session: Session, app: Application, status: ApplicationStatus, now: datetime
) -> Application:
    """Change the tracker stage, log it, and keep the job's status in step."""
    if status not in TRACKER_STAGES:
        raise ValueError(f"{status} is not a tracker stage")
    if status is not app.status:
        _record(session, app, status, now)
        app.status = status
        app.updated_at = now
        if status is ApplicationStatus.applied and app.applied_at is None:
            app.applied_at = now
    job = session.get_one(Job, app.job_id)
    job.status = _job_status_for(app)
    session.add_all([app, job])
    return app


def set_job_status(session: Session, job: Job, status: JobStatus, now: datetime) -> None:
    """Dashboard triage. Creates, advances or removes the application as needed."""
    app = application_for(session, job)
    if status is JobStatus.shortlisted:
        if app is None:
            _create(session, job, ApplicationStatus.shortlisted, now)
        elif app.status not in _PRE_APPLICATION:
            return  # already applied: shortlisting again doesn't move it back
    elif status is JobStatus.applied:
        if app is None:
            _create(session, job, ApplicationStatus.applied, now)
        elif app.status in _PRE_APPLICATION:
            move_application(session, app, ApplicationStatus.applied, now)
    elif app is not None and app.status in _PRE_APPLICATION:  # new or dismissed
        session.exec(delete(ApplicationEvent).where(col(ApplicationEvent.application_id) == app.id))
        session.delete(app)
    elif app is not None:
        return  # applied jobs keep their application; change the stage on the tracker
    job.status = status
    session.add(job)


def start_application(session: Session, job: Job, now: datetime) -> Application:
    """Put a job on the tracker (as shortlisted) if it isn't there already."""
    existing = application_for(session, job)
    if existing is not None:
        return existing
    set_job_status(session, job, JobStatus.shortlisted, now)
    app = application_for(session, job)
    assert app is not None
    return app
