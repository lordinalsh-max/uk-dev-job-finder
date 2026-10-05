# UK Dev Job Finder — Development Plan

> Paste this file into a new repo as `PLAN.md` and ask Claude Code to work through it phase by phase.
> Suggested opening prompt: *"Read PLAN.md. Set up Phase 0, then stop and show me what you've built before moving on."*

---

## 1. Goal

A personal, single-user app that regularly pulls new UK software developer/engineer job postings from several sources, scores them against my preferences (location, salary, tech stack, seniority, remote policy, etc.), and shows the best matches in a web dashboard with a role summary and company background to help me apply.

## 2. Constraints and principles

- **Backend:** Python 3.12+. **Frontend:** TypeScript.
- Single user, runs locally (or on a small VPS) — no auth or multi-tenancy needed at first.
- **Stick to legitimate data access.** Indeed and LinkedIn both ban automated scraping in their terms of service, and LinkedIn actively blocks and pursues scrapers. Use official APIs and job-alert emails as the main sources. Any scraper must be an optional adapter that is off by default (see §5).
- Every job source is a plug-in behind one interface, so adding or removing a source never touches the core logic.
- Keep it simple: SQLite, one backend process, one frontend. Don't add infrastructure until it's needed.

## 3. Tech stack

| Area | Choice |
|---|---|
| Python tooling | `uv` (deps and venv), `ruff` (lint and format), `mypy --strict`, `pytest` |
| API | FastAPI + Pydantic v2 |
| DB | SQLite via SQLModel/SQLAlchemy 2.0, migrations with Alembic |
| HTTP | `httpx` (async), `tenacity` for retries |
| Scheduling | APScheduler, running inside the backend process |
| LLM (optional) | Anthropic API, used to extract structured fields from descriptions and write summaries |
| Frontend | Vite + React + TypeScript, TanStack Query, Tailwind, `pnpm` |
| API types | Generate TS types from FastAPI's OpenAPI schema with `openapi-typescript` (no hand-written duplicate types) |
| Frontend tests | Vitest + React Testing Library, Playwright for one smoke test |
| Packaging | `docker-compose.yml` with `backend` and `frontend` services |

## 4. Repo layout

```
job-finder/
├── CLAUDE.md                # conventions and commands for Claude Code
├── PLAN.md                  # this file
├── docker-compose.yml
├── backend/
│   ├── pyproject.toml
│   ├── alembic/
│   ├── src/jobfinder/
│   │   ├── api/             # FastAPI routers
│   │   ├── core/            # config, logging, db session
│   │   ├── models/          # SQLModel tables + Pydantic schemas
│   │   ├── sources/         # one module per job source (adapter pattern)
│   │   ├── pipeline/        # normalise → dedupe → enrich → score
│   │   ├── enrichment/      # LLM extraction, company lookup
│   │   ├── scoring/
│   │   └── scheduler.py
│   └── tests/               # plus tests/fixtures/ with recorded API responses
└── frontend/
    ├── package.json
    └── src/
        ├── api/             # generated types + typed client
        ├── components/
        ├── pages/           # Dashboard, JobDetail, Preferences, Tracker
        └── hooks/
```

## 5. Data sources

Build these in priority order. Each one implements:

```python
class JobSource(Protocol):
    name: str
    async def fetch(self, query: SearchQuery, since: datetime) -> list[RawJob]: ...
```

1. **Reed.co.uk API.** UK-focused and free with an API key. Gives salary ranges, location and full descriptions.
2. **Adzuna API.** Free tier with good UK coverage. It aggregates many boards, including a lot of the listings that also appear on Indeed.
3. **Job-alert email ingestion (the legitimate route to LinkedIn and Indeed).** I set up saved-search email alerts on LinkedIn and Indeed. The app reads those emails from a dedicated Gmail label or folder over IMAP or the Gmail API, parses the job cards, and stores each job's title, company, location and URL. The full job page is **not** scraped. The user opens it from the dashboard.
4. **Optional/extra:** Jooble API, the Findwork.dev API, company ATS feeds (Greenhouse, Lever and Ashby have public JSON job boards for target companies), and remote-job RSS feeds.
5. **Disabled-by-default scraper adapter** (e.g. `python-jobspy`). Include it only behind `ENABLE_SCRAPERS=false`, with a README warning about ToS and account or IP bans. Low priority.

