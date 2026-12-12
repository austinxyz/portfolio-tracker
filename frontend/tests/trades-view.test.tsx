/**
 * The trades view.
 *
 * Two things here are easy to get wrong in a way that looks right.
 *
 * The row order belongs to the backend (`trade_date desc, created_at
 * desc`); a frontend sort would agree with it today and diverge later,
 * and there is no ordering criterion the console knows that the query
 * does not. So the table is asserted to render exactly what it is handed,
 * including an order no sort would produce.
 *
 * A malformed date must drop the *filter*, not the page. The backend
 * answers 400 for one, and a 400 inside a Server Component sends the whole
 * page to error.tsx over a typo in the URL. The assertions are therefore
 * written on the arguments handed to fetchTrades — "it was called without
 * that key" — never on "it was not called", because the page still has to
 * render its data.
 */

import { describe, it, expect, afterEach, vi } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import { TradesTable } from "@/app/trades/TradesTable";
import { TradeFilters } from "@/app/trades/TradeFilters";
import { readTradeQuery, tradeRequest, type TradeQuery } from "@/app/trades/query";
import { loadTrades } from "@/app/trades/data";
import type { Trade } from "@/lib/api";

afterEach(cleanup);

function trade(over: Partial<Trade> = {}): Trade {
  return {
    id: "t1",
    ticker: "NVDA",
    account: "Roth IRA",
    action: "buy",
    shares: 20,
    price: 452.3,
    fees: 0,
    trade_date: "2024-09-05",
    note: null,
    created_at: "2024-09-05T10:00:00",
    gross_amount: 9046,
    net_amount: 9046,
    cost_basis_per_share: null,
    realized_pnl: null,
    ...over,
  };
}

/** A TradeQuery as `readTradeQuery` would hand it over.
 *
 * `page` and `per` are required on the type because the reader always fills
 * them -- the first page at the smallest size is a real answer, not an
 * absence. Hand-written literals here would otherwise drift from what the
 * page actually passes.
 */
function q(over: Partial<TradeQuery> = {}): TradeQuery {
  return { page: 1, per: 50, ...over };
}

describe("交易表", () => {
  it("renders the eight columns verbatim, in order", () => {
    render(<TradesTable trades={[trade()]} />);

    const heads = [...document.querySelectorAll("th")].map((th) => th.textContent);
    // 成交额, not 金额. The positions page next door shows 市值 -- what a
    // holding is worth now -- and a bare 金额 in a ledger sits close
    // enough to that to be read as the same kind of number. This column
    // is shares x the price of THAT trade, a historical fact that does
    // not move when the quote does.
    // Was seven. The assertion is rewritten rather than deleted: it was
    // true when written, the realised column made it stale, and the order
    // is part of the design source that nothing else would notice moving.
    expect(heads).toEqual([
      "日期", "方向", "代码", "账户", "股数", "价格", "成交额", "已实现",
    ]);
  });

  it("right-aligns the last three columns and no others", () => {
    render(<TradesTable trades={[trade()]} />);

    const heads = [...document.querySelectorAll("th")];
    expect(heads.slice(0, 4).every((th) => th.className.includes("text-left"))).toBe(true);
    expect(heads.slice(4).every((th) => th.className.includes("text-right"))).toBe(true);
    expect(heads).toHaveLength(8);
  });

  it("colours BUY and SELL differently", () => {
    render(
      <TradesTable
        trades={[
          trade({ id: "b", action: "buy" }),
          trade({ id: "s", action: "sell" }),
        ]}
      />,
    );

    const pills = [...document.querySelectorAll("[data-action-pill]")];
    expect(pills.map((p) => p.textContent)).toEqual(["BUY", "SELL"]);
    // Same shape, different palette. A single colour would make the one
    // column that says which way the money went carry no signal at all.
    expect(pills[0].className).not.toBe(pills[1].className);
    expect(pills[0].className).toContain("#dcfce7");
    expect(pills[1].className).toContain("#fee2e2");
  });

  it("renders the amount as a magnitude, without a direction sign", () => {
    // gross_amount and net_amount are magnitudes on both sides: a buy and
    // a sell of the same size carry the same sign, and `action` is what
    // says which way the money went. Signing the column here would invite
    // summing it into a net cash figure that the data does not support.
    render(<TradesTable trades={[trade({ action: "sell", net_amount: 3060 })]} />);
    expect(document.querySelector('[data-col="amount"]')!.textContent).toBe("$3,060.00");
  });

  it("spells out which direction the money went, per row", () => {
    // The magnitude is the same either way, so the cell alone cannot say
    // whether it was paid or received. The pill two columns over does,
    // but only if you connect them.
    render(<TradesTable trades={[trade({ action: "buy", net_amount: 9046 })]} />);
    expect(document.querySelector('[data-col="amount"]')!.getAttribute("title")).toBe(
      "买入付出，含手续费。按成交价计，不随现价变动。",
    );

    cleanup();

    render(<TradesTable trades={[trade({ action: "sell", net_amount: 3060 })]} />);
    expect(document.querySelector('[data-col="amount"]')!.getAttribute("title")).toBe(
      "卖出收到，已扣手续费。按成交价计，不随现价变动。",
    );
  });

  it("says so when there are no trades at all", () => {
    render(<TradesTable trades={[]} />);
    expect(screen.getByText("还没有交易记录")).toBeInTheDocument();
  });

  it("distinguishes an empty filter result from an empty ledger", () => {
    render(<TradesTable trades={[]} filtered />);
    expect(screen.getByText("没有符合条件的交易")).toBeInTheDocument();
  });
});

