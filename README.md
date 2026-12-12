# stock-positions

Personal portfolio tracking app — positions, transactions, daily snapshots.
Exposes both a REST API (Next.js frontend) and an MCP endpoint (for external
skill/agent integrations). See [CLAUDE.md](CLAUDE.md) for architecture
discipline and tech stack.

> **Disclaimer**: the market and analysis data in this repository **is not
> investment advice** of any kind, and is not guaranteed to be accurate, timely
> or complete. It connects to no broker; every trade record is entered by hand.

## Stack

```
browser → Next.js 16.2 (App Router) → FastAPI (Python 3.12) → Supabase hosted Postgres
```

The browser does not talk to the backend directly, and does not talk to the
database at all. See the architecture discipline in [CLAUDE.md](CLAUDE.md).

| Layer | Technology |
|---|---|
| frontend/ | Next.js 16.2 App Router + React 19 + TypeScript + Tailwind 4 |
| backend/ | FastAPI + Python 3.12 + SQLModel |
| DB | Supabase hosted Postgres |
| Tests | pytest + httpx TestClient / vitest + React Testing Library |
| Deploy | Vercel (frontend) + Render (FastAPI) + Supabase cloud |

## The interface

A read-only console, seven views:

| Route | |
|---|---|
| `/` | Overview — a top line naming the two days being compared and the largest move of the day, **six cards each naming its own basis**, and below that **two columns**: a single card on the left (account / bucket tabs + ring + one merged list), and on the right the alerts grouped by guard severity |
| `/accounts` | Accounts — a **ten-column table** (including `tax_type`, **this year**, and **realized, for tax**), accounts holding nothing included, a totals row, and a detail panel listing that account's positions; **a 280px ring below the table** (200px at 375), and **a 196px ring inside the detail panel splitting that one account by ticker** |
| `/buckets` | Buckets — **the same table as the accounts page** (including the **this year** column), grouped by "what is this money betting on"; uncategorised gets its own row, which **appears whenever it has P&L for the year, even with nothing left in it**; each row links through to the positions page filtered to that bucket; two rings of the same shape, where **the bottom one uses the seven-bucket denominator and uncategorised has no arc** |
| `/positions` | Positions — a ten-column table (including bucket and today's change), four filters (account / bucket / search / stop-and-target, combined with AND), and a totals row that follows the filters; **the level column spells out whether an order is really resting at the broker (`挂 23`, "resting at 23") or merely planned (`计 26.9`, "planned at 26.9"), parenthesised when unknown; when a resting stop has been breached, one extra row at the foot of the table discloses it on its own and names the quote date** |
| `/trades` | Trades — an eight-column ledger; direction / account / date range / symbol search are served server-side, **bucket and year are applied in the frontend**; paging 50 / 100 / 200 |
| `/trend` | Trend — **time-weighted return** against **two benchmarks, SPY and QQQ**: three curves starting from 0% (the benchmarks distinguished by **line style**) + five figures across the top (portfolio / SPY / QQQ / **excess vs SPY** / **excess vs QQQ**) + the real trading days at each end of the window + month ticks; switchable across all / one account / one bucket. A `day` can **select a single day**: every drawable point is a **transparent hit area**, and selecting one draws a vertical line and three hollow points, with the date / cumulative / segment / that day's amount / each benchmark's cumulative written out below. When the segment cannot be computed it says `—` and explains why, and **never `0.0%`** — that would be the claim "it did not move", when the truth is that this segment cannot be computed. **That day's amount and the segment return are not the same population** — the former is every priced position on that day, while the latter's denominator is the **comparable basket** (those quoted at both ends), and the page says how many positions fall outside the basket; the two measures agree on almost every day, and that sentence is their only observation point. Selecting a non-trading day **snaps to the last point no later than it** and says so |
| `/composition` | Composition — **where the money moved**: a stacked area chart, with **bucket / account** tabs × **share / absolute** axes, the layer order fixed for the whole window by market value on the last day, month ticks reused from the trend page. Missing quotes are **carried forward** (only between a position's first and last known quote) — **the opposite of the trend page's whole-day exclusion**, and that disagreement is written on the page. A `day` can **select a day inside the window**, and the chart then **draws two rings side by side** below it (the selected day on the left, the **most recent day with quotes** on the right; the default being "start of year vs latest") plus **one union table** — each row giving both sides' amount and share, and the **`Δpt`** (the difference in share). Where a group exists on only one of the days, the other side and `Δpt` both say `—`, **never `$0.00` / `0.0%`** (that would claim "it was worth zero", when the truth is it was not in the portfolio that day). **There is no absolute-amount difference**: a per-group change in amount mixes the market with buying and selling, and this page's whole premise is "layer height is market value, decoupled from gains and losses". Ring area does not encode amount (both days' rings are the same size), so the total goes in the ring's centre and the day is marked on the stacked chart; selecting a day with no quotes **snaps to the last trading day no later than it** and says which day was actually rendered. A layer's population is **"held on that day", not "still held now"**, so a position cleared out during the year appears on the days before it was sold |
| `/ticker/<TICKER>` | Single symbol — a close-price curve + **my fills in each account** (buys above, sells below, coloured by account) + one **stepped cost line per account**; the header **names both bases separately** (acquisition cost / start-of-year mark), **each carrying its own percentage below it**, and the current price states which day's close it is; below the chart a **fill-by-fill table** (date / account / direction / shares / price / amount, oldest to newest, the colour dot matching the triangle on the chart); reached from the position detail panel, and it carries the current filters back |

**In that left-hand card on the overview, the legend and the per-account bars are
one list.**
They answer the same question about the same money, and the design source listed
the same accounts twice within one card (six accounts meaning twelve rows).
Merged, one row carries everything: dot / name / amount / share / progress bar /
unrealized P&L % / position count. **Share and P&L % are two different
numbers** — the first against the priced market value of all accounts, the second
against that account's own cost — and conflating them under one name is the
costliest class of error in this repository.

**One row of the accounts table carries four P&L columns against four bases, and
each column names its own under the column header.**

| Column | Measured against |
|---|---|
| Today | Yesterday's close |
| Unrealized | Cost |
| **This year** | **Start-of-year price** |
| **Realized, for tax** | **Acquisition cost** (taxable accounts only) |

The first two are self-describing — the word "today" says which day it compares
against.
**"This year" is not self-describing**: it names a **time window**, not a basis.
A reader will assume it shares the basis of "unrealized" next to it, and in
production those two bases differ by **$17,100** on EBAY.
So the basis goes in the **column header**, not a footnote under the table — the
further the carrier sits from the number, the less it holds.

**The tax column on a tax-free account is `—`, not `$0.00`.** The first says
"this question does not apply", the second says "realized zero for tax this
year", and a taxable account really can make the second statement.

**The two "this year" columns do not cover the same set of positions as market
value / cost / unrealized, and the foot of the table says so.**
The market-value columns look only at current positions; the annual P&L includes
lots **cleared out during the year** (a double-digit number of them in
production). So on a single row, "unrealized" and "this year" **cannot be
reconciled against each other** — and two adjacent columns are a natural
invitation to subtract.

**Per-account and per-bucket "this year" each sum to the overview card.**
That is the only guard these two columns have: it simultaneously pins down that
no lot was dropped, none was counted twice, and that the grouping key covers the
whole set. This is why the uncategorised row on the buckets page has to exist —
in production every unbucketed lot has been cleared out, so under the old
"only show it if it holds something" condition that row did not render at all,
its P&L would have vanished silently, and the totals failing to add up is the
only place that would have said so.

**The share shown under the bucket tab uses the ring's denominator (all
accounts), not the denominator of that column on the buckets page (the seven
buckets).**
The two give different percentages for the same bucket, and both are right: the
ring asks "how much of the portfolio is this", the buckets column asks "how much
of the categorised money is this". So each place states its own denominator.

**On days with no alerts the left column takes the full width.** The alerts panel
does not render at all when there is nothing to report (an empty panel reads as
broken, not as good news), and that is the normal case in production — keeping
two columns always would leave four hundred-odd pixels of blank. Going full-width
changes only the width; the ring's size does not move.

**An account whose every position is unpriced still gets a row**, but with no dot
and a share of `—` rather than `0%` — it has no arc on the ring to point at, and
zero is a number you can act on where "nobody ever priced it" is not.

**None of the four rings on the accounts and buckets pages draws a legend — the
table is the legend.**
The legend in the design source repeated three columns of the table directly
above it word for word: the same things listed twice on one screen, and the two
copies then obliged to agree forever. The cost is that **colour becomes the only
correspondence between a row and an arc**, which turns two things that were
merely good habits into preconditions: colour is assigned **by account name /
bucket slug / ticker, never by row index** (the table sorts by name and the ring
by market value, and in production `Roth IRA` is the ring's 2nd arc and the
table's 6th row), and **no two arcs in one ring may share a colour** — past seven
groups it takes the six largest plus one neutral grey "other N", and the rows
folded into it are still listed individually, carrying that segment's grey dot
(they have an arc, they just share one).
**A row with no arc gets no dot**: fully unpriced accounts, accounts holding
nothing, and the buckets page's uncategorised row. Giving them a dot points at
something that does not exist.

**The denominator of the lower ring on the buckets page is the seven buckets,
matching the "share" column on that page, and therefore differs from the bucket
ring on the overview.**
Uncategorised is not one of the seven buckets and has no arc on this ring — the
same measure under which it has no share in the table.
That is the third denominator on this one page (one for the table column, one for
the bottom ring, one for the detail ring), so all three state their own, and the
sentence on the buckets page **names the overview explicitly**, because that is
the one a reader cannot derive from this page.

**The trend page draws return, not market value — adding to a position is not
counted as a gain.**
In production, 134 trades across eight months landed on 73 trading days, so a
market-value curve would be lifted by new money about every other day, and that
is not performance. So cash is placed **outside** the portfolio boundary: every
buy is an inflow, every sell an outflow.
This is also why it **needs neither a cash account nor any record of deposits and
withdrawals** — whether the money for a buy came from savings or from selling
something else only matters to a money-weighted measure.
It does **not** answer "how much did my money make": that is a different measure,
and not comparable to an index.

**The trend page has three disclosures, each appearing only when it applies.**
Unpriced positions are excluded segment by segment, and **excluding them produces
exactly the same curve as counting them as 0** — the count is the only
observation point this fact has. The curve is **price return, excluding
dividends**, and JEPI / SCHD in the portfolio distribute more than either
benchmark, so that disclosure **states the direction** (actual performance is
better than shown): writing only "excludes dividends" leaves the reader unable to
work out the sign, and the sign is the whole point of it.
Selecting a bucket adds one more sentence: buckets apply retroactively by their
**current** classification, so reclassifying rewrites the historical curve.
Account slices do not have this problem.

**After the two benchmarks, there is no bare "excess" anywhere in the interface.**
The two excess figures sit side by side and can carry opposite signs, so an
"excess" with no subject is certain to be misread.
Benchmarks are distinguished by **line style**, not colour — a categorical colour
in this console means "a position".
When a benchmark has no quotes for an entire window it is **dropped** and the
chart still draws (one fewer reference line, not a blank page), and the trading
days that were not drawn **name which benchmark was missing**; that count and the
total are **two different measures, deliberately not additive** (a day missing
both benchmarks is counted once for each), so the copy states them separately.
The horizontal axis is evenly spaced **by trading day**, so **distance does not
represent elapsed time** — skipped days occupy the same width as adjacent ones.

**The trades page's six filters split across two layers, and that is not legacy
baggage: it follows from how buckets are stored.**
Direction / account / date range / symbol search are filtered in the backend;
**bucket and year are applied in the frontend** — buckets are stored against the
**ticker** (the same ticker in two accounts is the same bucket), while a trade
row carries only a lot, so the backend has no ability to filter by bucket.
The order is therefore **backend filter → bucket → slice, with the slice last**:
move it earlier and the rows per page start varying with the bucket condition,
distorting page numbers and totals together.

Year is **not a new URL key**; it writes the existing `from` / `to`, and its
selected state is inferred back from the range — a range that is not a whole year
highlights no year at all. Two keys expressing one thing would force an answer to
"who wins when `year=2025` meets `from=2026-03-01`", and any answer is wrong at
some entry point.

**Paging slices in the page while the endpoint still returns everything**, so that
unbounded query is left exactly as it was. The condition for revisiting it is
written in the spec rather than left to be discovered: **past 2000 ledger rows or
a 500KB response**, filtering and paging move to the backend together. A number
is written down because an unbounded query gets slower gradually, and nothing
will raise an alarm.

**Accounts and buckets are two ways of slicing the same positions, so they are
the same table**: group name / positions / market value / share / cost / today /
unrealized, in that order in both. Only what cannot be shared differs — accounts
have a tax type, buckets have a link through to the positions page.
The totals rows on the two pages should match figure for figure; they go through
the same `accountMoney`.

**The two "share" columns have different denominators, so each table says which
in its header stamp**: the buckets page divides by the priced market value of the
seven buckets (uncategorised is not in the denominator), the accounts page by the
priced market value of all accounts.
One name over two different measures is the costliest class of error in this
repository — every number looks reasonable on its own.
A group's **cost** sums only the **quoted** positions: pairing partial market
value against complete cost reports a paper loss nobody is actually carrying.

The overview's six cards **each name their own basis**. An earlier version used
four groups, with the group heading carrying the basis; once the overview was
compressed into one row the group headings went away, and **the labels did not —
the carrier moved from the group to the card**:

| Card | Basis |
|---|---|
| Today's P&L | Against the previous trading day's close (the stamp names the two days actually compared) |
| Market value / cost / unrealized P&L | Against cost, since purchase |
| This year | Against the start-of-year price |
| Realized, taxable | Against acquisition cost · taxable only |

**Annual and taxable are two cards, never merged.** In production those two
figures were equal on every single position until `EBAY` got its broker
acquisition cost and they came apart by $17,100 — and before that, nothing could
have distinguished a figure computed on the wrong basis. Merging them would put a
number from one measure under the other measure's heading.

The overview also has two **distribution rings** (account / bucket, toggled with
`?dist=bucket`, on keys distinct from the ones used to select an account or
bucket). Every row of the ring and of the legend is a link. **Its denominator is
the priced market value of all accounts** — not the same as that column's
denominator on the buckets page (the seven buckets), so both places state their
own: uncategorised has a share on the overview's ring and none in the buckets
column, which is not a contradiction but two answers to two questions.

One position can produce opposite signs under these bases: bought at 20, marked
at 100 at the start of the year, sold at 80 gives +60 a share against cost and
−20 against the start-of-year price — both correct, answering different
questions.
**The label is not typography. It is the only thing on this page that says which
question a number is answering.**

**The stamp on the day's-P&L card is not decoration.** It names the two trading
days actually compared — and "which two days" is decided by the latest row in the
price table and **the row before it**, never derived from the calendar: no trading
calendar is maintained, no check is made for whether the market is open today, and
across a weekend the previous trading day is naturally Friday.
Nothing refreshes prices automatically, so what shows on a Monday morning is
often Friday's close against Thursday's — and **that number looks exactly like
live data**, the stamp being the only thing that tells them apart.
When `D` is older than `STALE_AFTER_DAYS` the stamp changes colour and states the
number of days, while **the value still displays**; when there is no comparable
previous trading day it shows `—` rather than `$0.00`, the latter being the
assertion "flat today".

**The "needs attention" section groups by guard severity first and sorts by the
day's move only within a group.** The reason the section exists is that a guard
fired, not the size of the move: a flat list sorted by absolute change would sink
"breached its stop but barely moved today" to the bottom, and that is precisely
the row that most needs to be seen.

**The annual card gives no percentage.** The app has no cash account, a buy
cannot be told from the redeployment of a previous sale's proceeds, and net
contributions are therefore unknowable; both computable denominators are wrong, so
it gives the start-of-year total market value instead and leaves you to take the
ratio yourself.

**The tax card supplies inputs, not a tax conclusion** — it is "proceeds minus
the cost on record", and says nothing about holding periods, wash sales, annual
deduction limits or other income. Sales with no acquisition cost on record are
excluded, and their count appears in the disclosure line. Where a position held
since the start of the year is missing its start-of-year basis, the annual and tax
groups show "cannot be computed yet" rather than 0 — the three cards above are
unaffected.

Clicking any row expands the detail panel (trades, price axis, baseline date),
with the selection in the URL: `/positions?ticker=NVDA&account=Roth+IRA` —
refreshable and shareable. Filters use `acct` / `q` / `guard` and do not interfere
with the selection.

**Amount** on the trades page is shares filled × the price of that fill, not
current value — current value lives only in the market-value column of the
positions page. An invalid date typed into the URL by hand is ignored, with a note
in the filter bar, and does not turn the whole page into an error screen.

The last column, **realized**, has three clearly distinct states: an amount when
there is a cost basis (green for gains, red for losses), `$0.00` when it came out
exactly flat, and `—` for buy rows and for anything with no cost on record. From
here on, every sale carries a cost basis.

Imported historical trades were originally **all** in the third state.
`realized-pnl-backfill` filled in fifteen of them (fourteen by replaying this
repository's own ledger forward, one taken from the broker figure in
`positions.md`), with the provenance recorded in `trades.cost_basis_source`. The
rest are still `—`: six have no acquisition record in the database at all, and one
lot's ledger is missing a buy (replaying it goes negative). **`—` always means
"no cost on record", never "came out flat".**

**The interface is read-only.** Opening a position, changing a stop or target and
recording a trade all happen through MCP in a Claude session — the sidebar says so
on the interface itself, so nobody goes hunting for an input box on the page.

> **Behaviour change (`realized-pnl`)**: a sale on a position with **no cost on
> record** is now **rejected** (400). Some lots in the database were written
> directly by `migrate_from_markdown.py` and have no acquisition record.
> The consequence of not rejecting is not an error but a **silent fabrication**:
> cost recorded as 0 → realized equals the entire proceeds → one enormous green
> gain on the interface.
> The way out: retry once with `cost_basis_per_share` (acquisition cost per
> share). The trade is recorded, **and that position's unrealized P&L also goes
> from an absurd number to the right one.** The error message gives the parameter
> name verbatim.

> **BREAKING (`console-shell`)**: `/trades/new`, the page for recording a trade by
> hand, **has been deleted**. It was the frontend's only write path and conflicted
> directly with a read-only console. The capability itself is not lost —
> `record_trade` survives intact over MCP. In the same round the home page `/` also
> moved from the positions page to the overview.

The sidebar timestamp changes colour once quotes are more than 4 days stale. Four
rather than three, because Friday's close is already 3 days old on a normal Monday
and 4 on the Tuesday after a Monday holiday, and the US market has about six such
holidays a year; and because nothing refreshes prices automatically, staleness is
the normal state rather than a fault, and an indicator that cries wolf soon stops
being read.

## Running locally

Prerequisites: Node 20.19+, Python 3.12, uv, Supabase CLI.

```bash
npm run dev
```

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

### Bootstrapping an empty database

With all four tables empty, **account creation goes through MCP, not the
interface** — the console is read-only for now. In a Claude session wired to this
project's MCP endpoint, call in order:

1. `create_account` — for example `{"name": "Chase", "tax_type": "taxable"}`
   (`tax_type` accepts only `tax_free` / `tax_deferred` / `taxable`, and cannot be
   changed after creation)
2. `record_trade` — record a buy under that account
3. `refresh_prices` — fetch prices and write them
4. `get_positions` — you should see the position you just recorded, **with a
   market value**

None of this requires connecting to the database and writing SQL. `get_accounts`
is there to confirm an account name before recording a trade, so you do not hit a
400 with a name that does not exist.

> **Step 3 cannot be skipped.** Prices come from the `prices` table and the read
> path never fetches live — until `refresh_prices` has run successfully,
> `get_positions` returns `market_value` as `null`.
> That is expected behaviour, not a fault: fetching live would mean one network
> call per position with no timeout protection (a single slow ticker through
> yfinance blocks for about 30 seconds in the worst case).
>
> **Nothing currently calls `refresh_prices` automatically** — the scheduling side
> (rwh-overlay) is not wired up yet, so for now you have to trigger it by hand or
> prices will not update.
> The `price_as_of` / `price_age_days` fields returned by `get_positions` are
> there to tell you how old the prices are.

MCP currently exposes ten tools: `get_positions` / `get_position` /
`set_position_targets` / `record_trade` / `get_trades` / `get_portfolio_summary` /
`create_account` / `get_accounts` / `record_prices` / `refresh_prices`. `/health`
is not one of them.

The difference between `record_prices` and `refresh_prices`: the first accepts
prices you have already fetched elsewhere
(`{"prices": [{ticker, price, as_of_date}, ...]}`), the second has this deployment
go and fetch them itself.

`set_position_targets` sets stops and targets: `{"ticker": "NVDA", "stop": 95}`.
**Each level can also carry its own order state** (`stop_order` /
`target1_order` / `target2_order`, valued `live` / `planned` / `unknown`) along
with `order_as_of`.
Three states rather than a boolean: levels imported from markdown carry no order
information at all, and recording them as "planned" asserts something nobody ever
said. It is carried per level, because one OCO order rests on the stop and
`target2` together.
**Change a price without mentioning the order state and that level is set to
`unknown`** — an order resting at the old price does not follow the number you
edited.
**Send only the fields you want to change** — anything omitted keeps its value,
and an explicit `null` is what clears one.
When the same ticker is held in several accounts, name one with `account`, or it
answers 400 and lists the candidates.
A misspelled field name answers 422; it never succeeds silently.

`get_trades` reads the trade ledger, newest first. Four optional filters combine
freely: `ticker` / `account` / `from` / `to` (the date range is **closed at both
ends**).
When the same ticker is held in several accounts it returns all of them — this is
filtering, not addressing.
Each row carries `gross_amount` (excluding fees) and `net_amount` (fees added on a
buy, subtracted on a sell). Both are **unsigned magnitudes**, the direction is
carried by `action`, and adding them together does not give a net cash flow.

> **Ordering limitation**: several trades on the same day are ordered by
> `created_at`, which is **insertion time**, not execution time. `record_trade`
> places no constraint on `trade_date`, so a historical trade entered after the
> fact sorts as though it happened today. The order is stable across calls, but it
> is not a record of the sequence in which trades were filled. `created_at` comes
> back in the response precisely so you can check this yourself.

## Tests

```bash
(cd backend && uv run pytest)
(cd backend && uv run pytest ../scripts/tests)   # scripts/ is not a separate uv project; it shares backend's environment
(cd frontend && npm run test)
(cd frontend && npm run lint)                    # react-hooks/* are errors here, not warnings
(cd frontend && npx tsc --noEmit)
(cd frontend && npm run e2e)                     # needs the backend running; it starts the frontend server itself
```

**What `npm run e2e` covers is the half that jsdom structurally cannot reach.**
jsdom does not lay anything out, so every requirement phrased in pixels (ring
size, whether it shrinks on a narrow screen, whether the whole page overflows
horizontally) is entirely invisible to the unit tests — measured with a probe:
removing the account ring's narrow-screen shrink left **all 559 unit tests
green**, and only e2e went red. The division of labour is deliberate: arithmetic
(denominators, folding, nine groups) stays in the unit tests' fixtures, and
**e2e asserts not one monetary amount**, only the invariants that are independent
of the data — every dot matching the colour of its own arc, rows without an arc
having no dot, the arcs summing to a whole ring, and the share printed in the
table equalling the share the arc draws.
A separate group of cases tests **both directions** of that Basic Auth gate: no
credentials 401, wrong password 401, **right password 200** — a fail-closed gate
looks identical from outside whether it is configured correctly or not configured
at all, and only that last case can tell the two apart.
