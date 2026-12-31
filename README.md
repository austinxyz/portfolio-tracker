# stock-positions

Personal portfolio tracker for positions, trades and daily prices. A read-only Next.js console shows the data; a REST API and an MCP endpoint serve it to the console and to Claude sessions, which is where all writes happen.

> **Disclaimer**: nothing in this repository is investment advice, and its market data is not guaranteed to be accurate, timely or complete. It connects to no broker; trades are recorded by you.

- How to use it: [docs/user-guide.md](docs/user-guide.md)
- Deployment and security: [docs/deployment.md](docs/deployment.md)
- Architecture rules and conventions: [CLAUDE.md](CLAUDE.md); pitfalls: [docs/pitfalls.md](docs/pitfalls.md)
- Capability specs: [openspec/specs/](openspec/specs/README.md) (index in Chinese)

## Structure

```
backend/    FastAPI + SQLModel + uv (Python 3.12); REST and MCP
frontend/   Next.js 16.2 + React 19 + TypeScript + Tailwind 4
supabase/   SQL migrations, the only source of schema
scripts/    imports, backfills, broker reconciliation, public-surface probe
openspec/   capability specs and workflow config
docs/       user guide, deployment, pitfalls, a sample change
```

```
browser -> Next.js (Vercel) -> FastAPI (Render) -> Postgres (Supabase)
```

The browser talks only to Next.js. Next.js calls the backend server-side through `BACKEND_URL`, and only the backend touches the database.

## Views

| Route | Shows |
|---|---|
| `/` | Overview: today's move, market value, cost, unrealized, this year and taxable realized P&L, distribution, alerts |
| `/accounts` | Holdings and P&L by account |
| `/buckets` | The same table grouped by what the money is betting on |
| `/positions` | Every position, with stops, targets and filters |
| `/trades` | The trade ledger, with filters and paging |
| `/trend` | Time-weighted return against SPY and QQQ |
| `/composition` | How the mix of buckets or accounts changed over time |
| `/ticker/<TICKER>` | One symbol: closing prices, your fills and cost lines |

Similar-looking numbers can be measured against different bases (cost, start of year, previous close). Each one names its own; the [user guide](docs/user-guide.md) explains them.

## Running locally

Prerequisites: Node 20.19+, Python 3.12, [uv](https://docs.astral.sh/uv/), and a Postgres database with `supabase/migrations/` applied in number order. `0003` refers to Supabase's `anon` and `authenticated` roles, so plain Postgres needs those two roles created first.

1. Create `backend/.env` with `DATABASE_URL` and `SUPABASE_JWT_SECRET`. The backend refuses to start without both.
2. Mint a service token:

   ```bash
   cd backend && uv run python ../scripts/make_service_token.py
   ```

3. Copy `frontend/.env.example` to `frontend/.env.local`, then set `SERVICE_TOKEN` to that token and choose a `BASIC_AUTH_USER` and `BASIC_AUTH_PASSWORD`. Without the last two, every page returns 401.
4. Start both services, each in its own terminal from the repository root:

   ```bash
   cd backend && uv run python -m uvicorn app.main:app --port 8000
   cd frontend && npm install && npm run dev
   ```

5. Open `http://localhost:3000` and sign in with the credentials from step 3.

An empty database shows an empty console. Create the first account and trade through MCP at `http://localhost:8000/mcp`, using the service token as a bearer token: see [Bootstrapping an empty database](docs/user-guide.md#bootstrapping-an-empty-database). Prices do not update on their own; call `refresh_prices` to fetch them.

## Deployment

1. **Supabase**: create a project, remove `public` from the exposed schemas, and apply `supabase/migrations/` in number order. Run the `0003_preflight` query at the end of `0003` before applying that file. Skipping this step can leave your holdings readable through Supabase's generated REST API.
2. **Render**: deploy the backend from `render.yaml`, setting `DATABASE_URL` and `SUPABASE_JWT_SECRET`. `/health` should return `{"status":"ok"}`.
3. **Vercel**: import the repository with `frontend/` as the root directory, setting `BACKEND_URL`, `SERVICE_TOKEN`, `BASIC_AUTH_USER` and `BASIC_AUTH_PASSWORD`. Use a long random password: it is the only thing protecting the site.
4. Check what the deployment exposes without credentials:

   ```bash
   cd backend && uv run python ../scripts/probe_public_surface.py \
       --backend https://<render-host> --frontend https://<your-app>.vercel.app
   ```

   Exit code 0 means everything matched, 1 means something did not, and 2 means a check was skipped. Set `PROBE_BASIC_USER` and `PROBE_BASIC_PASSWORD` to run them all.

Render's free tier sleeps after 15 minutes without a request. The first visit then shows a loading page and an automatic retry while the backend wakes, which is normal. Full steps, credential rotation and troubleshooting are in [docs/deployment.md](docs/deployment.md).

## Tests

Tests make no real network requests. Run each line from the repository root:

```bash
cd backend && uv run pytest
cd backend && uv run pytest ../scripts/tests
cd frontend && npm run test
cd frontend && npm run lint
cd frontend && npx tsc --noEmit
cd frontend && npm run e2e      # needs the backend running
```

The unit tests cover the arithmetic. The Playwright e2e tests cover what jsdom cannot: layout, ring sizes, horizontal overflow and the sign-in gate.

## License

[MIT](LICENSE)