describe("行序完全沿用后端", () => {
  it("renders the rows in the order it was handed, not in any sorted order", () => {
    // Deliberately an order no sort produces: not by date either way, not
    // by ticker, not by amount. If anything re-sorts, this changes.
    const given = [
      trade({ id: "1", ticker: "MSFT", trade_date: "2024-03-12" }),
      trade({ id: "2", ticker: "AAPL", trade_date: "2025-11-18" }),
      trade({ id: "3", ticker: "ZM", trade_date: "2024-07-30" }),
      trade({ id: "4", ticker: "BRK.B", trade_date: "2026-01-02" }),
    ];
    render(<TradesTable trades={given} />);

    const tickers = [...document.querySelectorAll('[data-col="ticker"]')].map(
      (el) => el.textContent,
    );
    expect(tickers).toEqual(["MSFT", "AAPL", "ZM", "BRK.B"]);
  });

  it("keeps same-day trades in the order the backend gave them", () => {
    // Same trade_date, so any date sort is free to reorder these two. The
    // backend breaks the tie on created_at; the frontend must not have an
    // opinion at all.
    const given = [
      trade({ id: "1", ticker: "SECOND", trade_date: "2024-09-05", created_at: "2024-09-05T09:00:00" }),
      trade({ id: "2", ticker: "FIRST", trade_date: "2024-09-05", created_at: "2024-09-05T11:00:00" }),
    ];
    render(<TradesTable trades={given} />);

    const tickers = [...document.querySelectorAll('[data-col="ticker"]')].map(
      (el) => el.textContent,
    );
    expect(tickers).toEqual(["SECOND", "FIRST"]);
  });
});

/**
 * The direction filter, and what the filter bar refuses to show.
 *
 * Every dimension is served: changing one is a round trip, the same model
 * the positions page uses. The design source puts a count on each
 * direction chip ("买入 96"); with the filter server-side those counts are
 * not in hand — the response is already filtered — so the bar shows only
 * the current result count. A deliberate visible difference, asserted so
 * it cannot drift back in as an approximation.
 */
