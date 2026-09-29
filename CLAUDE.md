# Job Finder — notes for Claude Code

Personal UK dev-job finder. The full spec and phased roadmap live in [PLAN.md](PLAN.md). Work one phase at a time and stop for review at the end of each.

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

Frontend (run from `frontend/`):

| Task | Command |
|---|---|
| Install | `pnpm install` |
| Dev server | `pnpm dev` (proxies `/api/*` to `BACKEND_URL`, default `http://localhost:8000`) |
| Test | `pnpm test` |
| Lint | `pnpm lint` |
| Types | `pnpm typecheck` |
| Regenerate API types | `pnpm gen:api` (dumps OpenAPI from the backend, writes `src/api/schema.ts`) |

Whole stack: `docker compose up --build`, then open http://localhost:5173.

Pre-commit: `cd backend && uv run pre-commit install` (hooks: ruff, mypy, tsc, eslint).

## Conventions

- Every phase ends with pytest, ruff, mypy, eslint and tsc all clean.
- **API types are generated, never hand-written.** After changing any backend route or schema, run `pnpm gen:api` and commit `frontend/src/api/schema.ts`. Call the API only through the typed client in `frontend/src/api/client.ts`.
- Give every route an explicit `operation_id` and a Pydantic response model so the generated types stay readable.
- Backend routes have no prefix (`/health`, `/jobs`). The frontend calls `/api/...`, and the Vite proxy strips the prefix.
- Settings come from `jobfinder.core.config.get_settings()` (pydantic-settings, reads the repo-root `.env`). All API keys are optional, and a feature with no key is skipped, not a crash.
- Tests never make real HTTP calls. Mock `httpx` with `respx` (from Phase 1).
- Keep `pipeline/` and `scoring/` as small, typed, pure functions.
- Say why before adding a dependency the plan doesn't list.
- Job sources must use official APIs or alert emails. Scrapers stay behind `ENABLE_SCRAPERS=false`.

## Decisions log

- **Phase 0:** Local dev uses the system Python 3.13 (`.python-version`), which fits the plan's 3.12+. mypy checks against 3.12 as the floor. Docker uses `python:3.13-slim`.
- **Phase 0:** Added `openapi-fetch` (same project as `openapi-typescript`) as the typed client, so there is no hand-written fetch wrapper.
- **Phase 0:** TypeScript is pinned to `~5.9` because typescript-eslint and openapi-typescript don't support TS 6.1+/7 yet.
- **Phase 0:** Dark mode follows the OS (`prefers-color-scheme`) through Tailwind's default `dark:` variant.
