/**
 * app/error.tsx — what the user sees when the positions fetch fails.
 *
 * The assertion that matters most is that retrying calls `unstable_retry`
 * and not `reset`. Both make the button look responsive, so a test that
 * only checks "clicking does something" passes either way. Only one of
 * them refetches: `reset` just blanks the boundary's state, and for a
 * failed Server Component fetch the error IS the payload, so the same
 * payload re-renders and throws again on the spot.
 */

import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import ErrorPage from "@/app/error";

// vitest.config sets globals:false, so @testing-library never registers its
// automatic afterEach cleanup. Without this, one test's DOM is still mounted
// while the next one queries — and "assert the digest line is absent" then
// finds the previous test's digest line and fails for the wrong reason.
afterEach(cleanup);

function renderError(overrides: Partial<Parameters<typeof ErrorPage>[0]> = {}) {
  const reset = vi.fn();
  const unstable_retry = vi.fn();
  const error = Object.assign(new Error("boom"), { digest: undefined });
  render(
    <ErrorPage error={error} reset={reset} unstable_retry={unstable_retry} {...overrides} />,
  );
  return { reset, unstable_retry };
}

describe("error page", () => {
  it("retries by refetching, not by resetting the boundary", () => {
    const { reset, unstable_retry } = renderError();

    fireEvent.click(screen.getByRole("button", { name: /重试/ }));

    expect(unstable_retry).toHaveBeenCalled();
    expect(reset).not.toHaveBeenCalled();
  });

  it("shows the digest so it can be matched against server logs", () => {
    renderError({
      error: Object.assign(new Error("boom"), { digest: "a1b2c3d4e5f60789" }),
    });

    expect(screen.getByText(/a1b2c3d4e5f60789/)).toBeInTheDocument();
  });

  it("renders no identifier line at all when there is no digest", () => {
    renderError({ error: Object.assign(new Error("boom"), { digest: undefined }) });

    expect(screen.queryByText(/错误标识/)).not.toBeInTheDocument();
  });

  it("says the same thing whether or not the message survived to production", () => {
    /**
     * In production Next replaces a Server Component's error.message with a
     * generic string and keeps only the digest. Copy that sorts on message
     * therefore reads perfectly in `npm run dev` and collapses to one
     * sentence once deployed — the failure is invisible until it ships.
     */
    const devMessage = "timeout fetching http://localhost:8000/api/positions after 15000ms";
    const prodMessage = "An error occurred in the Server Components render.";

    const { container: devDom } = render(
      <ErrorPage
        error={Object.assign(new Error(devMessage), { digest: "d" })}
        reset={vi.fn()}
        unstable_retry={vi.fn()}
      />,
    );
    const devText = devDom.textContent;

    const { container: prodDom } = render(
      <ErrorPage
        error={Object.assign(new Error(prodMessage), { digest: "d" })}
        reset={vi.fn()}
        unstable_retry={vi.fn()}
      />,
    );

    expect(prodDom.textContent).toBe(devText);
    expect(devText).not.toContain(devMessage);
  });
});
