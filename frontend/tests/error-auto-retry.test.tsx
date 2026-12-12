/**
 * Auto-retry on the error page, and the budget that stops it looping.
 *
 * The first request after a sleep times out by construction — 15s timeout
 * against a cold start measured in tens of seconds — so the page tries once
 * on its own rather than requiring the user to know that clicking works.
 *
 * The budget is the delicate part. Component state here is neither reliably
 * kept nor reliably cleared: when the retry throws during render that render
 * never commits, so React reconciles against the committed tree, finds this
 * same component and keeps its hooks — while a navigation or reload mounts it
 * clean. A `useRef` guard is therefore wiped on some failures and not others,
 * and on the wiped ones "retry once" becomes "retry forever" against a machine
 * that is still starting. The guard has to hold across both paths, which is
 * what the remount tests below are really checking.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup, act } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import ErrorPage, { __resetAutoRetryForTests } from "@/app/error";

afterEach(cleanup);

beforeEach(() => {
  vi.useFakeTimers();
  __resetAutoRetryForTests();
});

afterEach(() => {
  vi.useRealTimers();
});

function mount() {
  const unstable_retry = vi.fn();
  const view = render(
    <ErrorPage
      error={Object.assign(new Error("boom"), { digest: "d" })}
      reset={vi.fn()}
      unstable_retry={unstable_retry}
    />,
  );
  return { unstable_retry, view };
}

/** React only processes the interval's setState inside act(); advancing
 *  the fake clock on its own leaves the countdown looking stuck. */
function advance(ms: number) {
  act(() => {
    vi.advanceTimersByTime(ms);
  });
}

const COUNTDOWN_MS = 10_000;
const BUDGET_WINDOW_MS = 5 * 60_000;

describe("auto retry", () => {
  it("fires once when the countdown runs out", () => {
    const { unstable_retry } = mount();

    advance(COUNTDOWN_MS);

    expect(unstable_retry).toHaveBeenCalledTimes(1);
  });

  it("has not fired halfway through", () => {
    const { unstable_retry } = mount();

    advance(COUNTDOWN_MS / 2);

    expect(unstable_retry).not.toHaveBeenCalled();
  });

  it("shows the seconds remaining while counting down", () => {
    mount();

    expect(screen.getByRole("button", { name: /10/ })).toBeInTheDocument();
  });
});

describe("auto retry budget", () => {
  it("does not fire again after a remount", () => {
    /**
     * The whole reason the guard cannot be a useRef. A reload or a fresh
     * navigation mounts this component clean, so a per-instance guard would
     * be blank and start another countdown against a backend that is still
     * cold-starting. (The in-render failure path keeps state instead — see
     * the file header. The budget has to hold across both.)
     */
    const first = mount();
    advance(COUNTDOWN_MS);
    expect(first.unstable_retry).toHaveBeenCalledTimes(1);

    cleanup();
    const second = mount();
    advance(COUNTDOWN_MS);

    expect(second.unstable_retry).not.toHaveBeenCalled();
  });

  it("stays spent inside the window", () => {
    mount();
    advance(COUNTDOWN_MS);
    cleanup();

    advance(BUDGET_WINDOW_MS - COUNTDOWN_MS - 1_000);
    const second = mount();
    advance(COUNTDOWN_MS);

    expect(second.unstable_retry).not.toHaveBeenCalled();
  });

  it("comes back once the window has passed", () => {
    /**
     * A tab left open all day is the normal case here, and the backend
     * sleeps after 15 idle minutes — so a second and third cold start are
     * ordinary, not marginal. A boolean guard would make auto-retry useful
     * exactly once per page load.
     */
    mount();
    advance(COUNTDOWN_MS);
    cleanup();

    advance(BUDGET_WINDOW_MS + 1_000);
    const second = mount();
    advance(COUNTDOWN_MS);

    expect(second.unstable_retry).toHaveBeenCalledTimes(1);
  });
});

describe("manual retry during the countdown", () => {
  it("cancels the countdown instead of firing twice", () => {
    const { unstable_retry } = mount();

    fireEvent.click(screen.getByRole("button", { name: /重试/ }));
    advance(COUNTDOWN_MS * 2);

    expect(unstable_retry).toHaveBeenCalledTimes(1);
  });
});
