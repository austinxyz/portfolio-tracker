/**
 * The account filter segment, shared by the positions page and the trades
 * page.
 *
 * Both write `acct` into the URL. The trades page has no selection to
 * collide with and could have used `account` to match the API, but the same
 * thing under two names across two URLs is worse than a name that differs
 * from the API's — the mapping happens once, at the boundary.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import { AccountSegment } from "@/app/AccountSegment";

afterEach(cleanup);

const ACCOUNTS = ["Chase 个人应税账户", "Roth IRA"];
const COUNTS = { "Chase 个人应税账户": 5, "Roth IRA": 3 };

function renderSeg(basePath: string, active?: string) {
  return render(
    <AccountSegment
      basePath={basePath}
      accounts={ACCOUNTS}
      counts={COUNTS}
      total={8}
      active={active}
      carry={{}}
    />,
  );
}

describe("shared account segment", () => {
  it("writes acct= on the positions page", () => {
    renderSeg("/positions");
    const link = screen.getByRole("link", { name: /Roth IRA/ });
    const url = new URL(link.getAttribute("href")!, "http://x");
    expect(url.pathname).toBe("/positions");
    expect(url.searchParams.get("acct")).toBe("Roth IRA");
  });

  it("writes acct= on the trades page too, not account=", () => {
    renderSeg("/trades");
    const link = screen.getByRole("link", { name: /Roth IRA/ });
    const url = new URL(link.getAttribute("href")!, "http://x");
    expect(url.pathname).toBe("/trades");
    expect(url.searchParams.get("acct")).toBe("Roth IRA");
    expect(url.searchParams.has("account")).toBe(false);
  });

  it("offers 全部 with the total, and each account with its own count", () => {
    renderSeg("/trades");
    const all = screen.getByRole("link", { name: /全部/ });
    expect(all).toHaveTextContent("8");
    expect(screen.getByRole("link", { name: /Roth IRA/ })).toHaveTextContent("3");
  });

  it("drops acct entirely for 全部 rather than sending an empty value", () => {
    // `acct=` would filter to an account literally named "", matching
    // nothing -- an empty table that looks like the data went missing.
    renderSeg("/trades", "Roth IRA");
    const all = screen.getByRole("link", { name: /全部/ });
    expect(new URL(all.getAttribute("href")!, "http://x").searchParams.has("acct")).toBe(
      false,
    );
  });

  it("marks an account as active when one is selected", () => {
    renderSeg("/trades", "Roth IRA");
    expect(screen.getByRole("link", { name: /Roth IRA/ })).toHaveAttribute(
      "aria-current",
      "true",
    );
    expect(screen.getByRole("link", { name: /全部/ })).not.toHaveAttribute("aria-current");
  });

  it("marks 全部 as active when no account is selected", () => {
    // The other branch. Rendering only the selected-account case let a
    // no-op ternary ship: both halves returned undefined, so 全部 never
    // announced itself as current in the state it is current in — which is
    // the default one.
    renderSeg("/trades");
    expect(screen.getByRole("link", { name: /全部/ })).toHaveAttribute(
      "aria-current",
      "true",
    );
    expect(screen.getByRole("link", { name: /Roth IRA/ })).not.toHaveAttribute(
      "aria-current",
    );
  });

  it("carries the other filters through untouched", () => {
    render(
      <AccountSegment
        basePath="/trades"
        accounts={ACCOUNTS}
        counts={COUNTS}
        total={8}
        carry={{ action: "buy", from: "2026-01-01" }}
      />,
    );
    const link = screen.getByRole("link", { name: /Roth IRA/ });
    const url = new URL(link.getAttribute("href")!, "http://x");
    expect(url.searchParams.get("action")).toBe("buy");
    expect(url.searchParams.get("from")).toBe("2026-01-01");
  });
});

describe("the positions page wires it correctly", () => {
  // The shared component is tested above on its own. What is untested by
  // that is what each page hands it — the same shape of gap that let
  // console-shell read one URL param for two different things while
  // selectPosition and applyFilters were each individually correct.
  it("carries the search and guard filters onto the account links", async () => {
    const { Filters } = await import("@/app/positions/Filters");
    render(
      <Filters
        params={{ q: "kw", guard: "flagged" }}
        accounts={ACCOUNTS}
        counts={COUNTS}
        buckets={["broad", "china"]}
        bucketCounts={{ broad: 6, china: 4 }}
        unclassified={0}
        shown={1}
        total={8}
      />,
    );
    const link = screen.getByRole("link", { name: /Roth IRA/ });
    const url = new URL(link.getAttribute("href")!, "http://x");
    expect(url.searchParams.get("acct")).toBe("Roth IRA");
    expect(url.searchParams.get("q")).toBe("kw");
    expect(url.searchParams.get("guard")).toBe("flagged");
  });

  it("omits guard when it is all", async () => {
    const { Filters } = await import("@/app/positions/Filters");
    render(
      <Filters
        params={{ guard: "all" }}
        accounts={ACCOUNTS}
        counts={COUNTS}
        buckets={["broad", "china"]}
        bucketCounts={{ broad: 6, china: 4 }}
        unclassified={0}
        shown={8}
        total={8}
      />,
    );
    const link = screen.getByRole("link", { name: /Roth IRA/ });
    const url = new URL(link.getAttribute("href")!, "http://x");
    expect(url.searchParams.has("guard")).toBe(false);
  });
});

describe("the filter bar keeps the bucket filter alive", () => {
  // Four drop sites across two files: filterParams in query.ts (feeding
  // selectHref and closeHref, covered in positions-bucket-filter) and the
  // three below. Fixing one is not fixing it -- each of these was
  // independently dropping the param.
  it("carries the bucket onto the account links", async () => {
    const { Filters } = await import("@/app/positions/Filters");
    render(
      <Filters
        params={{ bucket: "china" }}
        accounts={ACCOUNTS}
        counts={COUNTS}
        buckets={["broad", "china"]}
        bucketCounts={{ broad: 6, china: 4 }}
        unclassified={0}
        shown={4}
        total={33}
      />,
    );
    const link = screen.getByRole("link", { name: /Roth IRA/ });
    const url = new URL(link.getAttribute("href")!, "http://x");
    expect(url.searchParams.get("bucket")).toBe("china");
  });

  it("carries the bucket onto the guard chips", async () => {
    const { Filters } = await import("@/app/positions/Filters");
    render(
      <Filters
        params={{ bucket: "china" }}
        accounts={ACCOUNTS}
        counts={COUNTS}
        buckets={["broad", "china"]}
        bucketCounts={{ broad: 6, china: 4 }}
        unclassified={0}
        shown={4}
        total={33}
      />,
    );
    const link = screen.getByRole("link", { name: "触及/接近 stop" });
    const url = new URL(link.getAttribute("href")!, "http://x");
    expect(url.searchParams.get("bucket")).toBe("china");
    expect(url.searchParams.get("guard")).toBe("flagged");
  });

  it("carries the bucket through the search box submit", async () => {
    const { Filters } = await import("@/app/positions/Filters");
    const { container } = render(
      <Filters
        params={{ bucket: "china" }}
        accounts={ACCOUNTS}
        counts={COUNTS}
        buckets={["broad", "china"]}
        bucketCounts={{ broad: 6, china: 4 }}
        unclassified={0}
        shown={4}
        total={33}
      />,
    );
    // A GET form submits its hidden inputs and nothing else, so the param
    // has to be present as one -- asserting on the form's action would
    // pass while the filter still vanished on submit.
    const hidden = container.querySelector('input[type="hidden"][name="bucket"]');
    expect(hidden).not.toBeNull();
    expect(hidden!.getAttribute("value")).toBe("china");
  });
});
