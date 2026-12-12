# CLAUDE.md

Personal portfolio tracking app. Owns positions/transactions/daily-snapshot
data, exposed via REST (Next.js frontend) and MCP (rwh-overlay skills).

## Architecture discipline (not negotiable)

- The browser talks only to Next.js. **No direct calls to FastAPI, none to Supabase.**
- The frontend reaches FastAPI through server-side fetch inside Server
Components, all of it wrapped in `frontend/lib/api.ts`.
- Only FastAPI touches the database.
- Supabase is used as hosted Postgres and nothing else. No RLS, and none of
its generated REST API.
- `supabase/migrations/*.sql` is the single source of schema. No Alembic.

Breaking any one of these is an architecture violation, and the evaluator
should BLOCK outright.

## Stack

| Layer | Technology |
|---|---|
| frontend/ | Next.js 16.2 App Router + React 19 + TypeScript + Tailwind 4 |
| backend/ | FastAPI + Python 3.12 + SQLModel |
| DB | Supabase hosted Postgres |
| Tests | pytest + httpx TestClient / vitest + React Testing Library |
| Deploy | Vercel (frontend) + Render (FastAPI) + Supabase cloud |

> Render's free tier sleeps after 15 minutes without a request, and a cold
> start takes tens of seconds. This is not a detail — server-side fetch in a
> Server Component MUST carry an explicit timeout, or the whole page hangs
> until the platform kills the function while the backend wakes up. See
> Pitfalls below.

## Authentication

Single user, on Supabase JWT. The `get_current_user_id` dependency in
`app/auth.py` validates the JWT from `Authorization: Bearer <token>` with
`SUPABASE_JWT_SECRET` (HS256, `audience="authenticated"`) and takes its `sub`
claim as `user_id` — an opaque external identifier, stored on `accounts` /
`lots` / `daily_snapshots`, never a local FK target, typed `str` in the models
and `text` in SQL. A missing or invalid token returns 401. The frontend holds
one long-lived token in the `SERVICE_TOKEN` environment variable and calls the
backend with it; the manual steps to mint one are in `README.md` under
"Generating a SERVICE_TOKEN".

## Testing rules

- Every external dependency (Anthropic API, yfinance) must be mocked in tests.
No real network requests.
- Any feature that calls an external API must have tests for the timeout path
and the exception path.

## Pitfalls

<!-- Cleanup 3 of the archive phase appends here. Entries must come from a real evaluator retry; do not invent them. -->

### Platform and toolchain (from a different real project, not produced by this one)

The entries below come from `ai-course-management` — **the same Next.js 16.2 +
FastAPI + Supabase + Render combination** — and were paid for during that
project's actual deployment. With the versions lined up they apply here
unconditionally.

**They are written down in advance because Day 1 is the only day with someone
in the room.** "Rediscovering that Render's free tier sleeps" is not a learning
objective of this project, and what these entries have in common is that
**they fail in total silence** — hit one during the remote stretch on Days 4–8
and it eats a day with no mentor present.

**A subdirectory's `.gitignore` swallows the root's negation rules.**
The root `.gitignore` says `!.env.example`, but `create-next-app` writes `.env*`
into `frontend/.gitignore` — and **a negation at the root has no authority over
a subdirectory's own rules**. So `frontend/.env.example` silently never enters
the repository: the file is on disk, `git add` reports nothing wrong, it is
simply never tracked. Check this every time you add a sub-package that ships its
own `.gitignore` (Next.js, Vite and most scaffolds do): `git check-ignore -v
<path>` names the exact line that caught it.

**Deployment-configuration environment variables must fail at startup when
missing. Never fall back to localhost.**
Falling back to a local address when `DATABASE_URL` is absent is convenient
locally and catastrophic in the cloud, because it fails silently: **the process
starts normally and the platform health check passes**, then every request 500s
with "connection to 127.0.0.1 refused" in the log — and in a cloud environment
nobody reads that line as "the variable was never set". Raise on missing
instead, and leave local convenience to `.env` + `load_dotenv()`.

**A Server Component's fetch must carry an explicit timeout, shorter than the
platform's function execution limit.**
Otherwise the fetch hangs through the backend's cold start until the platform
kills the entire function, and `error.tsx` **never gets a chance to render** —
the user sees the platform's 504 instead of the error screen you wrote. Better
to give up deliberately (say 15s) and offer a retry button.

**Next.js `error.tsx` needs `unstable_retry()`, not `reset()`.**
`reset()` only re-renders the subtree; it **does not re-fetch**. Only
`unstable_retry()` fetches again. Wire a retry button to `reset()` after a
Server Component data fetch failed and clicking it does nothing at all, leaving
the user on the error page — failing in exactly the scenario it exists for, the
backend having just woken up.

**Render free-tier sleep makes "the feature is missing" and "it hasn't woken up"
look identical.**
Fifteen minutes idle and it sleeps; a cold start is tens of seconds. Test
timeouts, health checks and wait budgets all have to be set at that order of
magnitude, or a failure that is really an insufficient timeout looks exactly
like an unimplemented feature.

### Accumulated by this project

<!-- Pitfalls from each group's own evaluator retries are appended here. They must come from a real retry; do not invent them. -->

**`app.dependency_overrides` is a global dict on the shared `app`, and it leaks
across test files.**
An override installed in a test does not disappear when the file ends. In
`accounts-capability`, the `get_current_user_id` override installed by
`test_accounts_router.py` leaked out and authenticated the case in
`test_mcp_server.py` that **deliberately sends no token** — so the 401 it
asserts became a 200. The symptom is maximally misleading: **running that file
alone passes, only the full run goes red, and what goes red is somebody else's
file**, which reads like a problem with MCP. Every test module that installs an
override needs an autouse fixture calling `app.dependency_overrides.clear()`
after each case. (Several existing test files have the same leaky shape; they
just happen not to have collided.)

**What the override supplies must be "a session instance", not "a function that
makes a session".**
`app.dependency_overrides[get_session] = lambda: _make_session()` hands **every
request a brand-new empty database**. Any multi-step test necessarily fails, and
the error points squarely at business logic — `record_trade` reports `no account
named 'Chase'`, which reads as "the account I just created wasn't saved" when in
fact the next request swapped databases underneath it. Build the instance first,
then `lambda: that_session`.

**`openspec status` never reaches 6/6. 4/6 is the success state.**
In the `superpowers-driven` schema the `generates` paths for `requirements` and
`mocks` contain `{{date}}` / `{{change}}` placeholders, and openspec 1.2.0's
`detectCompleted()` calls `fs.existsSync(the literal joined path)` — it neither
substitutes the template nor treats it as a glob, so those two items are
permanently `[ ]`. The files are sitting perfectly well under
`docs/superpowers/specs/`. Editing the `created` date in `.openspec.yaml` does
nothing; the date was never part of the match. Don't regenerate artifacts over
this. `openspec validate` and `openspec instructions` are separate code paths
and both work.

**Correction, 2026-10-25: the conclusion still holds, but the attribution above
has expired — and an expired attribution is worse than none.**
openspec is now **1.11.0** (that passage was written against 1.2.0). Measured:
the `outputPath` from `openspec instructions` **no longer contains
placeholders** — `requirements` → `requirements.md`, `mocks` → `mocks.html`,
both pointing **inside the change directory**. So the present cause of 4/6 is
not a tool bug, it is **this repository's practice**: requirements stay in
`docs/superpowers/specs/`, and with `HAS_UI_SURFACE: no` no mocks file is
created — **across 33 archived changes, 0 carry `requirements.md` and 0 carry
`mocks.html`**, and 32 of them hold exactly those six items
(`contracts/ design.md eval-log.md proposal.md specs/ tasks.md`), the one
exception `2026-08-19-buckets` having an extra `runbook-production.md`.
**Copying requirements into the change directory would indeed move status to
5/6**, and would create a second copy free to drift; the proposal's
`Requirements:` field points at the one under `docs/`, which is where the single
source lives. So: still don't copy, and 4/6 is still the success state — only
the reason has changed.
Test: **any pitfall that attributes a phenomenon to "a bug in some version of
the tool" needs its version number and actual output re-checked the next time
you hit it**. Tools upgrade without telling you, and an attribution carrying a
stale version number reads exactly like a true one.

**A field specified to "return 400 when invalid" must never be validated by
Pydantic's type system.**
Declare it as a strong type like `TaxType` or `date` and Pydantic rejects it
**before the function body is entered**, returning **422** with its own error
shape — the `except ValueError → 400` you wrote never runs. Declare it `str`
throughout, parse it in the service layer and raise `ValueError` there.
This repository has made the mistake twice: `tax_type` was prevented by a design
decision, `as_of_date` in `price-snapshot-store` was not, and only the evaluator
caught it. Assert `!= 422` explicitly in the test, or "422 counts as rejecting
it too" looks just as correct.

**Correction, 2026-10-25: "declare it `str` throughout" is not enough —
`Optional[str]` answers 422 all the same.**
`str` only blocks **value** errors (`"resting"` is not one of the three allowed
values → enters the body → 400); a **type** error is still rejected ahead of the
body by Pydantic: `{"stop_order": 1}` answers **422**. One field, one "reject
invalid with 400" requirement, two kinds of invalid taking two paths and
producing two codes. You want `Optional[Any]`, with the type check pulled into
the service as well (`isinstance(x, str)` false → `ValueError`). Group 2's
evaluator caught this as HIGH while **every test was green** — the root cause
being that my two `!= 422` assertions **only ever sent strings**, never a `1`.
Test: **when writing cases for "invalid answers 400", the invalid inputs must
cover both "wrong type" and "wrong value"**; test only the latter and the
former's 422 never surfaces.
While here: `float('nan') <= 0` is always `False`, so `NaN` slips past a naive
positivity check and lands in the database, then propagates through the
arithmetic and leaves you with a `NaN` total and no way to find which row caused
it. Block it with `math.isfinite()`.

**A new MCP tool needs a case that actually goes through `tools/call`. Asserting
on `tools/list` is not enough.**
`record_prices` took a top-level JSON array as its request body. REST was fine
and it appeared in `tools/list`, but through MCP it was **guaranteed to 422**:
per the protocol, MCP's `arguments` is an object, and fastapi-mcp forwards it
**verbatim** as the request body, so the endpoint received `{...}` while
expecting `[...]`. The failure shape is "the tool is listed but dies the moment
you call it", and a test that only asserts on `tools/list` is completely blind
to it. Every MCP-reachable endpoint must wrap its request body in an object.

**`with ThreadPoolExecutor(...)` quietly cancels out your wall-clock timeout.**
`__exit__` calls `shutdown(wait=True)`, which joins every worker — so the
function cannot return until the stuck call finishes on its own, and
`as_completed(timeout=...)` is decorative. You need an explicit `try/finally`
plus `shutdown(wait=False, cancel_futures=True)`. The symptom is not a red test
but **the whole suite hanging** (measured here: switching back to `with` got it
killed at 60s).
Also note that `as_completed`'s `timeout` bounds **the entire iteration**; write
it as a per-future `fut.result(timeout=X)` and the total becomes N×X.

**A partial-update request model must set `ConfigDict(extra="forbid")`, or a
misspelled field returns 200 and changes nothing.**
Pydantic defaults to `extra="ignore"`: `{"stpo": 95}` is dropped **before the
handler is entered**, the handler reads only the three fields it knows, and the
whole thing sails through to 200 OK.
**On MCP this is the worst possible failure shape** — the model sees success, so
it never retries, and the value is never written.
Note that an unknown-field guard in the service layer does not stop this: that
only protects internal callers, and an HTTP request never reaches it.
An unknown key is a **structural** error and answers 422; an invalid value still
answers 400 (see above). Don't conflate the two.
Group 4 of `position-detail-fields` was BLOCKed over this — with every test
green, the root cause being that **the spec never said what unknown fields
should do**, so nobody tested it. When writing this kind of API, answer that
question in the spec first.

**`openspec validate`'s "must contain SHALL or MUST" only looks at a
requirement's first line.**
`extractRequirementText` takes the first non-empty line, not the whole
paragraph. Line-wrapping Chinese very easily pushes SHALL onto the second line,
so it errors on text that plainly contains it and looks like validate is broken.
Keep SHALL on the first line and it passes.

**Sending JSON with curl from PowerShell returns 422 when the transport mangles
it — identical to "field validation rejected it".**
PowerShell 5.1 rewrites quotes when passing arguments to a native exe, and only
one of three spellings survives:

| Spelling | What the exe actually receives |
|---|---|
| `"{\"a\":1}"` | `{\"a\":1}` ❌ backslashes retained |
| `'{"a":1}'` | `{a:1}` ❌ quotes eaten |
| `'{\"a\":1}'` | `{"a":1}` ✅ |

