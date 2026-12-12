/**
 * The error and loading screens against the design tokens.
 *
 * Tokens are asserted, not eyeballed, because the one that carries meaning
 * is the status box: red says "this is broken", neutral says "this is the
 * deployment behaving normally". A cold-start timeout is the latter, and
 * getting it backwards would put a red warning in front of the owner every
 * morning for something that is working as designed.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup, act } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import ErrorPage, { __resetAutoRetryForTests } from "@/app/error";
import Loading from "@/app/loading";

afterEach(cleanup);
afterEach(() => vi.useRealTimers());
beforeEach(() => {
  vi.useFakeTimers();
  __resetAutoRetryForTests();
});

const PAGE_BG = "rgb(15, 23, 42)"; // #0f172a
const BRAND = "rgb(22, 163, 74)"; // #16a34a
const DANGER_BORDER = "rgb(127, 29, 29)"; // #7f1d1d
const NEUTRAL_BORDER = "rgb(51, 65, 85)"; // #334155

function renderError() {
  const unstable_retry = vi.fn();
  render(
    <ErrorPage
      error={Object.assign(new Error("boom"), { digest: "d" })}
      reset={vi.fn()}
      unstable_retry={unstable_retry}
    />,
  );
  return { unstable_retry };
}

function statusBox() {
  return document.querySelector("[data-status-box]") as HTMLElement;
}

describe("design tokens", () => {
  it("puts both screens on the console's dark background", () => {
    const { container: errorDom } = render(
      <ErrorPage
        error={Object.assign(new Error("boom"), { digest: "d" })}
        reset={vi.fn()}
        unstable_retry={vi.fn()}
      />,
    );
    const { container: loadingDom } = render(<Loading />);

    expect((errorDom.firstElementChild as HTMLElement).style.background).toBe(PAGE_BG);
    expect((loadingDom.firstElementChild as HTMLElement).style.background).toBe(PAGE_BG);
  });

  it("uses the brand green for the primary action", () => {
    renderError();

    expect(screen.getByRole("button").style.background).toBe(BRAND);
  });

  it("keeps the fonts on stacks that survive without the webfonts", () => {
    /**
     * console-shell loads Noto Sans SC and JetBrains Mono; this change does
     * not. Without a system fallback these screens would render in the
     * browser default until that lands.
     */
    const { container } = render(<Loading />);
    const root = container.firstElementChild as HTMLElement;

    expect(root.style.fontFamily).toMatch(/system-ui|sans-serif/);
  });
});

describe("status box tone", () => {
  it("is neutral while counting down to the automatic retry", () => {
    renderError();

    expect(statusBox().style.borderColor).toBe(NEUTRAL_BORDER);
  });

  it("is neutral while the retry is in flight", () => {
    renderError();
    fireEvent.click(screen.getByRole("button", { name: /重试/ }));

    expect(statusBox().style.borderColor).toBe(NEUTRAL_BORDER);
  });

  it("turns red only once the automatic retry has been spent and still failed", () => {
    // Burn the budget, then mount again inside the window: no countdown is
    // offered, which is the "we already tried and it did not help" state.
    renderError();
    act(() => vi.advanceTimersByTime(10_000));
    cleanup();

    renderError();

    expect(statusBox().style.borderColor).toBe(DANGER_BORDER);
  });
});