describe("方向筛选", () => {
  it("maps a URL action onto the request", () => {
    expect(tradeRequest(q({ action: "buy" }))).toEqual({ action: "buy" });
  });

  it("ignores a direction the backend would reject rather than sending it", () => {
    // The backend answers 400 for anything but buy/sell, and a 400 in a
    // Server Component takes the whole page down. Same treatment as a bad
    // date: drop the condition, keep the page.
    const { query, problem } = readTradeQuery({ action: "BUY" });
    expect(query.action).toBeUndefined();
    expect(problem).toMatch(/方向/);
  });

  it("accepts only the two lowercase values", () => {
    expect(readTradeQuery({ action: "sell" }).query.action).toBe("sell");
    expect(readTradeQuery({ action: "buy" }).query.action).toBe("buy");
    expect(readTradeQuery({ action: "" }).query.action).toBeUndefined();
    expect(readTradeQuery({}).query.action).toBeUndefined();
  });

  it("renders three direction chips, verbatim and without counts", () => {
    render(
      <TradeFilters
        query={q()}
        accounts={["Roth IRA", "Chase"]}
        accountCounts={{ "Roth IRA": 40, Chase: 88 }}
        shown={128}
        problem={null}
      />,
    );

    const chips = [...document.querySelectorAll("[data-direction-chip]")];
    expect(chips.map((c) => c.textContent)).toEqual(["全部", "买入", "卖出"]);
    // Not "买入 96". Producing that number would need a second query per
    // direction under the other active filters.
    for (const c of chips) expect(c.textContent).not.toMatch(/\d/);
  });

  it("marks the active direction, and 全部 when none is set", () => {
    render(
      <TradeFilters query={q({ action: "sell" })} accounts={[]} accountCounts={{}} shown={0} problem={null} />,
    );
    const active = [...document.querySelectorAll("[data-direction-chip][aria-current]")];
    expect(active.map((c) => c.textContent)).toEqual(["卖出"]);

    cleanup();

    render(<TradeFilters query={q()} accounts={[]} accountCounts={{}} shown={0} problem={null} />);
    const none = [...document.querySelectorAll("[data-direction-chip][aria-current]")];
    expect(none.map((c) => c.textContent)).toEqual(["全部"]);
  });

  it("carries the other filters when switching direction", () => {
    render(
      <TradeFilters
        query={q({ acct: "Roth IRA", from: "2026-01-01" })}
        accounts={["Roth IRA"]}
        accountCounts={{ "Roth IRA": 40 }}
        shown={12}
        problem={null}
      />,
    );
    const buy = [...document.querySelectorAll("[data-direction-chip]")].find(
      (c) => c.textContent === "买入",
    )!;
    const href = buy.getAttribute("href")!;
    expect(href).toContain("action=buy");
    expect(href).toContain("acct=Roth+IRA");
    expect(href).toContain("from=2026-01-01");
  });

  it("shows the current result count and nothing per-direction", () => {
    render(
      <TradeFilters query={q()} accounts={[]} accountCounts={{}} shown={128} problem={null} />,
    );
    expect(document.querySelector("[data-result-count]")!.textContent).toBe("128 条");
  });
});

/**
 * A malformed date drops the condition, not the page.
 *
 * These assertions are deliberately phrased on the request that WAS made.
 * "fetchTrades was not called" would also pass if the page had bailed out
 * entirely — and bailing out is the failure being guarded against. The
 * page still has to render the ledger; it just declines to ask a question
 * the backend would answer 400 to.
 *
 * loadTrades is what the page calls, so this covers the wiring rather than
 * the two pure functions underneath it, which is where the last round's
 * escaped bug lived.
 */
describe("非法日期不得把整页变成错误屏", () => {
  const stubFetch = () => {
    const spy = vi.fn(async () => new Response("[]", { status: 200 }));
    vi.stubGlobal("fetch", spy);
    return spy;
  };
  const requestedUrl = (spy: ReturnType<typeof vi.fn>) =>
    new URL((spy.mock.calls[0] as unknown as [string])[0]);

  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it("still fetches, without the malformed bound", async () => {
    vi.stubEnv("SERVICE_TOKEN", "a-token");
    const spy = stubFetch();

    const result = await loadTrades({ from: "2026-13-99" });

    // The request happened. This is the half that "not called" would miss.
    expect(spy).toHaveBeenCalledTimes(1);
    expect(requestedUrl(spy).searchParams.has("from")).toBe(false);
    expect(result.problem).toMatch(/「从」不是合法日期（YYYY-MM-DD），该条件已忽略/);
    expect(result.trades).toEqual([]);
  });

  it("drops both ends of an inverted range and keeps the rest", async () => {
    vi.stubEnv("SERVICE_TOKEN", "a-token");
    const spy = stubFetch();

    const result = await loadTrades({
      from: "2026-08-12",
      to: "2026-01-01",
      acct: "Roth IRA",
      action: "buy",
    });

    const url = requestedUrl(spy);
    expect(url.searchParams.has("from")).toBe(false);
    expect(url.searchParams.has("to")).toBe(false);
    // The conditions that were fine survive. Dropping them too would be a
    // second, quieter bug: the page would render someone else's data.
    expect(url.searchParams.get("account")).toBe("Roth IRA");
    expect(url.searchParams.get("action")).toBe("buy");
    expect(result.problem).toMatch(/起始日期晚于结束日期，该条件已忽略/);
  });

  it("sends a well-formed range through untouched", async () => {
    vi.stubEnv("SERVICE_TOKEN", "a-token");
    const spy = stubFetch();

    const result = await loadTrades({ from: "2026-01-01", to: "2026-08-12" });

    const url = requestedUrl(spy);
    expect(url.searchParams.get("from")).toBe("2026-01-01");
    expect(url.searchParams.get("to")).toBe("2026-08-12");
    expect(result.problem).toBeNull();
  });

  it("maps the URL's acct onto the API's account, in one place", async () => {
    vi.stubEnv("SERVICE_TOKEN", "a-token");
    const spy = stubFetch();

    await loadTrades({ acct: "Roth IRA" });

    const url = requestedUrl(spy);
    expect(url.searchParams.get("account")).toBe("Roth IRA");
    expect(url.searchParams.has("acct")).toBe(false);
  });

  it("drops an action the backend would reject, and still fetches", async () => {
    vi.stubEnv("SERVICE_TOKEN", "a-token");
    const spy = stubFetch();

    const result = await loadTrades({ action: "BUY" });

    expect(spy).toHaveBeenCalledTimes(1);
    expect(requestedUrl(spy).searchParams.has("action")).toBe(false);
    expect(result.problem).toMatch(/方向/);
  });
});

