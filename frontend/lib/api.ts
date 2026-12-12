const BACKEND_URL = process.env.BACKEND_URL ?? "http://localhost:8000";
const FETCH_TIMEOUT_MS = 15_000;

async function fetchWithTimeout(url: string, init?: RequestInit): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
  // Race against the abort signal explicitly rather than trusting the fetch
  // implementation to reject on abort: some fetch implementations (and test
  // doubles that ignore the signal) never settle, which would otherwise hang
  // forever instead of surfacing the timeout.
  const timeoutRejection = new Promise<never>((_, reject) => {
    controller.signal.addEventListener("abort", () => {
      reject(new Error(`timeout fetching ${url} after ${FETCH_TIMEOUT_MS}ms`));
    });
  });
  try {
    return await Promise.race([fetch(url, { ...init, signal: controller.signal }), timeoutRejection]);
  } catch (err) {
    if (err instanceof Error && err.name === "AbortError") {
      throw new Error(`timeout fetching ${url} after ${FETCH_TIMEOUT_MS}ms`);
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

// Trimmed because these tokens are pasted into a deployment platform's env-var
// field by hand, and a copied terminal line often carries a trailing newline.
// Untrimmed, that newline reaches the backend as part of the bearer token and
// comes back as an indistinguishable 401.
function authHeader(): string {
  const token = process.env.SERVICE_TOKEN?.trim();
  if (!token) {
    throw new Error(
      "SERVICE_TOKEN is not set — the backend will reject every request. " +
        "Set it in the deployment environment and redeploy without the build cache.",
    );
  }
  return `Bearer ${token}`;
}

// The backend distinguishes "missing bearer token" from "invalid token" from
// "token missing sub claim", all as 401. Throwing the status alone discards the
// one piece of information that says which.
async function describeFailure(resp: Response): Promise<string> {
  let body = "";
  try {
    body = (await resp.text()).slice(0, 200);
  } catch {
    // A body we cannot read is not worth failing over — the status still helps.
  }
  return body ? `${resp.status} ${body}` : `${resp.status}`;
}

/** Whether a level is really placed, only intended, or unstated. */
export type OrderState = "live" | "planned" | "unknown";

export interface Position {
  ticker: string;
  account: string;
  current_shares: number;
  avg_cost: number | null;
  cost_basis: number;
  market_value: number | null;
  unrealized_pnl: number | null;
  unrealized_pnl_pct: number | null;
  status: string;
  // The per-share price behind market_value, and how stale it is. The
  // backend reports the age and refuses to judge it -- no freshness
  // threshold exists server-side, so the console owns that decision.
  price: number | null;
  price_as_of: string | null;
  price_age_days: number | null;
  /**
   * Which of the seven buckets this ticker is filed under, or null when
   * nobody has filed it. null, never a string: the bucket view sums the
   * seven and lists the rest separately, and a value like "other" would
   * quietly become an eighth bucket.
   */
  bucket: string | null;
  // The owner's own plan. null means unset, which is NOT the same as 0:
  // a stop of 0 is a real instruction.
  stop: number | null;
  target1: number | null;
  target2: number | null;
  /** Whether each level above is actually resting at the broker.
   *
   * Per level: a one-cancels-other pair commonly rests its upper leg at
   * `target2` while `target1` is only a plan, and "will this one execute
   * by itself" is a question about one level, not about the row.
   *
   * `unknown` is not `planned`. One says nobody has told us; the other
   * says a decision was made.
   *
   * OPTIONAL, and that is the honest type rather than a convenience. The
   * two services deploy separately, so on every release the front end
   * runs against the previous backend for a while and these keys are
   * simply ABSENT -- not null. Declaring them required would make the
   * type assert something false for that window, and `undefined !== null`
   * is true, which is how a page here once rendered "比 undefined" with
   * tsc saying nothing. */
  stop_order?: OrderState | null;
  target1_order?: OrderState | null;
  target2_order?: OrderState | null;
  /** When this lot's order information was gathered. Beside the states
   *  for the same reason `price_as_of` sits beside `price`: an order
   *  placed months ago may have filled or lapsed without anyone saying
   *  so, and the figure alone cannot admit that. */
  order_as_of?: string | null;
  // The lot's day-0 baseline, not its first purchase date. Null for most
  // lots -- nothing on the write path fills it in.
  opening_date: string | null;
  // The same ticker's close on the previous trading day, and what the day
  // moved. null and 0 are different claims: null means there is no
  // comparable prior day (the lot was opened after it), 0 means there is one
  // and the price held. Rendering null as 0 puts a position that cannot be
  // compared into the totals as a flat one.
  //
  // The percentage is against that day's market value, not cost.
  prev_price: number | null;
  /** The day `prev_price` came from. Paired with it: both set or both null,
   *  so a row can never caption a comparison it did not make. */
  prev_price_as_of: string | null;
  day_change: number | null;
  day_change_pct: number | null;
}

/** The console's positions.
 *
 * `status: "all"` opts into closed lots as well. Only the trades page wants
 * that, and only because it needs a bucket for every ticker in the ledger:
 * a ticker sold to zero keeps its trades but loses its active lot, so the
 * default request cannot see it and its rows would be reported as unfiled.
 * Everything else keeps the default — sending it always would quietly
 * change what the positions page shows.
 */
export async function fetchPositions(
  opts: { status?: "all" } = {},
): Promise<Position[]> {
  const query = opts.status ? `?status=${opts.status}` : "";
  const resp = await fetchWithTimeout(`${BACKEND_URL}/api/positions${query}`, {
    headers: { Authorization: authHeader() },
  });
  if (!resp.ok) throw new Error(`fetchPositions failed: ${await describeFailure(resp)}`);
  return resp.json();
}

export interface PortfolioSummary {
  total_market_value: number;
  total_cost_basis: number;
  total_unrealized_pnl: number;
  // Positions excluded from the totals because they have no quote. Nonzero
  // means the totals UNDERSTATE the portfolio -- it does not mean those
  // positions are worth zero. The overview has to say so rather than
  // present a partial total as a whole one.
  positions_missing_price: number;
  // The day's move, and WHICH two trading days produced it. Every one of
  // these is null/0 rather than a figure when the price table holds fewer
  // than two trading days -- there is nothing to compare against, and a zero
  // would read as a flat market.
  //
  // positions_up + positions_down may be LESS than positions_with_day_data:
  // a position that did not move has data while counting toward neither
  // side. Both numbers are needed to explain the gap.
  //
  // day_as_of / day_prev_as_of are carried because this summary and
  // /api/positions are separate requests. A refresh landing between them
  // would otherwise leave the stamp and the table disagreeing with nothing
  // on screen to show it.
  day_change: number | null;
  day_change_pct: number | null;
  positions_with_day_data: number;
  positions_up: number;
  positions_down: number;
  day_as_of: string | null;
  day_prev_as_of: string | null;
}

export async function fetchPortfolioSummary(): Promise<PortfolioSummary> {
  const resp = await fetchWithTimeout(`${BACKEND_URL}/api/portfolio/summary`, {
    headers: { Authorization: authHeader() },
  });
  if (!resp.ok) {
    throw new Error(`fetchPortfolioSummary failed: ${await describeFailure(resp)}`);
  }
  return resp.json();
}

export interface AnnualPerformance {
  realized: number;
  unrealized: number;
  total: number;
  // Given INSTEAD of a rate of return. With no cash account a buy cannot be
  // told apart from a redeployed sale, so net contributions are unknowable
  // and every computable denominator is wrong in a way that reads as right.
  starting_value: number;
  sales_without_basis: number;
  // The other half of the identity, over EVERY lot. These are displayed.
  // NOT "contributions" -- see starting_value above for why that figure is
  // unknowable. cash and vested sum to net and carry opposite signs, which
  // is why the card states them side by side rather than as a subset.
  flow_cash: number;
  flow_vested: number;
  flow_net: number;
  // The reconciliation, over a NARROWER set, and never rendered:
  //   end value - reconcile_start - reconcile_flow == reconcile_ledger
  // Separate from the figures above because what a lot was worth on January
  // 1 does not depend on whether anybody fetched a quote today, while the
  // identity needs every term over one consistent set of lots.
  reconcile_start: number;
  reconcile_flow: number;
  reconcile_ledger: number;
  // Holdings still holding shares with no price. Compared against
  // summary.positions_missing_price: the two are computed by different code
  // and a disagreement means the residual describes the SETS, not the sums.
  reconcile_excluded: number;
  taxable_realized: number;
  // In the taxable total, on a year-start mark rather than an acquisition
  // cost. Not tax figures.
  taxable_non_acquisition_basis: number;
  // NOT in the taxable total, and invisible unless stated.
  taxable_sales_without_basis: number;
  // How many taxable sales the total is actually made of. Zero here means
  // there were none, which $0.00 alone cannot say.
  taxable_sales_counted: number;

  // --- the same year, cut two ways ---
  //
  // A regrouping of the figures above, not a second computation. Each cut
  // sums back to `total`, and the totals row on the accounts page is where
  // that guard lands on screen.
  //
  // Read through `present()` (app/overview/reconcile.ts), never a null
  // check: the two halves of this app deploy separately, so the failure in
  // that window is a MISSING KEY, and `undefined !== null` is true.
  by_account: AnnualGroup[];
  by_bucket: AnnualGroup[];
}

/** This year for one account or one bucket, keyed by NAME.
 *
 * `taxable_realized` is meaningful on the account cut and always 0 on the
 * bucket cut -- tax status belongs to the ACCOUNT, and a bucket spans
 * several, so a per-bucket tax figure would cover a different set of lots
 * from the figure beside it.
 */
export interface AnnualGroup {
  name: string;
  total: number;
  taxable_realized: number;
}

/** Returns an Error rather than throwing.
 *
 * /annual refuses (409) when a lot held at the start of the year has no
 * baseline. Throwing would send the whole overview to error.tsx, taking
 * down market value, cost and unrealised — three cards that have nothing to
 * do with the year-start mark. The caller renders the annual group as
 * unavailable and leaves the rest alone.
 */
export async function fetchAnnualPerformance(): Promise<AnnualPerformance | Error> {
  try {
    const resp = await fetchWithTimeout(`${BACKEND_URL}/api/portfolio/annual`, {
      headers: { Authorization: authHeader() },
    });
    if (!resp.ok) {
      return new Error(`fetchAnnualPerformance failed: ${await describeFailure(resp)}`);
    }
    return await resp.json();
  } catch (err) {
    return err instanceof Error ? err : new Error(String(err));
  }
}

export interface Trade {
  id: string;
  ticker: string;
  account: string;
  action: string;
  shares: number;
  price: number;
  fees: number;
  trade_date: string;
  note: string | null;
  created_at: string;
  // Both are magnitudes, not signed cash flows: a buy and a sell of the
  // same size carry the same sign, and `action` says which way the money
  // went. Summing net_amount does not give a net cash position.
  gross_amount: number;
  net_amount: number;
  /** Per-share acquisition cost recorded at the moment of this sale.
   *  Null on buys, and on sells recorded before the backend captured it. */
  cost_basis_per_share: number | null;
  /** (price x shares - fees) - (cost_basis_per_share x shares), computed
   *  server-side. Null in exactly the cases above -- never 0, because
   *  "no cost record" and "broke even" are different facts. */
  realized_pnl: number | null;
}

export interface Account {
  id: string;
  name: string;
  /** `tax_free` / `taxable` / `tax_deferred`. Fixed at creation and not
   *  editable afterwards; the only field GET /api/accounts supplies that
   *  the positions endpoint cannot. */
  tax_type: string;
  created_at: string;
  /** Open positions in this account. Zero is a real answer -- list_accounts
   *  uses an outer join so a freshly created account does not vanish. */
  position_count: number;
}

export interface TrendPoint {
  day: string;
  portfolio: number;
  /** Cumulative return per benchmark, in percent.
   *
   * A record rather than named fields, so rendering iterates over what is
   * actually here. Named fields let a caller draw the first and quietly
   * forget the second. */
  benchmarks: Record<string, number>;
  /** Comparable days were dropped immediately before this one.
   *
   * Sent by the server rather than inferred here: trading days are not
   * contiguous calendar days, so a gap in the dates is a weekend as often
   * as it is a dropped day. */
  break_before: boolean;
  /** That day's priced market value, following the slice.
   *
   * NOT the same population as `portfolio`. The return divides by the
   * comparable basket -- what was priced at both ends of the segment --
   * and this is everything priced that day. `outside_segment` is the only
   * place the difference is visible. */
  value: number;
  /** The move since the previous drawn point, in percent, or null when
   *  there was no measurable segment: the first point, or the first one
   *  after a break. Null, never 0 -- a flat segment asserts the portfolio
   *  did not move and an unmeasurable one supports no such claim. */
  segment: number | null;
  /** Holdings priced that day but outside the segment's basket, or null
   *  when there is no segment for them to be outside of. */
  outside_segment: number | null;
}

export interface Trend {
  start: string | null;
  end: string | null;
  points: TrendPoint[];
  portfolio_return: number;
  benchmark_returns: Record<string, number>;
  /** The portfolio's lead over each benchmark, in percentage points. */
  excess_pp: Record<string, number>;
  /** Benchmarks that carried at least one price in the window, in display
   *  order. Every entry here is drawable. */
  benchmarks: string[];
  /** Benchmarks that carried none. Listed rather than flagged: the page
   *  has to name them. */
  unavailable_benchmarks: string[];
  excluded_positions: number;
  excluded_value: number;
  skipped_days: number;
  /** Days a basket existed but a benchmark had no price, per benchmark.
   *
   * Not a breakdown of `skipped_days`: that also counts days lost to an
   * empty basket, and a day missing both benchmarks is charged to each
   * here. The two are reported separately for that reason. */
  missing_benchmark_days: Record<string, number>;
}

export async function fetchTrend(slice?: string): Promise<Trend> {
  const url = new URL("/api/trend", BACKEND_URL);
  // Only when set. `?slice=` empty would parse to the whole portfolio
  // anyway, but two URLs meaning one page is how caches and bug reports
  // start disagreeing.
  if (slice) url.searchParams.set("slice", slice);

  const resp = await fetchWithTimeout(url.toString(), {
    headers: { Authorization: authHeader() },
  });
  if (!resp.ok) throw new Error(`fetchTrend failed: ${await describeFailure(resp)}`);
  return resp.json();
}

export async function fetchAccounts(): Promise<Account[]> {
  const resp = await fetchWithTimeout(`${BACKEND_URL}/api/accounts`, {
    headers: { Authorization: authHeader() },
  });
  if (!resp.ok) throw new Error(`fetchAccounts failed: ${await describeFailure(resp)}`);
  return resp.json();
}

export async function fetchTrades(
  filters: {
    ticker?: string;
    account?: string;
    action?: string;
    from?: string;
    to?: string;
  } = {},
): Promise<Trade[]> {
  const url = new URL("/api/trades", BACKEND_URL);
  // Only set what was supplied. Sending `account=` (empty) would filter to
  // an account literally named "", which matches nothing -- an empty result
  // that looks exactly like "this position has no trades".
  if (filters.ticker) url.searchParams.set("ticker", filters.ticker);
  if (filters.account) url.searchParams.set("account", filters.account);
  if (filters.action) url.searchParams.set("action", filters.action);
  if (filters.from) url.searchParams.set("from", filters.from);
  if (filters.to) url.searchParams.set("to", filters.to);

  const resp = await fetchWithTimeout(url.toString(), {
    headers: { Authorization: authHeader() },
  });
  if (!resp.ok) throw new Error(`fetchTrades failed: ${await describeFailure(resp)}`);
  return resp.json();
}

export interface TickerPoint {
  day: string;
  price: number;
  /** A WEEKDAY with no price sits immediately before this one. Stated by
   *  the server: trading days are not contiguous calendar days, so the
   *  client cannot tell a dropped day from a weekend. */
  break_before: boolean;
}

export interface TickerFill {
  day: string;
  account: string;
  action: "buy" | "sell";
  shares: number;
  price: number;
  /** Fractional trading-day index -- not an integer for fills dated on a
   *  weekend, which are placed between the days around them rather than
   *  snapped onto one of them. */
  at: number;
}

export interface TickerLotBasis {
  account: string;
  /** What the positions page shows. */
  acquisition: number | null;
  /** Where the cost line ends up: the YEAR-TO-DATE basis, starting from a
   *  year-start market mark. A different quantity from `acquisition`, and
   *  on production NVDA they differ by five times. */
  annual_basis: number | null;
  /** Each already positioned on the trading-day axis by the server. The
   *  client must not look the date up: a step dated on a non-trading day
   *  is not in `points`, and a failed lookup puts it at the left edge. */
  steps: { day: string; at: number; value: number }[];
  /** `no_baseline` or `ledger_gap`, or null when the line is drawable. */
  unavailable: string | null;
}

export interface TickerHistory {
  ticker: string;
  points: TickerPoint[];
  fills: TickerFill[];
  lots: TickerLotBasis[];
  /** No stored price at all -- a different state from having no fills, and
   *  one calling for the opposite action. */
  no_prices: boolean;
}

export async function fetchTickerHistory(ticker: string): Promise<TickerHistory> {
  const resp = await fetchWithTimeout(
    `${BACKEND_URL}/api/ticker/${encodeURIComponent(ticker)}`,
    { headers: { Authorization: authHeader() } },
  );
  if (!resp.ok) {
    throw new Error(`fetchTickerHistory failed: ${await describeFailure(resp)}`);
  }
  return resp.json();
}

export interface CompositionPoint {
  day: string;
  /** ABSOLUTE market value per group. A group absent that day is absent
   *  from this map, not present with 0 -- a zero layer claims the group is
   *  worth nothing, which differs from "cannot be priced". */
  groups: Record<string, number>;
}

export interface CompositionOut {
  points: CompositionPoint[];
  /** Every group in the window, ordered by the LAST day's value
   *  descending, fixed for the whole window. A stack whose layers reorder
   *  day by day cannot be read. */
  groups: string[];
  /** Holdings with no price anywhere in the window. They contribute 0 to
   *  every layer, so skipping them and counting them as zero draw the same
   *  chart -- this count is the only place the difference shows. */
  never_priced: number;
  never_priced_cost: number;
}

export async function fetchComposition(dim: string): Promise<CompositionOut> {
  const resp = await fetchWithTimeout(
    `${BACKEND_URL}/api/composition?dim=${encodeURIComponent(dim)}`,
    { headers: { Authorization: authHeader() } },
  );
  if (!resp.ok) {
    throw new Error(`fetchComposition failed: ${await describeFailure(resp)}`);
  }
  return resp.json();
}
