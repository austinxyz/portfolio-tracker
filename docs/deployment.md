# Deployment and security

Environment variables, the two access-control layers, and the Vercel + Render +
Supabase deployment. Creating the first account and trade is in
[user-guide.md](user-guide.md#bootstrapping-an-empty-database).

## Environment variables

| Variable | Purpose | Where it comes from |
|---|---|---|
| `DATABASE_URL` | PostgreSQL connection string (backend) | Supabase project → Settings → Database → URI (pick Transaction Mode) |
| `SUPABASE_JWT_SECRET` | JWT signing secret (backend) | Supabase project → Settings → API → JWT Secret |
| `BACKEND_URL` | Base URL of the backend API (frontend) | The service URL after deploying to Render, e.g. `https://<your-service>.onrender.com` |
| `SERVICE_TOKEN` | Auth token the frontend uses to call the backend (frontend) | A JWT minted by hand from Supabase Auth for an internal service (see the deployment steps) |
| `BASIC_AUTH_USER` | Site access username (frontend) | Your choice |
| `BASIC_AUTH_PASSWORD` | Site access password (frontend) | A long random passphrase of your choice. Do not reuse a password from anywhere else |

## Security: the site itself needs a door

`SERVICE_TOKEN` is the door to the **backend**. The frontend once had no door at
all — opening the production URL showed real positions, because "single user" had
been implemented as "never asks who you are". And a Vercel hostname is not a
secret: every one of them lands in the certificate transparency logs and is
enumerable.

`frontend/proxy.ts` puts HTTP Basic in front of **every** request. Three things
are worth remembering:

**It is called `proxy.ts`, not `middleware.ts`.** Next 16 renamed Middleware to
Proxy, and a `middleware.ts` **is never loaded and never errors** — the build
passes, the deploy succeeds, and the site stays wide open.
`tests/proxy.test.ts` carries a case that **asserts the filename statically**,
because no behavioural test can catch a file the framework never reads.

**With a variable missing it refuses, it does not pass traffic through.** If
either variable is absent or an empty string, every request returns 401 —
including yours. That is deliberate: the opposite turns one typo in the dashboard
into a silently open site that looks exactly like a working one.
**It follows that a local `npm run dev` also needs both variables in
`frontend/.env.local`**, or you cannot get in either.

**It is not a complete authorization scheme.** Next's own documentation says
Proxy "should not be used as a full session management or authorization
solution". What this is, is one gate at the network boundary, suited to "there is
exactly one principal and nothing to distinguish". If this app ever gains a
second user, or an endpoint that something other than a browser should reach,
this shape is the wrong one and should be replaced rather than built upon.

### Verifying the public surface: one command

```bash
cd backend && uv run python ../scripts/probe_public_surface.py \
    --backend https://<render-host> --frontend https://<your-app>.vercel.app
```

The exit code has three states: **0** everything checked out, **1** something
disagreed, **2** nothing disagreed but some item **did not run**.

`2` is not success. What gets skipped is always "with the right credentials it
should let you in" — and that is the **only** check that can separate
"authentication is working" from "the variables were never set" (the gate is
fail-closed, both cases answer 401, right down to identical response headers).
To run it, set:

```bash
export PROBE_BASIC_USER=...      # PowerShell: $env:PROBE_BASIC_USER = "..."
export PROBE_BASIC_PASSWORD=...
```

The probe is read-only; its single POST is the MCP handshake, and it calls a
read-only tool.

**Why a script rather than curl typed out on the spot.** On 2026-08-13,
hand-assembled probes were wrong twice: in PowerShell `curl` is an alias for
`Invoke-WebRequest` (`-s` gets taken as `-SessionVariable`); and probing `/mcp`
by status code — an unauthenticated MCP tool call **answers 200 by design**, with
the 401 inside the body's `isError`, so that check could never fail.
Both times the probe was broken while the output looked like a conclusion.

### Rotating credentials

After changing `BASIC_AUTH_PASSWORD` (or `BASIC_AUTH_USER`):

1. Vercel → Settings → Environment Variables, change the value
2. **Redeploy by hand** — changing an environment variable does **not**
   automatically trigger a rebuild, and without one the 401 you probe comes from
   the previous build
3. Run the probe with `PROBE_BASIC_*` set and confirm the new credentials get in

The passphrase must be **long and random**. Basic Auth has no lockout and
Vercel's free tier has no rate limiting — the entropy of that passphrase is the
**only** layer here, not the first of several.

## Security: closing Supabase's generated REST surface

**Mandatory after creating a project, and it is not in `supabase/migrations/`.**

The architecture discipline says "Supabase is used as hosted Postgres and none of
its generated REST API" — but "we do not use it" is not the same as "it is
closed". Supabase exposes the `public` schema to PostgREST by default, none of the
five tables has RLS enabled, and so anyone holding the anon key can read every
position, cost basis and stop level, with `DELETE` available too (this repository
has no delete endpoint, and therefore no recovery path).

The danger is that **the anon key is public by design** — the official docs,
templates and tutorials all paste it straight into the browser. The premise of
its being safe is precisely that RLS is on.

A real exposure was confirmed by measurement on 2026-08-12: `GET /rest/v1/lots`
returned `200` with a `Content-Range` naming every row in the table.

### Two layers, both required

**1. Dashboard → Settings → API → Exposed schemas → remove `public`**

The backend connects to Postgres directly through the pooler, never through
PostgREST, so this step does not affect it.
**This is a console setting, not a migration** — it is lost when the project is
rebuilt, which is why it is written down here.

**2. Run `supabase/migrations/0003_close_postgrest_surface.sql`**

It revokes the grants on `anon` / `authenticated` and enables RLS. **Run
`0003_preflight` at the end of that file first**: if the connecting role neither
bypasses RLS nor owns the tables, then afterwards every backend query returns
zero rows **without raising an error** — the data all appears to be there, you
simply cannot select a single row of it.

### Verification

```bash
# Before: 200 with a Content-Range row count. After: 404 carrying error=PGRST205
curl -s -D - -o /dev/null "https://<ref>.supabase.co/rest/v1/lots?select=id&limit=1"   -H "apikey: <anon-key>" -H "Authorization: Bearer <anon-key>" -H "Prefer: count=exact"
```

`PGRST205` means "no such table in the schema cache", which is exactly the
signature of no longer being exposed.

**Probes come in groups.** A single "expect something other than 200" probe gives
the right conclusion for the wrong reason — with the key unset every request
401s, which looks identical to "it is blocked". Use `GET /rest/v1/` as the
positive control: with a valid key it returns 200. By the same token, with RLS
enabled but no policy, PostgREST answers **200 with an empty array** rather than
401, so read the row count in `Content-Range` instead of the status code.

### Keys

The `anon` key **does not need rotating** — it is public by design, and the
problem was never that it leaked but that there was no gate behind it.
The real secrets are the `service_role` key and the JWT Secret: the first bypasses
RLS entirely, the second can forge any token at all (including `SERVICE_TOKEN`).
If either gets out, rotate it in Dashboard → Settings; after rotating the JWT
Secret, re-sign `SERVICE_TOKEN` as described below.
The database password lives in Settings → Database → Reset database password, and
changing it means updating Render's `DATABASE_URL` to match.

## Deployment

This project supports a production deployment on Vercel (frontend) + Render
(backend) + Supabase (database).

### Deploying the backend (Render)

1. **Create a Render account** if you do not have one, and sign in.
2. **Connect GitHub**: connect this repository's GitHub account in the Render
   dashboard.
3. **Deploy the service**:
   - Create a new Web Service
   - Select this repository
   - Choose Python as the runtime
   - Render picks up the `render.yaml` configuration automatically
4. **Set the environment variables**: add two of them in the Render dashboard:
   - `DATABASE_URL`: copied from Supabase
   - `SUPABASE_JWT_SECRET`: copied from Supabase
5. **Verify the deployment**:
   ```bash
   curl -s https://<your-service>.onrender.com/health
   ```
   It should return `{"status":"ok"}`

### Deploying the frontend (Vercel)

1. **Create a Vercel account** if you do not have one, and sign in.
2. **Import the project**:
   - Click "Import Project" in the Vercel dashboard
   - Select this repository
   - Set Root Directory to `frontend/`
3. **Set the environment variables**: add four of them in the Vercel project
   settings:
   - `BACKEND_URL`: the Render deployment URL from the previous step
   - `SERVICE_TOKEN`: minted by hand from Supabase (see below)
   - `BASIC_AUTH_USER` / `BASIC_AUTH_PASSWORD`: site access credentials, your
     choice.
     **Leave either one unset and the site returns 401 to everyone**, yourself
     included — see "the site itself needs a door" above. On the free tier there
     is no Vercel Deployment Protection, so these two variables are the entire
     door.
4. **Minting a SERVICE_TOKEN**:
   - Run the following Python locally (it needs PyJWT, which is already in
     backend/pyproject.toml):
     ```python
     import jwt

     # Replace with your actual SUPABASE_JWT_SECRET from the previous step
     secret = "<your SUPABASE_JWT_SECRET value>"

     token = jwt.encode(
         {
             "sub": "owner",  # Any stable identifier (doesn't need to be a real Supabase user ID)
             "aud": "authenticated"
         },
         secret,
         algorithm="HS256",
     )
     print(token)
     ```
   - Run it and copy the token string it prints
   - Set that token as `SERVICE_TOKEN` in the Vercel env vars
   - **Note**: this is a one-off manual step; the token itself carries no built-in
     expiry; the `sub` value is an opaque user identifier (stored on the
     `accounts` / `lots` tables) and can be any stable string

### Verifying end to end

Once deployed, open the Vercel frontend URL and you should see an empty positions
page. If you have run the Task 8 migration in a development environment, you will
see the migrated data too.

The backend can be verified on its own (see the previous section for obtaining
`SERVICE_TOKEN`):

```bash
curl -H "Authorization: Bearer $SERVICE_TOKEN" https://<render-host>/api/accounts
```

An empty database should return `[]` with a 200 — not a 404, and not a 500.

> Render's free tier sleeps after 15 minutes without a request, and the first
> request then waits tens of seconds for a cold start. Not waiting long enough
> makes "it hasn't woken up" look exactly like "the feature was never deployed".

**What the frontend should look like while the backend is still asleep.** The
above describes what you see when things go smoothly, but the **first** visit
after a sleep is almost certain not to: a single request waits at most 15
seconds, and a cold start takes tens. So the normal sequence is:

1. A full-page "connecting to the backend" loading state (not a blank page)
2. "Cannot reach the backend" + a neutral notice box + a countdown, "retrying
   automatically in N seconds"
3. When the countdown ends the page **retries by itself**, and on success the
   positions page appears — you never have to click anything
4. Only if that automatic retry also fails does the notice turn red and offer a
   manual retry button

Reaching step 2 **does not mean something is broken**; that is the normal
behaviour of this deployment. What is worth investigating is step 4: a red box
means it still could not connect after retrying, so go look at the backend
service and `SERVICE_TOKEN` on the platform. The "error identifier" string on the
page can be matched against the server logs.

If what you see is Next.js's or the platform's own default error page rather than
any of the above, the frontend did not deploy this time.
