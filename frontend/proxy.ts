/**
 * HTTP Basic auth in front of everything.
 *
 * This app has no users. The owner's SERVICE_TOKEN lives server-side and
 * every Server Component fetch carries it, so the backend has a door. The
 * browser did not: opening the production URL rendered the real portfolio
 * for whoever asked. "Single user" had been implemented as "never ask who
 * you are", and a Vercel hostname is not a secret — every one of them is
 * published in certificate transparency logs.
 *
 * WHY THIS FILE IS CALLED proxy.ts. Next 16 renamed Middleware to Proxy.
 * A file named `middleware.ts` is not loaded, and nothing says so: the build
 * succeeds and the site stays open. A test asserts the filename for that
 * reason — no behavioural test can catch a file the framework never reads.
 *
 * WHAT THIS IS NOT. Next's own documentation says Proxy "should not be used
 * as a full session management or authorization solution", and that is
 * right: this is one gate at the network boundary, not per-request
 * authorization inside each Server Function. It suits an application with
 * exactly one principal and nothing to distinguish between. If this app ever
 * grows a second user, or an endpoint that should be reachable by anything
 * other than the owner's browser, this is the wrong shape and should be
 * replaced rather than extended.
 *
 * NO MATCHER, DELIBERATELY. Without one, Proxy runs on every request
 * including `_next/static` and `public/`. For a site whose entire content is
 * private that is the point: a matcher here is a list of things NOT behind
 * the gate, and every future route would have to remember to stay off it.
 * The cost is that assets are challenged too, which browsers handle by
 * replaying the credentials they already hold.
 */

import { createHash, timingSafeEqual } from "node:crypto";
import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

const REALM = "stock-positions";

/** Constant-time equality that does not leak length either.
 *
 * `timingSafeEqual` throws on unequal lengths, so comparing raw secrets
 * would either crash or force a length check that leaks the length. Digests
 * are always 32 bytes.
 */
function sameSecret(a: string, b: string): boolean {
  const digest = (s: string) => createHash("sha256").update(s, "utf8").digest();
  return timingSafeEqual(digest(a), digest(b));
}

function challenge(): NextResponse {
  return new NextResponse("Authentication required.", {
    status: 401,
    headers: {
      "WWW-Authenticate": `Basic realm="${REALM}", charset="UTF-8"`,
      // Nothing behind this gate should ever be held by a shared cache, and
      // a 401 least of all.
      "Cache-Control": "no-store",
    },
  });
}

/** The credentials in an `Authorization: Basic` header, or null.
 *
 * Returns null for every malformed shape rather than throwing. A thrown
 * error inside Proxy is a 500, and a 500 on a bad header is a way to tell
 * "this host has a gate" apart from "this host does not" without knowing
 * any password.
 */
function parseBasic(header: string | null): { user: string; password: string } | null {
  if (header === null) return null;
  const [scheme, encoded] = header.split(" ", 2);
  if (scheme?.toLowerCase() !== "basic" || !encoded) return null;

  let decoded: string;
  try {
    decoded = Buffer.from(encoded, "base64").toString("utf8");
  } catch {
    return null;
  }

  // Split on the FIRST colon only: a password may contain colons, a
  // username may not.
  const separator = decoded.indexOf(":");
  if (separator < 0) return null;
  return {
    user: decoded.slice(0, separator),
    password: decoded.slice(separator + 1),
  };
}

export function proxy(request: NextRequest): NextResponse {
  const user = process.env.BASIC_AUTH_USER;
  const password = process.env.BASIC_AUTH_PASSWORD;

  // Fail CLOSED. The tempting alternative — no password configured, so let
  // everyone through — turns a typo in the dashboard into a silently open
  // site that looks exactly like a working one. The same lesson is already
  // written down in this repo about DATABASE_URL falling back to localhost.
  // An empty string counts as missing: it is what an unset variable looks
  // like once a deploy pipeline has interpolated it.
  if (!user || !password) return challenge();

  const offered = parseBasic(request.headers.get("authorization"));
  if (offered === null) return challenge();

  // Both compared, and both in constant time. Checking the user first and
  // returning early would answer "is this a valid username" on its own.
  const userOk = sameSecret(offered.user, user);
  const passwordOk = sameSecret(offered.password, password);
  if (!userOk || !passwordOk) return challenge();

  return NextResponse.next();
}