/**
 * Where a trade row goes.
 *
 * To the position, via selectHref — the same identity the positions page
 * uses, `(ticker, account)`, because the API never hands out a lot's UUID.
 *
 * GET /api/positions lists active lots only, so a sale that closed a
 * position lands on a positions page that renders normally with no panel
 * open. That is the agreed degradation, not a bug: selectPosition finds no
 * match and returns null. The alternative, ?status=all, would mix
 * zero-balance closed lots into the table for every visitor.
 */
describe("行链接", () => {
  const hrefOf = (t: Trade) => {
    render(<TradesTable trades={[t]} />);
    return document.querySelector("[data-trade-link]")!.getAttribute("href")!;
  };

  it("points at the position, carrying both halves of its identity", () => {
    expect(hrefOf(trade({ ticker: "NVDA", account: "Roth IRA" }))).toBe(
      "/positions?ticker=NVDA&account=Roth+IRA",
    );
  });

  it("encodes an account name with spaces and punctuation", () => {
    expect(hrefOf(trade({ ticker: "BRK.B", account: "Chase 个人应税账户" }))).toBe(
      "/positions?ticker=BRK.B&account=" + encodeURIComponent("Chase 个人应税账户").replace(/%20/g, "+"),
    );
  });

  it("carries no trades-page filter into the positions page", () => {
    // The two pages filter different things. Carrying `action=sell` to
    // /positions would land on a page that silently ignores it, and
    // carrying `acct` would filter the positions table to an account the
    // owner did not ask about there.
    const href = hrefOf(trade({ ticker: "KWEB", account: "Chase" }));
    expect(href).not.toContain("action");
    expect(href).not.toContain("acct=");
  });
});

/**
 * The empty-filter sentence cannot lean on a total the page does not have.
 *
 * The positions table can say "3 个持仓中没有匹配的" because it filters in
 * memory and holds the full set. This page filters server-side, so the
 * only number in hand is the filtered one — getting the ledger size would
 * take the second query that the proposal explicitly declined. The
 * earlier test passed a totalHint and never exercised its absence, which
 * is how "全部 笔交易中没有匹配当前筛选的" reached the page.
 */
describe("空筛选结果的文案", () => {
  it("reads as a sentence when no ledger total is available", () => {
    const { container } = render(<TradesTable trades={[]} filtered />);
    const text = container.textContent!;
    expect(text).toContain("没有符合条件的交易");
    expect(text).toContain("换个方向、账户或日期区间再看。");
    // No dangling measure word waiting on a number that never arrives.
    expect(text).not.toMatch(/全部\s*笔/);
    expect(text).not.toContain("undefined");
  });

  it("still tells an untouched ledger apart from a filtered one", () => {
    const { container } = render(<TradesTable trades={[]} />);
    expect(container.textContent).toContain("还没有交易记录");
    expect(container.textContent).not.toContain("换个方向");
  });
});

