/**
 * The design tokens exist in two places and must not drift apart.
 *
 * `app/tokens.ts` is what TypeScript reads; the `@theme` block in
 * `globals.css` is what Tailwind reads. Neither can be generated from the
 * other without adding a build step, so this test is the only thing holding
 * them together.
 *
 * That matters more than it looks. error.tsx and loading.tsx keep their
 * values inline — jsdom does not run the Tailwind build, so a class-based
 * rewrite would make every existing token assertion in tokens.test.tsx read
 * an empty string, including the one that decides whether the status box is
 * red or neutral. Keeping them inline means the hexes are duplicated, and a
 * duplicate that drifts shows up as "the error page and the console look
 * like two different products" with nothing failing anywhere.
 */

import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { CATEGORICAL, MONO, SANS, TOKENS } from "@/app/tokens";

const GLOBALS = readFileSync(join(process.cwd(), "app", "globals.css"), "utf8");

/** `navLine` -> `--color-nav-line`. The mapping is mechanical so a new token
 *  cannot be added to one side without this test noticing. */
function cssVar(key: string): string {
  return "--color-" + key.replace(/[A-Z]/g, (c) => "-" + c.toLowerCase());
}

function declaredInCss(name: string): string | null {
  const m = GLOBALS.match(new RegExp(`${name}\\s*:\\s*([^;]+);`));
  return m ? m[1].trim() : null;
}

describe("design tokens", () => {
  it("declares every token from tokens.ts in the @theme block", () => {
    const missing = Object.keys(TOKENS).filter((k) => declaredInCss(cssVar(k)) === null);
    expect(missing).toEqual([]);
  });

  it.each(Object.entries(TOKENS))("%s has the same value in both places", (key, value) => {
    expect(declaredInCss(cssVar(key))).toBe(value);
  });

  it("declares no console token in CSS that tokens.ts does not know about", () => {
    const inCss = [...GLOBALS.matchAll(/(--color-[a-z0-9-]+)\s*:/g)].map((m) => m[1]);
    const known = new Set(Object.keys(TOKENS).map(cssVar));
    expect(inCss.filter((n) => !known.has(n))).toEqual([]);
  });

  it("keeps the font stacks identical apart from the webfont at the front", () => {
    // Same drift risk as the colours, and the same reason it cannot be
    // generated: TS names the webfont literally ("Noto Sans SC") because
    // error.tsx renders before next/font's CSS variable is guaranteed to
    // exist, while the @theme block goes through --font-noto-sans-sc. Only
    // the head differs; the system fallbacks behind it must not.
    const fallbacksOf = (s: string) =>
      s.split(",").slice(1).map((p) => p.trim().replace(/["']/g, ""));

    const cssSans = declaredInCss("--font-sans")!;
    const cssMono = declaredInCss("--font-mono")!;
    expect(fallbacksOf(cssSans)).toEqual(fallbacksOf(SANS));
    expect(fallbacksOf(cssMono)).toEqual(fallbacksOf(MONO));
  });

  it("puts the tokens inside an @theme block so Tailwind actually picks them up", () => {
    // A :root block would satisfy every assertion above and generate no
    // utility classes at all -- the tokens would be "consistent" and
    // completely unused.
    expect(GLOBALS).toMatch(/@theme\s*\{/);
  });

  it("keeps the categorical palette off every semantic colour", () => {
    // The distribution rings need colours that mean nothing. Green means
    // "up" in this console, red means "down", amber means "stale" -- a
    // category painted in any of them reads as a judgement about that
    // category.
    //
    // Asserting the KEYS differ would be trivially true and prove nothing;
    // it is the VALUES that reach the screen.
    // Widened to string[] deliberately. `as const` makes these literal
    // types, and tsc then rejects the comparison as provably false -- which
    // is true of the values checked in today, and says nothing about the
    // ones someone edits in tomorrow. The check has to survive at runtime.
    const semantic: string[] = [TOKENS.brand, TOKENS.gain, TOKENS.loss,
                                TOKENS.warnBg, TOKENS.warnFg, TOKENS.warnBd];
    const collisions = CATEGORICAL.filter((c) => semantic.includes(c));

    expect(collisions).toEqual([]);
  });

  it("draws the categorical palette from tokens.ts, so the equality test above covers it", () => {
    // CATEGORICAL must be built out of TOKENS entries rather than declared
    // beside them: the it.each above iterates TOKENS, so a palette living
    // outside it would never be checked against the CSS at all.
    const known = new Set(Object.values(TOKENS));
    expect(CATEGORICAL.filter((c) => !known.has(c))).toEqual([]);
  });
});
