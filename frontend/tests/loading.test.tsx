/**
 * The retrying state on the error page, and app/loading.tsx.
 *
 * These belong together because of one fact: `unstable_retry` wraps
 * `refresh()` in `startTransition`, and React keeps the already-visible UI
 * through a transition instead of swapping in a Suspense fallback. So
 * loading.tsx does NOT appear while a retry is in flight — the error page
 * has to own that state itself, or the user clicks and sees nothing change.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import ErrorPage, { __resetAutoRetryForTests } from "@/app/error";
import Loading from "@/app/loading";

afterEach(cleanup);
beforeEach(() => {
  __resetAutoRetryForTests();
});

describe("retrying state", () => {
  it("says it is retrying and stops the button firing again", () => {
    render(
      <ErrorPage
        error={Object.assign(new Error("boom"), { digest: "d" })}
        reset={vi.fn()}
        // A retry that never settles is exactly the case being tested: the
        // backend is cold-starting and the request is still in flight.
        unstable_retry={() => {}}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /重试/ }));

    expect(screen.getByText(/正在重试/)).toBeInTheDocument();
    expect(screen.getByRole("button")).toBeDisabled();
  });

  it("becomes usable again when the retry fails and a new error arrives", () => {
    /**
     * The failure path does NOT remount this component. `reset` blanks the
     * boundary's error and renders children, the children throw during that
     * render, and the render never commits — so React reconciles against the
     * tree that IS committed, which still contains this component. Same type,
     * same position: hook state is kept.
     *
     * So `retrying` survives, and without clearing it the button stays
     * disabled forever — stuck in "重试中" in exactly the situation this page
     * exists for, a backend that is still cold after the first attempt. The
     * only way out for the user would be a hard reload.
     */
    const { rerender } = render(
      <ErrorPage
        error={Object.assign(new Error("first"), { digest: "d1" })}
        reset={vi.fn()}
        unstable_retry={() => {}}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: /重试/ }));
    expect(screen.getByRole("button")).toBeDisabled();

    rerender(
      <ErrorPage
        error={Object.assign(new Error("second"), { digest: "d2" })}
        reset={vi.fn()}
        unstable_retry={() => {}}
      />,
    );

    expect(screen.getByRole("button")).not.toBeDisabled();
  });
});

describe("loading page", () => {
  it("says what it is waiting for", () => {
    render(<Loading />);

    expect(screen.getByText(/正在连接后端/)).toBeInTheDocument();
  });

  it("is not a skeleton of the positions table", () => {
    /**
     * console-shell replaces that table wholesale, so a skeleton shaped
     * like it would be rewritten in the next change. This asserts the
     * absence rather than trusting the intent.
     */
    const { container } = render(<Loading />);

    expect(container.querySelector("table")).toBeNull();
    expect(screen.queryByText("代码")).not.toBeInTheDocument();
    expect(screen.queryByText("市值")).not.toBeInTheDocument();
  });
});
