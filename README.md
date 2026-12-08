# Job Finder

A personal, single-user app that collects UK software developer jobs from several sources, scores them against your preferences, and helps you track and write applications.

- **Sources:** Reed and Adzuna (official APIs), plus LinkedIn and Indeed alert emails read from a Gmail label.
- **Scoring:** hard filters (location and commute, salary, contract type, seniority, exclusions) and a weighted score with a per-factor breakdown.
- **Enrichment (optional):** Companies House facts and recruitment-agency detection, and LLM extraction and summaries with a monthly budget.
- **Applying:** a Kanban tracker, a requirements checklist, cover-letter pointers and an optional tailored cover-letter plan.
- **Runs itself:** fetches every few hours, sends ntfy notifications for strong matches, and backs up its database daily.

Every integration is optional. With no keys at all the app still runs; it just has nothing to fetch.

## Quick start

You need Python 3.12+, [uv](https://docs.astral.sh/uv/), Node 22+ and [pnpm](https://pnpm.io/).

```bash
cp .env.example .env            # then fill in the keys you have (see below)

cd backend
uv sync
uv run alembic upgrade head     # creates backend/jobfinder.db
uv run uvicorn jobfinder.main:app --reload

# in a second terminal
cd frontend
pnpm install
pnpm dev                        # http://localhost:5173
```

Open http://localhost:5173, go to **Preferences**, set your locations, salary, tech and profile, then click **Save and rescore**. Use **Fetch now** in the header for a first fetch rather than waiting for the scheduler.

Docker alternative: `docker compose up --build`, then open http://localhost:5173. The database and backups live in the `backend-data` volume.

> **The API process fetches from real sources.** With `ENABLE_SCHEDULER=true` (the default) it fetches at 07:30 and 18:00 (`INGEST_TIMES`), and about a minute after startup if a fetch is overdue. Set it to `false` to fetch only on demand.

For day-to-day use, install it to run in the background instead: see [Run it continuously](#run-it-continuously-windows).

### Try it without any keys

```bash
cd backend
uv run python -m jobfinder.demo --db demo.db --reset
```

This serves sample jobs, applications and fetch history on port 8000, so `pnpm dev` works against it. It blanks every credential and turns the scheduler and LLM off whatever your `.env` says, so it can't contact anything.

## API keys and accounts

All settings go in `.env` at the repo root; `.env.example` lists every one with its default. Restart the backend after changing it. The **Status** page shows what is configured and how each source is doing, without making any calls.

### Reed (job source, free)

1. Sign up at https://www.reed.co.uk/developers/jobseeker.
2. Once registered, your API key is shown on the jobseeker API page.
3. Set `REED_API_KEY=...`.

Reed documents no rate limit. The app waits 0.5 s between requests and skips detail requests for jobs it has already stored.

### Adzuna (job source, free)

1. Register at https://developer.adzuna.com/signup.
2. Copy the Application ID and Application Key from your developer dashboard.
3. Set `ADZUNA_APP_ID=...` and `ADZUNA_APP_KEY=...`.

The free tier allows 25 requests a minute and 250 a day (1,000 a week, 2,500 a month). The default of 3 saved searches × 5 pages × 4 runs a day stays inside that. Adzuna's terms require a "Jobs by Adzuna" credit wherever its listings appear; the dashboard shows one.

### Companies House (company facts, free)

1. Create an account at https://developer.company-information.service.gov.uk/.
2. **Your applications > Create an application**, and choose the **Live** environment.
3. In the application, **Create new key** and choose **REST**.
4. Copy the key, a 36-character UUID such as `1a2b3c4d-...`, and set `COMPANIES_HOUSE_API_KEY=...`.

Streaming keys, OAuth client IDs and Sandbox (test) keys won't work. The Status page warns if the key isn't 36 characters. The limit is 600 requests per 5 minutes; lookups are cached for 90 days.

### Anthropic (LLM extraction and cover-letter plans, paid, optional)

1. Create an API key at https://console.anthropic.com/ (**Settings > API keys**) and add credit. The API has no free tier.
2. Set `ANTHROPIC_API_KEY=...` and `ENABLE_LLM=true`.

The default model, `claude-haiku-4-5`, is the cheapest, at about $0.004 per job. `LLM_MONTHLY_BUDGET_USD` (default 2) and `LLM_MAX_CALLS_PER_RUN` (default 40) are hard stops, and the Status page shows this month's spend. Your profile is only sent when you click **Generate** for a tailored cover-letter plan.

### Gmail (LinkedIn and Indeed alert emails, free)

The app reads one Gmail label over IMAP, strictly read-only: messages aren't marked as read, moved or deleted.

1. Turn on 2-Step Verification for your Google account.
2. Create an app password at https://myaccount.google.com/apppasswords.
3. In Gmail, create a filter `from:(jobalerts-noreply@linkedin.com OR jobs-noreply@linkedin.com OR alert@indeed.com)` that applies the label `JobAlerts`.
4. Set:
   ```
   IMAP_HOST=imap.gmail.com
   IMAP_USER=you@gmail.com
   IMAP_PASSWORD=<the 16-character app password>
   IMAP_FOLDER=JobAlerts
   ```

Outlook and Microsoft 365 mailboxes don't work, because Microsoft has turned off password IMAP logins. Forward your alerts to Gmail instead. To see what the parsers find without storing anything, run `uv run jobfinder email-check --days 7`.

### ntfy (phone notifications, free)

1. Install the ntfy app (https://ntfy.sh) and subscribe to a new topic.
2. Set `NTFY_TOPIC=...` and send a test with `uv run jobfinder notify --test`.

Anyone who knows the topic can read your alerts, so make it long and random, for example `jobfinder-<32 random characters>`. After each scheduled fetch you get one digest of new jobs scoring at least `NOTIFY_MIN_SCORE` (default 70), plus an alert if a source fails 3 times in a row.

## Using it

- **Jobs:** new matches by score, with filters. Shortlist, dismiss or mark applied.
- **Job page:**
  - Highlighted tech, the score breakdown and the company panel.
  - **Paste the full advert** for LinkedIn and Indeed jobs. Their alert emails only carry a snippet, so open the posting, copy the description and paste it. The checklist, cover-letter aids, tech matching and score then use it, and so does LLM extraction if it's on. You can revert to the original at any time.
  - **Application:** the job's stage, CV version, next action and history.
  - **Application aids:** the requirements checklist, cover-letter pointers and the optional tailored plan.
- **Tracker:** applications by stage. Drag cards, or use each card's stage menu.
- **Preferences:** everything that drives scoring and fetching.
  - Includes your profile for the cover-letter plan.
  - A live count shows how many current jobs would pass before you save.
  - **Import JSON / Export JSON** move preferences in and out as a `preferences.json` file. The CLI equivalent is `uv run jobfinder preferences load preferences.json`.
- **Status:**
  - Each source's last run, failures and backoff.
  - Companies House and LLM usage.
  - Scheduler and backups.

Your own `backend/preferences.json` is gitignored, because it holds personal details such as your locations and profile. `backend/preferences.example.json` is the committed starting point.

## Run it continuously (Windows)

This installs Job Finder as a background task that starts with Windows, restarts itself if it stops, and serves the API and UI from one process on http://localhost:8080. No terminal needs to stay open.

From an **administrator** PowerShell in the repo:

```bash
powershell -ExecutionPolicy Bypass -File scripts\windows\install-task.ps1
```

Then set `APP_URL=http://localhost:8080` in `.env` so notification links open it, and run `restart-task.ps1` (below).

**How fetching works:**
- It fetches at `INGEST_TIMES` (default 07:30 and 18:00, `TIMEZONE` Europe/London).
- A watchdog checks every 5 minutes. If a time was missed because the PC was asleep or off, it fetches within about 5 minutes of the PC coming back, then carries on as normal. Several missed times become one fetch.
- Nothing is lost while the PC is off:
  - Reed and Adzuna fetch everything posted since each source's last successful fetch. Adzuna pages further back when catching up.
  - Alert emails wait in your Gmail label and are read on the next fetch.
- If the PC is asleep at 07:30, that fetch happens when it wakes. For an exact 07:30 run, set **Sleep** to *Never* in Windows power settings.

**Checking on it:**
- The **Status** page shows the schedule, the next and last fetch, and each source's health.
- A source shows **No recent data** if it hasn't succeeded for two fetch slots, and ntfy sends one alert when that happens. There's also an alert after 3 failures in a row.
- The log is in `backend\logs\jobfinder.log`.
- Task state: `Get-ScheduledTaskInfo JobFinder`.

**Updating:** after `git pull` or editing `.env`, run `scripts\windows\restart-task.ps1` (administrator). It installs dependencies, rebuilds the UI and restarts the task. Database migrations run automatically on start.

**Removing:** `scripts\windows\uninstall-task.ps1`. Your data, backups and logs stay.

**Only one process fetches.** Only one process per database runs the scheduler, and one fetch runs at a time across processes, so running `uvicorn --reload` or the CLI alongside the background task is safe: they defer to it. To run without the task: `cd backend`, then `uv run jobfinder serve` (after `pnpm build` in `frontend`).

## Backups and restore

When the scheduler is on, it copies the database to `BACKUP_DIR` every `BACKUP_INTERVAL_HOURS` (default 24) and keeps the newest `BACKUP_KEEP` (default 14). It uses SQLite's online backup, so copies are consistent while the app runs. The default folder is `backend/backups`.

```bash
uv run jobfinder backup          # take one now
uv run jobfinder backup --list   # list backups
```

To restore, stop the backend (`Stop-ScheduledTask JobFinder` if installed), copy a backup over `backend/jobfinder.db` (or your `DATABASE_URL` file), and start it again.

## Logs

Logs go to stderr, and also to `LOG_FILE` if set. `jobfinder serve` (the background task) always writes `backend/logs/jobfinder.log`, rotated at 5 MB with 5 kept. Set `LOG_FORMAT=json` for one JSON object per line, with context such as source, search, counts and duration as separate fields, for example `... | jq 'select(.source == "reed")'`. API keys never appear in logs: request-URL logging from the HTTP clients is switched off, because Adzuna puts its key in the URL.

## Development

See [CLAUDE.md](CLAUDE.md) for commands and conventions, and [PLAN.md](PLAN.md) for the design.

```bash
cd backend && uv run pytest && uv run ruff check . && uv run mypy
cd frontend && pnpm test && pnpm lint && pnpm typecheck
```

The end-to-end smoke test starts the demo backend and a Vite server on their own ports and drives the main pages in a real browser:

```bash
cd frontend
pnpm exec playwright install chromium   # once; or use an installed browser:
PLAYWRIGHT_CHANNEL=msedge pnpm e2e      # PowerShell: $env:PLAYWRIGHT_CHANNEL="msedge"; pnpm e2e
```
