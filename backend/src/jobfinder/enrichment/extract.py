"""LLM job extraction and company summaries (both optional, budgeted, cached)."""

import hashlib
from datetime import datetime

from sqlmodel import Session, col, or_, select

from jobfinder.enrichment.llm import LlmService
from jobfinder.enrichment.schemas import CompanySummary, JobExtraction
from jobfinder.models import Company, Job, JobStatus

JOB_PROMPT_VERSION = "job-v1"
JOB_SYSTEM = """You extract structured facts from UK software job adverts for a personal \
job-matching tool. Report only what the advert states or clearly implies; when it doesn't \
say, use "unknown" or null rather than guessing.

- tech_stack: specific technologies the role uses or requires (languages, frameworks, \
databases, cloud platforms, tools), using their common names, e.g. "Python", \
"PostgreSQL", "AWS". Leave out soft skills and methodologies.
- seniority: the level the role is pitched at, judged from the title and experience asked for.
- ir35: only for contracts that state inside or outside IR35.
- visa_sponsorship: "offered" only if sponsorship is stated as available; "not_offered" if \
the advert requires existing right to work or rules sponsorship out.
- years_experience_min: minimum years of professional experience asked for, if stated.
- remote_policy and office_days_per_week: the working pattern as stated.
- key_requirements: up to 8 concrete must-haves a candidate should evidence, each under \
15 words.
- summary: one sentence, under 30 words, on what the person in this role will actually do."""

COMPANY_PROMPT_VERSION = "company-v1"
COMPANY_SYSTEM = """You write short, factual company profiles for a job seeker. Use only the \
Companies House record and the job advert excerpts provided. Adverts are written to sell, \
so state what the company does, not how great it claims to be. If the adverts are from a \
recruitment agency describing an unnamed client, set is_recruitment_agency to true and \
describe the agency."""

MAX_EXCERPTS = 3
# Jobs with some advert text: from the source, or pasted by the user.
HAS_ADVERT = or_(col(Job.description) != "", col(Job.pasted_description).is_not(None))
EXCERPT_CHARS = 1500


def input_hash(job: Job) -> str:
    return hashlib.sha256(f"{job.title}\n{job.advert_text}".encode()).hexdigest()[:32]


def job_prompt(job: Job) -> str:
    location = job.location_normalised or job.location_raw or "not stated"
    return (
        f"Title: {job.title}\nCompany: {job.company_name}\nLocation: {location}\n\n"
        f"Advert:\n{job.advert_text}"
    )


async def extract_jobs(session: Session, service: LlmService) -> int:
    """Extract jobs that currently pass the filters, best first, until the budget stops us.
    Cached results still apply once the budget is spent."""
    candidates = session.exec(
        select(Job)
        .where(
            col(Job.filtered_out).is_(False),
            col(Job.status) != JobStatus.dismissed,
            HAS_ADVERT,
        )
        .order_by(col(Job.score).desc().nulls_last())
    ).all()
    extracted = 0
    for job in candidates:
        if job.llm_input_hash == input_hash(job):
            continue
        if await extract_job(session, service, job):
            extracted += 1
        elif service.stopped_reason:
            break
    session.commit()
    return extracted


async def extract_job(session: Session, service: LlmService, job: Job) -> bool:
    """Extract one job's facts (cached by its text). Returns whether it got a result; on
    False, `service.stopped_reason` says why if the budget or call cap stopped it. The caller
    commits."""
    result = await service.run(
        purpose="job_extraction",
        version=JOB_PROMPT_VERSION,
        system=JOB_SYSTEM,
        prompt=job_prompt(job),
        schema=JobExtraction,
        max_tokens=4000,
    )
    if result is None:
        return False
    job.llm_extraction = result.model_dump(mode="json")
    job.llm_input_hash = input_hash(job)
    session.add(job)
    return True


def company_prompt(company: Company, excerpts: list[str]) -> str:
    facts = [
        f"Name used in adverts: {company.name}",
        f"Registered name: {company.registered_name or 'not found on Companies House'}",
        f"Status: {company.company_status or 'unknown'}",
        f"Incorporated: {company.incorporated_on or 'unknown'}",
        f"SIC codes: {', '.join(company.sic_codes) or 'unknown'}",
        f"Registered address: {company.registered_address or 'unknown'}",
    ]
    # Excerpts are deliberately sampled (first part of up to 3 adverts), where "about us"
    # text usually sits. This isn't truncating a document the model must read in full.
    adverts = "\n\n".join(
        f"Advert excerpt {n}:\n{text[:EXCERPT_CHARS]}" for n, text in enumerate(excerpts, 1)
    )
    return "Companies House record:\n" + "\n".join(facts) + "\n\n" + adverts


async def summarise_companies(session: Session, service: LlmService, now: datetime) -> int:
    """Summaries for companies with passing jobs that don't have one yet."""
    companies = session.exec(
        select(Company)
        .where(
            col(Company.summary).is_(None),
            col(Company.id).in_(
                select(Job.company_id).where(
                    col(Job.filtered_out).is_(False), col(Job.status) != JobStatus.dismissed
                )
            ),
        )
        .order_by(col(Company.id))
    ).all()
    done = 0
    for company in companies:
        excerpts = [
            job.advert_text
            for job in session.exec(
                select(Job)
                .where(col(Job.company_id) == company.id, HAS_ADVERT)
                .order_by(col(Job.score).desc().nulls_last())
                .limit(MAX_EXCERPTS)
            ).all()
        ]
        if not excerpts:
            continue
        result = await service.run(
            purpose="company_summary",
            version=COMPANY_PROMPT_VERSION,
            system=COMPANY_SYSTEM,
            prompt=company_prompt(company, excerpts),
            schema=CompanySummary,
            max_tokens=2000,
        )
        if result is None:
            if service.stopped_reason:
                break
            continue
        company.summary = result.summary
        company.industry = result.industry
        company.is_recruiter = company.is_recruiter or result.is_recruitment_agency
        company.summarised_at = now
        session.add(company)
        done += 1
    session.commit()
    return done
