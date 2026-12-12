/**
 * Structural guards for the composition page.
 *
 * Both are static, and neither is reachable by a rendering test: a route
 * missing from the sidebar renders perfectly on its own, and a layout that
 * fetches renders perfectly until the backend is cold.
 */

import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const read = (...parts: string[]) =>
  readFileSync(join(process.cwd(), ...parts), "utf8");

describe("the sidebar", () => {
  it("offers the composition page", () => {
    expect(read("app", "ConsoleShell.tsx")).toContain('href: "/composition"');
  });
});

describe("the root layout stays a document shell", () => {
  it("fetches nothing", () => {
    // Next's error boundary does NOT wrap the layout at its own level, and
    // error.tsx renders as that layout's child. A fetch here would let a
    // cold-start throw escape error.tsx into the framework's built-in 500
    // page, taking the automatic retry with it.
    //
    // Static, because no rendering test reaches it: everything looks right
    // until the backend is asleep.
    const layout = read("app", "layout.tsx");
    expect(layout).not.toContain("lib/api");
    expect(layout).not.toMatch(/\bfetch\(/);
  });
});

describe("the page is dynamic and never pre-rendered", () => {
  it("declares force-dynamic and no revalidate", () => {
    // A revalidate value makes Next pre-render the route at build time,
    // and the server-side fetch really goes out during the build -- so a
    // deploy fails whenever the backend happens to be asleep,
    // intermittently and unrelated to the code being deployed.
    const page = read("app", "composition", "page.tsx");
    expect(page).toContain('export const dynamic = "force-dynamic"');
    expect(page).not.toMatch(/export const revalidate/);
  });
});
