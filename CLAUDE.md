# stock-positions

Single-user portfolio tracker. It owns the positions, trades, prices and daily snapshots, and exposes them two ways: REST for a read-only Next.js console, and MCP for Claude sessions (the rwh-overlay skills). All writes go through MCP or the REST API; the console has no write path. It connects to no broker.

## Stack and layout

- `backend/`: FastAPI + SQLModel + uv (Python 3.12), pytest. `app/routers/` handles HTTP only, `app/services/` holds the logic, `app/models.py` the tables, `app/mcp_server.py` the MCP allowlist (`TARGET_OPERATIONS`).
- `frontend/`: Next.js 16.2 App Router + React 19 + TypeScript + Tailwind 4, vitest, Playwright. `lib/api.ts` is the only backend client; `proxy.ts` is the site's Basic Auth gate. This Next.js version has breaking changes: read `node_modules/next/dist/docs/` before writing code (`frontend/AGENTS.md`).
- `supabase/migrations/`: numbered SQL, the only source of schema.
- `scripts/`: imports, backfills, broker reconciliation, migration checks and the public-surface probe. Not a separate uv project; it runs in `backend/`'s environment.
- `openspec/`: `specs/<capability>/spec.md` is the current truth for each capability, indexed in `openspec/specs/README.md`; `config.yaml` holds the project's test commands and guards.
- Deployment: Vercel (frontend) + Render (backend, `render.yaml`) + Supabase (Postgres).

## Architecture discipline (not negotiable)

Breaking any of these is an architecture violation, and the evaluator should BLOCK outright.

- The browser talks only to Next.js. No direct calls to FastAPI, none to Supabase.
- The frontend reaches FastAPI through server-side fetch inside Server Components, all of it wrapped in `frontend/lib/api.ts`.
- Only FastAPI touches the database at runtime.
- Supabase is hosted Postgres and nothing else: none of its generated REST API, and no RLS policies. RLS is enabled in `0003` only to close that REST surface.
- `supabase/migrations/*.sql` is the single source of schema. No Alembic.

## Common commands

```bash
cd backend && uv run python -m uvicorn app.main:app --port 8000   # needs backend/.env
cd frontend && npm run dev                                        # needs frontend/.env.local

cd backend && uv run pytest
cd backend && uv run pytest ../scripts/tests
cd frontend && npm run test
cd frontend && npm run lint          # react-hooks/* are errors, not warnings
cd frontend && npx tsc --noEmit
cd frontend && npm run e2e           # needs the backend running; starts its own frontend
```

Run each line from the repository root. Lint and `tsc` are part of the checklist: green tests catch neither.

## Workflow

Features go through OpenSpec one at a time: `/opsx:explore` -> `/opsx:propose` -> `/opsx:apply` -> `/opsx:archive`. Each task group starts with a failing test and ends with an independent evaluator. A HIGH finding is a BLOCK whatever the score. `docs/reference/sample-change/` is a complete example of a change's artifacts.

Record new pitfalls in `docs/pitfalls.md`, not here. Entries must come from a real failure; do not invent them. Add a line below only if the rule is one every session needs.

## Authentication

- **Backend**: `get_current_user_id` in `app/auth.py` validates the bearer JWT with `SUPABASE_JWT_SECRET` (HS256, `audience="authenticated"`) and returns `sub` as `user_id`; a missing or invalid token is a 401. `user_id` is an opaque external string, never a local foreign key. Every endpoint except `/health` requires it.
- **Frontend to backend**: one long-lived `SERVICE_TOKEN`, held server-side and minted with `scripts/make_service_token.py`.
- **Browser to frontend**: HTTP Basic in `frontend/proxy.ts` on every request. It fails closed: with `BASIC_AUTH_USER` or `BASIC_AUTH_PASSWORD` unset, everyone gets a 401.
- Secrets live only in environment variables, `backend/.env` and `frontend/.env.local`, all git-ignored. Broker statements (`statement/`) never enter the repository.

## Testing rules

- Mock every external dependency (yfinance, Anthropic API). No real network requests in tests.
- Any feature that calls an external API needs tests for the timeout path and the exception path.
- Every new router ships with both a router test and a service test.

## Most important rules

The words in parentheses are search terms for the full entry in `docs/pitfalls.md`.

