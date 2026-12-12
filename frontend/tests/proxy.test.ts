/**
 * The gate in front of the whole site.
 *
 * This app has no users. A single owner's SERVICE_TOKEN lives server-side and
 * every Server Component fetch carries it, so the BACKEND has a door —— and
 * the browser walked straight past it. Anyone who opened the production URL
 * got the real portfolio rendered for them, because "single user" had been
 * implemented as "never ask who you are".
 *
 * TWO TRAPS THIS FILE EXISTS TO HOLD SHUT.
 *
 * 1. Next 16 renamed Middleware to Proxy. A file called `middleware.ts` is
 *    IGNORED —— no error, no warning, the build passes and the site stays
 *    open. So one test asserts the filename itself, statically. No amount of
 *    behavioural testing of an imported module can catch a file the
 *    framework never loads.
 *
 * 2. A missing password variable must DENY. The tempting shape is "no
 *    password configured, so let everyone through" —— which turns a typo in
 *    the Vercel dashboard into a silently open site, indistinguishable from
 *    a working one. This repo has the same lesson written down about
 *    DATABASE_URL falling back to localhost.
 */

import { describe, it, expect, beforeEach, afterEach } from "vitest";
import { readdirSync } from "node:fs";
import path from "node:path";
import { NextRequest } from "next/server";

import * as proxyModule from "@/proxy";
import { proxy } from "@/proxy";

const ROOT = path.resolve(__dirname, "..");

const USER = "owner";
const PASSWORD = "correct horse battery staple";

function request(credentials?: string): NextRequest {
  const headers = new Headers();
  if (credentials !== undefined) {
    headers.set("authorization", `Basic ${btoa(credentials)}`);
  }
  return new NextRequest("https://example.test/overview", { headers });
}

let saved: Record<string, string | undefined>;

beforeEach(() => {
  saved = {
    user: process.env.BASIC_AUTH_USER,
    password: process.env.BASIC_AUTH_PASSWORD,
  };
  process.env.BASIC_AUTH_USER = USER;
  process.env.BASIC_AUTH_PASSWORD = PASSWORD;
});

afterEach(() => {
  // Restore rather than delete: another test file in the same worker would
  // otherwise inherit whatever this one left behind.
  for (const [key, value] of [
    ["BASIC_AUTH_USER", saved.user],
    ["BASIC_AUTH_PASSWORD", saved.password],
  ] as const) {
    if (value === undefined) delete process.env[key];
    else process.env[key] = value;
  }
});

describe("the file the framework actually loads", () => {
  it("is named proxy.ts, because Next 16 ignores middleware.ts", () => {
    const names = readdirSync(ROOT);
    expect(names).toContain("proxy.ts");
    // Not merely "proxy.ts exists". A leftover middleware.ts would read as a
    // second gate to anyone skimming the tree, and it is not one.
    expect(names).not.toContain("middleware.ts");
    expect(names).not.toContain("middleware.js");
  });
});

describe("proxy, with a password configured", () => {
  it("challenges a request that carries no credentials", async () => {
    const res = await proxy(request());
    expect(res.status).toBe(401);
    expect(res.headers.get("www-authenticate")).toMatch(/^Basic /);
  });

  it("rejects the right user with the wrong password", async () => {
    const res = await proxy(request(`${USER}:wrong`));
    expect(res.status).toBe(401);
  });

  it("rejects the wrong user with the right password", async () => {
    const res = await proxy(request(`intruder:${PASSWORD}`));
    expect(res.status).toBe(401);
  });

  it("lets the owner through", async () => {
    const res = await proxy(request(`${USER}:${PASSWORD}`));
    expect(res.status).toBe(200);
    expect(res.headers.get("www-authenticate")).toBeNull();
  });

  it("rejects a malformed Authorization header without throwing", async () => {
    const headers = new Headers({ authorization: "Basic !!!not-base64!!!" });
    const res = await proxy(
      new NextRequest("https://example.test/", { headers }),
    );
    expect(res.status).toBe(401);
  });

  it("rejects a non-Basic scheme", async () => {
    const headers = new Headers({ authorization: "Bearer some-token" });
    const res = await proxy(
      new NextRequest("https://example.test/", { headers }),
    );
    expect(res.status).toBe(401);
  });
});

describe("what the challenge itself is allowed to be", () => {
  // The rejection is a protocol answer, not an application one. Routing it
  // through error.tsx would put an unauthenticated request inside the React
  // tree and hand it to the automatic retry that exists for a cold backend
  // — retrying a request that has no credentials, forever, and moving the
  // gate inside the application while it does.
  it("carries no application shell", async () => {
    const res = await proxy(request());
    const body = await res.text();
    for (const marker of ["<html", "<body", "__next", "ConsoleShell"]) {
      expect(body).not.toContain(marker);
    }
    expect(res.headers.get("content-type") ?? "").not.toContain("text/html");
  });

  it("forbids shared caches from keeping it", async () => {
    const res = await proxy(request());
    expect(res.headers.get("cache-control")).toContain("no-store");
  });
});

describe("what the gate covers", () => {
  it("challenges a static asset too", async () => {
    const res = await proxy(
      new NextRequest("https://example.test/_next/static/chunks/main.js"),
    );
    expect(res.status).toBe(401);
  });

  // The reason there is no matcher, asserted rather than only explained.
  //
  // A matcher is a list of paths NOT behind the gate, and every route added
  // afterwards has to remember to stay off it. Nothing about adding one
  // fails: the site simply serves those paths to everyone. This assertion
  // is the only thing standing between that and a one-line diff.
  it("exports no matcher, so a new route is covered without being listed", () => {
    const config = (proxyModule as { config?: { matcher?: unknown } }).config;
    if (config !== undefined) {
      expect(config.matcher).toBeUndefined();
    }
    expect(config).toBeUndefined();
  });
});

describe("proxy, misconfigured", () => {
  // Each of these is the failure that looks like success: the site serves
  // every page to everyone and nothing anywhere reports a problem.
  it("denies when the password variable is missing", async () => {
    delete process.env.BASIC_AUTH_PASSWORD;
    const res = await proxy(request(`${USER}:${PASSWORD}`));
    expect(res.status).not.toBe(200);
  });

  it("denies when the user variable is missing", async () => {
    delete process.env.BASIC_AUTH_USER;
    const res = await proxy(request(`${USER}:${PASSWORD}`));
    expect(res.status).not.toBe(200);
  });

  it("denies when the password is set to the empty string", async () => {
    process.env.BASIC_AUTH_PASSWORD = "";
    const res = await proxy(request(`${USER}:`));
    expect(res.status).not.toBe(200);
  });
});