/**
 * Which control turns red.
 *
 * The bar had one `problem` string and reddened both date boxes whenever
 * it was non-null — so a rejected direction, which has nothing to do with
 * dates, pointed the owner at the wrong control. The dropped fields are
 * reported structurally rather than by matching words in the sentence.
 */
describe("报错样式按字段作用域", () => {
  const boxes = () => ({
    from: document.querySelector('[aria-label="从"]')!,
    to: document.querySelector('[aria-label="到"]')!,
  });

  it("reports which fields were dropped, not just that something was", () => {
    expect(readTradeQuery({ action: "BUY" }).dropped).toEqual({ action: true });
    expect(readTradeQuery({ from: "2026-13-99" }).dropped).toEqual({ from: true });
    expect(readTradeQuery({ from: "2026-08-12", to: "2026-01-01" }).dropped).toEqual({
      from: true,
      to: true,
    });
    expect(readTradeQuery({ from: "2026-01-01" }).dropped).toEqual({});
  });

  it("leaves the date boxes alone when it was the direction that was rejected", () => {
    render(
      <TradeFilters
        query={q()}
        accounts={[]}
        accountCounts={{}}
        shown={7}
        problem="方向只能是买入或卖出，该条件已忽略"
        dropped={{ action: true }}
      />,
    );
    expect(boxes().from.className).not.toContain("border-loss");
    expect(boxes().to.className).not.toContain("border-loss");
  });

  it("reddens only the malformed end of the range", () => {
    render(
      <TradeFilters
        query={q({ to: "2026-08-12" })}
        accounts={[]}
        accountCounts={{}}
        shown={7}
        problem="「从」不是合法日期（YYYY-MM-DD），该条件已忽略"
        dropped={{ from: true }}
      />,
    );
    expect(boxes().from.className).toContain("border-loss");
    expect(boxes().to.className).not.toContain("border-loss");
  });
});

/**
 * The realised column.
 *
 * Three states, not two. A sale with a cost basis shows money; a sale
 * that happened to break even shows $0.00; a buy, or a sale recorded
 * before the cost basis was captured, shows an em dash. An implementation
 * that folds "broke even" into "no record" passes any suite that only
 * covers a gain and a loss — which is why the zero case is here.
 *
 * The 128 rows imported from markdown are all in the third state, so on
 * the day this ships the column is almost entirely em dashes. That is the
 * honest rendering of "no cost record", not a placeholder.
 */
describe("已实现列", () => {
  const cell = () => document.querySelector('[data-col="realized"]')!;

  it("carries both new fields on the Trade shape", () => {
    const t = trade({ cost_basis_per_share: 60, realized_pnl: 1800 });
    expect(t.cost_basis_per_share).toBe(60);
    expect(t.realized_pnl).toBe(1800);
  });

  it("renders a gain in the gain colour", () => {
    render(<TradesTable trades={[trade({ action: "sell", realized_pnl: 1200 })]} />);
    expect(cell().textContent).toBe("+$1,200.00");
    expect(cell().className).toContain("text-gain");
  });

  it("renders a loss with U+2212 in the loss colour", () => {
    render(<TradesTable trades={[trade({ action: "sell", realized_pnl: -180 })]} />);
    // \u2212 is a minus sign, not a hyphen. format.ts's signed() uses it
    // and the ledger must not disagree with the positions table.
    expect(cell().textContent).toBe("\u2212$180.00");
    expect(cell().className).toContain("text-loss");
  });

  it("renders a genuine zero as $0.00, not as an em dash", () => {
    render(<TradesTable trades={[trade({ action: "sell", realized_pnl: 0 })]} />);
    expect(cell().textContent).toBe("$0.00");
    expect(cell().textContent).not.toBe("\u2014");
    // No leading +: a break-even sale did not gain zero, it gained nothing.
    expect(cell().textContent).not.toContain("+");
  });

  it("renders an em dash when there is no cost record", () => {
    render(<TradesTable trades={[trade({ action: "sell", realized_pnl: null })]} />);
    expect(cell().textContent).toBe("\u2014");
  });

  it("renders an em dash on a buy", () => {
    render(<TradesTable trades={[trade({ action: "buy", realized_pnl: null })]} />);
    expect(cell().textContent).toBe("\u2014");
  });

  it("shows no percentage — the row is one line at 46px", () => {
    render(<TradesTable trades={[trade({ action: "sell", realized_pnl: 1200 })]} />);
    expect(cell().textContent).not.toContain("%");
  });
});