**Money and data**
- Every P&L, return, cost or share figure must state which basis or denominator it uses, in the spec and on screen. Never put two bases under one name (`When two bases happen to be equal`).
- `null` and `0` are different claims: "cannot be computed" shows `—`, never `$0.00` or `0.0%`. Aggregate with `is not None`, not `x or 0` (`unobservable in a sum`).
- A baseline already contains the trades that produced it; replay only trades on or after its date (`A baseline is a state`).
- Fetch prices with `auto_adjust=False`. It does not undo stock splits, so check any historical price used as a baseline against a statement (`does not stop stock splits`).
- Implement a rule once and share it. Two copies drift, and the guard grows on only one of them (`has two implementations`).

**Backend and API**
- A field that must answer 400 when invalid is declared `Optional[Any]` or `str` and validated in the service layer; a strong Pydantic type answers 422 first. Test both a wrong type and a wrong value, and reject `NaN` and `inf` (`return 400 when invalid`).
- Write request models set `ConfigDict(extra="forbid")`, or a misspelled field returns 200 and changes nothing (`partial-update request model`).
- MCP request bodies must be objects, not top-level arrays, and each new tool needs a test through `tools/call`. Register routers before `mount_mcp` (`goes through`).
- An unauthenticated MCP tool call returns HTTP 200 with the 401 in the body, so never judge `/mcp` by status code (`Some checks cannot give the right answer`).
- Guard against N+1 queries by counting statements, not by timing (`An N+1 query`).
- Missing deployment variables must fail at startup. No localhost fallback in the backend (`must fail at startup`).

**Migrations and production data**
- Check the last migration number before adding one (`Migration numbers collide`). New money columns are `numeric` (`A column-type mismatch`).
- A CHECK passes on `NULL`; use `coalesce` when either side can be null (`Three-valued logic`).
- Adding a column: migrate, then deploy. Dropping one: deploy, then migrate (`which goes first`).
- Most scripts read `DATABASE_URL` from the environment and fall back to `backend/.env`. Confirm which database you are connected to before any write; a dry run looks the same against either (`A dry-run against the wrong database`).

**Next.js and frontend**
- The gate file is `proxy.ts`. A `middleware.ts` is silently ignored and leaves the site open (`renamed`). Do not export a `matcher` (`cannot see the framework's`).
- Server-side fetches carry an explicit timeout (15 s) shorter than the platform limit; Render's free tier sleeps after 15 minutes and takes tens of seconds to wake (`must carry an explicit timeout`).
- `error.tsx` retries with `unstable_retry()`, not `reset()` (`unstable_retry`). `app/layout.tsx` must not fetch data, or errors escape `error.tsx` (`error boundary does not wrap`).
- Data pages use `force-dynamic`. `revalidate` makes the build call the backend and fail when it is asleep (`to a page makes the build hit`).
- The two ends deploy independently, so a new response field may be absent, not just `null`. Check for presence, not `!== null` (`does not mean "has a value"`).
- Take colours from `app/tokens.ts`. Never assemble a `var(--color-...)` name at runtime, because Tailwind drops variables it cannot scan (`Tailwind keeps only`). Assign them by account, bucket or ticker, never by row index.
- Every link or form that changes a filter must carry all the other filters (`How many places build a URL`).

**Tests and verification**
- Ask "can this test fail?" before trusting a pass. Break the implementation on purpose and confirm that the expected test goes red (`mutation probe`).
- jsdom does no layout. Anything stated in pixels needs e2e or a real browser (`jsdom`).
- Clear `app.dependency_overrides` after each test (`dependency_overrides`), and keep MCP cases in the existing roundtrip test (`session manager`).
- Copy fixture shapes from the real file or the library's real signature, not from memory (`sample data used in a test is made up`).
- After a restart, look for the new field in the response; a 401 only proves that something is listening (`After restarting a local service`).

**Working on this Windows machine**
- Smart App Control can block uv's `.exe` launchers: use `uv run python -m <module>` and a signed Python 3.12 (`Smart App Control`).
- In PowerShell use `curl.exe`; `curl` is an alias, and JSON quoting and `~` also behave differently (`PowerShell`).
- Keep `git commit` in its own call: a hook blocks any command containing a standalone `-n` (`block--n-verify`).

## Documentation index

- `README.md`: overview, local setup, deployment summary.
- `docs/user-guide.md`: every view, the basis of each number, and writing data through MCP.
- `docs/deployment.md`: environment variables, access control, deployment, credential rotation.
- `docs/pitfalls.md`: the full record of every pitfall.
- `openspec/specs/README.md`: capability index (in Chinese).
