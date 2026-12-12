/**
 * The shell: the root layout's obligations, and the sidebar's contents.
 *
 * The layout assertions are static — they read the source file rather than
 * render it. That is deliberate. What they guard against is someone adding
 * a fetch to the root layout, and the damage from that is invisible in
 * jsdom: Next's error boundary does not wrap the layout in its own segment
 * (node_modules/next/dist/docs/01-app/03-api-reference/03-file-conventions/
 * error.md:96), and global-error.tsx does not exist here, so a throw during
 * a cold start would land on the framework's built-in 500 page instead of
 * the retry UI that exists for exactly that moment. No rendering test
 * catches that; nothing turns red; the page simply stops being ours.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup, within } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { ConsoleShell } from "@/app/ConsoleShell";

afterEach(cleanup);

const LAYOUT = readFileSync(join(process.cwd(), "app", "layout.tsx"), "utf8");

describe("root layout", () => {
  it("fetches nothing", () => {
    expect(LAYOUT).not.toMatch(/\bfetch\s*\(/);
  });

  it("does not import the api client", () => {
    expect(LAYOUT).not.toMatch(/from\s+["']@?\/?(\.\.\/)*lib\/api["']/);
  });

  it("does not render the sidebar itself", () => {
    // error.tsx and loading.tsx arrive as this layout's `children`
    // (layout.md:58). A sidebar here would sit beside those full-page
    // screens and squeeze them, which is not what they were designed as.
    //
    // Matched on import and JSX rather than on the bare name: the file
    // explains in prose why the sidebar lives elsewhere, and a test that
    // forbade saying so would push that reasoning out of the file that
    // needs it.
    expect(LAYOUT).not.toMatch(/^\s*import\s[^\n]*ConsoleShell/m);
    expect(LAYOUT).not.toMatch(/<(aside|ConsoleShell)[\s/>]/);
  });

  it("loads the console's typefaces and no longer loads Geist", () => {
    expect(LAYOUT).toMatch(/Noto_Sans_SC/);
    expect(LAYOUT).toMatch(/JetBrains_Mono/);
    expect(LAYOUT).not.toMatch(/Geist/);
  });
});

function renderShell(
  active: "overview" | "positions" | "accounts" | "trades" = "overview",
) {
  return render(
    <ConsoleShell
      active={active}
      positionCount={45}
      accountCount={6}
      stamp={{ asOf: "2026-08-11", ageDays: 0, olderCount: 0 }}
      title="总览"
      count="12 个持仓"
      subtitle="组合当前状态。"
    >
      <p>content</p>
    </ConsoleShell>,
  );
}

describe("sidebar", () => {
  it("offers exactly seven destinations", () => {
    renderShell();
    const nav = screen.getByRole("navigation", { name: "主导航" });
    expect(within(nav).getAllByRole("link")).toHaveLength(7);
  });

  // Was "does not advertise the views this change does not build", which
  // asserted 账户 and 交易 were absent. That was true while a click on
  // either would have done nothing. Both views now exist, so the
  // assertion is turned positive rather than deleted: the order is part
  // of the design source, and nothing else would notice it changing.
  it("names them 总览 账户 桶 持仓 交易 趋势 构成, in that order", () => {
    renderShell();
    const nav = screen.getByRole("navigation", { name: "主导航" });
    const labels = within(nav)
      .getAllByRole("link")
      .map((a) => a.textContent?.replace(/\d+/g, "").trim());
    expect(labels).toEqual(["总览", "账户", "桶", "持仓", "交易", "趋势", "构成"]);
  });

  it("says out loud that it is read-only", () => {
    renderShell();
    expect(screen.getByText("READ-ONLY CONSOLE")).toBeInTheDocument();
    expect(
      screen.getByText(/建仓、改 stop\/target、记交易都在 Claude skill 里经 MCP 完成，本界面只读。/),
    ).toBeInTheDocument();
  });

  it("has no account controls, because there is no session to leave", () => {
    renderShell();
    expect(screen.queryByText("退出")).toBeNull();
    expect(screen.queryByText(/@/)).toBeNull();
  });

  // Scoped to <nav>: the narrow layout renders the same two destinations in
  // a top bar, so an unscoped query matches both copies. That is the point
  // of the top bar, not a duplicate to be removed.
  it("carries the position count next to its own link", () => {
    renderShell();
    const nav = screen.getByRole("navigation", { name: "主导航" });
    expect(within(nav).getByRole("link", { name: /持仓/ })).toHaveTextContent("45");
  });

  it("carries the account count too, since every page can know it", () => {
    renderShell();
    const nav = screen.getByRole("navigation", { name: "主导航" });
    expect(within(nav).getByRole("link", { name: /账户/ })).toHaveTextContent("6");
  });

  it("puts no count on 交易, because no page holds the ledger's size", () => {
    // The design source shows one. Every other page would have to run the
    // ledger query -- unbounded and growing -- to produce it, and the
    // trades page itself holds only the FILTERED count, so ?action=buy
    // would badge "交易 5" beside a header saying something else. A number
    // that changes with an unrelated filter is worse than no number.
    renderShell();
    const nav = screen.getByRole("navigation", { name: "主导航" });
    expect(within(nav).getByRole("link", { name: /交易/ }).textContent).toBe("交易");
  });

  it("marks the active destination", () => {
    renderShell("positions");
    const nav = screen.getByRole("navigation", { name: "主导航" });
    expect(within(nav).getByRole("link", { name: /持仓/ })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(nav).getByRole("link", { name: /总览/ })).not.toHaveAttribute(
      "aria-current",
    );
  });
});

/**
 * The narrow layout's top bar.
 *
 * It is the ONLY navigation on a phone -- the 216px sidebar is hidden
 * there -- so it carries the same seven destinations and keeps its own
 * <nav aria-label> landmark. The landmark was raised as a HIGH in the
 * console-shell review when the bar had none, and growing from two
 * entries to four is exactly the kind of edit that drops it.
 */
describe("narrow top bar", () => {
  const topNav = () => screen.getByRole("navigation", { name: "主导航（窄屏）" });

  it("is a landmark of its own, not an unlabelled div", () => {
    renderShell();
    expect(topNav().tagName).toBe("NAV");
  });

  it("offers the same seven destinations as the sidebar", () => {
    renderShell();
    const labels = within(topNav())
      .getAllByRole("link")
      .map((a) => a.textContent?.replace(/[0-9]+/g, "").trim());
    expect(labels).toEqual(["总览", "账户", "桶", "持仓", "交易", "趋势", "构成"]);
  });

  it("marks the active one here too", () => {
    renderShell("trades");
    expect(within(topNav()).getByRole("link", { name: /交易/ })).toHaveAttribute(
      "aria-current",
      "page",
    );
  });

  it("overflows sideways rather than wrapping when it runs out of room", () => {
    // At 390 and 320 the four entries fit on one row (362 and 292 wide,
    // measured in a browser). This rule governs what happens when they
    // stop fitting: the bar scrolls and stays one row, rather than
    // wrapping and taking a row of vertical space from the content on
    // every phone. jsdom runs no layout, so the class is what is
    // asserted here; 6.7 measured the behaviour for real at 240.
    renderShell();
    expect(topNav().className).toMatch(/overflow-x-auto/);
    expect(topNav().className).not.toMatch(/flex-wrap/);
  });
});


describe("the trend entry", () => {
  it("points at /trend", () => {
    renderShell();
    const nav = screen.getByRole("navigation", { name: "主导航" });

    expect(within(nav).getByRole("link", { name: /趋势/ })).toHaveAttribute(
      "href",
      "/trend",
    );
  });
});
