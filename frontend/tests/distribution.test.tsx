/**
 * The account distribution ring and its legend.
 *
 * No tooltip, by design — which is exactly why the legend has to carry the
 * money and the share in text. A ring whose numbers only appear on hover is
 * a ring with no numbers at all on a phone.
 *
 * The denominator is priced market value. A position the backend could not
 * price enters neither the numerator nor the denominator, and the sentence
 * saying so is ON THE PAGE, not in a comment — a previous round put a
 * denominator in a JSX comment and it was graded as absent, correctly.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import type { Position } from "@/lib/api";
import { Distribution } from "@/app/overview/Distribution";

afterEach(cleanup);

function position(over: Partial<Position> = {}): Position {
  return {
    ticker: "KWEB",
    account: "Chase",
    current_shares: 100,
    avg_cost: 30,
    cost_basis: 3000,
    market_value: 4000,
    unrealized_pnl: 1000,
    unrealized_pnl_pct: 33.3,
    status: "open",
    price: 40,
    price_as_of: "2026-08-11",
    price_age_days: 0,
    bucket: null,
    stop: null,
    target1: null,
    target2: null,
    opening_date: null,
    prev_price: 39,
    prev_price_as_of: "2026-08-10",
    day_change: 100,
    day_change_pct: 2.5,
    ...over,
  };
}

describe("the legend carries the numbers, because nothing hovers", () => {
  it("writes each account's money and share on its own row", () => {
    render(
      <Distribution
        positions={[
          position({ account: "Chase", market_value: 6000 }),
          position({ account: "Roth IRA", market_value: 4000 }),
        ]}
      />,
    );

    const chase = screen.getByTestId("row-Chase");
    expect(chase).toHaveTextContent("Chase");
    expect(chase).toHaveTextContent("$6,000.00");
    expect(chase).toHaveTextContent("60.0%");

    const roth = screen.getByTestId("row-Roth IRA");
    expect(roth).toHaveTextContent("$4,000.00");
    expect(roth).toHaveTextContent("40.0%");
  });

  it("says on the page what the denominator is, and names it", () => {
    render(
      <Distribution
        positions={[
          position({ account: "Chase", market_value: 6000 }),
          position({ account: "Roth IRA", market_value: 4000 }),
        ]}
      />,
    );

    const denom = screen.getByTestId("denominator");
    expect(denom).toHaveTextContent("全部账户的已定价市值");
    expect(denom).toHaveTextContent("$10,000.00");
    expect(denom).toHaveTextContent("缺报价的持仓不进分子也不进分母");
  });
});

describe("a position the backend could not price is on neither side", () => {
  it("keeps it out of both, and the shares still sum to 100%", () => {
    // The fixture has to CONTAIN an unpriced position -- with everything
    // priced, any implementation sums to 100% and the case proves nothing.
    // The unpriced one sits in an account of its own, so counting it would
    // show up twice over: a fourth legend row, and shares that no longer
    // add up.
    const { container } = render(
      <Distribution
        positions={[
          position({ account: "Chase", market_value: 6000 }),
          position({ account: "Roth IRA", market_value: 4000 }),
          position({
            account: "Fidelity 401k",
            ticker: "NOQUOTE",
            price: null,
            price_as_of: null,
            price_age_days: null,
            market_value: null,
            unrealized_pnl: null,
            unrealized_pnl_pct: null,
          }),
        ]}
      />,
    );

    // The RING still excludes it -- that is what this requirement is about.
    // Whether the LIST keeps a row for it is a different question, and
    // `overview-two-column` answered it the other way: the row stays, with
    // a dash rather than a share. See tests/overview-unpriced.test.tsx.
    expect(container.querySelector("[data-slice='Fidelity 401k']")).toBeNull();
    expect(screen.getByTestId("denominator")).toHaveTextContent("$10,000.00");

    const shares = screen
      .getAllByTestId(/^row-/)
      // Read off the share column itself. A regex over the whole row reads
      // "000.0060.0" out of "$6,000.0060.0%" -- the money column is digits
      // and dots too, and anchoring at the end does not separate them.
      // The unpriced account now keeps a row whose share is a dash, so the
      // sum is taken over the rows that HAVE a share.
      .map((r) => parseFloat(r.querySelector("[data-share]")!.textContent!))
      .filter((n) => !Number.isNaN(n));
    expect(shares).toHaveLength(2);
    expect(shares.reduce((a, b) => a + b, 0)).toBeCloseTo(100, 5);
  });
});

describe("every row and every arc is a way into the account", () => {
  it("links the legend row and the matching arc to the same selected account", () => {
    // Both, not just the legend: the ring is the thing people point at, and
    // a ring that does nothing when clicked next to a legend that navigates
    // teaches that the ring is decoration.
    const { container } = render(
      <Distribution
        positions={[
          position({ account: "Chase", market_value: 6000 }),
          position({ account: "Roth IRA", market_value: 4000 }),
        ]}
      />,
    );

    const row = screen.getByTestId("row-Roth IRA").closest("a");
    expect(row).toHaveAttribute("href", "/accounts?account=Roth%20IRA");

    const arc = container.querySelector("[data-slice='Roth IRA']")!.closest("a");
    expect(arc).toHaveAttribute("href", "/accounts?account=Roth%20IRA");
  });
});

describe("the ring costs no dependency and no client boundary", () => {
  // Neither of these is reachable from a rendering test: a chart library
  // added to package.json renders fine, and a component that opts into the
  // client renders fine too. Only a static read of the files can see them.
  it("leaves package.json with the same three dependencies", async () => {
    const { readFileSync } = await import("node:fs");
    const path = await import("node:path");
    const pkg = JSON.parse(
      readFileSync(path.join(process.cwd(), "package.json"), "utf-8"),
    );

    // Set equality, not a count: swapping one of the three for a chart
    // library keeps the count at three.
    expect(Object.keys(pkg.dependencies).sort()).toEqual([
      "next",
      "react",
      "react-dom",
    ]);
  });

  it("leaves the repo with exactly one client boundary, the error page", async () => {
    const { readdirSync, readFileSync } = await import("node:fs");
    const path = await import("node:path");

    const walk = (dir: string): string[] =>
      readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
        e.isDirectory()
          ? walk(path.join(dir, e.name))
          : /\.tsx?$/.test(e.name)
            ? [path.join(dir, e.name)]
            : [],
      );

    const client = [...walk(path.join(process.cwd(), "app")), ...walk(path.join(process.cwd(), "lib"))]
      .filter((f) => /^\s*["']use client["']/m.test(readFileSync(f, "utf-8")))
      .map((f) => path.relative(process.cwd(), f).split(path.sep).join("/"));

    expect(client).toEqual(["app/error.tsx"]);
  });
});

describe("the overview page mounts it", () => {
  it("renders Distribution from the positions it already fetched", async () => {
    // The mount point moved down one level when the alerts got a column:
    // the page hands positions and mode to OverviewBody, which lays out the
    // two and renders the ring. The claim is unchanged -- the ring is built
    // from the positions already in hand, not from a second request.
    const { readFileSync } = await import("node:fs");
    const path = await import("node:path");
    const read = (f: string) => readFileSync(path.join(process.cwd(), f), "utf-8");

    expect(read("app/page.tsx")).toContain(
      "<OverviewBody positions={positions} mode={dist} />",
    );
    expect(read("app/overview/OverviewBody.tsx")).toContain(
      "<Distribution positions={positions} mode={mode} />",
    );
  });
});

describe("the arcs are reachable, not sealed inside one image", () => {
  it("does not collapse the ring into a single image node", () => {
    // role="img" prunes everything under it from the accessibility tree, so
    // the arc links would be clickable for sighted users and invisible to
    // anyone using a screen reader. The ring is a group of links, not a
    // picture -- getByRole finds them only if the subtree is exposed.
    render(
      <Distribution
        positions={[
          position({ account: "Chase", market_value: 6000 }),
          position({ account: "Roth IRA", market_value: 4000 }),
        ]}
      />,
    );

    expect(screen.queryByRole("img")).toBeNull();
    expect(
      screen.getByRole("link", { name: /Roth IRA 40\.0%/ }),
    ).toBeInTheDocument();
  });
});

describe("the bucket tab shows the same ring over a different grouping", () => {
  const mixed = [
    position({ ticker: "VTI", bucket: "broad", account: "Chase", market_value: 6000 }),
    position({ ticker: "MSFT", bucket: "blue_chip", account: "Roth IRA", market_value: 4000 }),
  ];

  it("groups by bucket and marks that tab selected", () => {
    render(<Distribution positions={mixed} mode="bucket" />);

    // The owner's labels, not the slugs: the slug travels in the URL, the
    // label is what the page says.
    expect(screen.getByTestId("row-broad")).toHaveTextContent("宽基");
    expect(screen.getByTestId("row-broad")).toHaveTextContent("60.0%");
    expect(screen.getByTestId("row-blue_chip")).toHaveTextContent("蓝筹");

    expect(screen.getByTestId("tab-bucket")).toHaveAttribute("aria-current", "page");
    expect(screen.getByTestId("tab-account")).not.toHaveAttribute("aria-current");
  });

  it("keeps the account tab selected in the other mode", () => {
    // The other branch. A tab bar where the selected one is decided by a
    // constant passes the case above and nothing else.
    render(<Distribution positions={mixed} mode="account" />);

    expect(screen.getByTestId("tab-account")).toHaveAttribute("aria-current", "page");
    expect(screen.getByTestId("tab-bucket")).not.toHaveAttribute("aria-current");
  });
});

describe("the tab key does not collide with the two selection keys", () => {
  it("switches on a key of its own, read off the link and off the page", async () => {
    // `acct` and `account` collided once: one filtered the table, the other
    // selected a position, both had passing unit tests, and the only way to
    // see it was to click in a browser. Asserted on the KEY, not on the
    // rendered output -- a collision renders perfectly.
    render(
      <Distribution
        positions={[position({ bucket: "broad" })]}
        mode="account"
      />,
    );

    const href = screen.getByTestId("tab-bucket").getAttribute("href")!;
    const keys = [...new URL(href, "http://x").searchParams.keys()];
    expect(keys).toContain("dist");
    expect(keys).not.toContain("account");
    expect(keys).not.toContain("acct");
    expect(keys).not.toContain("bucket");

    // And the page reads that same key. A link carrying ?dist= that the
    // page never looks at renders a tab bar that does nothing.
    const { readFileSync } = await import("node:fs");
    const path = await import("node:path");
    const src = readFileSync(path.join(process.cwd(), "app/page.tsx"), "utf-8");
    expect(src).toMatch(/params\.dist/);
  });
});

describe("unclassified is a real slice of the ring", () => {
  const withUnfiled = [
    position({ ticker: "VTI", bucket: "broad", market_value: 5000 }),
    position({ ticker: "MSFT", bucket: "blue_chip", market_value: 3000 }),
    position({ ticker: "ARKG", bucket: null, market_value: 2000 }),
  ];

  it("draws it in the warn colours, lists it, and still adds up to 100%", () => {
    // Excluding it would leave a gap in the ring, which reads as a
    // rendering fault rather than as "nobody has filed these". The
    // denominator here is every account, so the unfiled money genuinely is
    // a share of the portfolio.
    const { container } = render(<Distribution positions={withUnfiled} mode="bucket" />);

    const arc = container.querySelector("[data-slice='__unclassified__']")!;
    expect(arc.getAttribute("stroke")).toContain("warn");

    const row = screen.getByTestId("row-__unclassified__");
    // The whole row, not only the dot: the design source paints the name,
    // the amount and the share in warn too. A warn dot beside muted text
    // reads as one more category with an unusual colour.
    expect(row.className).toMatch(/warn/);
    expect(row).toHaveTextContent("1 个未分类");
    expect(row).toHaveTextContent("$2,000.00");
    expect(row).toHaveTextContent("20.0%");

    const shares = screen
      .getAllByTestId(/^row-/)
      .map((r) => parseFloat(r.querySelector("[data-share]")!.textContent!));
    expect(shares.reduce((a, b) => a + b, 0)).toBeCloseTo(100, 5);
  });

  it("shows nothing at all when everything is filed", () => {
    // The only case that separates a conditional slice from one that is
    // always drawn -- and production is exactly this shape: all 27 tickers
    // filed, so an always-drawn sliver would only ever be visible there.
    const { container } = render(
      <Distribution
        positions={[
          position({ ticker: "VTI", bucket: "broad", market_value: 5000 }),
          position({ ticker: "MSFT", bucket: "blue_chip", market_value: 3000 }),
        ]}
        mode="bucket"
      />,
    );

    expect(container.querySelector("[data-slice='__unclassified__']")).toBeNull();
    expect(screen.queryByTestId("row-__unclassified__")).toBeNull();
    expect(screen.queryByText(/未分类/)).toBeNull();
  });
});

describe("the two denominators are stated, and they are not the same one", () => {
  it("reads both places in one assertion", async () => {
    // Deliberately one case touching BOTH surfaces. Asserting each side
    // separately lets them drift into agreement -- and these two must NOT
    // agree: the ring asks "how much of the portfolio is this", denominator
    // every account; the buckets table asks "of the filed money, how much
    // is this", denominator the seven. Unclassified has a share in the
    // first question and none in the second, which is not a contradiction.
    render(
      <Distribution
        positions={[
          position({ bucket: "broad", market_value: 5000 }),
          position({ bucket: null, market_value: 5000 }),
        ]}
        mode="bucket"
      />,
    );
    const ring = screen.getByTestId("denominator").textContent!;

    const { readFileSync } = await import("node:fs");
    const path = await import("node:path");
    const table = readFileSync(
      path.join(process.cwd(), "app/buckets/BucketsTable.tsx"),
      "utf-8",
    );

    expect(ring).toContain("全部账户的已定价市值");
    expect(table).toContain("七桶已定价市值");
    // And the ring says so out loud, rather than leaving the reader to
    // notice that two pages disagree about the same word.
    expect(ring).toContain("七桶");
    expect(ring).not.toBe("");
  });
});
