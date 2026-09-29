"""Company rows for employers named in jobs, enriched from Companies House."""

import logging
from datetime import datetime, timedelta

import httpx
from sqlmodel import Session, col, or_, select

from jobfinder.enrichment.companies_house import (
    CompaniesHouseClient,
    CompanyFacts,
    looks_like_recruiter,
)
from jobfinder.models import Company, Job, JobStatus

logger = logging.getLogger(__name__)

LOOKUP_TTL = timedelta(days=90)
ERROR_RETRY_AFTER = timedelta(days=1)


def ensure_companies(session: Session) -> int:
    """Create a Company for every company_key seen in jobs, and link jobs to it."""
    companies = {c.key: c for c in session.exec(select(Company)).all()}
    created = 0
    for job in session.exec(select(Job).where(col(Job.company_key) != "")).all():
        company = companies.get(job.company_key)
        if company is None:
            if session.exec(select(Company).where(col(Company.name) == job.company_name)).first():
                continue  # same display name under an older key; leave it
            company = Company(
                name=job.company_name,
                key=job.company_key,
                is_recruiter=looks_like_recruiter(job.company_name, []),
            )
            session.add(company)
            session.flush()
            companies[company.key] = company
            created += 1
        if job.company_id != company.id:
            job.company_id = company.id
            session.add(job)
    session.commit()
    return created


def _due_for_lookup(now: datetime) -> list[object]:
    return [
        col(Company.lookup_status) == "pending",
        (col(Company.lookup_status) == "error")
        & (col(Company.looked_up_at) < now - ERROR_RETRY_AFTER),
        col(Company.lookup_status).in_(["matched", "not_found"])
        & (col(Company.looked_up_at) < now - LOOKUP_TTL),
    ]


def apply_facts(company: Company, facts: CompanyFacts | None, now: datetime) -> None:
    company.looked_up_at = now
    company.updated_at = now
    if facts is None:
        company.lookup_status = "not_found"
        return
    company.lookup_status = "matched"
    company.companies_house_number = facts.number
    company.registered_name = facts.name
    company.company_status = facts.status
    company.company_type = facts.company_type
    company.incorporated_on = facts.incorporated_on
    company.sic_codes = facts.sic_codes
    company.registered_address = facts.registered_address
    company.active_officers = facts.active_officers
    company.is_recruiter = company.is_recruiter or looks_like_recruiter(facts.name, facts.sic_codes)


async def lookup_companies(
    session: Session, client: CompaniesHouseClient, now: datetime, *, limit: int = 60
) -> int:
    """Look up companies that are due, those with active matching jobs first.
    Stops early on a rate limit (429) so we don't hammer the API."""
    active_ids = select(Job.company_id).where(
        col(Job.filtered_out).is_(False), col(Job.status) != JobStatus.dismissed
    )
    due = session.exec(
        select(Company)
        .where(or_(*_due_for_lookup(now)))  # type: ignore[arg-type]
        .order_by(col(Company.id).in_(active_ids).desc(), col(Company.id))
        .limit(limit)
    ).all()

    done = 0
    for company in due:
        try:
            facts = await client.lookup(company.name)
        except httpx.HTTPStatusError as exc:
            company.lookup_status, company.looked_up_at = "error", now
            session.add(company)
            if exc.response.status_code == 429:
                logger.warning("Companies House rate limit hit; stopping lookups for this run")
                break
            logger.warning("Companies House lookup for %r failed: %s", company.name, exc)
            continue
        except httpx.TransportError as exc:
            company.lookup_status, company.looked_up_at = "error", now
            session.add(company)
            logger.warning("Companies House unreachable: %s", exc)
            break
        apply_facts(company, facts, now)
        session.add(company)
        done += 1
    session.commit()
    return done
