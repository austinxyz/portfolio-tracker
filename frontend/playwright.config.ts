import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end, in a real browser, against the real Next server.
 *
 * These exist for the things the vitest suite structurally cannot reach.
 * jsdom does not lay anything out, so every requirement phrased in pixels
 * -- the ring is 280 and shrinks to 200, the page does not scroll
 * sideways, the panel does not overflow -- was verified by hand up to now,
 * and a hand check is not a check that runs again next week. Rows growing
 * from 46px to 53px once shipped in this repo with 46 green tests.
 *
 * WHAT THEY DO NOT DO is re-test the arithmetic. Shares, denominators and
 * fold behaviour are pinned in the vitest suite against fixtures chosen to
 * separate the cases; asserting them again here against whatever the
 * database currently holds would be slower and weaker. So these specs
 * assert INVARIANTS that hold for any data -- every dot matches its own
 * arc, the arcs sum to a whole ring, nothing overflows -- and never a
 * literal amount.
 *
 * THE GATE. proxy.ts fails closed, so a browser reaches nothing without
 * credentials. Rather than hand the suite the owner's real password, the
 * webServer below is started with a throwaway pair, which the shell
 * environment supplies and .env.local therefore does not override. That is
 * asserted, not assumed: gate.spec.ts checks that a wrong password is
 * refused, which is the only thing separating "the gate let us in" from
 * "the gate was never on".
 */

const PORT = Number(process.env.E2E_PORT ?? 3100);
const BASE_URL = `http://localhost:${PORT}`;

/** Credentials that exist only for this local run. Overridable so CI can
 *  supply its own; never the owner's real pair. */
export const E2E_USER = process.env.E2E_BASIC_AUTH_USER ?? "verify";
export const E2E_PASSWORD = process.env.E2E_BASIC_AUTH_PASSWORD ?? "verify-only-local";

export default defineConfig({
  testDir: "./e2e",
  // The backend is a cold-start-prone free tier in production and a
  // separate process locally; a stingy timeout here reads exactly like a
  // broken feature.
  timeout: 60_000,
  expect: { timeout: 15_000 },
  forbidOnly: !!process.env.CI,
  retries: 0,
  reporter: process.env.CI ? "list" : [["list"]],
  use: {
    baseURL: BASE_URL,
    httpCredentials: { username: E2E_USER, password: E2E_PASSWORD },
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    // Next 16 refuses a second dev server from the same directory, so an
    // already-running one is reused rather than fought with.
    //
    // The credentials travel in `env`, NOT inside a `node -e` string. The
    // previous form assigned them in evaluated source, and the quotes
    // JSON.stringify produced were stripped by the Windows shell, leaving
    // `process.env.BASIC_AUTH_USER=verify` -- a bare identifier and a
    // ReferenceError. It never surfaced because `reuseExistingServer` kept
    // finding a dev server someone had already started by hand, so the
    // command was not run. On a machine with nothing running -- CI, or a
    // clean checkout -- the suite could not start at all.
    //
    // Node 24 will not spawn a .cmd shim without a shell, so this goes at
    // Next's own entry point rather than the `next` wrapper.
    command: `node node_modules/next/dist/bin/next dev --port ${PORT}`,
    env: {
      BASIC_AUTH_USER: E2E_USER,
      BASIC_AUTH_PASSWORD: E2E_PASSWORD,
    },
    url: BASE_URL,
    reuseExistingServer: true,
    timeout: 120_000,
  },
});