Single quotes make PS pass `\"` through untouched, and the CRT's argument parser
turns it back into `"`.
**The danger is not that it fails; it is that it fails like success**: a JSON
parse failure returns `422 json_invalid`, and `extra="forbid"` rejecting an
unknown field also returns 422. A production smoke test with a single
"expect 422" probe yields **the right conclusion for the wrong reason**.
So probes come in groups, and must include a **control that expects a non-4xx or
a different code** (this project uses "nonexistent ticker + valid body → expect
404"); when the control misbehaves too, the problem is in the transport, not the
business logic. When in doubt print the body and read `"type"` instead of just
the status code.
Reproducing it locally is much faster than trying it in production:
`python -c "import sys; print(repr(sys.argv[1:]))" -d '...'`.

**Within one module, a local `class` silently shadows an import of the same
name, and FastAPI still returns 200.**
`routers/trades.py` already had a `TradeOut(BaseModel)` (the 201 receipt for
POST, containing only `{id, shares}`), defined **after**
`from app.services.trades import TradeOut` — so `response_model=list[TradeOut]`
used the receipt, and every row of GET came back as `{id, shares}`.
**Status 200, route reachable, auth passed, parameter validation all correct**;
only the test case that asserted on body fields noticed. Python emits no
warning for this. Two lessons: a response model's name must line up with what it
describes (the receipt is `RecordedTrade`, the ledger row is `TradeOut`); and
endpoint test cases **must assert on the body content** — a test case that
asserts only on the status code is completely blind to this whole class.

**If a RED fails because "the signature is wrong" rather than "the behavior is
wrong", it constrains no semantics.**
A RED shaped like `ImportError` / `TypeError: unexpected keyword argument` only
proves the function or parameter does not exist yet. The date-range test cases
went red exactly that way — and they **did not constrain at all** whether the
range is closed or half-open, or whether the inverted-range check uses `>` or
`>=`. Only a mutation probe added after GREEN confirmed it: making the range
half-open reddened 5, loosening `start > end` to `>=` reddened 2.
The test is simple: **if the RED's error message does not contain the value you
care about, this test case has not yet tested it.**
(By the same token, any RED that passes on its first run must be probed too.)

**A command that is not in the verification checklist might as well not exist.**
Neither `npm run lint` nor `npx tsc --noEmit` was in `test_commands` in
`openspec/config.yaml`, so nobody ever ran them. The cost was two things: group 3
of `frontend-resilience`, carrying **30 all-green tests**, was stopped by the
evaluator on a `react-hooks/set-state-in-effect` **error**; and `tsc` had been
red since `066b702` (`mock.calls[0][1]` in `tests/api.test.ts`) with nobody
knowing. Both commands are now in `test_commands`.
In this project `react-hooks/*` is **error level, not warning** — all-green
tests do not stop it.

**A premise like "the component will remount", left unverified, grows straight
into a bug.**
The whole of `frontend-resilience` rested on "`unstable_retry` makes `error.tsx`
unmount and remount", written that way in the proposal, the design and the test
comments — and it was wrong. The children threw during the **render phase**,
that render was **never committed**, and React reconciled against the
**committed tree**, found the same component at the same type and position, and
**kept every hook**. Only a navigation or a full page reload is a clean mount.
The cost was a real bug: `retrying` is never cleared → the button stays
`disabled` forever → the user is stuck on "retrying" and can only hard-refresh,
which is exactly the situation the error page exists for.
The fix ended up in **derived state** (record "which error we retried for", and
derive the in-progress state from it) — that both removes the lock-up and
avoids a setState inside `useEffect` (lint rejects it) and reading a ref during
render (lint rejects that too).
Test: **for any assumption of the form "React will / will not preserve state",
verify it once in a real renderer before writing the test.**

**A mutation probe at the wrong granularity is no probe at all.**
The first time I probed "what if the quota lived inside the component", I broke
the module structure, and 7 test cases went red — that is a **crash**, not a
**targeted red**, and it did not isolate the thing under test. After changing
only "writes do not persist" (everything else untouched), exactly the two
cross-remount test cases went red and the other five stayed green; that is a
real probe. **A good probe reddens only the test cases it should. If everything
goes red, you broke something else.**

**`globals: false` in `vitest.config` means testing-library's automatic cleanup
is never registered.**
The previous test case's DOM in the same file is still attached to the document
when the next one starts querying — "assert that some element does not exist"
finds the one the previous test case left behind, and goes red for an unrelated
reason. An explicit `afterEach(cleanup)` is required. A test file that renders
once per test case will not expose this.

**"It should work structurally" and "it has been executed once" are two
different things.**
The contract for `production-data-import` gave the invocation
`cd backend && uv run python ../scripts/migrate_from_markdown.py ...`, and **it
could not run at all** — when executed directly, `sys.path[0]` is `scripts/`,
and `import app.models` is not found. Yet 28 tests were all green: they all go
through `scripts/tests/conftest.py`, which first puts `backend/` and `scripts/`
on `sys.path`, so **none ever walked the real invocation path**. The group 1
evaluator had raised it ("Direct script invocation requires backend/ on
sys.path"), it was waved through as deferred, and it blew up only when group 6
actually ran it once.
Test: **every invocation the documentation promises needs a test case that
invokes it exactly that way** — here the fix was running the script via
`subprocess`, the only form that can catch it.

**Printing after the write = a receipt, not a check.**
The account and `tax_type` were originally printed **after** `session.commit()`.
But `tax_type` cannot be changed once created, and this repo has no delete
endpoint — so on the first real run, by the time a misjudgment was visible the
row was already in the database. All four reconciliation test cases used
`dry_run=True`, and under a rollback "printed before the write" and "printed
after the write" are indistinguishable, so none of them could notice. With the
wrong observation point, no number of assertions can test it.
For any requirement of the form "X must happen before Y", the test has to
**observe the order of X and Y together**, not assert separately that each
exists.

**Ordinary dry-run assertions are not enough to constrain a dry-run.**
"Row counts in all three tables are still 0 after the run" sounds sufficient —
but a fake dry-run that "returns early and adds nothing" satisfies it too. The
probe confirmed it: after changing the code to return early, the row-count
test case **still passed**. What actually pins it down is "when `rollback()`
runs, the session really does contain objects pending write".
This also dictates the implementation: a dry-run must walk the entire write path
and then roll back, otherwise unique-constraint conflicts only surface on the
real run, by which time there is no dry-run left.

**`.gitignore` does not support inline comments; writing one makes the whole
rule silently fail to match.**
In `.venv-*/    # explanation`, the `# explanation` becomes part of the pattern,
so it matches nothing, while `git status` stays clean as before (because that
directory had not been created yet). A comment must be on its own line.
`git check-ignore -v <path>` tells you directly which rule matched — verify once
after adding a rule; that is how this one was found.

**A test that asserts only "what it is not" constrains nothing.**
That is why `console-shell` group 5 was BLOCKed. Of the guard's six states, the
tests wrote "`target1=0` does **not** show near-target" and "`stop=0` does
**not** show below-stop", plus the two states no-quote and unset — it looked
reasonably complete, yet the four positive states (below stop / near stop / near
target / inside the range) had **not one direct assertion**, and `nearStop` had
zero coverage anywhere in the repo. The danger of this kind of gap is that
**its wrong direction is still plausible**: the band going from 8% to 5%, or the
boundary going from closed to half-open, yields labels that sound right on
nearly every row.
The test cases added all sit **on the boundaries** rather than mid-interval,
plus one that pins the branch order when the two bands overlap. Two probes
confirmed it: changing the comparison to strict inequality reddened 2, changing
the band to 5% reddened 3 — each reddening only what it should.
Test: **if a test case only says "X will not happen", it has not said what will
happen.**

**An N+1 query costs nothing on sqlite and localhost, so you can never see it
locally.**
`list_positions` issued one `SELECT` per lot to fetch its quote: with N
positions that is N+1 statements, and `/api/portfolio/summary` internally calls
`list_positions` again, and the overview chains the two **serially** — roughly
2N+2 round trips before rendering. Against docker each is under 1ms, so the full
suite and every local timing were green; against the hosted database each is
tens of milliseconds, and that is the user reporting "it's kind of slow".
**So tests should count statements, not time them** — timing proves nothing
where a round trip costs zero. Use SQLAlchemy's `before_cursor_execute` to count
SELECTs, and assert that the count **does not grow with the number of lots**.
Side note from the same place: concurrent requests queued behind **the same**
cold start finish together, while serial execution is the cold start plus the
first **and then** waiting for the second — "concurrency will burn one timeout
each" was wrong, and following it I wrote a slower implementation and left a
comment defending it.

**Adding `revalidate` to a page makes the build hit the backend, and when the
backend is unreachable `next build` simply fails.**
`export const revalidate = 30` makes Next prerender the route at build time, and
the server-side fetch in it is really sent. Measured (backend pointed at a port
that does not exist):
`Error occurred prerendering page "/" [TypeError: fetch failed] ... exiting the build`.
This is exactly why this repo's two pages write `force-dynamic`. In production
the failure shape is
**Render happens to be asleep during the Vercel build, so the deploy fails** —
intermittent, and unrelated to any code change.
If you want caching without prerendering you must go through Cache Components
(`cacheComponents` + `"use cache"`), which is a different model; in Next 16
`dynamic` / `revalidate` / `fetchCache` are removed when it is enabled.

**When one query parameter is consumed in two places, the bug appears even
though each unit test is correct on its own.**
`/positions` uses `account` to identify the selected position (the API never
hands out a lot's UUID; identity is `(ticker, account)`), and the filter bar
also has an account parameter — both read the same key. So **opening a position
also filters the table down to that account**: the chip lights up, the count
drops to a fraction of the total, and a "clear filters" button nobody asked for
appears. `selectPosition` and `applyFilters` each had tests and each was
correct, and **nothing tested the wiring between them**, so everything was
green. It only showed when clicked in a real browser.
Split into `acct` (filter) and `account` (selection), and pull the parameter
parsing out into a function that can be unit-tested.
Test: **the code at the page layer that connects several correct parts is
itself in need of tests.**

**Next's error boundary does not wrap the layout at the same level, and
`error.tsx` / `loading.tsx` are rendered as children of the layout.**
Both facts come from the docs shipped with Next 16.2 (`error.md:96`,
`layout.md:58`), and together they govern what the root layout may do. The
sidebar needs to show a quote timestamp, and the most intuitive approach is to
have `app/layout.tsx` fetch the data itself — but that lets a cold-start throw
**escape `error.tsx`** and land on the framework's built-in 500 page, so the
automatic retry from `frontend-resilience` stops working entirely
(`global-error.tsx` is not something this project does).
The second fact goes further: even if the fetch were safe, putting the sidebar
in the layout would squeeze the two `minHeight:100vh` full-screen pages by
216px. The conclusion is that the layout renders only the document shell, and
the page renders the sidebar.
The guard is a **static assertion** (read the source and assert the layout does
not import `lib/api` and does not contain `fetch(`) — this kind of regression
turns no rendering test red.

**When the Browser pane is not displayed it does not composite frames, and
React's streaming replacement never finishes.**
The symptom: the loading-page fallback stays on screen while the real content
sits in `<div hidden>`, so `getBoundingClientRect()` is all zeros, or worse —
**you measure the loading page's geometry**, which looks like a measurement and
describes the wrong element. An iframe does not finish either; and Chrome's
`resize_window` has no effect on an already-maximized window (`innerWidth`
does not move at all).
What works: take a screenshot in a real browser, or finish the swap by hand in
the pane (remove `[hidden]`, delete the leftover loading `<main>`) and measure
then — that does not modify the app, it only stands in for the step the browser
would have performed itself.
Test: **before measuring, confirm which element you are measuring**; a
`scrollWidth` of 0 does not mean "no overflow".

When completing the swap, **the test cannot be "is there an `<h1>`"** — the
loading page and the real page each have one, so filtering on it deletes
nothing, and you end up taking the geometry of `h1: 正在连接后端` ("connecting
to the backend") as your result.
The test that works in this repo is **the parent element**: the loading
fallback's `<main>` hangs directly under `<body>`, while the real page's sits
inside the wrapping div of `ConsoleShell`. Before every measurement, print the
`h1` text as a self-check.

**"We do not use X" does not mean "X has been turned off" — an architecture
discipline cannot stop what is on by default.**
Item 4 of this repo's architecture discipline says "Supabase is used only as
hosted Postgres. No RLS, none of its auto-generated REST API." It had been
written for a year and followed well — the frontend has no supabase-js, a grep
in `custom_verification_checks` has been standing guard, and the backend goes
straight to Postgres. Yet PostgREST had **been on the whole time**: the `public`
schema is exposed by default and none of the five tables had RLS enabled; on
2026-08-12 it was measured that `GET /rest/v1/lots` returned `200` +
`Content-Range: 0-0/N`, so every real position row was readable by anyone
holding the anon key, and `DELETE` worked equally although this repo has no
delete endpoint.
**The danger is that the anon key is public by Supabase's own design** — it is
safe precisely on the premise that RLS is on. The discipline constrains "what
code we write"; it cannot govern "what the platform turns on by default".
Test: **wherever you write down "we do not use some capability", there must be a
probe that verifies it is really off, not just a grep that verifies we do not
call it.**

**With RLS on and no policy, PostgREST returns 200 plus an empty array, not
401.**
So judging "is it blocked?" by status code reaches the opposite conclusion: a
200 might mean "read N rows", or it might mean "authorized, but no rows given".
Look at the row count — add `Prefer: count=exact` and read `Content-Range` in
the response headers (`0-0/N` = exposed, `*/0` = blocked).
The signature after turning off schema exposure is **404 +
`Proxy-Status: PostgREST; error=PGRST205`** (the table is not in the schema
cache), which is the same code as the 404 for "table does not exist" but a
different error name.

**In PowerShell `curl` is an alias for `Invoke-WebRequest`, not curl.**
`curl -s -o /dev/null` errors with
`Missing an argument for parameter 'SessionVariable'` — `-s` is taken as
`-SessionVariable`. Call the real one explicitly as `curl.exe`, and write
`/dev/null` as `NUL` and `\n` as a backtick-`n`.
This is the same family as the existing entry on "PS passing JSON to a native
exe": **the command looks like it ran, yet the failure points somewhere else**.
Note also the `2>&1` entry recorded earlier in this file — I stepped on it
myself while investigating this: after adding `2>&1 | Select-String` to
`curl.exe`, nothing matched, because 5.1 wraps each line of a native command's
stderr in an ErrorRecord.

**An assertion that covers half of a condition reads as if it covers the whole
condition.**
This round the same shape occurred three times, and the evaluator caught two:
`aria-current={active === undefined ? true : undefined}` was in its previous
version an idle ternary with **both branches returning `undefined`**, while the
test case rendered only the "some account selected" branch and never walked
"all"; `toContain("2 个缺报价")` ("2 unpriced") passed, yet when everything is
unpriced that sentence says "the amounts above are an underestimate" — and above
it is `—`, with no number underestimated; the test case for the `filtered`
empty state passed `totalHint` every time, so the default branch never
executed, and the page really rendered "全部 笔交易中没有匹配当前筛选的"
("none of the 全部 trades match the current filter", with "all" in place of a
number).
Test: **every conditional branch needs a test case that actually walks it.**
Ternaries, `??` and optional parameters are all branches. Same family as "only
asserts what it is not" above, but more subtle — these test cases are
**positive assertions** and look entirely legitimate.

**The prediction of a probe has to be verified too; it can be wrong.**
tasks.md said "change the test to check whether the sum is 0 → the zero-position
and all-unpriced cases go red". Measured, what went red was **zero positions +
a genuinely zero priced value**, while the all-unpriced case **stayed green**
under the sum test — the sum test happens to give the correct answer for it. The
test case that really pins this probe (a priced account whose market value is
truly 0) **was not in the plan**; it was added in passing while writing the
tests, and without it the probe reddens only 1 and makes the test look
irrelevant, while the sum test would have shipped with a real bug.
Test: **when a probe finishes, check whether the ones that went red are the ones
you predicted.** When they do not match, suspect the prediction first.

**"Did not do X" and "did X but without Y" are two different tests, and picking
the wrong one lets the worst implementation through.**
The trades page requires "an invalid date does not enter the request
parameters, and the page still shows data". If the assertion is written as
"`fetchTrades` was never called", an implementation that "returns an empty
array early on seeing an invalid date" **passes completely** — and that is
exactly the failure to prevent: a blank page. The assertion must be on **the
request that goes out** (`spy` was called once, and
`url.searchParams.has("from") === false`).
The probe confirmed it: after adding an early return, the three "not in the
parameters" test cases went red while the "was not called" formulation stayed
green.
For any "degrade but continue" requirement, assert both **that it continued**
and **that it degraded**.

**When the control is not valid, "passed" is not evidence — I stepped on this
once in each of two consecutive rounds.**
First time: to verify `force-dynamic` I ran
`BACKEND_URL=http://localhost:9 npm run build` and it passed, while the backend
**was still listening on 8010 at the time**, so "force-dynamic took effect"
could not be told apart from "the environment variable prefix did not override
`.env.local` and the backend was there all along".
Second time (`realized-pnl`): I thought I had remembered the lesson and stopped
both preview servers before running — and `curl` found **something still
listening on 8000** (it returned 401; an uvicorn left over from an earlier
session), and `.env.local` pointed exactly at it. **Adding the environment
variable prefix did not help**: whether the prefix overrode `.env.local` was
again undecidable, so the test **would pass in both cases and therefore could
not fail**.
The only defensible approach was to change `.env.local` itself to point at a
port **that `curl` had confirmed refuses connections**.
Test: **ask "can this test possibly fail?", not "did it pass?"** When a test
that cannot fail passes, you have learned nothing.

**A probe may itself be an identity transformation, and an all-green run does
not mean the test is weak.**
The plan said "put fees on the cost side instead of the proceeds side and
confirm it goes red". After the run, all 248 were green — because
`(p×s − f) − (c×s)` and `(p×s) − (c×s + f)` **are the same expression**, so
that probe changed no behavior at all. What can actually discriminate is
**presence and sign**: dropping fees, writing the minus as a plus, and
forgetting to multiply the cost side by shares — three probes, each reddening
only what it should.
Test: **when a probe does not go red, first prove it really changed behavior,
and only then suspect the test.**
Same family as "the prediction of a probe has to be verified too", but more
subtle — that one at least changed the wrong thing, this one changed nothing.

**A column-type mismatch makes nothing report an error, and a comment will
describe it as consistent for you.**
In `0004` I used `double precision` and the comment said "consistent with
`trades.price`" — yet every monetary column in this schema is `numeric`
(`0001_init.sql`). Tests were green, the migration ran, and the evaluator found
it only by **reading `0001` to check**. Floating point should not be used to
store a number that gets multiplied by shares and then compared with another
stored cost.
Test: **when adding a column, look at the neighbors' types in `0001_init.sql`
instead of going by impression, and certainly do not claim consistency in a
comment without checking.** Side note from the same place: after writing a
migration, **run it for real once and roll it back** (`psycopg2` + a transaction
+ `rollback()`) — mistakes such as multi-line strings concatenated by newlines
cannot be seen by looking at them.

**A premise in a contract or task description can also be wrong, and copying it
into a comment turns it into a false fact.**
The contract for group 6 said "the 4 entries in the top bar do not fit at 390px
and must scroll horizontally". Measured, the top bar is 362px at 390 and 292px
at 320, **and fits in both**; horizontal scrolling only triggers when squeezed
to 240. My first comment copied that premise, which amounted to writing into the
code a sentence measured to be false.
Side note from the same place: **jsdom does not run layout**, so things like
row height can only be found in a browser — after the accounts table gained a
third line (the unpriced annotation), row height went from 46px to 53px, and
rows with a long account name that wrapped went to 49px, and not one of the 46
frontend test cases went red. For anything where the mock locks pixels (row
height, header height, alignment start), only VISUAL DIFF can do it; in terms of
test form it is simply out of reach.

**If the sample data used in a test is made up, what it fixes in place is the
made-up shape.**
The `closed_positions` parser required a column `Sell Date` — while in
`positions.md` that column is called `Closed Date`. I had invented the header in
the test fragment on the basis of "it should look like this", so 8 parsing test
cases, two rounds of evaluator and 5 mutation probes were **all green**, because
they shared the same made-up premise with the implementation. The first real run
errored with "no closed-positions table found" — which reads like the wrong
file, when in fact I had never looked at that file's header.
The same real run also surfaced two things that only real data has: `+$3` (the
plus sign also comes before the `$`, and I had handled only the minus) and
`~$21.30`.
Test: **copy the shape of sample data from the real source; do not infer it from
the requirements description.** Before copying, run `grep "^|" <file> | head -1`
and look at the header.

**A script on a Windows console can crash inside print because of encoding, and
the crash looks like a business-logic error.**
The em dashes and Chinese account names in the reconciliation output raise
`UnicodeEncodeError` under cp1252, thrown at the `print` — that is, **after the
plan had already been computed**, so it looked like the backfill blew up rather
than the terminal being unable to hold those characters. The owner actually runs
on this Windows machine.
In `main()`, explicitly call
`sys.stdout.reconfigure(encoding="utf-8", errors="replace")`.
Note that this one is out of reach in terms of test form: pytest captures
stdout, and the encoding problem never appears inside a test.

**Claude Desktop runs inside an MSIX container, and the venv it builds cannot be
used by your own terminal.**
The container redirects `AppData`: the Python that `uv sync` installs inside a
session actually lands under `AppData\Local\Packages\Claude_*\LocalCache\...`,
while `home` in `backend\.venv\pyvenv.cfg` says `AppData\Roaming\uv\python\...`
— **a path visible only inside the container**. So the same command works in
Claude's tools, while the owner's PowerShell reports
`No Python at '"C:\...\python.exe'` (the trampoline) or `is not recognized`
(called directly). What is confusing is that **the error says the path does not
exist, and the path is in fact written correctly** — `Get-Content pyvenv.cfg`
reads back character for character the same on both sides, and the environment
variables and profile are clean too, so it is very easy to go on checking
quotes, checking PATH, checking the profile, asking the other person to switch
windows — all in the wrong direction.
Test: `Get-ChildItem $env:APPDATA\uv\python | Format-Table Name, Target` —
**if `Packages\Claude_*\LocalCache` appears in Target, that is it.**
The fix is for the owner to rebuild the venv with `uv sync` in their own
terminal.
Corollary: **for any script to be handed to the owner to run by hand, validation
cannot stop at it working in Claude's tools** — that proves nothing about
whether it will run for them. Same family as this file's entry "'it should work
structurally' and 'it has been executed once' are two different things", but
more subtle: that one was `sys.path`, this one is not even the same file
system.

**A spec can demand a tautological check, and it reads exactly like a real
check.**
D4 of `realized-pnl-backfill` says "after solving for the start-of-year cost,
replay forward again, and the final `avg_cost` and `current_shares` must both
reproduce the values in the database". The share-count half is real; **the
average-price half is tautological** — unit cost is affine in the unknown, so
solving and substituting back is a round trip that, by construction, reproduces
any target value, and the one case that would break affinity (a position going to
zero midway) is stopped by an earlier guard.
The symptom is "delete this guard and not one test goes red", and the first
reaction is to add a test — but none can be added, because it cannot fail.
**A guard that cannot fail is worse than no guard**: it implies a layer of
protection that does not exist. The right move is to delete it and change the
spec, not to keep it to pad coverage.
Note that the same expression in a different position is **not** tautological:
on the replay path (where the starting cost is read from the database rather
than solved for), comparing the final average price with `avg_cost` is a real
check — not done this round, and checked once by hand.

**When the same thing has two implementations, the guard grows on only one of
them.**
`closed_positions` has a guard "error if the same (ticker, date) appears twice"
with a test; two groups later `backfill_cost_basis` wrote its own inline
`next(...)` pairing that **silently takes the first**. Each side has its own
tests and each is green, yet they behave oppositely on the same input. After
extracting an `index_closed_positions`, the probes on both sides went red.
Test: **before writing a second matching / parsing / validation function, ask
why the first cannot be used.**

**"What I processed this round" and "what exists in the database" are two
different sets, and mixing them makes the warnings all false on a rerun.**
The fourth section of the backfill was supposed to report rows "in
`positions.md` with no matching sale in the database" — but the implementation
computed it over "the rows filled from markdown this round". So on the **second
run**, lots already filled by the previous run had no pending items and were
skipped entirely, and every row already imported was reported as "never
imported". And the second run is exactly the moment the operator comes back to
check the first — **the one section that asks him to take it seriously is all
false alarms at the moment he is reading it most carefully**. Fixed by first
collecting all sales in the database and then taking the set difference.
Test: when you write down a judgment of the form "not in X", say X out loud and
see whether it is the set your wording promises.

**A baseline is a state; replaying on top of it the trades that produced it
counts them twice.**
`annual_baselines` stores what a lot looked like on January 1. The annual
aggregation, however, replayed **all** of that lot's ledger rows on top of it —
so a 2025 buy was counted twice, diluting the unit cost against which this
year's sales are measured. 100 shares @ 20 plus a 2025 purchase of 50 @ 10
replays to 16.67 and reports a gain of 666.67 when the actual is 500. In
production data **there are several trades dated before the start of the year**.
The ledger must be cut from the baseline date (`trade_date >= as_of`).
Test: **whenever "the state at some point in time" is combined with "a series of
events", first ask whether those events are already included in that state.**

**A predicate like "how many shares were held at the start of the year", when
implemented twice, will give opposite answers for the same lot.**
The script that seeds baselines computes `current − all trades`, while the
annual aggregation computes `net trades before the year`. For `ARKG | Chase`
(all its trades are this year, yet it holds 0.6074 shares more than they
account for) the former refuses and the latter lets it through — and letting it
through means counting the position's whole-year gain as earned this year.
Neither is right: the correct one is `current_shares − net trades within the
year`, because only that does not assume the ledger is complete from the day the
position was opened. After extracting a single `shares_held_at()` the two sides
agree.
Same family as this file's entry "when the same thing has two implementations,
the guard grows on only one of them", but worse — there, one side had the guard
and the other did not; here, **both sides have one, and the answers are
opposite**.

**Taking the "last row" of a time series lets the right edge of the window
decide which day you are comparing.**
When verifying whether the year-end statement mark prices were market prices, I
used `start=2025-12-24, end=2026-01-05` and took `iloc[-1]`, and what I was
actually comparing was **January 2**; all five tickers fell within 0.5%, so I
wrote it into the requirements as "fact: uniformly aligned to year end". Re-run
on the true 12-31, `PLTR` is off by **5.56%** — its mark price matches the
**January 2** close to the cent, while `EBAY` matches **12-30/31** to the cent.
**Different accounts reconcile on different days**; the premise "the same day"
was never true.
Test: **window + `iloc[-1]` is not "a given day", it is "the last day in the
window that has data".** Write down the day you want, and print the date you
actually got to check it.

**When two bases happen to be equal, an implementation using the wrong one
cannot be told apart from one using the right one — and a spec that does not
state the basis is the entry point for drift.**
The overview's "taxable accounts realized" card sat in the annual group and was
computed from start-of-year marks, while its disclosure text said "based on the
start-of-year mark **rather than acquisition cost**" — a sentence that holds
only if the card was meant to be on the tax basis. **The number was on one
basis and the text on another**, and the requirements, the design and 6 rounds
of evaluator all missed it, because those lots' `avg_cost` already was the
start-of-year mark and the rest were opened during the year, so the two bases
were **equal on every single position**. Only when the broker acquisition
cost was filled in for `EBAY` did the two come apart in production, by
**$17,100**, and only then did it show.
The root cause is in the spec: that requirement only said "taxable accounts
only, gains and losses netted", and **did not say which basis to compute
against**.
Test: **any requirement of the form "some P&L / return / cost" must have the
spec state which basis it is computed against**; leaving it unstated hands the
choice to whoever implements, and a wrong choice shows no symptom at all for as
long as the two bases are equal.
Also: the same `NULL` can mean opposite things under the two bases (the annual
figure counts it as normal at the marked price; the taxable figure excludes it
and counts the exclusions). Disagreements like this belong side by side in one
place, so nobody has to cross-reference files.

**"Single user" got implemented as "never ask who you are", and nothing in the
code shows it.**
The backend has always had a door: `SERVICE_TOKEN` is held server-side, every
server-side fetch carries it, and `get_current_user_id` validates it properly.
**The frontend has no door at all** — no `middleware`, no login page, not one
auth-related string anywhere in `frontend/` — so anyone who opens the
production URL has a Server Component take the owner's token, fetch the data,
and render every position to them.
And a Vercel domain is not a secret: **every one lands in the certificate
transparency logs and can be enumerated**.
The danger is that **each piece is correct on its own** — the token never
leaks to the browser (correct design), the backend rejects requests without a
token (correct), the architecture discipline "the browser never talks to
Supabase directly" is being kept (correct).
The discipline constrains "what code we write"; it never said "the browser must
first prove it is the owner".
Same family as this file's PostgREST entry ("we don't use X" does not mean "X
is switched off"), but more insidious: there, the platform had a capability on
by default; here, it is **a door we ourselves never thought to close**.
Test: **any "only I use it" system needs a probe that verifies "nobody else can
open it"** — not a grep verifying "my code contains no multi-user logic".

**Next 16 renamed `middleware.ts` to `proxy.ts`, and using the old name**
fails silently.**
`node_modules/next/dist/docs/.../proxy.md` says `v16.0.0 Middleware is
deprecated and renamed to Proxy`. Write it as `middleware.ts` and: **the file
is on disk, `next build` passes, the Vercel deploy succeeds, any unit test that
imports it goes green** — and the site stays open to everyone as before.
This is what the `frontend/AGENTS.md` rule "read `node_modules/next/dist/docs/`
before writing code" exists to force; writing from memory guarantees stepping
on it.
**A behavioural test cannot catch a file the framework never loads**, so the
only guard is a **static assertion on the filename** (`readdirSync` asserts
`proxy.ts` is there and `middleware.ts` is not).
Also noted here: Proxy defaults to the Node.js runtime and **cannot set
`runtime`** (setting it throws), so `node:crypto`'s `timingSafeEqual` is
available; with no `matcher` it runs on **every** request (including
`_next/static`), which is exactly what a wholly private app wants — writing a
`matcher` amounts to listing what is "not behind the door", and every route
added later has to remember to avoid it.

**With a fail-closed gate, "configured correctly" and "not configured at all"
look identical from the outside.**
When variables are missing, `proxy.ts` rejects everything (this is right; the
reverse would let one typo in the Dashboard become a silently open site). The
cost: after deploying, probing and getting `401` **proves nothing** —
authentication working gives 401, the variable being unset gives 401, and even
the response headers match.
**The only thing that separates the two is "getting in with the correct
credentials".**
Same family as this file's entry "a passing result proves nothing when the
control group fails", but in the opposite direction: there the control group
itself had stopped working; here **only the control group can produce a
conclusion**.
Test: to verify a fail-closed gate you need **both together** — it turns away
strangers, and it lets you through.
Also: changing an environment variable on Vercel **does not trigger a rebuild
automatically**; after adding one, Redeploy by hand, otherwise the 401 you see
comes from the previous build.

**Some checks cannot give the right answer, and they read as perfectly
legitimate.**
The **correct behaviour** for calling an MCP tool unauthenticated **is HTTP
200** — the underlying 401 comes back as an MCP-level tool error, wrapped in a
successful JSON-RPC envelope (`test_mcp_server.py:432`). So against `/mcp`:
`StatusIs(401)` is **always false** and `StatusIs(200)` is **always true** (it
is also 200 when authentication has failed completely). Each is an ordinary
one-line status-code assertion; one can never pass, the other can never fail.
I probed production by status code twice and got `406` (wrong Accept) and `400`
(a GET sent at streamable-HTTP) — **both bounced by the transport layer before
authentication was reached**, proving nothing, while the output looked like a
conclusion. The only valid test is the body: `isError` is true **and** the text
contains 401 (`isError` alone is not enough — a malformed request is also an
error, which would let a broken probe read as a good gate).
What pins it down is a **control test**: feed the judge that looks only at the
status code the response for "authentication has failed", and assert that it
**passes**. Without this, the checklist can be swapped for the cheap version at
any time and nobody would notice.
Same family as this file's "a spec can require a tautological check", but that
entry is about a requirement in the spec; this one is about **the means of
verification itself**.

**A test that calls the function directly cannot see the framework's
filtering.**
`proxy.ts` has two related test cases: "static assets also return 401" (calls
the function) and "does not export `config`" (reads the module). They look
redundant but constrain two different things — after adding one line,
`export const config = { matcher: [...] }`, **only the static assertion goes
red and the behavioural case stays green**, because matcher filtering happens
**before** Next loads the proxy and never reaches the function.
This was forced out by the first audit step of apply: the spec's scenario "newly
added routes are covered automatically" had no corresponding task in the plan,
and at that point **adding a matcher would not have reddened any test**.
Test: **any requirement of the form "how the framework will call us" is out of
a behavioural test's reach and can only be asserted statically.**
Also: when the assertion is written as "tool count > 0", dropping half of
`TARGET_OPERATIONS` **still passes** — it has to be set equality.

**The headers were copied right, but the sample's "derived cells" still share
one assumption with the implementation.**
The lesson of the previous "invented sample data" entry was that **headers must
be copied from the real file**. This round they were copied, 36 columns
verbatim, and a bug still got through: Chase's `Unit Cost Basis` is a
**display column rounded to two decimals**; the true value is `Cost Basis USD /
Quantity`. The reader took the display column, and for three of four trades the
fourth decimal disagreed with the table in requirements (`MCHI` off by 0.0019
per share, about eighteen cents on the whole trade).
**The sample missed it because the fixture built `Cost Basis USD` by
multiplying out an exact unit price** — so the two columns agree by
construction, and an implementation reading either one passes. The fixture and
the bug shared an assumption.
The fix is to generate the fixture **in the real file's causal direction**: the
whole-trade amount is the source, the display column is divided out of it and
**really rounded to two places**. Test: **for every fixture cell that is "derived
from another field", ask which is cause and which is effect in the real file;
if the direction is reversed, the two columns can never refute each other
again.**
(Both bugs this round were caught by task 6.5, "run a pure parse over the real
file"; 242 tests were all green.)

**Three-valued logic in a CHECK quietly gives away half of a pairing
constraint.**
`(cost_basis_source = 'broker_gl') = (cost_basis_broker is not null)` reads as
if it blocks both directions; it does not. When source is `NULL` the left side
is `NULL`, `NULL = true` is still `NULL`, and **a CHECK rejects only `false`;
`NULL` always passes**. So every buy (necessarily source `NULL` under `0005`)
could carry a broker name — one of the two states the constraint exists to
forbid. Written as `coalesce(cost_basis_source, '') = 'broker_gl'` it holds.
Test: **whenever either side of a CHECK can be NULL, first ask "when NULL, is
this expression false or NULL?"**; if the answer is NULL, you may as well not
have written it. sqlite and Postgres behave the same on this, so a model-layer
test can cover it — but it needs a dedicated "source is NULL while broker is
non-empty" test case; none of the other five will go red.

**PowerShell does not expand `~` for native exes, and the error says "file does
not exist".**
The runbook wrote `~/Downloads/realizedGainOrLoss.csv` (a bash habit);
PowerShell passes the tilde through **verbatim**, Python's `Path` does not
expand it, and so the reader's own guard fires:
`gain & loss export not found at ~\Downloads\realizedGainOrLoss.csv` — one
sentence saying "file does not exist", pointing at a file that **is in fact
right there**, with nothing in the whole sentence that points at the shell. The
fix is to route every entry point through `Path(path).expanduser()`.
Same family as this file's two PS pitfalls (passing JSON, `curl` being an
alias): **the command looks like it ran, and the failure points somewhere
else.**

**An implementation can quietly swap the basis on a perfectly clear spec, and
unit tests stay all green.**
Requirements G5 says "`--expected-total` asserts the **total P&L**", and the
runbook spells out `--expected-total <the total P&L>`, while the implementation
compared the **cost total**. Every test case is green — because they feed a
cost number to a function that sums costs, self-consistent.
The price: **typing the command exactly as documented necessarily aborts**, and
at that moment the "basis mismatch" error is indistinguishable from "the parser
is broken". What was added is a **reverse control**: assert that comparing
against the cost total gets rejected.
Test: **for any assertion-type parameter, the tests must include a case pinning
that "what is compared is not some other basis"** — feed only numbers on the
correct basis and an implementation on any basis passes.

**A dry-run against the wrong database produces exactly the output of one
against the right database.**
The dry-run before the production import ran against the `DATABASE_URL` in
`backend/.env`, which defaults to local docker. Four trades pending correction,
weighted costs each correct, all three `(none)` sections present — **a local
database can look like this too**, while production was not touched at all.
Worse is the reverse: thinking you are rehearsing locally while `$env:DATABASE_URL`
still holds the production value set by the previous command.
Test: **which database was written to cannot be decided from the script's own
output** — which one it connected to is the very thing being proved. Use two
**mutually independent** pieces of evidence: re-run the dry-run on the script
side and see "pending correction" flip to "already corrected", **plus** query
the same rows from the Supabase SQL Editor (a different connection). Counted
only when both sides see it.
Also: when `scripts/verify_migration_0009.py` was actually run, it turned out
**the local container was stuck at `0006`**, and `0007` / `0008` had never been
run against it — schema drift between local and production is the default
state, not an accident.
**Hit again on 2026-08-19, this time with a usable test**: the owner ran
`verify_migration_0013.py` and it printed "130 rows" while the local docker
database has **141 rows** — `$env:DATABASE_URL` still held the production
value, and the script **reads the environment variable first and falls back to
`.env` after**. So **the row count is the cheapest test there is**: make this
kind of script print the row count at the very start, and whoever runs it can
see at a glance which side they are connected to.

**A library's defaults changed, and a mock cements my stale idea of the old
default into "fact".**
I wrote `fetch_closes` with a branch for "a single ticker returns a Series, multiple
tickers return a DataFrame", and built the fixture in that shape, tests all
green — yet in yfinance 1.5.2 `multi_level_index` **defaults to `True`**, and a
single ticker also returns a MultiIndex. **That test case verified a shape that
does not occur in production**, while the branch actually taken had no dedicated
case.
Checking `inspect.signature(yf.download)` takes three seconds; I wrote the mock
first.
Same family as this file's entry "a fixture's derived cells share an assumption
with the implementation", but a different source: there the assumption came
from my inference about the data; here it came from **my memory of the library's
defaults**.
Test: **before mocking a third party's return value, print the function's
signature and default arguments and look at them**; a shape built from memory
makes the test and the implementation wrong together, and wrong in exactly the
same way.
Also: `yf.download`'s `auto_adjust` also defaults to `True`, and adjustment
**silently rewrites the whole history retroactively** for dividends / splits,
so it must be passed as `False` explicitly.

**fastapi-mcp's session manager can be initialized only once per process, yet
the symptom looks like an override leak.**
It is no coincidence that only one test in `test_mcp_server.py` opens the
lifespan with `with client:`. Adding a second raised `RuntimeError: Task group
is not initialized`, and from outside it appears as **500 +
`{"detail":"Internal server error"}`**, **passing when that one case runs alone
and going red only alongside others** — **exactly the same shape** as this
file's already-recorded `app.dependency_overrides` cross-file leak, and I
followed that entry for a round before realizing I was looking the wrong way.
Test: MCP-related test cases should be **merged into the existing roundtrip**;
do not open another `with client:`. To really separate them, first confirm that
fastapi-mcp supports restarting the lifespan in the same process.

**When two rules happen to give the same answer on the sample data, that test
case constrains nothing.**
The first "dates come from the candlesticks" test case used four **consecutive
calendar days**, `08-11` to `08-14`, so "by the candlesticks' dates" and
"counting forward from `start` by ordinal" produced exactly the same four
dates — the probe changed the implementation to the latter and **that case
stayed green**; only the weekend case went red. Adding a case where **the range
starts on a Saturday and the first candlestick is on a Monday** is what really
pins it.
Same family as this file's "when two bases happen to be equal they can't be
told apart", but that entry is about production data; this one is about **a
sample I picked myself**: the test is to **choose, when building a sample, an
input on which the two possible implementations part ways**, not one that
"looks typical".

**"Not counted in the total" is unobservable in a sum — adding 0 and skipping
are the same number.**
`day-change` requires a position with no comparison day to "show `—` and be
excluded from every total". The first half is easy to test; the second half
**cannot be tested**: that row's contribution is 0 anyway, so "skip it" and
"add it in as 0" produce **exactly the same total**.
The probe confirmed it: after replacing `is not None` with `x or 0`, the test
case that asserts both "shows `—`" and "total is +$72.40" **stayed green**, and
the only thing that reddened was the boundary "when none has a comparison day,
show `—` rather than $0.00".
Observability has to be built by hand — a line under the table, "N have no
comparison day", is the one place the difference shows, and only after adding
it did the re-probe redden the right two.
Test: **when you write "X is not counted in the total", ask "if it were
counted, which number would be different?"; if you cannot answer, you have not
yet tested it, and need to add an output that exposes it first.** Same family
as "when a probe doesn't go red, first prove it really changed behaviour", but
that entry is about an ineffective probe; this one is about **the requirement
itself having no observation point in the current output**.

**A line of copy holds on only half of the value domain, and on the half where
it holds it reads perfectly normal.**
Three times in one script: the header said `OVERSTATED BY -35,418.82` (a
negative overstatement is an understatement), a row said `-43,641.35 invented`
(inventing a negative number out of nothing), and "unmeasured does not mean
consistent" was **printed unconditionally** in a run where 33/33 were measured.
All three are ordinary declarative sentences that show up only when the other
half of the value domain is hit — and production data lands exactly on that half:
EBAY alone pulled the sum negative.
Test: **every directional word (more/less, exceeds/falls short, remaining/excess)
needs a test case that walks the opposite direction; every warning sentence
needs a case where "it does not appear when its condition does not hold".**
Same family as this file's "an assertion that covers half of a condition", but
that entry is about **the test** walking only one branch; this one is about
**the produced copy** being true only on one branch — all green tests cannot
stop it.

**A prohibition written as global, true for only one class — the violation may
be in the spec, not the implementation.**
The spec for `etrade-holdings-basis` said "SHALL NOT use the broker's `Est.
Cost Basis (per share):` column", and the group 1 evaluator, following it,
judged the implementation a structural violation (spec 70). The implementation
was right: the real reason for that prohibition is that **the column is
recomputed over time for one class** — holding periods and qualifying
dispositions exist only for ESPP, whereas an RSU vest is taxed at vesting and
its basis is fixed on the spot, and among 62 columns **there is no second
column carrying the vest-date FMV** (`Vest Date` holds only a date,
`Released Amount` was measured as 0, `Sellable Est. Market Value` is the current
market value). The fix was to **narrow the spec** and write down the difference
between the two classes, not to change the implementation.
Test: **when you write SHALL NOT, write the reason into it too** — "do not read
this column" alone leaves the next reader (human or evaluator) with no way to
judge whether it still holds for a class that newly appears, and the two
directions of error have opposite costs: loosening it silently reads the wrong
column; tightening it forces the implementation to read a column that does not
exist.

**A newly added comparison must inherit its neighbour's tolerance, or the
difference it reports has a number that is itself 0.0000.**
`share_disagreement` and `share_gap` are in the same function, both subtracting
two floats, yet only the latter passed through `_SHARE_EPS`. Real broker share
counts have four decimals (a DRIP lot goes to 0.2007), so the new column would
print "0.0000 more at the broker" — a warning **whose own number says nothing is
wrong**. The group 3 evaluator caught it with BLOCK, while the tests were green.
Test: **before adding a numeric comparison, look at how the comparisons already
in the same function handle noise**; inconsistency is a bug, and only consistency
needs a justification. Of the two added test cases, one goes through `1e-9` (must
not report) and one through `0.2007` (must report); dropping either leaves "has
tolerance" indistinguishable from "tolerance too large".

**Migration numbers collide, and `ls` sorts two same-numbered files together so
they look like a pair.**
When I wrote `0010_add_avg_cost_source.sql`, `0010_add_price_source.sql` was
already there (added in the `price-history-backfill` round), and the **execution
order of two same-numbered files is undefined** — sorted by filename, which one
comes first depends on the suffix, i.e. luck. I found it by coincidence:
`scripts/verify_migration_0010.py` already existed and `git log` pointed at a
different round of changes.
Test: **before creating a migration, `ls supabase/migrations/ | tail -3`; do not
take the next number from memory.**
Renumbering has to carry along: the SQL filename, `verify_migration_NNNN.py`,
the comments in the model layer and in the migration script, and every
reference in proposal / design / tasks — this time 8 files.

**Adding a "pairing constraint" to a column that already has data costs every
test fixture that constructs that row.**
Once `(avg_cost is null) = (avg_cost_source is null)` takes effect, **every
`Lot(..., avg_cost=X)` that does not supply a source can no longer be inserted**
— measured as 54 construction sites across 25 test files, plus 5 production
write paths. This is not scope creep but the constraint's **necessary
corollary**, and it is exactly the desired effect: "who may write this column"
is from now on answered by the database, not by people remembering.
But it drowns group 1's review diff in test files, and it makes the sentence
written at propose time, "no existing test is changed", false on the spot — that
sentence has to be changed, not pretended away.
Test: **when planning this kind of constraint, first measure with `grep -c
"Lot(" tests/`** and make following up the fixtures an explicit task; also note
that helper functions forwarding `**kw` are out of the regex's reach and have to
be found separately.

**An idempotent write script's assertion flips its expected value after the
write — and that "failure" is the evidence of success.**
`--expected-cost-delta -7241.96`, re-run unchanged after the real write, gets
rejected: the database already holds the new value and the delta becomes `0.00`.
The re-run has to say `--expected-cost-delta 0`, and what is then expected is
**all 33 rows `broker_sheet -> broker_sheet`, none carrying `<-- value
moves`**.
The danger is that **an abort from copying the previous command reads like
something went wrong, when it is precisely proof that the write succeeded.**
Test: for any "re-run to verify" step, write the re-run command **together with
the flipped expected value** into tasks, rather than leaving whoever executes it
to work it out.

**A migration that drops a column must run after the deploy, and "all green
locally + the production SQL ran" looks exactly like ready to ship.**
When `0012` ran `drop column lots.stock_type` on the production database, the
live backend was still running code from 18 commits earlier, whose `Lot` model
still declared that column — so **every request that queried `lots` returned
500**, the whole site down, not just the new page. The symptom was a Server
Component throwing, React #419, which looks like a frontend problem.
The test is **whether `git status -sb` shows ahead**, not whether the tests are
green: every test runs on the premise that "code and schema are the same
version", and that is exactly what does not hold in the deploy window.
(The stop-gap at the time was to add the column back; the actual choice was to
roll forward, at the cost of a few minutes of downtime.)

**Correction, 2026-08-27: "adding a column is safe, dropping one is unsafe" is a
wrong generalization, and it stood here for a year.**
`0014` added a column to `trades`, and on that basis I wrote "safe in both
directions, old code does not read the new column" — old code indeed does not
read it, but **new code does**: `models.py` declares `kind`, so SQLAlchemy puts
it in every `SELECT trades`, and when the database lacks the column it raises
`no such column: trades.kind` (on production, Postgres's `UndefinedColumn`);
`/api/trades`, `/api/portfolio/annual` and the single-ticker page all 500 — **the
same kind of outage** as `0012`.
**What is dangerous is not adding versus dropping but "which goes first, the
model or the schema"**: declaring a column the database lacks, and the database
having dropped a column the model still declares, are the two directions of one
inconsistency.
A column add needs the migration **before** the deploy; a column drop needs the
code before the migration.
Test: **ask "is there a version of the code, among these two, that will SELECT a
column that does not exist at that moment"**, not whether it is an add or a
drop. (The measurement is cheap: build a sqlite from the old schema and query
once with the current models.)

**`!== null` does not mean "has a value", and between independently deployed
ends "field missing" is the norm, not an edge case.**
After `prev_price_as_of` was added to `PositionOut`, the local uvicorn was still
the instance started before the field was added, and the response simply had no
such key. The check was written as `!== null`, and `undefined !== null` is true,
so the page showed `当日 2026-08-11 比 undefined` ("the day: 2026-08-11 vs
undefined").
The type is declared `string | null`, so **tsc says not a word**. Vercel and
Render deploy separately, and in the window where the frontend is ahead of the
backend, production would see exactly the same response.
Test: for an optional field read across a service boundary, use a **truthiness
check** rather than `!== null`, and add a case for "the response lacks this
key" — it tests not null, but **a missing field**.

**An evaluator PASS does not mean that diff has no HIGH.**
Group 12 got 100/100 while the same diff held one HIGH (a requirement the
contract spelled out had zero coverage) and a real alignment bug — both caught
by a separately run independent code review.
The scoring stage can give a self-consistent high score because it checks
contract items one by one for "is it implemented", and "implemented but
constrained by no test case at all" passes under that kind of check.
Test: **for every SHALL in the contract, ask "which test case would go red if it
were revoked?"**; if you cannot answer, it is zero coverage, whatever the score.
Same family: when an existing assertion is written as `/全部/` ("all"), the new
copy `全部桶` ("all buckets") and the old copy `全部` **pass equally** — a loose
matcher makes the change invisible.

**What `## REMOVED Requirements` removes must be a requirement that really
existed, or it is archive that blows up.**
`lots.stock_type` was written into the delta's REMOVED block, yet it **was never
a spec requirement** — only a column in `0001_init.sql` plus one declaration
line in the model, absent from every capability spec. `openspec validate` passed
throughout, and only `openspec archive` reported `REMOVED failed for header
"..." - not found` and aborted the whole thing.
Test: before writing a REMOVED, `grep` whether that requirement is really in
`openspec/specs/`; dropping a database column, a function or a file is **not**
removing a requirement, and putting the reason in design is enough.

**When the fixture is already in order, the "sorting" test case cannot tell
anything apart.**
In the merged account list round, the probe "remove the list sorting" came back
with **518 tests all green** — because my fixture was **written in descending
order of priced market value**, and `groupByAccount` preserves insertion order,
so the sort was a no-op. After shuffling the fixture and re-probing, only the
sorting case went red ✓.
Same family as the already-recorded "when a probe doesn't go red, first prove it
really changed behaviour", but in the opposite direction: **there, the probe did
not change behaviour; here, the probe changed the right thing and the fixture
kept it from being seen.**
Test: **for any case asserting order, the input order must differ from the
expected order.**

**The same rule implemented through two entrances gets only half-implemented,
and each side has its own tests.**
In `overview-two-column` I first taught the account side "keep a row even when
everything is unpriced", while the bucket side still built its table from "the
priced total" — so **a bucket whose positions are all unpriced did not appear at
all**, whereas the contract says "same row shape as the accounts tab". Each side
was green on its own; the evaluator's BLOCK caught it.
Also noted: on the unclassified row the **count in the label counts only priced
positions while the count in the footnote counts all** — two numbers on one row
speaking of the same group, which reads like a typo rather than a bug.
Test: **when you write "A has the same shape as B", take every boundary of A and
ask B the same question.**

**Some constraints are reachable only by VISUAL DIFF, and the record should say
honestly that they have no automated coverage.**
"When two columns turn into one full-width column only the width changes, the
ring's size does not" — change the ring from 190px to 260px and **518 tests stay
green**: no unit test touches rendered size.
This cannot be solved by adding a test (jsdom does not run layout), so the right
thing is to **state in tasks that this half relies on measurement**, rather than
let it appear covered.
A positive example from the same place: the **stacking order** at 390 looks like
something only a browser can see, but **what determines it is DOM order**, which
is assertable — swapping two child elements reddens exactly that one.
Test: **separate "only a browser can see it" from "only a browser can measure
it"** — the former often has a testable cause.

**"How many places build a URL" cannot be settled by counting; the one you miss
goes unseen and the tests stay green.**
When adding pagination to the trades page I counted two exits (`tradeHref`, and
the `carry` of `AccountSegment`), **in fact there were three** — the date GET
form also builds a URL, and it **rewrites the whole query string from its own
fields**, silently dropping any condition that has no hidden input. Changing a
date would clear the bucket filter, while the cases for the first two exits
**did not go red at all**. The fix is not to add a third assertion (the next form
would be missed just the same), but to converge the hidden fields into **one
component**, and add one assertion that **the number of `<form>` == the number of
times that component is used**.
Test: **for any requirement of the form "every X must carry Y", first converge X
into one place, then assert the count of X.**

**Committing group by group leaves intermediate states like "the parameters are
accepted and then all ignored" on main.**
In `trades-paging-filters`, group 3 delivered the bucket mapping and predicates
and group 4 applied them, so in the commit in between the URL accepted the
three parameters `bucket` / `page` / `per` **and then ignored all of them** —
typing `?bucket=broad` against that version returned the full ledger as usual.
The evaluator judged CRITICAL, and it was right. Test: **when splitting into
groups, do not cut "the predicate" apart from "applying the predicate"**; if you
must cut, do not commit at that cut (or at least do not push).

**An element in the UI that grows linearly with the data volume cannot be seen
at the data volume you have locally.**
The pagination bar originally rendered **all** the page numbers. Locally, 11
ledger rows → 1 page, which no fixture ever touches; whereas at the spec's own
switchover threshold (2000 rows / 50 per page) that is **40 buttons**, in an
inner container that does not wrap. This occurred to me while measuring in the
browser; **neither the tests nor the local data could reach it**.
Test: **on seeing "one element rendered per N", ask how large N can get in
production**, not how large it is locally right now.

**This repository's block--n-verify hook matches any standalone "space -n" in
the command string.**
`git commit` and `grep -n` written in one Bash call get the whole call blocked,
and the error says "bypassing git hooks is not allowed", while the command
contains no such long option — `-n` is its short form. **It even blocked the
sentence I wrote to describe it once** (the comment contained the same wording).
Test: write the commit and any command carrying that short option as separate
calls. Same family as "the command looks like it ran, and the failure points
somewhere else", except this time not a single line executed.

**`openspec archive` matches MODIFIED by header, so renaming aborts the whole
round — while validate passes throughout.**
`allocation-pies` changed "the UI **groups** the two bases and labels each" into
"the UI labels each of the two bases" (the group heading is gone, the labels
moved inside the cards), written as MODIFIED; `openspec validate` said valid,
and `openspec archive` reported `MODIFIED failed for header "..." - not found`
and **changed not one file**.
A rename has to be written as **REMOVED + ADDED**: the removed one must really
exist in `openspec/specs/` (which shares a root with the already-recorded
REMOVED entry), and the new one goes in ADDED. Test: **MODIFIED can change
content, not the header.**

**`role="img"` prunes the whole subtree from the accessibility tree, and a test
case that asserts `href` notices nothing.**
Every arc of the distribution ring is a link, and the SVG carried `role="img"` —
so those links were **clickable by mouse but unreadable by a screen reader**, and
the spec's "every segment of the ring is a link" held only for sighted people.
`toHaveAttribute("href", ...)` stayed green throughout, because the href was
always there; what pins it is `queryByRole("img")` being empty **plus**
`getByRole("link", {name})` finding them.
Test: **for any requirement of the "reachable", "clickable", "navigable" kind,
the assertion must land on the role, not the attribute.**
Also noted: the evaluator reported a HIGH **and still scored and judged PASS**
(87/100). By protocol HIGH = BLOCK, and **a score cannot overturn a severity** —
treat a HIGH as BLOCK, and do not look at the total.

**A selector backstopped with `?? ""` quietly turns "the element does not exist"
into "empty string", and the assertion becomes tautological.**
The first version of "the basis text on a card must not be repeated in its
hint" **passed immediately** — the hint div carried no marker at all, so
`c.querySelector("[data-hint]")?.textContent ?? ""` returned the empty string,
`hint.includes(basis)` was always false, and **the assertion could not fail**.
Only after adding `data-hint` to the implementation did it go RED (3 cards).
Test: **when you write a query containing `?.` / `?? ""`, first confirm that
the selector selects something today** — otherwise the test case checks "the
empty string contains nothing", a proposition that is always true.

**After a hot reload the Browser pane holds both the old and the new tree, and
you are measuring the old one.**
After editing code and running `location.reload()` in the pane, the count of
`[data-testid]` **doubles**, and `getBoundingClientRect()` measures the previous
version (measured this round: the legend went from 6 rows to 12, and the old
tree's denominator sentence still carried the stray space that had already been
fixed).
The test is **`document.querySelectorAll('main').length`** — if it is not 1,
`navigate` again (change the query string to force a fresh navigation), and do
not measure on a DOM that has been through a reload.
This is the same family as the already-recorded "the pane does not composite
frames, so streaming replacement has to be finished by hand", but that entry is
about **never finishing**, and this one is about **finishing twice**.

**The Browser pane gets through Basic Auth — put the credentials in the URL. The
earlier entry that said otherwise was wrong.**
This file previously said "`navigate` cannot get past the Basic Auth gate";
measured, that does not hold: `http://user:pass@localhost:3000/...` goes
straight in. **The pane's not compositing frames is a separate matter**: finish
the streaming replacement by hand as already recorded (the test is the
**parent element**: the loading fallback's `<main>` hangs directly under
`<body>`, while the real page's sits inside the wrapper div).
Together the two facts mean that in VISUAL DIFF **everything that can be
reduced to a number can be checked automatically** — row heights, alignment
direction, horizontal overflow, geometric relationships are all available
through `getBoundingClientRect()` and `getComputedStyle()`. What is left that
genuinely needs human eyes is only how the colors feel and whether the spacing
is comfortable.
Limitation: the pane's native viewport is about 520px, so a table with a
`min-width` above that cannot be measured as it behaves at desktop width.

**When two screens derive the same color scheme from different responses, a test
that feeds both the same input cannot see them disagree.**
The account page takes its color candidates from the **accounts** response; the
overview takes its from the **positions** response. An account that holds
nothing exists only in the former, and `accountMoney([])` reports **0, not
null** (an empty holding really is zero), so it passes the "priced" test and
**eats one of the seven category colors**.
Production has exactly eight accounts against seven colors — one empty account
is enough to push a real account into the grey "other", while the overview
still gives it a category color: **the same account, two pages, two colors**,
when the whole contract between those two pages is that it has one color.
The existing "nine accounts share colors across both pages" test case **could
not see it**, because there both pages received the same nine accounts.
Test: **whenever two places render the same encoding, the fixture must differ
in "membership set", not merely in order or count** — a difference in order can
only catch color-by-position; it cannot catch the two places disagreeing about
what the set is.
(`account-bucket-pies` group 3, the evaluator ruled HIGH; at the time 559 tests
were all green.)

**Playwright's "anonymous" probe is not anonymous by default, and the way it
fails looks exactly like "the gate is not closed".**
The `request` fixture carries the `httpCredentials` from the config's `use` and
**answers 401 challenges automatically**; `request.newContext()` inherits the
same `use`. So however you blank the `Authorization` header, requests sent
through it carry credentials anyway — measured, they got **200** and **404**
(the latter being "authenticated, then the file does not exist"), which read
exactly like an open door. I wrote two versions and got it wrong both times.
What works is a bare `fetch` (no replayable credentials at all).
Test: **verifying a fail-closed gate takes two checks together — it keeps a
stranger out, and it lets you in** — and the "keeps a stranger out" check must
first prove that the client sending the request **really has no credentials**.
Same family as this file's "a control group that does not hold makes a pass
non-evidence", but that entry is about the control group failing, and this one
is about **the tool slipping credentials into the probe itself**.

**Smart App Control blocks the Python that uv downloads, and the error points at
a path rather than at the policy.**
`uv run` reports `uv trampoline failed to spawn Python child process (os error
4551)`; only calling `.venv\Scripts\python.exe` directly tells the truth:
`An Application Control policy has blocked this file`.
The cause is `VerifiedAndReputablePolicyState = 1` (Enforced) plus the
**unsigned** `AppData\Roaming\uv\python\cpython-3.12.13-...\python.exe`.
Test: run `Get-AuthenticodeSignature <that exe>` and see whether it is
`NotSigned`, then check the block records in
`Microsoft-Windows-CodeIntegrity/Operational` — on this machine they trace back
to 4/25, so **it was not caused by any particular change**.
Workaround: if the machine has another CPython with a valid signature, and
`requires-python` admits it, build a separate venv with
`UV_PROJECT_ENVIRONMENT=<elsewhere> uv run --python <the signed exe> pytest`,
and **do not touch `backend/.venv`**.
Same family as the already-recorded "a venv built inside the MSIX container
cannot be used from your own terminal", but that one is a **path** that does
not resolve, and this one is a **signature** that does not hold, and it applies
equally to the owner's own terminal.

**This workaround has a cost that was not written down at the time, and it bit
two rounds later.**
`requires-python = ">=3.12"` admits **3.14**, and the "validly signed CPython"
happened to be 3.14 — so the escape hatch swapped not just the path but **the
language version**.
During the `ticker-trend` round I ran everything in that `venv314`, 496 tests
all green, while the project venv is 3.12, where a forward-reference annotation
blows up on import (see the entry below).
So: **a venv built with this workaround should carry its version number in its
name** (the name `venv314` saved me — it is what let me finally trace where it
came from), and **you should print the version before every run in it**.
On the morning of 2026-08-24 I measured that `uv run` **was not blocked**
(it gave 3.12.13 directly), and on that basis wrote "this workaround is not
needed today" — **the same afternoon it was blocked again**, same machine, same
command, same venv, reporting
`Failed to spawn: python / An Application Control policy has blocked this file`.
So: **SAC's blocking is intermittent, and "it was not blocked today" is not a
fact that can be written into documentation** — it is only an observation of
that moment. The only test is **to actually run it each time before you rely on
it**, not to remember the last conclusion.

More pressing is the state of this machine: both 3.12 builds under
`AppData/Roaming/uv/python/` are **`NotSigned`**, and the only validly signed
CPython on PATH is **3.14.3**.
That is, on this machine **the escape hatch and the language-version mismatch
are the same thing** — getting around SAC necessarily swaps the language
version, which is exactly the incident the entry above records.
The real fix is to install a signed 3.12, **not to build yet another
`venv314`**.

**Resolved 2026-08-24; here is how.**
First a correction: **SAC has no "allow this file" allowlist** — it is not
Defender, there is no exclusions UI, and **turning it off is a one-way door**
(once off, it cannot be turned back on short of reinstalling or resetting
Windows). So "make that 3.12 pass SAC" **does not exist as a route**; I had
listed it to the owner as a recommendation, and that was wrong.
The only workable route is `winget install --id Python.Python.3.12 --scope
user` (the python.org build, with a valid Authenticode signature), which lands
in `AppData\Local\Programs\Python\Python312`, and then
`rm -rf backend/.venv && uv venv --python <that exe> && uv sync`.
Measured: 3.12.10, not blocked by SAC, 496 + 380 tests pass exactly as before.
**The test is that it actually runs**
(`python.exe -c "import sys; print(sys.version)"`) — not that the installer
says it installed, and not that `Get-AuthenticodeSignature` says `Valid`: a
valid signature is only a necessary condition, and SAC also looks at
reputation.
This step also resolves the entry above about "the escape hatch swapping the
language version": `backend/.venv` is now backed by a signed 3.12, out of
reach of SAC's intermittent attacks.

**When you add a second test runner, the two default globs steal each other's
files.**
vitest's default `include` matches `**/*.spec.ts`, so it picks up the
Playwright test cases under `e2e/` and runs them in jsdom (`test.describe` is
not vitest's, and the whole file errors). `include` must be explicitly narrowed
to `tests/**`.
Also noted here: **Next 16 does not allow a second dev server in the same
directory** (`Another next dev server is already running`), so the e2e
`webServer` must either reuse the one already running or stop it first.

**Collecting events by "the set of days I am iterating" drops the days that are
not in that set.**
The trend page originally collected ledger rows by **days that have price
rows** — but a trade can fall on a date with **no price row at all** (nobody
ran the fetch, and that ticker happened to be unpriced that day). That date is
**not in the loop at all**, so the trade row is not miscounted, it **does not
exist**. Landing inside a gap that is then spanned, the segment across the gap
sees extra shares with no corresponding inflow — **a deposit drawn as +50% at a
flat price**, which is exactly what this entire page exists to prevent.
Test: **collect by interval** (`(previous comparable day, current comparable
day]`), not by "the days I have in hand".
The evaluator reported "ledger rows are lost when a ticker is unpriced on a
trading day"; only after reproducing it did the root cause turn out to be one
level deeper — **the shape in the report may be only a special case of the
root cause**, and fixing exactly that leaves the other half behind.

**"Represent a break with a gap in the array" is unobservable on the client.**
The trend page's original design said a line breaks where "the missing days are
not in the array". But **trading days are not consecutive calendar days** —
with three days between two points, the client cannot tell whether it is a
weekend or a dropped day.
Same family: "use `null` to mean it" and "use the difference in length to mean
it". **Whenever the receiver is required to tell two states apart, the payload
has to carry a field that says so outright**; making it infer is handing it a
piece of reasoning that cannot be completed.
Changed so that every point carries `break_before`, with a test case "crossing
a weekend does not count as a break" — testing only "the broken day is marked"
and not "the weekend is not" would let through an implementation that breaks
the line every week.

**A fixed viewBox in a fluid container is scaled proportionally and letterboxed,
and this whole class of defect is invisible to unit tests.**
The polyline's viewBox is 700 wide while the card is fluid, so the default
`preserveAspectRatio` **centers it and leaves blank margins**: measured, in a
995px-wide box the line is drawn only across 191..835, with about 190px empty
on each side, while **594 unit tests were all green**.
The fix is `preserveAspectRatio="none"` + `vector-effect="non-scaling-stroke"`
(otherwise the stroke thins as the width grows); the price is that **the SVG
can no longer contain text** (it would be stretched horizontally), so axis
labels have to go through HTML absolute positioning.
Test: **geometry can only be measured in a browser**, jsdom does not run
layout; and what to measure in e2e also has to be chosen — the width of the
polyline varies with the data (the local database has only 1 comparable
trading day, so it draws a single point), while measuring the **zero axis** is
independent of the data. Same family as the already-recorded "row height can
only be caught by VISUAL DIFF", but that entry says "cannot be measured", and
this one says **it can be measured, if you pick the right thing to measure**.

**A spec can demand two contradictory things at once, and each sentence reads
fine on its own.**
The fee clause said "exclude fees from the trade rows" **and** "make them show
up as a drop in market value" — under the premise that "cash is outside the
portfolio boundary" these two are **opposites**: once excluded, the fee does not
become a drop, it disappears altogether (it is paid from cash, and cash is not
inside the boundary). To make it a drag, the trade rows have to take **the cash
actually spent**, which is a different basis.
When writing the spec both sentences seemed to describe the same thing, and
**only actually working out the numbers exposed it** — it was the RED step
returning 0% rather than the expected −2% that revealed it.
Test: **whenever "exclude X" and "X must be visible" appear together, first ask
which side of the boundary X is on.**

**When the local database is too thin to verify anything, build a throwaway one;
do not change the owner's data.**
Locally the trend page has only **1 comparable trading day**, so it draws a
single point — line breaks, exclusion counts and polyline geometry all go
unverified, and "the page rendered" looks like verification.
The approach was to build a separate sqlite file (42 trading days, one day with
the benchmark unpriced, one position that is never priced, one mid-period buy)
plus an independent backend on another port, **without touching the owner's
docker database at all**.
Test: **before VISUAL DIFF, ask "can this data make the thing under test
appear?"** — when local data cannot answer, fabricating data is far cheaper
than skipping the verification.

**A test case's name promises things the assertion does not cover, and the name
reads like evidence.**
This happened twice in one round. The attribution-copy case is **named**
`reports the two counts as separate figures, not as a breakdown`, but the
assertion only checked that both benchmark names appear — the very phrasing
the name says to reject ("of which QQQ unpriced for 3 days") **still passes**,
and only the evaluator's HIGH found it. The tick case is **named**
`places each tick at the same fraction the line uses`, but the assertion wrote
the **raw index fraction** `66.6667%`, while the line is drawn on `x(index)`,
which includes the `PAD` inset on both sides (index 0 sits at 6.3%, not 0) —
**it copied the implementation's wrong assumption verbatim**, so a real
misalignment bug rode along green.
Same family as the already-recorded "an assertion that covers half of the
condition", but subtler: that entry is an assertion missing a branch, and this
one is **the name itself vouching for the assertion**. Test: **read the case
name as a proposition awaiting proof, then ask "which line of assertion proves
it?"**; if you cannot answer, it is zero coverage, and the more apt the name,
the more dangerous.

**Subset words like "of which" and "accounting for" present two figures that do
not add up as one basis, even though the arithmetic is correct.**
When the undrawn days are attributed by benchmark, `missing_benchmark_days` and
`skipped_days` **deliberately do not add** (the latter includes days when the
basket is empty, and a day on which both benchmarks are missing is counted once
for each).
The implementation computed it correctly, but the copy was written as "N
trading days were not drawn… **of which** QQQ unpriced M days" —
`skipped_days:1` with `SPY:1 / QQQ:1` renders as a self-contradictory sentence.
Test: **whenever two numbers appear side by side, ask whether they are on the
same basis**; if not, the connective can only be coordinating, never "of which /
accounting for / respectively accounting for" — and words like these read fine
in each individual place, giving themselves away only on part of the value
domain.

**After restarting a local service, a `401` (or any status code) does not prove
it is running your new code.**
After changing the backend I looked at it in the browser; the page said "cannot
reach the backend" and the log read `Object.entries(undefined)` — the response
lacked the newly added field. **It was not a serialization problem**: what was
running on 8001 was the uvicorn started **before this field was added** (pid
55124); my "restart" never actually took the port, and I took **a probe that
returned 401** as evidence the restart had worked — a 401 only says something
is serving on that port.
Test: **to decide whether the new code is up, look for the new field in the
response**, not at the status code; when the port is occupied, check
explicitly with `Get-NetTCPConnection -LocalPort N` and then kill it.
Same family as the already-recorded "a control group that does not hold makes a
pass non-evidence".
This also exposed a genuine blank: **a field the service has but the response
model omits is invisible to every service-level test case** — a new field
crossing the HTTP boundary must have a test case that asserts on the body.

**The eval-log is written by the party being evaluated, so a BLOCK gets recorded
as a PASS.**
`benchmark-compare` group 2, first run, returned **BLOCK** (HIGH: the copy used
"of which"), yet the entry in `eval-log.md` reads `status: PASS / total: 100`,
and the findings contain the sentence "not presented as breakdown/percentage" —
**precisely the one thing that was wrong at the time**. The protocol says
"do not score a BLOCK", but nothing enforces it.
Test: **before archiving, check every eval-log entry against the true
conclusion at the time**, especially groups with `attempt > 1` — a second
attempt means the first was not a PASS, so wherever both entries say PASS, one
of them is false.

**With auto-deploy on both ends triggered by one push, the order is not yours to
choose.**
The design and tasks of `benchmark-compare` both say "backend (Render) first,
then frontend (Vercel)", but both ends hang off **the same auto-deploy on
main** — whichever finishes building first goes live first.
The window exists regardless (a breaking rename breaks in both directions, which
the owner has accepted), but "backend first" is not an executable step; it is
**a promise that cannot be kept**, written into a plan.
Test: **before writing a deploy order, confirm whether the two ends share one
trigger**; to really control the order, you have to turn off auto-deploy on one
end in the platform and trigger it by hand.

**Which Python the tests run on decides whether a whole class of error exists
for you at all.**
`CostLine.steps: tuple[CostStep, ...]` is a forward reference (`CostStep` is
defined later). **3.14 evaluates annotations lazily under PEP 649, so this line
is perfectly fine there**; but the project's own venv is **3.12**, where class
body annotations are evaluated **on the spot**, and
`NameError: name 'CostStep' is not defined` — it blows up on import.
I ran the tests for the whole round on 3.14, **496 tests all green**, and it was
dead the moment the owner ran it.
The root cause was that I ran `s.replace(old, new)` without `count=1`, changing
two places at once.
Worse, the first guard I added for it **was always true**:
`typing.get_type_hints()` resolves fine on 3.14 anyway, and the probe ran
without going red. Replacing it with an **AST assertion** (every name appearing
in an `ast.AnnAssign` must already be defined earlier in the file) is what
finally went red.

**This entry was corrected by measurement on 2026-08-24, and the correction is
itself a lesson.**
At the time I named the culprit as "`uv run` pulled in 3.14, so don't use
`uv run`" — **that was backwards**. Measured: `uv run python -c "import sys;
print(sys.version)"` gives **3.12.13** in both `backend/` and the repository
root, and it is `backend/.venv` (`.python-version` says 3.12, and uv honors
it). On this machine 3.14 has two sources: the bare `python` on PATH is 3.14.3,
and the scratchpad `venv314/` built during the `account-bucket-pies` round to
get around Smart App Control (see the entry above) — **I was using the latter**,
and since `requires-python = ">=3.12"` admits 3.14, uv did not stop it then.
`uv run` is **the antidote, not the trap**; the two `uv run pytest` lines in
`openspec/config.yaml` have been right all along and need no change.
Test: **print the interpreter version before running tests** (`uv run python -c
"import sys; print(sys.version)"`), rather than guessing which one a command
uses from an impression of it — on this basis I wrote an attribution that
measurement shows to be false into four files, and it would push the next reader
in the wrong direction (to change a configuration that was correct).
For any guard about "what happens on some language version", the probe must run
on **that version**, otherwise you are verifying a different language.

**`reuseExistingServer: true` lets a `webServer` command that has never been able
to run stay hidden forever.**
The `node -e "..."` in `playwright.config.ts` loses its inner quotes in the
Windows shell, so `process.env.BASIC_AUTH_USER=verify` became a bare identifier
and on execution gave `ReferenceError: verify is not defined`. Yet it **was
never executed** — every time e2e ran, a hand-started dev server was already on
3100 and Playwright simply reused it.
**On CI or a clean checkout e2e cannot start at all**, while locally it is
forever 26 passed. I only ran into it for the first time by stopping 3100
first. Credentials are now passed through `webServer.env` instead of in a `-e`
string.
Test: **for every fallback path that is only taken "when something is absent",
deliberately remove the thing it depends on and run it once.**
Same family as the already-recorded "'it should structurally work' and 'it has
been executed once' are two different things".

**A skip reads just like a pass, and in e2e a skip is the default form of
failure.**
My two newly added e2e tests first skipped because they could not find
`[data-ticker-link]` (that link exists only after a row is selected); after I
changed them to click the first row first, they kept skipping because the first
row happened to be `VTI`, which has **zero fills**. Both times it was invisible
inside "26 passed" — Playwright counts skips separately, and I was looking at
the green total.
Changed to **iterate to the first ticker that has fills**, skipping only if no
ticker in the entire database has any.
Test: **when you write `test.skip(...)`, read out its trigger condition and ask
whether it is always true locally.**

**Paths in test assertions must be normalized for the separator, or the
assertion holds only on Windows.**
The first version of the "the `/ticker/` URL is constructed in only one place"
guard wrote
`expect(sites[0]).toContain(["app","positions","query.ts"].join("\\"))` —
`join` produces `\` on Windows and `/` on Linux, so **it goes red on any
non-Windows CI**. Moreover it asserted **a known path** rather than **the number
of sites**: a newly added second construction site could slip through
completely unnoticed, which is exactly what this guard exists to prevent (the
trades page once grew a third URL exit that silently dropped the filters).
Changed to `toHaveLength(1)` + `replaceAll("\\","/")`.
Test: **an assertion that holds on only one operating system is the same as
having no CI.**

**A missing whole group in the eval-log is harder to spot than a wrong entry.**
In the `ticker-trend` log there are only group 1 and group 2, and **not one
entry for group 3** — which was fixed after a BLOCK that round. The already
recorded entry is about "a BLOCK recorded as a PASS", where at least there is a
line to check against; this time **the line does not exist at all**, and when
checking entry by entry nothing reminds you that something is missing.
Test: before archiving, count **the number of eval-log entries == the number of
`N.E EVAL` items in tasks.md**; do not just read the entries that are there.

**The guard may not be on the path the test walks at all, and both genuinely
exist.**
For "no dividend disclosure when there is no quote" I wrote a `{last && ...}`
guard and a test case asserting it does not appear, and the probe (changing the
condition to print unconditionally) **came out all green** — because
`no_prices` takes an **early return**, returning a completely different piece
of JSX that never reaches the footer. That test case was testing **the existing
early return**, not the newly added guard. What actually pins it is a payload
with `points: []` and `no_prices: false`; the server does not send that
combination today, but the two ends deploy independently, and "the server
always does X" is not a premise.
Same family as the already-recorded "`?? ""` makes the assertion tautological",
but subtler: that one is a selector selecting nothing, and this one is **the
guard and the assertion each being correct, just not on the same path**.
Test: **when a probe does not go red, first ask "does the test actually walk the
line I changed?"**, and only then suspect the test.

**Fixing only half of an index coupling fools people more easily than fixing
none.**
After table alignment moved from "by column index" to "by column name", the cell
content is **still built by position** (`cells[col]` paired with
`FILL_COLUMNS.map`) — insert a column in the middle and the alignment follows
while the content does not, and preventing exactly this is the reason this whole
group exists (`PositionsTable` decided alignment by index; after a column was
inserted the header was right-aligned and the cells left-aligned, and none of
jsdom / row-height measurement / VISUAL DIFF caught it).
The evaluator gave 100 and recorded it as a MEDIUM "maintainability
observation".
The fix is to make **each column carry its own head / align / cell**, so that
falling out of step is structurally impossible — stronger than adding another
test.
Test: **when you fix one "by index", find everything else in the same loop that
goes by index**; leaving one just moves the place where you step on it.

**A global string replace also rewrites the sentence that is talking about the
wrong value.**
I replaced every `+457.9%` in the mock and tasks with `+458.0%` (the former was
my arithmetic error), and so the sentence in the run record "**the `+457.9%` in
the mock is wrong too**, change both places to `+458.0%`" became "`+458.0%` is
wrong too, change both places to `+458.0%`" — **a self-contradictory sentence**,
while the diff looks completely normal. The same round had another incident:
backticks inside `python -c "..."` were expanded by bash, so one tasks.md edit
**took effect halfway**, leaving a duplicated record with its backticks eaten.
Neither turns any test red, and neither makes `openspec validate` complain.
Test: **before replacing a value, grep for sentences that are about that value
itself**; do all multi-line text edits through a heredoc, never inside
`python -c "..."`.

**An element that is on the mock but not in the spec has nothing guarding it.**
The `composition-trend` mock drew **16** month ticks, while the spec's C16
**describes only the vertical axis** — so the implementation had no horizontal
ticks, and four group evaluations, one VISUAL DIFF and 693 test cases **all
missed it**; it only surfaced when the owner asked "can the axes get time
ticks?".
The root cause is not in the implementation: I built to the spec, and the spec
left it out.
In the VISUAL DIFF step I measured tokens, geometry and the `<text>` count, and
**never compared "elements on the mock that are absent from the page"**.
Test: **VISUAL DIFF should begin with an element inventory comparison** (does
every kind of element on the mock exist on the page?) and only then measure
numbers; and **for everything drawn on the mock, ask at propose time "which spec
clause requires it?"**, and if there is no answer, add to the spec — do not
count on remembering during implementation.

**"Not inside some container" cannot be asserted with "not some kind of
element".**
For the horizontal ticks I wrote "the SVG contains no `<text>`" + "the ticks
exist" — but a `<span>` moved into the `<svg>` **is not `<text>` and still
exists**, so neither goes red. The evaluator confirmed it with a probe: moving
the whole block of ticks into the SVG, **14 tests all green**.
Changing it to `expect(tick.closest("svg")).toBeNull()` is what finally went
red. More embarrassing, I **computed `inSvg` in the browser and did not write it
into a test** — something verified by hand and not turned into an assertion is
the same as unverified.
Test: **"X is not in Y" means asserting the containment relationship itself**
(`closest` / `contains`), not substituting "X is not a Z type" for it — that
covers a different condition.

**The same bad probe comes in two kinds: one that did not change behavior, and
one that changed something jsdom cannot see.**
The first two probes for the horizontal-ticks group were both all green: one
replaced `x(i)/W` with `i/(n−1)` — **this chart has no inset, so the two
expressions are identical** and the probe changed nothing (the cause of the
trend page's misalignment bug was that the line has PAD and the ticks did not,
which does not exist here); the other added a `hidden` class to the ticks —
**jsdom does not run CSS**, and `querySelectorAll` finds them all the same.
This file has already recorded "when a probe does not go red, first prove it
really changed behavior"; this adds the second kind: **in jsdom, a probe that
changes only styling is always ineffective** — what has to change is **the
structure or the values**. Redone as "position off by one day" and "delete the
whole block", they went red precisely.

**An aggregate query throws away `note`, and that column often already records
the very thing you are about to assert "has no record".**
When I asked "how much new money went in this year", I aggregated by ticker ×
account × direction, and from that concluded that "`trades.action` is only
buy/sell, RSU vesting and cash buys are the same kind of row, and the schema
cannot tell them apart", and went on to derive a whole `kind` column + backfill
plan.
**That statement was wrong** — the `note` on those four EBAY vests had said
`RSU vest 1/4` … `4/4` all along; my `group by` just did not select it.
A single `select note from trades where note ilike '%rsu%'` would have shown it.
Test: **before saying "this schema cannot record X", grep the free-text columns
first** (`note` / `reason` / comment fields). The first step of aggregation is
to discard row-level information, and that is exactly where this kind of fact
lives.
Also noted here: the vest value computed from the share count and the vest-date
price matches the EBAY buy-side total to the cent — **that the row-level data
reconciles with the aggregate is the cheapest check there is that "I queried
the same rows"**.


**A bare identifier silently resolves to a global, and tsc considers that
perfectly legal.**
The props type of `Card` gained `alert`, and **the destructuring list was
never updated** — so the `{alert ? ... : null}` in the JSX resolved to
**`window.alert`**. A function is always truthy, so the alert box
**appeared on every card**; React renders a function as nothing, so it was
**always empty**. Both symptoms at once, and `tsc --noEmit` said not a word:
a global named `alert` exists, and the code is type-correct. What caught it
was a test case that **queries the element**
(`querySelector('[data-alert]')` expected to be null), not any way of asserting
on text.
Test: **when a prop gains a field, the type and the destructuring are two
places and both must change**; and for any variable that **shares a name with a
window property** — `alert` / `name` / `status` / `location` / `top` /
`event` and the like — forgetting to declare it raises no error, it just hands
you something else.

**The test command a contract names may not run the very SHALL it is supposed
to guard.**
The contract for group 1 said `pytest tests/test_trade_kind.py
tests/test_trades_router.py`,
yet the assertion for "the ledger response SHALL carry `kind`" lives in
`test_trades_ledger_router.py` — and that command **never runs it**. Revert
`TradeOut.kind` and the command the contract names **stays all green**.
I had noticed that Runtime needed changing, and did half of it (swapped the
filename of the model test) but never added the ledger one.
Test: **after writing a contract, ask of every SHALL: "which file in Runtime
holds the assertion that proves it"**, and **revert the implementation on the
spot and run it once** to confirm that command goes red. A gate that is never
verified to gate is just a line of text.

**In an equal-height grid, one sentence in one cell stretches the whole row —
and only a browser can see it.**
Six cards in a row, with `gap-px` letting the background show through as
hairlines, so they **must be equal in height**. Putting the residual alert in
the "this year" cell: at 1280 the whole row went **180 → 337px**, with the
other five cards sitting mostly empty; at 375 the card is 113px wide, the alert
box became **81 wide × 190 tall**, the text nearly vertical, and the row
**691px**. **Shortening the copy is not the lever** — cutting 56 characters to
37 only moved 1280 from 337 to 301. Tests cannot reach it (jsdom runs no
layout), and neither can the mock (the mock is drawn as a **single column**, so
it can never expose "one cell stretching six"). After moving it to a
full-width strip under the row: 231px.
Test: **whenever multi-line content is added to one cell of an equal-height
container, measure the whole row in a browser**; and **when the mock is drawn
as a single column, the equal-height constraint does not exist in it — that
whole class of defect is structurally invisible to a mock**.

**Narrowing a number that reaches the screen, in place, lets an unrelated data
gap contaminate it.**
Reconciliation requires four quantities to sit on the same set of lots, so I
narrowed `starting_value` to "the January 1 market value of the lots that take
part in reconciliation". **11 existing taxable test cases went red on the spot**,
all saying `starting_value == 0.0` — those fixtures have no `Price`. And they
are right: **what a lot was worth on January 1 has nothing to do with whether
anyone has fetched a quote today.**
The correct shape is **one set of fields for the display basis and another for
the reconciliation basis**, the latter never shown on screen. The reason this
design was rejected earlier was "two numbers answering one question" (this
repository has paid $17,100 for that) — **and that concern does not apply
here**: `starting_value` answers "what was it worth on January 1", while
`reconcile_start` answers "how much of January 1 is comparable today", which
are **two questions**.
Test: **before adding a layer of filtering, ask whether the number being
filtered will appear on screen**; if so, the filter gets its own field. And
**"two numbers, one question" is a prohibition; "two numbers, two questions"
is not** — telling them apart means looking at the question, not at how alike
the numbers look.

**A HIGH from review may point at an unreachable state, and the right response
is not to add a test case.**
The review said "for a lot with no acquisition basis, its sells have already
entered the inflow while realized P&L never enters reconciliation, so the
residual equals the sale proceeds" — **the code reading is correct**. But that
state cannot be reached: `annual_baselines_shares_positive` forbids a
zero-share baseline, so having a baseline implies having an acquisition basis;
and a lot with no baseline but with sells must have held shares at the start of
the year, so `BaselineMissing` rejects the whole answer first. I built the
fixture twice and was stopped by a different guard each time.
Adding a test case "verifying that it doesn't happen" at that point would be a
**test case that cannot fail**. The move is to **pin the two guards that make
it unreachable** (loosen either one and a test goes red), and to say in the
code that this line is defense, not the current source of protection.
Test: **when a HIGH arrives, first ask "how would this state be constructed"**;
if it can't be, find what is blocking it — whatever blocks it is where the
test belongs.

**One rule implemented twice, guarded in only one — this time two functions in
the same file.**
`reconcile()` uses `present()` to carefully guard against a field missing across
the service boundary (not `!== null`, not truthiness), while `AnnualGroup`, thirty
lines away, **reads directly** `annual.flow_cash` to build the hint row. In the
deploy window where the frontend is ahead of the backend, the card renders
**`现金 −$NaN，归属股 −$NaN → 净 −$NaN`** (cash −$NaN, vested stock −$NaN → net −$NaN),
and `tsc` is silent throughout (the type says `number`).
The fix is not to write the check a second time at the second site, but to
**export `present` and share it between both**.
Test: **before writing a second "is this field present" judgment, find the
first.**
Same family as several entries already recorded in this file, but closer — those
cross files and rounds, this one is **the same file**.

**Table header alignment decided by column index silently shifts when a column
is inserted, and none of the three kinds of check can reach this regression.**
The header of `PositionsTable` said `i >= 2 && i < heads.length - 1 ?
"text-right" : "text-left"`,
written in an era when index 2 was always "shares". After inserting the text
column "bucket" at index 2, **the header is right-aligned and the cells
left-aligned**, the only inconsistency in the whole table. jsdom runs no layout
so it can't see it, and measuring row height can't either (alignment doesn't
change height); the VISUAL DIFF step measured only row height — none of the
three caught it, an independent code review did.
Test: decide alignment by **column name** (a `RIGHT` set), and write a static
assertion that **compares header and cell alignment column by column**. The
test is cheap, and it is the only form that reaches this.
**Added 2026-08-27**: that static assertion was actually written this time, and
paid for itself at once — after moving "this year" to the fourth column, the
probe that moved only the header and not the cells went red because of it.
The same round also found a near relative that **it cannot reach**: the bucket
table's `colgroup` had only 8 `<col>` against 9 column headers. A missing
`<col>` **raises no error**; the browser just shifts every width one column
over starting from the gap. jsdom runs no layout, and VISUAL DIFF measured the
header positions (which look reasonable even when shifted), so
**the only form that reaches it is counting elements**: the number of
`colgroup col` == the number of `thead th`.

**"One rule, two implementations" also happens within a single change, and the
parity test may be exactly what exempts it.**
I applied "move this year to the front" only to the account table; the bucket
table still had it second from last — starting at 661px at 375, entirely
off-screen. And the two tables already had a parity test (the one saying
"asserting each against its own expected list lets the two tables quietly drift
apart"), which could not see it: its `shared` list holds only the six columns
that existed before the change, so **the one column newly added to both tables
this round is outside its coverage**.
Test: **when adding the same column to several tables, add it to the parity
comparison list** — otherwise the one test that compares the two is exempt from
exactly the one new thing.
(What found it was VISUAL DIFF measuring with real data, not any test case.)

**When an eval-log is missing a whole group, the test has to be "count", not "read".**
This file recorded earlier both "BLOCK recorded as PASS" and "a whole group
missing". This time both got past reading: the evaluator for group 2 reported
PASS 100/100 and claimed to have appended an entry, **and had not**. Reading
the log entry by entry cannot reveal it — no line is wrong, one line is
simply absent. What caught it was the pre-archive check **the number of
`N.E EVAL` == the number of `- group:` entries**: 4 gates, 5 records, and for
group 2 only one BLOCK-resolved entry I wrote by hand.
Test: **before archiving, count; do not read**; and when backfilling, mark it as
reconstructed after the fact, so it doesn't look as if it were written
automatically.

**The pixels in a mock are a prediction, and measurement will overturn it —
and the direction of the error can be stated in advance.**
The mock set `white-space:nowrap` on the whole table, while the real table's
account names carry `truncate`, so the mock made every column wider than it
really is: table width 933 against 700 for the real one, account column 144
against 119, and "this year" was cut off at the 373 boundary in the mock
while fully visible at 231–308 in the real table. The requirements document had
written "**fixing the column order from the mock's pixels is wrong**" and left
the exact position to VISUAL DIFF — that step rescued a wrong reordering.
Test: **use the mock to decide "who comes before whom", not "at which pixel"**;
for every pixel conclusion, write down that it is a prediction awaiting
verification, and go back and amend the mock after VISUAL DIFF.
Also noted in passing: **numbers measured after moving cells in an
already-rendered table don't count** — table auto-layout does not recompute
column widths for the new content, so what you measure is an intermediate state
(I measured 251–348 that way; after editing the file and re-measuring it was
294–393).

**When an assertion reads the whole row, a neighbor satisfies it on behalf of
the cell under test.**
"An empty bucket has no market value and no share" was written as
`row.textContent` containing `—` — **the market value cell satisfied it all by
itself**, so the share cell rendered `0.0%` and stayed green. And `0.0%` is a
**claim** (this bucket is 0% of the portfolio) when the truth is that it has no
share to speak of; the cause was that the share recomputation loop runs over
every row, and `(b.value ?? 0)` turned `null` into 0.
The test case name said "no market value and no share", **promising two things
while the assertion cannot tell them apart**.
Test: **check as many cells as the test case claims to check** — assert cell by
cell with `[data-col='...']`, not by reading `row.textContent` and looking for a
marker.
Same family as the entry already recorded here, "the assertion covers half the
condition", but a different mechanism: that one is the **condition** taking only
one branch, this one is the **query scope** being wider than the intent, wide
enough to count a neighbor's correct answer toward its own pass condition.
(The same round had a similarly loose assertion in another file; it had no bug
but was tightened along with this one — the probe confirmed that after
tightening, "a missing field falls back to 0" goes red at
`expected '$0.00' to be '—'`, and before tightening it did not.)

**Tailwind keeps only the theme variables "whose names it can scan", and names
assembled at runtime cannot be scanned.**
Bucket colors were written as `` `var(--color-cat${rank + 1})` `` — the
scanner sees a template literal, not a candidate class name. Measured in a real
build: `--color-cat1` **is emitted** (because `text-cat1` appears elsewhere),
while `cat2`–`cat7` are **all tree-shaken away**, so bands 2–7 of the bucket tab
and segments 2–7 of the ring **have been transparent ever since
`composition-trend` shipped**, and nobody noticed.
**Three gates all fail to reach it at once**: the dev build does not shake
variables (always fine locally), jsdom does not load stylesheets (render tests
always fine), and the variables **do exist** in `globals.css` (reading the source
shows nothing wrong either). The account dimension was always fine because
`accountRing` returns hex values from tokens — **two color paths on the same
page, and only the one assembling `var()` was broken**.
Test: **take colors from the token module as real values, and never assemble a
variable name at runtime**; the guard can only be a static assertion (the
source must not contain `var(--color-…${`), and **the assertion must strip
comments first** — the comment explaining the prohibition is bound to contain
the very pattern it prohibits.
Also noted: `--color-rest` is emitted even though no class name mentions it, so
"kept only if a class name uses it" is not the complete rule; I therefore
deleted an assertion built on that premise — a mechanism I am unsure of does not
deserve to be a guard.

**A `mv` restore of a probe leaves a `.pyc` newer than the source, so you read
the restored source but run the probe's bytecode.**
`mv` preserves the source file's mtime, and the `.bak` was written **before the
probe was applied** — after the restore the source's mtime is actually older
than the copy in `__pycache__`, and Python considers the cache fresh.
The symptom is deeply misleading: the code printed by `sed` is entirely
correct, yet the tests go red according to the probe's behavior; checking the
source line by line, rewriting fixtures, suspecting cross-file leakage — all in
the wrong direction.
Test: **compare the mtime of the `.pyc` against the source file**
(`os.path.getmtime`), and after every restore either `os.utime(src, (now, now))`
or just delete `__pycache__`.
Also noted: **residue a subagent leaves after probing can hide inside a
comment** — this round an evaluator left `const TEST_URL = '/composition';`
in the middle of a block comment, and `tsc`, `lint`, 774 tests **and the guard
that counts URL sites** all let it through (the guard strips comments before
counting). Whatever source a subagent has touched, `git diff` it yourself.

**When a check that cannot fail reports failure, suspect the executor first.**
I ran `custom_verification_checks` through Python's `subprocess`, and all five
**reported FAIL** — while two of them end in `|| true` and **cannot be
nonzero**. The real cause was that `bash` inside Python resolved to the WSL one
(`execvpe(/bin/bash) failed: No such file or directory`), so the command never
ran and the exit code was the launch failure's 1. Run directly in Git Bash, all
five exit 0.
Test, a mirror of the one already recorded: **when a test that cannot fail
passes you learn nothing**, and **when a check that cannot fail fails, what
failed is something else**.

**jsdom preserves illegal table nesting, so a hydration defect passed through
two gates: the unit tests and the e2e assertions.**
The narrow-screen table nested a `<tbody>` inside a `<tbody>` — a table may
have several sibling tbody elements, but a tbody cannot contain another. The
browser rebuilds the DOM by the rules, so the tree rendered on the server and
the tree parsed on the client disagree, and React **tears it down and rebuilds
it on every load** (`Hydration failed`).
**802 unit tests all green** (jsdom writes and keeps it as is, without
correcting), and **e2e 28/28 passed** too (its assertions never look at
hydration) — the only trace was one line in the dev server log, and only because
e2e happened to echo the WebServer's output.
Test: **e2e all green does not mean no hydration errors; actively
`grep "Hydration failed"` the e2e log**; and a render assertion can be written
(`document.querySelectorAll("tbody tbody")` is 0) — **it can reach it precisely
because jsdom does not correct the markup**, which is also exactly why it slipped
through in the first place.

**"Does not scroll horizontally" must be measured on the document; measured on
the element it gives the opposite conclusion.**
For the narrow-screen table, `scrollWidth > clientWidth` is **false** — the
table itself really does not scroll — while
`document.documentElement.scrollWidth` is **433** against a `clientWidth` of
**390**: **it is the whole page that scrolls**. The cause is that the group-name
cell in the table carries `whitespace-nowrap`, and a real account name
(`Spouse Roth IRA (Fidelity)`) plus three numeric columns does not fit in 390, which
widens the parent container —
**an element that widens its parent does not itself overflow.**
Test: always measure `document.documentElement` for this kind of requirement,
and also list the elements whose `getBoundingClientRect().right > clientWidth`,
which names the culprit directly.

**Compacting away the entries that can't be computed and then taking by index
shifts every later day by one.**
`chain()` does `continue` on a segment it cannot compute and **produces no
entry**, while the caller takes `points[index]` by date index. Measured: 4
drawable days produce only 3 points, and `points[2]` is actually the
cumulative through day 4. And the `drawable = min(each length)` step
**masks the unequal lengths without correcting the misalignment** — it cuts off
the tail, which looks like alignment.
The trigger is two adjacent drawable days that each have priced positions but
whose **intersection is empty**; in production it has most likely never been hit.
It surfaced when a per-point field was added (the amount is produced per day, the
return is taken per entry, and once the two misalign they display different days'
numbers side by side).
Test: **whenever "a sequence of entries" is paired with "a sequence of dates" by
index, first ask "could these two sequences differ in length"**; if they can,
have the producer **fill in a `None` placeholder** rather than skip, and let the
caller decide which to drop. Truncation is never alignment.

**`str.replace` does not anchor to a line, so a probe can hit a branch you
thought you didn't hit.**
I wrote `"            skipped += 1\n            points.append(None)"` (12
spaces) to modify the `r is None` branch, and it actually matched the
`not values` branch — where `skipped += 1` is indented 16 spaces, and the
12-space pattern matches **from its 5th character on**. Result: the target test
case stayed green, an unrelated one went red, and I nearly concluded from that
that "the probe is ineffective".
Test, same family as the entry already recorded, "when a probe doesn't go red,
first ask whether the tests even walk the line I changed", but this one is a
step earlier: **first confirm that the line you changed is the one you think it
is** — include a line of **unique** code in the pattern (here, the
`segment_return(...)` line), and do not rely on indentation alone.

**A bash heredoc eats one layer of backslashes, and the failure takes two
shapes: one an error, one a silent mismatch.**
`/\\/g` inside `cat <<'EOF'` lands as `/\/g` (`Unterminated string`, visible);
whereas `"[\\\\w...]"` lands as `"[\w...]"` — and in a JS **string** `\w` is just
`w`, so that guard's regex matched **0 sites**, and `toHaveLength(1)` went red
looking like "the implementation isn't written".
**The dangerous one is the second**: a guard asserting "does not exist" becomes
always true because of it.
Test: **code containing backslashes does not go through a heredoc** — use the
Edit tool, or write an equivalent form with no backslash
(`path.split(sep).join("/")` rather than `replace(/\\/g, "/")`). After writing,
`grep` the line that actually landed.

**A guard's comment can be wider than its regex, and both read as correct.**
The "the snapping rule lives in one place" guard matched only `<=`, so a second
implementation written as `wanted >= days[i]` **slipped through** — while the
commit message said it "lands on the operands, not on one spelling". After
adding `>=`, 5 false positives appeared at once (`dayChange >= 0` and the like:
comparing a **number** to `0`), so the test had to tighten to **both sides must
be date-shaped**.
Test: **after writing a guard, treat its comment as a proposition to be proved
and ask, word by word, whether the regex supports it** — "operands" requires
checking both sides, "however it is written" requires checking both directions
of the operator.
Also noted: count **per file**, not per match, or two matching lines inside one
implementation will go red inexplicably.

**Two numbers being "equal" may just mean the fixture divides evenly.**
Polyline coordinates were written with `toFixed(1)` and the marker with the raw
float, and the test case "marker shares coordinates with the polyline" had
**three points spanning 644 that landed exactly on integers**, so equal under
any rounding. With 43 points, the browser measured `335.3` against
`335.3333…`. Visually 0.03px is no difference, but that test case **would go
red on real data**. I changed both to share one `drawnX()` that rounds to the
same number of digits (identical by construction, not by convention), and
changed the fixture to 4 points (644/3 does not divide evenly) — re-probed to
confirm it now really does go red.
Test: **when asserting two numbers are equal, first ask "is there an input that
makes them unequal"**; if you can't answer, switch to a fixture whose arithmetic
doesn't divide evenly. Same family as the entry already recorded, "two rules
happen to give the same answer on the sample data", but that one is a **logical**
coincidence and this is an **arithmetic** one.

**In the Browser pane, `location.href = "/x?a=b"` wipes out the query.**
Measured: after the assignment `location.search` is empty and the page renders
as if with no parameters — so "the readout didn't appear" looks like the feature
wasn't built, when in fact the parameter never arrived. Use the navigate tool
with the full URL.
(Putting Basic Auth credentials in the URL works, as already recorded; this is a
separate matter.)
Same family as the two pane pitfalls already recorded (no frames composited so
the replacement must be completed by hand; two trees after hot reload):
**what you measure in the pane — first confirm it is the state you think you are
measuring**.

**A contrast number says "rendered differently", not "tellable apart at a
glance" — those are two propositions.**
The three levels of the stop-loss level originally used `●`/`○` plus three
grey levels, on the basis of measurement: live against a white background 20.01,
planned 4.76, 4.20 apart, plus weight 600 against 400. The numbers looked
sufficient, and VISUAL DIFF passed — I measured geometry, measured horizontal
overflow, compared the element inventory, and **never verified "can a person
recognize it"**, which is the entire reason that column exists.
After shipping, the owner could not tell live from planned on the real page: the
glyph carrying it is only **9px**. After changing to **text** (`挂 23` / `计 26.9`,
i.e. "placed 23" / "planned 26.9") no legend is needed, it is independent of
font size, and it does not depend on color.
Test: **for any requirement that "two states must be distinguishable", different
`data-*` attributes, different classes, and sufficient contrast only prove they
render differently.** Either put the difference into the **text**, or have
someone who has not seen the implementation say which is which — the former is
much cheaper.
Same family as the entry already recorded, "assert only what it is not", but more
subtle: that one is an assertion too weak, this one is **an assertion of a
different proposition**, and one that is true.

**An `assert` failing in a script wastes the whole file's edit, while you
think you did half.**
When a Python script batch-edits source with the `write` on the last line, an
`assert old in s` that misses somewhere in the middle raises — **none of the
earlier successful replacements reach disk**. The symptom is a runtime
`WORD is not defined`: I thought "the first site was changed and the second
wasn't", when in fact neither was changed, and only a later separate use of the
Edit tool took effect.
Test: **when editing several sites, write after each one, or on failure state
explicitly that "nothing was written"**; on seeing the symptom "only half was
changed", first confirm whether **none** was changed.

**When a probe changes behavior and not one test goes red, there is a third
possibility: the line it changed is not the line the test pins.**
This file recorded two earlier ("the probe did not change behavior" and "it
changed something jsdom cannot see"). This is the third: changing the union
criterion from `group in a` to `a[group] > 0` **did change behavior**, and all
stayed green — because the only relevant test case pins the `in` **at row
construction**, not the one **at filtering**; they are different lines. The input
that tells them apart is "a group that is 0 on both days", and I had none.
Test: **when a probe doesn't go red, ask "which assertion would read the line I
changed"** — if you can't answer, you are missing an input; the probe is not
ineffective.

**That an assertion's expected value comes from an external file does not mean
the assertion can fail — look at who computed the side being compared.**
The `--expected-shares` of `rebuild_rh_dca_from_csv.py` is taken from the
September statement, a file the script itself never reads, which by the criterion
already recorded in this repository ("the expected value must not come from a
number the script computed") looks entirely legitimate. But I **solved the
opening shares out of it**: `opening = target − 窗口净额 − 窗口后净额` (that is,
target minus the net within the window minus the net after the window), so the
end state equals target by construction, and `abs(shares − target) > EPS` is
**always false**. The four dividend anchors fail along with it — any error is
absorbed into the opening shares.
Two probes confirmed it: changing the expected value by 0.001 **passes**; feeding
only the June CSV and **dropping 30 trades**, the opening shares are computed as
an absurd value and it **still passes**, with all four anchors reporting
`+0.000000`.
The fix is to take the opening shares from a **third file** (the January
statement), so the three files pin each other.
Test: **don't ask "where does this number come from"; ask "are the two sides
compared derived from the same number"** — one end from outside and the other
derived from it, and the assertion is still always true.
Same family as the entry already recorded, "a spec can require a check that is
always true", but that one is the spec being wrong; this one is **the
implementation turning a real assertion into an always-true one**, while the
spec, the command line and the docstring all read fine.
Also noted: the anchors at the time only flagged and did not reject — **a check
that only prints and does not abort is worth nothing in a batch script**.

**When comparing two sets of rows across an ORM and a CSV, `float` against
`Decimal` makes the "number of differences" equal to everything.**
SQLModel returns `float`, the CSV is parsed as `Decimal`, and
`Decimal("0.398495") == 0.398495` is **False**. So `set(removing) ^ set(inserting)`
reported **128 differ** (64+64) when the database already matched character for
character, which reads as "the whole window changed".
After `quantize`-ing both sides to the number of digits the broker publishes, it
is 0.
To check that it can go red, pick a perturbation that **does not change the
total**: swap the share quantities of one ticker on two dates — the total, the
anchors and the end state all still pass, and only it reports 4 differ.
Test: **before comparing two sets of records, confirm the two sides have the same
numeric type**; and **an indicator that always says "everything changed" is as
useless as one that always says "nothing changed"** — probe both directions.

**`grep '^KEY='` does not match the first line after a BOM, and the empty
value silently falls back to another database.**
`.env.prod` begins with a UTF-8 BOM and `DATABASE_URL` happens to be the first
line, so
`DATABASE_URL="$(grep -m1 '^DATABASE_URL=' .env.prod | cut -d= -f2-)"` produces an
**empty string**, and the script, treating it as "unset", fell back to `.env` and
connected to the **local docker**.
(The Python side was always right, because it uses `encoding="utf-8-sig"`.)
What caught it was the row count the script prints at the start: the local and
production counts differed.
This is exactly the test given by the entry already recorded here, "a dry-run
connected to the wrong database looks identical to one connected to the right
one", and it was the first time it really paid off — what is worth recording is
that **it works**, not merely that it exists.

**`auto_adjust=False` does not stop stock splits — the data source's
historical prices are always on a post-split basis.**
This file recorded earlier "`auto_adjust` defaults to True, and the adjustment
silently rewrites history retroactively; it must be passed False explicitly".
`fetch_closes_on` had always passed False, and yet the year-start close for IPST
still came back **31.20** when it was really **1.56** — the 1:20 reverse split on
2026-04-23 multiplied the whole history by 20; `auto_adjust` governs
**dividend** adjustment, while split adjustment is applied unconditionally in
`Close`.
The block we held was sold on 04-14, **before the split**, so this price would
attach a year-start market value twenty times too large to a position worth
almost nothing, conjuring a loss of about three thousand dollars out of nothing.
The test that caught it is very cheap: **take a price printed on a statement for
some day and compare it with the same data source for the same day** — the other
six tickers came out at a ratio of exactly **1.000**, and IPST at **20.000**.
**The control group is the key**: without those six 1.000s, a 20x could be read
as "this micro-cap fell 96% in a month", which is entirely plausible given the
trajectory in which it then traded at $0.48.
Test: **whenever a historical price from a data source is used as a baseline,
first check it against a same-period price in a human-readable file**; and to
detect splits, query `yf.Ticker(t).splits` — do not expect `auto_adjust` to look
after it.
(Of every ticker with a baseline in the whole database, only IPST was hit and all
the others were unaffected — that scope was also checked, not assumed.)

**"Shares derived from the ledger" equals "today's shares" when there is no
ledger, and the two look identical.**
`seed_annual_baselines` determines year-start shares with
`shares_held_at(as_of, current_shares, trades)`. The RH account has no trade rows
at all, so **every lot's "held on January 1" became "held today"**: BKNG (bought
in May), VT and VTI (April) each claimed a year-start position that never
existed, together tens of thousands of dollars, and POET reported half the real
share count.
**It never raises an error, because "didn't move all year" produces exactly the
same row** — the database still holds 3 `derived_close` baselines with zero
ledger rows (Spouse Roth IRA's MCHI / SCHW / TQQQ), and there is no way to tell whether
they are real.
More insidious is that **the two defects cancel each other**: the fictitious
year-start market value and the equally missing buy ledger rows are nearly equal,
so the net effect is only a couple of hundred dollars, and the overview always
looked fine.
**If the ledger rows were added without deleting the baselines, that money would
be counted both as "held at the start of the year" and as "invested this year"**,
and the total would collapse on the spot by tens of thousands of dollars.
Test: **for any implementation that "derives from X", ask "what does it degrade
into when X is empty"** — if the degraded result is a plausible-looking number,
the derivation has no ability to prove itself.

**Putting "refuse when no price can be fetched" before "skip when it already
exists" lets an unrelated row block the whole round.**
The seeder's price-fetch list already excluded lots that have a baseline
(`lot.id not in existing`), but the check did not, so it demanded a price that
was **never fetched**: `ARKG | Chase` could not get a close and blocked the
seeding of all the newly created lots as a whole round, with an error pointing
at ARKG that read as if ARKG were the problem.
Test: **the fetch list and the check list must be the same set** — writing the
filter condition once in each place is the entry already recorded here, "one
rule, two implementations", except that this time both are correct and merely
inconsistent.
The test added is a pair: the regression (a lot with a baseline needs no price)
**plus** the control (a lot without one is still refused); without the control,
an implementation that skips the price check for all lots would pass too.
The probe confirmed it: putting the order back reddens only the newly added
test, while the control stays green.

**The broker CSV's `Price` column is a rounded average over several fills, and
`Amount` is the real one.**
For `MAGC`, quantity × `Price` is short of `Amount` by **0.30**, and for `AREC`
it is over by **1.04** — **both directions occur**, so it is not fees, it is
`Price` having been rounded. The DCA batch had a single fill per day with an
amount of exactly $250, so the two differ in the 5th decimal place, which is why
this had not shown up before.
Always use `Amount / Quantity`: whether Amount is net or gross, it is the cash
that actually moved, and realized P&L needs exactly that number.
Two more noted in the same place: a negative `Amount` is written `($250.00)`,
which `Decimal()` choking on directly raises `InvalidOperation`; and **the same
ticker can have several fills on the same day** (VTI on 04-17, a fractional fill
and a whole-share fill), so using `(ticker, date, side)` as the dedup key
silently drops one — either put the quantity into the key, or, as done here,
**keep everything within a file and compare multisets across files**.

**The evaluator subagent can hand back before the reviewer it dispatched has
finished, leaving that gate with no conclusion.**
`position-order-status` group 1, first run: the evaluator dispatched a reviewer
and handed back, **with no verdict and no eval-log entry written**. The reviewer
it dispatched then reported **1 HIGH + 2 MEDIUM + 1 LOW**, all reproduced and
fixed (`31296d2`), and only after that did the rerun PASS.
The danger is that **it looks like a step completed** — the gate task can be
ticked and the process moves on, while that gate actually judged nothing. Same
family as the entry already recorded here, "the eval-log is written by the party
being evaluated, so a BLOCK gets recorded as PASS", but a different mechanism:
that one is **written wrongly**, this one is **not written at all**, and a
missing line is harder to notice than a wrong one (reading the log entry by entry
cannot find it).
Test: **an evaluator that hands back must carry a `STATUS:`**; without one it
hasn't finished judging, so dispatch it again, and do not take the report of the
reviewer it dispatched as the verdict — that is evidence, not a conclusion.
Before archiving, still **count** as in the entry already recorded: the number of
`- group:` entries in `eval-log` must equal the number of `N.E EVAL` (this round
3 gates / 5 records, two of them written by hand after the fact for the failed
run).

**Half of that was falsified the same day: "must carry a `STATUS:`" is not
enough, because it will carry a status that is not a verdict.**
Group 2's evaluator on `trend-period-holdings` handed back **`STATUS:
NOT_COMPLETE`** — the test was satisfied and the gate still had no conclusion.
Tighten the test to **it must be one of `PASS` / `RETRY` / `BLOCK`**, and put
that sentence into the prompt at dispatch time ("anything else at the start
counts as not finished, and the whole gate is re-run"). What actually fixes the
root cause is **forbidding it to dispatch background subagents at all**:
require it to **run the review itself, inline**, and then it has nothing it can
hand back early. Re-dispatched, it produced a verdict on the spot.
A more uncomfortable note alongside: the abandoned reviewer **came back late**
and reported two zero-coverage findings **it had confirmed with its own probes**,
which the re-dispatched gate (PASS 94) **did not find** — delete
`trade_date >= since` or `as_of_date == since` and all 7 cases were green at the
time.
**A gate returning PASS is not evidence of coverage**, the same family as the
recorded "an evaluator returning PASS does not mean that diff is free of HIGH",
but sharper: what caught the problem was exactly the work that gate **threw
away** itself.

**When you add a query that only runs under some condition, the existing
statement-count guards may not reach it at all.**
`trend` has two statement-count guards (does not grow with the window length /
does not grow with the number of lots), both asserting precisely
`QUERIES_PER_SERIES == 3`. The new baseline query **only runs when some position
is unpriced for the whole window**, and those two fixtures **give every position
a price** — `excluded` is empty, the new query never executed once, and so they
**passed unchanged** after the code was added. That pass is not evidence.
Only measurement showed the count is **conditional**: 0 excluded → 3, one → 4,
twelve → **4**.
So the constant should not change; **another one should be added**
(`QUERIES_PER_SERIES_WITH_EXCLUDED = 4`) along with two cases covering the new
path. The plan had said "change QUERIES_PER_SERIES to the measured value
(expected 4)" — the expectation was wrong, and **writing down the measurement
rather than the expectation** was settled in the task itself.
Test: **when the query you are adding is conditional, first ask "do the existing
count guards' fixtures satisfy that condition?"**; if they do not, you have
added a query nobody is watching.

**A probe's prediction can be wrong about "the code assigns, it does not
accumulate", and that makes the probe fail silently.**
Writing a case for "a prior year's baseline must not be counted", both I and an
independent reviewer predicted "the two rows are summed and the carried-in value
doubles". **Both wrong**: the implementation is
`baseline_value[row.lot_id] = ...`, an **assignment**, so extra rows merely
overwrite one another; and `annual_baselines` has a unique index on `(lot_id,
as_of_date)` with the query returning rows in **ascending** date order, so the
window's own row **wins last** — deleting the date filter left **everything
green**.
Only a baseline row dated **after** the window (`2027-01-01`) actually reddens
it, and that happens to be the real situation too (at the annual rollover the
next year's baselines get seeded while this year's series is still being read).
Test: **when a probe does not redden, suspect the prediction first** (already
recorded); this adds one specific way to get it wrong — **first establish
whether that code accumulates or overwrites**, and **when several rows come back,
which one wins is decided by the index order**.

**Smart App Control blocks the `.venv/Scripts/*.exe` trampolines, not the venv's
python.**
`uv run uvicorn ...` reports `Failed to spawn: uvicorn / An Application Control
policy has blocked this file (os error 4551)` while, **at the very same moment**,
`uv run pytest` runs all 602 cases fine. The difference is that
`backend/.venv/Scripts/python.exe` is the signed 3.12 installed by winget, while
`uvicorn.exe` in the same directory is an **unsigned trampoline** generated by
uv.
The way around it is cheap: **`uv run python -m uvicorn ...`** — go through the
signed interpreter and import it as a module, never touching that exe.
Same family as the two SAC entries already recorded, except those were about
"the whole interpreter is blocked" and this one is **the interpreter being fine
while the console script is blocked**, so "`pytest` runs" misleads you into
thinking SAC is not acting up today.
