"""Persist normalised jobs: update known listings, merge duplicates, insert new jobs."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlmodel import Session, col, select

from jobfinder.models import ContractType, Job, JobListing, RemotePolicy
from jobfinder.pipeline.dedupe import find_duplicate
from jobfinder.pipeline.normalised import NormalisedJob


@dataclass(frozen=True)
class StoreResult:
    new: int
    merged: int
    updated: int


def _apply(job: Job, nj: NormalisedJob) -> None:
    """Overwrite source-derived fields. Never touches user state (status) or score."""
    raw = nj.raw
    job.url = raw.url
    job.title = nj.title
    job.company_name = nj.company_name
    job.company_key = nj.company_key
    job.location_raw = raw.location_raw
    job.location_normalised = nj.location_normalised
    job.region = nj.region
    job.latitude = nj.latitude
    job.longitude = nj.longitude
    job.remote_policy = nj.remote_policy
    job.salary_min = nj.salary.min
    job.salary_max = nj.salary.max
    job.salary_period = nj.salary.period
    job.salary_currency = raw.salary_currency
    job.salary_annual_min = nj.salary.annual_min
    job.salary_annual_max = nj.salary.annual_max
    job.contract_type = raw.contract_type
    job.description = nj.description
    job.posted_at = raw.posted_at
    job.dedupe_hash = nj.dedupe_hash


def _fill_gaps(job: Job, nj: NormalisedJob) -> None:
    """Enrich a job from a secondary listing without overriding what the primary said."""
    if job.salary_annual_min is None and job.salary_annual_max is None:
        job.salary_min = nj.salary.min
        job.salary_max = nj.salary.max
        job.salary_period = nj.salary.period
        job.salary_currency = nj.raw.salary_currency
        job.salary_annual_min = nj.salary.annual_min
        job.salary_annual_max = nj.salary.annual_max
    if len(nj.description) > len(job.description):
        job.description = nj.description  # e.g. Reed's full text beats Adzuna's snippet
    if job.remote_policy is RemotePolicy.unknown:
        job.remote_policy = nj.remote_policy
    if job.contract_type is ContractType.unknown:
        job.contract_type = nj.raw.contract_type
    if job.latitude is None and nj.latitude is not None:
        job.location_normalised = nj.location_normalised
        job.region = nj.region
        job.latitude = nj.latitude
        job.longitude = nj.longitude
    posted = nj.raw.posted_at
    if posted is not None and (job.posted_at is None or posted < job.posted_at):
        job.posted_at = posted


def store_jobs(session: Session, jobs: Sequence[NormalisedJob], seen_at: datetime) -> StoreResult:
    new = merged = updated = 0
    for nj in jobs:
        raw = nj.raw
        listing = session.exec(
            select(JobListing).where(
                col(JobListing.source) == raw.source, col(JobListing.source_id) == raw.source_id
            )
        ).first()

        if listing is not None:
            job = session.get_one(Job, listing.job_id)
            listing.last_seen_at = seen_at
            if not raw.partial:
                # A partial fetch (details skipped) would overwrite a full description
                # with a snippet, so it only marks the listing as seen.
                listing.url = raw.url
                listing.raw_payload = raw.payload
                if (job.source, job.source_id) == (raw.source, raw.source_id):
                    _apply(job, nj)
                else:
                    _fill_gaps(job, nj)
            job.last_seen_at = seen_at
            updated += 1
        else:
            existing = find_duplicate(session, nj, seen_at)
            if existing is None:
                job = Job(
                    source=raw.source,
                    source_id=raw.source_id,
                    url=raw.url,
                    title=nj.title,
                    company_name=nj.company_name,
                    first_seen_at=seen_at,
                    last_seen_at=seen_at,
                )
                _apply(job, nj)
                new += 1
            else:
                job = existing
                _fill_gaps(job, nj)
                job.last_seen_at = seen_at
                merged += 1
            session.add(job)
            session.flush()  # assigns job.id; later items in this batch can match it
            assert job.id is not None
            listing = JobListing(
                job_id=job.id,
                source=raw.source,
                source_id=raw.source_id,
                url=raw.url,
                first_seen_at=seen_at,
                last_seen_at=seen_at,
                raw_payload=raw.payload,
            )

        session.add(job)
        session.add(listing)
        session.flush()
    session.commit()
    return StoreResult(new=new, merged=merged, updated=updated)
