# Job Finder — notes for Claude Code

Personal UK dev-job finder. The full spec and phased roadmap live in [PLAN.md](PLAN.md); setup and API-key steps are in [README.md](README.md). Work one phase at a time and stop for review at the end of each.

## Layout

- `backend/`: Python 3.12+ (developed on 3.13), FastAPI, `src/jobfinder/` package, managed by `uv`
- `frontend/`: Vite + React + TypeScript + Tailwind v4 + TanStack Query, managed by `pnpm`
- `docker-compose.yml`: `backend` (port 8000) and `frontend` (Vite dev server, port 5173)

## Commands

Backend (run from `backend/`):

| Task | Command |
|---|---|
| Install | `uv sync` |
| Run API (reload) | `uv run uvicorn jobfinder.main:app --reload` |
| Test | `uv run pytest` |
| Lint / format | `uv run ruff check .` / `uv run ruff format .` |
| Types | `uv run mypy` (strict) |
| Migrate DB | `uv run alembic upgrade head` |
| New migration | `uv run alembic revision --autogenerate -m "..."` (then review it; `test_migrations` fails if models and migrations drift) |
| Preferences | `uv run jobfinder preferences show` / `uv run jobfinder preferences load preferences.json` (start from `preferences.example.json`; your own `preferences.json` is gitignored and was purged from history; locations are geocoded, then all jobs rescored) |
| Rescore | `uv run jobfinder rescore` (re-runs keyword extraction and scoring on every job) |
| Check alert emails | `uv run jobfinder email-check [--days 7] [--save DIR]` (parses recent alerts and prints what it found; stores nothing; `--save` writes raw .eml files, which contain personal data) |
| Enrich | `uv run jobfinder enrich` (Companies House lookups plus LLM extraction and summaries, whichever are configured; also runs after every ingest) |
| Best matches | `uv run jobfinder top [--limit 15] [--all]` (`--all` includes filtered-out jobs with reasons) |
| Scheduled cycle now | `uv run jobfinder scheduled-run` (saved searches, backoff and notifications, exactly as the scheduler runs it) |
| Notifications | `uv run jobfinder notify --test` (needs `NTFY_TOPIC`) / `uv run jobfinder notify` (send pending matches now) |
| Backup | `uv run jobfinder backup [--list]` (SQLite online backup into `BACKUP_DIR`, keeps the newest `BACKUP_KEEP`) |
| Always-on server | `uv run jobfinder serve [--port 8080]` (migrates, then serves the API under `/api` plus `frontend/dist`, with the scheduler; logs to `backend/logs/jobfinder.log`). Installed as a startup task by `scripts/windows/install-task.ps1`; `restart-task.ps1` / `uninstall-task.ps1` |
| Demo server | `uv run python -m jobfinder.demo --db demo.db --reset [--port 8000] [--site] [--scheduler]` (sample data; blanks every credential, LLM off; `--scheduler` is safe because nothing can be fetched) |
| Ingest | `uv run jobfinder ingest --source reed\|adzuna\|all [--keywords ...] [--location London --distance 20] [--since-days N]` (default window: since the source's last successful run, minus 1 day) |

Frontend (run from `frontend/`):

| Task | Command |
|---|---|
| Install | `pnpm install` |
| Dev server | `pnpm dev` (proxies `/api/*` to `BACKEND_URL`, default `http://localhost:8000`) |
| Test | `pnpm test` |
| Lint | `pnpm lint` |
| Types | `pnpm typecheck` |
| Smoke test (Playwright) | `pnpm e2e` (starts the demo backend on 8765 and Vite on 5199; set `PLAYWRIGHT_CHANNEL=msedge` to use the installed Edge, or `pnpm exec playwright install chromium` once) |
| Regenerate API types | `pnpm gen:api` (dumps OpenAPI from the backend, writes `src/api/schema.ts`) |

Whole stack: `docker compose up --build`, then open http://localhost:5173.

Pre-commit: `cd backend && uv run pre-commit install` (hooks: ruff, mypy, tsc, eslint).

## API (FastAPI, `backend/src/jobfinder/api/`)

`GET /system/status` (source health, integrations, scheduler, backups; calls nothing) · `POST /preferences/validate` (fills defaults, saves nothing) · `GET /preferences/tech` · `GET /jobs` (filters: `min_score`, `status`, `source`, `remote`, `min_salary`, `q`, `include_filtered`; `sort`; `limit`/`offset`) · `GET/PATCH /jobs/{id}` · `GET/PUT /preferences` · `POST /preferences/preview` · `POST /ingest/run` (202, background; 409 if one is running) · `GET /ingest/runs` · `GET /stats` · `GET /health`. Interactive docs: http://localhost:8000/docs.

## Frontend (`frontend/src/`)

- Routes: `/` is the Dashboard; `/tracker` is the Kanban board (drag and drop, plus a per-card stage menu); `/jobs/:id` is JobDetail, which includes the application and application-aids panels; `/preferences` is the preferences form (profile, live preview, JSON import/export); `/status` shows source health and integrations. Dashboard filters live in the URL query string.
- Data access goes through hooks in `hooks/` (TanStack Query) on top of the typed client. Import types from `api/types.ts`, which aliases the generated schema.
- Tests use `mockApi()` and `renderRoute()` from `test-utils.tsx` (a handler may return a `Response` for error statuses), and Testing Library cleanup runs in `test-setup.ts`. Vitest only picks up `src/**/*.test.ts(x)`; Playwright specs live in `e2e/`.
- Form fields (`components/preferences/fields.tsx`): `Field` takes a render prop that receives `id` and `aria-describedby`, so hints describe a control rather than becoming part of its name.

## Conventions

- Every phase ends with pytest, ruff, mypy, eslint and tsc all clean.
- **API types are generated, never hand-written.** After changing any backend route or schema, run `pnpm gen:api` and commit `frontend/src/api/schema.ts`. Call the API only through the typed client in `frontend/src/api/client.ts`.
- Give every route an explicit `operation_id` and a Pydantic response model so the generated types stay readable.
- Backend routes have no prefix (`/health`, `/jobs`). The frontend calls `/api/...`, and the Vite proxy strips the prefix.
- Settings come from `jobfinder.core.config.get_settings()` (pydantic-settings, reads the repo-root `.env`). All API keys are optional, and a feature with no key is skipped, not a crash.
- Tests never make real HTTP calls. Mock `httpx` with `respx`, with response fixtures in `backend/tests/fixtures/<source>/`. Async tests use `pytest.mark.anyio`.
- Sources implement `sources.base.JobSource` and emit `RawJob`. An adapter fills structured fields only when the source provides them as structured data; free-text parsing goes in `pipeline/`. Register new sources in `sources/registry.py`.
- Datetimes are always timezone-aware UTC. Use `UTCDateTime` for DB columns, since SQLite drops timezones.
- Pipeline: `sources` produce `RawJob`. Then `pipeline/normalised.py` (using the pure helpers in `normalise.py` and geocoding in `location.py`) turns them into `NormalisedJob`, then `dedupe.py`, then `store.py`, orchestrated by `ingest.py`.
- A `Job` is one real role. Each board's posting is a `JobListing`, and the first one seen is primary. Primary listings overwrite source fields; secondary ones only fill gaps. User state (`status`) and `score` are never overwritten.
- External HTTP goes through `sources/http.PoliteHttp` (throttle plus retries). Adapters whose credentials sit in the URL (Adzuna) must re-raise as `SourceError` with no URL. httpx request logging is silenced in `core/logging.py` for the same reason.
- Tests run on Windows, so keep test code ASCII-only or build special characters with `chr()`.
- Scoring (`scoring/score.py`) is pure: `score_job(JobFeatures, Preferences, now)`. Hard filters return human-readable reasons, and each factor returns a 0-1 score plus a detail string. A factor the user hasn't configured returns None and drops out of the weighted average. A configured factor with missing job data scores neutral. Hard filters only act on known facts.
- `scoring/apply.rescore_jobs` re-runs keyword extraction (`enrichment/keywords.py`) and scoring on every job. It runs after every ingest and every preferences load. Filtered jobs keep their score with `filtered_out=True`.
- Preferences are a Pydantic model (`scoring/preferences.py`) stored as JSON in the single `userpreferences` row. New fields need a default, not a migration.
- Keep `pipeline/` and `scoring/` as small, typed, pure functions.
- Say why before adding a dependency the plan doesn't list.
- Job sources must use official APIs or alert emails. Scrapers stay behind `ENABLE_SCRAPERS=false`.

## Decisions log

- **Phase 0:** Local dev uses the system Python 3.13 (`.python-version`), which fits the plan's 3.12+. mypy checks against 3.12 as the floor. Docker uses `python:3.13-slim`.
- **Phase 0:** Added `openapi-fetch` (same project as `openapi-typescript`) as the typed client, so there is no hand-written fetch wrapper.
- **Phase 0:** TypeScript is pinned to `~5.9` because typescript-eslint and openapi-typescript don't support TS 6.1+/7 yet.
- **Phase 0:** Dark mode follows the OS (`prefers-color-scheme`) through Tailwind's default `dark:` variant.
- **Phase 1:** The CLI uses stdlib `argparse`, so no new dependency.
- **Phase 1:** `Job.raw_payload` stores the source response verbatim, so Phase 2 normalisation can be re-run without refetching.
- **Phase 1:** `Job.status` is dashboard triage (new/shortlisted/dismissed/applied). The application workflow lives on `Application.status`.
- **Phase 1:** `IngestRun` has one row per source per run. Preferences storage is deferred to Phase 3, where its shape gets decided.
- **Phase 1:** Reed has no date filter, so `since` is applied client-side. Details are fetched only for results inside the window. The adapter throttles to 0.5 s between requests; Reed documents no limit.
- **Phase 1:** The Reed fixtures are hand-built from the documented and observed response shape, not recorded. Phase 2 confirmed the field names and dates against the live API.
- **Phase 2:** Day and hourly rates are annualised at 220 working days and 7.5 hours a day; the raw values are kept. An unknown period is taken from the text if possible, otherwise from magnitude (under £200 is hourly, under £2,000 a day rate). Salaries of zero or less count as unstated, because Reed sends `minimumSalary: 0`.
- **Phase 2:** Adzuna's `salary_is_predicted` estimates are dropped (they stay in the payload). **Its terms require a "Jobs by Adzuna" attribution wherever its listings are shown. Add it in Phase 4.** Limits: 25/min, 250/day, 1000/week, 2500/month. The adapter throttles to 2.5 s and 5 pages a run.
- **Phase 2:** Dedupe was tuned on a real Reed run. Agencies post many distinct roles under one generic title, so a job never absorbs two listings from the same source. Fuzzy matches (token-sort ratio of 95 or more) also need the same seniority words and overlapping salaries.
- **Phase 2:** Geocoding uses postcodes.io (`/postcodes`, `/outcodes`, `/places`) and caches hits and misses forever in `geocache`. Ambiguous names pick an exact match, then the biggest settlement, so "Richmond" resolves to North Yorkshire. Biasing towards the preferred locations is a Phase 3 follow-up. Counties ("Oxfordshire") don't resolve.
- **Phase 3:** Preferences live in the DB (one JSON row), not YAML, so Phase 4's form can edit them. Scoring weights live in the preferences too, so they're tunable.
- **Phase 3:** Keyword extraction for tech, seniority and IR35 was pulled forward from Phase 6 because scoring needs tech and seniority. The LLM extractor stays in Phase 6.
- **Phase 3:** Default weights are tech 35, salary 25, commute 15, recency 10 (7-day half-life) and remote 15. Tech combines must-have (0.7) and nice-to-have (0.3), minus 0.25 per avoided tech. Salary scales linearly from floor to target (default target is 1.5 × floor). Hybrid commutes count half. Day-rate jobs are checked against `day_rate_floor` when it is set.
- **Phase 3:** A preferred location can be limited to some work patterns (`remote_policies`). For example, a few nearby towns for any pattern, and London for hybrid or unknown only. A job that no location accepts is filtered with "no preferred location takes X roles".
- **Phase 3:** `/places` matches need the query as whole words anywhere in the name, because "Wootton Bassett" is listed as "Royal Wootton Bassett". The biggest settlement wins, so "Wootton" beats the village of Wootton Rivers.
- **Phase 3:** Ambiguous place names prefer places within 60 miles of a preferred location. postcodes.io `/places` is fuzzy full-text search ("USA" once matched "Usan"), so results are filtered to whole-word matches.
- **Phase 4:** Added `react-router` for routing. The CLI, API and (later) the scheduler share `pipeline/runner.ingest_sources`, and an in-process `ingest_lock` allows one ingest at a time.
- **Phase 4:** The job detail API returns `tech_spans` (character offsets from the backend's keyword regexes), so the UI highlights exactly what was scored without duplicating the dictionary in TypeScript.
- **Phase 4:** Adzuna listings show a text "Jobs by Adzuna" credit linked to adzuna.co.uk. Their terms describe a logo (116×23 or larger); swap it in if you ever publish this.
- **Phase 4:** The default DB path is anchored to `backend/jobfinder.db`. The old relative `./jobfinder.db` meant the CLI and server used different files depending on the working directory.
- **Phase 4:** "New since last visit" uses a `localStorage` timestamp. The company panel only links to a Companies House search until Phase 6.
- **Phase 5:** APScheduler is pinned to 3.x (4.x is a rewrite with a different API). It runs in the API process when `ENABLE_SCHEDULER=true`, every `INGEST_INTERVAL_HOURS`, with the first run about 1 minute after startup if one is overdue. It uses coalesce and max_instances=1, and shares the in-process `ingest_lock` with "Fetch now". **Starting the API therefore fetches from the real sources.** Tests force `ENABLE_SCHEDULER=false` in `conftest.py`.
- **Phase 5:** What to fetch lives in `Preferences.searches` (saved searches). Each (source, search) pair has its own fetch window, taken from `IngestRun.search`. The CLI or API `keywords` option runs a one-off search named "cli" or "api" instead.
- **Phase 5:** Backoff: after k consecutive failures a source waits interval × 2^(k-1), capped at 24h, before the scheduler retries it. "Fetch now" ignores backoff. A failing source isn't hit with its remaining searches in the same cycle, and one alert goes out at exactly 3 consecutive failures.
- **Phase 5:** Politeness: `JobSource.fetch` receives `known_ids`. Reed skips the details request for stored jobs and returns `partial=True`, which only bumps `last_seen_at`. Adzuna's limits (25/min, 250/day, 1000/week, 2500/month) fit 3 searches × 5 pages × 4 runs a day, which is about 1800 a month.
- **Phase 5:** Notifications use ntfy: a JSON POST to the server root with the topic in the body, so URLs and errors never contain it. After each scheduled cycle, one digest covers new, passing, unnotified jobs with score ≥ `NOTIFY_MIN_SCORE`. `Job.notified_at` means each job is sent at most once; a failed send leaves jobs pending for the next cycle.
- **Phase 6:** The pipeline order after fetching is store, rescore, enrich (`enrichment/run.enrich_all`), rescore. Enrichment targets jobs that pass the filters, best score first.
- **Phase 6:** Companies House matching uses `company_key` fuzzy ratio ≥ 92 (active companies win ties), with no guess below that. A `Company` row per key links jobs through `Job.company_id`. Lookups are cached for 90 days, errors retry after a day, and a run stops at a 429. The throttle is 0.6 s (limit 600 per 5 minutes). Recruitment agencies are detected by SIC 78109, 78200 or 78300, name keywords, or the LLM, and shown as an "Agency" tag plus a warning.
- **Phase 6:** LLM access goes through `enrichment/llm.LlmClient` (a protocol; tests use a fake, since the SDK 1.x runs on `httpx2`, which respx can't mock). The model defaults to `claude-haiku-4-5`, the cheapest; the user asked for the lowest cost. Haiku gets a plain `client.messages.parse(output_format=<Pydantic>)`, because it rejects `effort`. Opus, Sonnet 5.5 and Fable models go through `client.beta.messages.parse` with `effort="low"` and server-side refusal fallbacks (`fallbacks="default"`, beta `server-side-fallback-2026-07-01`). Every call is logged in `llmcall` with its cost; results are cached in `llmcache` by (purpose, prompt version, model, input); `LLM_MONTHLY_BUDGET_USD` (default $2) and `LLM_MAX_CALLS_PER_RUN` (40) are hard stops. Bump `JOB_PROMPT_VERSION` or `COMPANY_PROMPT_VERSION` when prompts change.
- **Phase 6:** LLM extraction merges into scoring in `scoring/apply.enrich_keywords`. Keyword matches win; the LLM fills gaps (seniority, IR35, remote policy) and adds tech only if `canonical_tech` recognises it. Visa, years of experience, key requirements and a summary are shown in the UI ("At a glance").
- **Phase 7:** The email source (`sources/email_source.py`) reads alert emails over IMAP using the stdlib `imaplib` in a thread, so there's no new dependency. It's strictly read-only: a read-only select (EXAMINE) and `BODY.PEEK[]`. Errors become `SourceError` messages that never contain the password. Gmail with an app password is the supported setup. Microsoft mailboxes reject password IMAP ("Basic authentication is disabled"), so the user forwards alerts from Outlook to Gmail rather than us adding OAuth.
- **Phase 7:** The parsers (`sources/email_alerts.py`) are layout-agnostic: they find job links by URL (LinkedIn `/jobs/view/<id>`, Indeed `jk=<hex>`) and read card text in document order (title, company, location, then the rest as a snippet). Tracking parameters are stripped to canonical URLs. Sponsored Indeed `pagead` links are skipped because they carry no stable ID. There's a plain-text fallback. Job pages are never fetched. Listings use source `linkedin` or `indeed`, so they merge with Reed and Adzuna duplicates; the adapter itself is `email`, with `uses_query = False`, so it runs once per cycle under the "alerts" window.
- **Phase 7:** The test fixtures in `tests/fixtures/emails/` are synthetic, and a test enforces `example.com` addresses. Real alerts saved with `email-check --save` must be redacted before they're added. Tests blank `IMAP_HOST` so they never log in to a real mailbox (an early run did, against the user's Outlook; the login was refused).
- **Phase 8:** Workflow rules live in `applications/workflow.py`; don't set `Job.status` or `Application.status` directly anywhere else. Shortlisting or marking applied on the dashboard creates or advances the application. Un-shortlisting or dismissing removes an application still at "shortlisted", but once applied it stays. Moving a card updates `Job.status`. Every move writes an `ApplicationEvent`, and `applied_at` is set the first time a job reaches "applied". Notes stay on `Job.notes`, and `Application.notes` was dropped. The migration backfills applications for jobs shortlisted or applied before the tracker existed.
- **Phase 8:** The requirements checklist uses the LLM's `key_requirements` when extraction ran; otherwise `requirements_from_advert` takes bullets under requirement-style headings. Headings are classified by keyword, with "other" words (benefits, responsibilities, desirable, programme or course, salary) winning. Tuning against 109 real Reed adverts took coverage from 26 to 51; the rest are correctly ignored (training course lists, benefits, responsibilities). Ticks are stored in `Job.requirement_checks`. The rule-based cover-letter pointers need no LLM; the tailored plan (`POST /jobs/{id}/cover-letter-plan`) is on demand only, uses `Preferences.profile`, and is stored on `Job.cover_letter_plan`.
- **Phase 8:** openapi-typescript makes request fields with a non-null default required, so give optional request flags `None` defaults (see `ApplicationUpdate.clear_next_action`).
- **Previews:** never run a preview backend against real credentials. Use the `backend-demo` launch config (`python -m jobfinder.demo`), which blanks every key and refuses to start if one survives, because the scheduler fetches real sources about a minute after startup. This happened once in Phase 8 (a read-only Gmail fetch into the demo database).
- **Phase 2:** SQLite migrations run with `PRAGMA foreign_keys=OFF` (in `alembic/env.py`) because batch mode rebuilds tables.
- **Phase 9:** The preferences page edits the DB row directly; `preferences.json` is now just an import/export format (`POST /preferences/validate` fills defaults, so the frontend doesn't duplicate them). Renaming a location clears its coordinates so it is geocoded again on preview or save. The form remounts only after a save, never on background refetches, so unsaved edits survive.
- **Phase 9:** Logging is stdlib only. `LOG_FORMAT=json` gives one object per line; context goes in `extra={...}` (kept as fields in JSON, appended as `[k=v]` in text). `configure_logging` replaces root handlers. `httpx2` (the Anthropic SDK's client) logs request URLs at INFO too, so it is silenced alongside `httpx`.
- **Phase 9:** Backups use `sqlite3.Connection.backup` (consistent while running), named `jobfinder-YYYYmmdd-HHMMSS.db` in UTC, pruned to `BACKUP_KEEP`. The scheduler runs them every `BACKUP_INTERVAL_HOURS` (default 24, 0 = off) in its thread pool, so it only happens while `ENABLE_SCHEDULER=true`. Docker writes them to `/data/backups` in the volume.
- **Phase 9:** Source health (`api/system.py`) reuses the scheduler's `failure_streak`/`backoff_until`, so the Status page agrees with what the scheduler will do. The Companies House key is checked for the 36-character REST-key shape; the key itself is never returned.
- **Phase 9:** Added `@playwright/test` (the plan lists Playwright). The smoke test runs against `jobfinder.demo` with its own DB (`frontend/e2e/.data/`), so it never needs network or credentials, and fails on any console error or 4xx/5xx API response. The app gained an inline SVG favicon because the missing one was a console 404.
- **Phase 10 (always-on):** The user runs the app on their Windows desktop (mostly on) as a Task Scheduler task (`scripts/windows/`, S4U, at startup and logon, restart every minute), via `jobfinder serve` on port 8080. `site.create_site` mounts the unchanged API app at `/api` (so the frontend's `/api/...` calls need no proxy) and serves `frontend/dist` with an index.html fallback; it passes the API's `lifespan` because mounted apps' lifespans don't run. `serve` runs Alembic migrations first.
- **Phase 10:** Fetch times are fixed local times (`INGEST_TIMES`, default 07:30 and 18:00, `TIMEZONE` Europe/London; `tzdata` added because Windows has no IANA database). Instead of cron or interval triggers, a watchdog ticks every 5 minutes and asks `core/schedule.Schedule.due(last_cycle, now)`, so slots missed during sleep or downtime run on return and collapse into one run. Cycles are recorded in `SchedulerCycle` (manual fetches aren't cycles); a cycle that ran no source still counts, or the watchdog would loop. Backups are checked on the same tick. Backoff and staleness use `Schedule.cycle` (the shortest gap between slots) in place of `INGEST_INTERVAL_HOURS`, which now only applies when `INGEST_TIMES` is empty.
- **Phase 10:** `core/locks.FileLock` (msvcrt or fcntl; the OS releases it if the process dies) sits beside the DB: `scheduler` (one scheduling process per database, others serve without scheduling) and `ingest` (one fetch at a time across processes; `runner.exclusive_ingest`/`acquire_ingest` take it with the asyncio `ingest_lock`). Lock files end in `.jobfinder-lock` and are gitignored.
- **Phase 10:** A source is "stale" when its last success is older than 2 cycles; ntfy alerts once, in the cycle that crosses the threshold (stateless: it compares against the previous cycle's start). Adzuna fetches up to `CATCH_UP_PAGES` (10) when the window is longer than 2 days. `jobfinder serve` always logs to a rotating file (`LOG_FILE`, default `backend/logs/jobfinder.log`).
- **Pasted adverts:** LinkedIn and Indeed jobs only have an alert-email snippet, so the job page lets the user paste the full advert (`PUT /jobs/{id}/advert`, `DELETE` to revert). It's stored in `Job.pasted_description`, separate from `description`, which ingest rewrites on every sighting, so fetches never clobber it. Everything that reads advert text uses `Job.advert_text` (pasted, else the source's): keyword enrichment, scoring, the requirements checklist, the cover-letter plan, LLM extraction (its input hash includes the paste, so changes re-extract), tech spans and search. Saving tidies the text (`aids.tidy_pasted_advert`), clears the cover-letter plan, rescores that job (`scoring/apply.rescore_job`) and, if the LLM is on, runs one extraction (`enrichment/extract.extract_job`); a skipped extraction comes back as `JobDetail.notice`. The LLM client is a FastAPI dependency (`api/deps.get_llm_client`) so tests inject `FakeLlm`.
