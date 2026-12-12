import { test, expect } from "@playwright/test";
import { E2E_USER, E2E_PASSWORD } from "../playwright.config";

/**
 * The gate in front of everything.
 *
 * Every other spec in this directory arrives holding credentials, so every
 * other spec would pass just as happily against a site with no gate at
 * all. This file is what makes those passes mean something.
 *
 * A fail-closed gate looks identical from outside whether it is configured
 * correctly or not configured at all -- both answer 401, with the same
 * headers. So neither half is sufficient alone: the refusals prove there
 * is a lock, and the admission proves it is the lock we think it is rather
 * than an unlocked door.
 */

test.describe("basic auth", () => {
  /** A request that genuinely carries no credentials.
   *
   * Not Playwright's `request` API, and not `request.newContext()` either.
   * Both inherit `httpCredentials` from the config's `use` block, and
   * Playwright answers a 401 challenge with them automatically -- so a
   * probe made through either can never be anonymous, whatever is done to
   * the Authorization header. Two earlier versions of this test suppressed
   * the header, got 200 and 404 back, and read exactly like "the gate is
   * open". Plain fetch has nothing to replay. */
  const anonymousGet = (baseURL: string, path: string) =>
    fetch(new URL(path, baseURL), { redirect: "manual" });

  test("refuses a request with no credentials", async ({ baseURL }) => {
    const res = await anonymousGet(baseURL!, "/accounts");

    expect(res.status).toBe(401);
    expect(res.headers.get("www-authenticate")).toContain("Basic");
  });

  test("refuses a wrong password", async ({ request }) => {
    const wrong = Buffer.from(`${E2E_USER}:definitely-not-it`).toString("base64");
    const res = await request.get("/accounts", {
      headers: { Authorization: `Basic ${wrong}` },
      failOnStatusCode: false,
    });
    expect(res.status()).toBe(401);
  });

  test("admits the configured pair", async ({ request }) => {
    // The control. Without this the two refusals above are equally
    // consistent with a gate that admits nobody because nothing is
    // configured -- which is what an unset variable in a dashboard looks
    // like, and is indistinguishable from working.
    const right = Buffer.from(`${E2E_USER}:${E2E_PASSWORD}`).toString("base64");
    const res = await request.get("/accounts", {
      headers: { Authorization: `Basic ${right}` },
      failOnStatusCode: false,
    });
    expect(res.status()).toBe(200);
  });

  test("covers static assets too, having no matcher", async ({ baseURL }) => {
    // proxy.ts deliberately declares no matcher: a matcher is a list of
    // things NOT behind the gate, and every future route would have to
    // remember to stay off it. Adding one would not fail any behavioural
    // test that calls the function directly, because the filtering happens
    // before Next loads the file at all.
    // 401 and NOT 404: the gate has to answer before the router decides
    // whether the file exists. A 404 would mean the request reached the
    // static handler, i.e. that this path sits outside the gate.
    const res = await anonymousGet(baseURL!, "/_next/static/does-not-exist.js");

    expect(res.status).toBe(401);
  });
});