> Before each adapter, check the provider's current API docs and terms. Record rate limits in the adapter and follow them.

## 6. Core data model

- **Job:** id, source, source_id, url, title, company_name, location_raw, location_normalised, remote_policy (onsite/hybrid/remote/unknown), salary_min, salary_max, salary_period, contract_type (perm/contract), ir35 (inside/outside/unknown), seniority, tech_stack (list), description, posted_at, first_seen_at, dedupe_hash, score, score_breakdown (JSON), status.
- **Company:** name, companies_house_number, website, size, industry/SIC, incorporation date, registered address, summary, notes.
- **Preferences:** a single row or a YAML file. Holds locations (with max commute radius), remote tolerance, salary floor, must-have / nice-to-have / avoid tech, seniority range, excluded companies and keywords, and contract vs perm.
- **Application:** job_id, status (new → shortlisted → applied → interviewing → offer/rejected/withdrawn), dates, notes, CV version used.

## 7. Pipeline

`fetch → normalise → dedupe → enrich → score → store → notify`

- **Normalise:** Convert salaries to annual GBP (turn day rates into an annual equivalent and keep the raw value). Map UK locations to a town and region, with lat/long from the free postcodes.io API. Detect remote/hybrid from the text.
- **Dedupe:** The same job often appears on several boards. Hash the normalised title, company and location, then fuzzy-match titles with `rapidfuzz`. Merge the duplicates and keep every source URL.
- **Enrich:**
  - Pull the tech stack, seniority, IR35 status, visa sponsorship and years of experience out of the description. Start with a keyword/regex dictionary. Add an optional LLM extractor that returns a Pydantic model, cache its results, and stay within a cost limit.
  - Company lookup through the **Companies House API** (free, UK), which gives legal status, age, SIC codes and officers. Add the company website and a short LLM-written summary if enabled.
- **Score (0–100):**
  - Hard filters remove a job outright: below the salary floor, excluded company, out of range and not remote, a wrong-seniority keyword in the title.
  - Weighted soft score: tech overlap (must-have vs nice-to-have), salary above the floor, commute distance, recency, remote preference.
  - Store the per-factor breakdown so the UI can explain *why* a job scored as it did.
  - Weights live in config so I can tune them.

## 8. API endpoints (FastAPI)

- `GET /jobs` supports filters (min score, status, source, remote, salary, text search), sorting and pagination.
- `GET /jobs/{id}` returns the job with its company, score breakdown and all source links.
- `PATCH /jobs/{id}` updates status and notes.
- `GET/PUT /preferences`
- `POST /ingest/run` triggers a manual fetch. `GET /ingest/runs` returns the history, with a per-source count of items fetched, new items and errors.
- `GET /stats` shows new jobs per day, jobs per source and the application funnel.

## 9. Frontend pages

- **Dashboard:** A list of new matches sorted by score, with tags for salary, location/remote and stack. It has quick filters and buttons to shortlist, dismiss or mark as applied, plus a "new since last visit" marker.
- **Job detail:** The job description with matched tech highlighted, the score breakdown, and a company panel with the Companies House facts, website and summary. It also has an "Application aids" section: key requirements as a checklist, suggested points to cover in a cover letter (LLM, optional), and links to the original postings.
- **Preferences:** A form that edits every scoring input and shows a live preview of how many current jobs pass.
- **Tracker:** A Kanban view or table of applications by status.
- Design needs: responsive, dark mode, and all types generated from the backend schema.

## 10. Phased build

Each phase ends with passing tests, `ruff` + `mypy` + `eslint` + `tsc` all clean, and a short summary for me to review.

