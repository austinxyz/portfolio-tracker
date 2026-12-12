/**
 * The full-page screens must use the same values the console does.
 *
 * error.tsx and loading.tsx keep their styles inline — see
 * tokens-consistency.test.ts for why they cannot become Tailwind classes.
 * Inline means the hexes could drift from the console's tokens, and the
 * symptom of that drift is not a failure anywhere: it is the error page
 * quietly starting to look like a different product than the page behind
 * it, which is the exact thing FullPageMessage was written to prevent.
 *
 * These assertions pass the moment they are written, because the values
 * already agree. That makes them worthless on their own — a mutation probe
 * is what establishes they have teeth. Changing TOKENS.nav alone must
 * redden the first case here and nothing else.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import { FullPageMessage, StatusBox } from "@/app/FullPageMessage";
import { TOKENS } from "@/app/tokens";

// vitest runs with globals: false, so testing-library's auto-cleanup never
// registers. Without this the previous case's DOM is still mounted and the
// next query finds it.
afterEach(cleanup);

function rgb(hex: string): string {
  const n = parseInt(hex.slice(1), 16);
  return `rgb(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255})`;
}

describe("FullPageMessage against the console tokens", () => {
  it("uses the dark surface token as the page background", () => {
    render(<FullPageMessage title="t" body="b" />);
    const main = screen.getByRole("main");
    expect(getComputedStyle(main).background).toContain(rgb(TOKENS.nav));
  });

  it("uses the brand token for the logo mark", () => {
    const { container } = render(<FullPageMessage title="t" body="b" />);
    const mark = [...container.querySelectorAll("div")].find(
      (d) => d.textContent === "$",
    );
    expect(mark).toBeDefined();
    expect(getComputedStyle(mark!).background).toContain(rgb(TOKENS.brand));
  });

  it("uses the danger tokens only for the danger tone", () => {
    render(<StatusBox tone="danger" title="t" body="b" />);
    const box = document.querySelector("[data-status-box]")!;
    expect(getComputedStyle(box).borderColor).toBe(rgb(TOKENS.dangerBd));
  });

  it("uses the neutral tokens for the neutral tone", () => {
    render(<StatusBox tone="neutral" title="t" body="b" />);
    const box = document.querySelector("[data-status-box]")!;
    expect(getComputedStyle(box).borderColor).toBe(rgb(TOKENS.navLine2));
    expect(getComputedStyle(box).background).toContain(rgb(TOKENS.navLine));
  });

  it("shares one font stack with the console rather than declaring its own", () => {
    render(<FullPageMessage title="t" body="b" />);
    const main = screen.getByRole("main");
    expect(getComputedStyle(main).fontFamily).toContain("Noto Sans SC");
  });
});