**Phase 0: Scaffolding**
Create the repo structure, `uv` project, Vite app, docker-compose, pre-commit hooks, `.env.example`, and a `CLAUDE.md` listing the commands (run, test, lint, generate types) and conventions. Add a health-check endpoint and have the frontend display it.

**Phase 1: Models and first source**
Set up the DB models and Alembic migrations, the `JobSource` protocol, and the Reed adapter. Add a CLI command, `jobfinder ingest --source reed`, and test it against recorded fixtures with no live calls in tests (use `respx` to mock `httpx`).

**Phase 2: Pipeline**
Build normalisation (salary, location, remote), dedupe and a second source (Adzuna). Make ingest runs idempotent and log each run.

**Phase 3: Preferences and scoring**
Store preferences, apply the hard filters, add the weighted scorer and the score breakdown. Use table-driven unit tests covering edge cases (no salary given, day rates, "London (hybrid)", "Remote UK only").

**Phase 4: API and dashboard MVP**
Build the endpoints, generate TS types, and add the Dashboard and Job detail pages. This is the first usable version.

**Phase 5: Scheduler and notifications**
APScheduler runs every N hours, backs off politely and records errors per source. Optionally send a notification for jobs above a score threshold (email digest, ntfy.sh or Telegram bot).

**Phase 6: Enrichment**
Add the Companies House lookup, the LLM extraction and summary (behind a feature flag, with caching and a cost limit), and the company panel in the UI.

**Phase 7: Email-alert ingestion**
Add the IMAP/Gmail adapter that parses LinkedIn and Indeed alert emails, with parsers tested on saved sample emails.

**Phase 8: Tracker and application aids**
Add the application status workflow, the Kanban page, and the requirements checklist and cover-letter pointers.

**Phase 9: Preferences page and hardening**
- **Preferences page** (§9), so `preferences.json` no longer needs hand-editing:
  - A form for every scoring input: locations with work patterns, salary and day-rate floors, tech must-have / nice-to-have / avoid, seniority, exclusions, weights and saved searches.
  - A large **profile** editor (the candidate background that drives the tailored cover-letter plan), with a character count against the 8000 limit and a note on what to include.
  - A live preview of how many current jobs pass before saving (`POST /preferences/preview`). Saving geocodes locations and rescores, as `preferences load` does.
  - Import from and export to `preferences.json`, so the file and the DB stay interchangeable.
- Structured logging, a view showing each source's health, DB backups, the Playwright smoke test, and a README with setup steps for each API key.

**Phase 10: Always-on running**
Run continuously on the user's Windows desktop: a startup task serving the API and UI from one process, fetches at fixed local times (07:30 and 18:00) with catch-up after sleep or downtime, one scheduler and one fetch at a time across processes, staleness alerts, and file logging.

## 11. Config and secrets (`.env`)

`REED_API_KEY`, `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `COMPANIES_HOUSE_API_KEY`, `ANTHROPIC_API_KEY` (optional), `IMAP_*` or Gmail OAuth creds, `INGEST_INTERVAL_HOURS`, `ENABLE_LLM`, `ENABLE_SCRAPERS=false`. Never commit secrets. Validate config at startup with `pydantic-settings`.

## 12. Instructions for Claude Code

- Work one phase at a time. Propose a short plan before writing code, then stop at the end of each phase for my review.
- Write tests alongside the code. External HTTP calls are always mocked in tests.
- Prefer small, typed, pure functions in `pipeline/` and `scoring/` so they're easy to test.
- Don't add dependencies beyond this plan without saying why.
- Keep `CLAUDE.md` up to date with commands and any decisions made.
- If an external API's current docs differ from this plan, follow the docs and flag the difference to me.

## 13. Later ideas

- Match jobs against my CV (embedding similarity) as an extra scoring factor.
- Salary benchmarking across the jobs collected.
- Browser extension to "save to Job Finder" from any job page I visit by hand.
- Tailor a CV for a specific job with the LLM.
