"use client";

import { useEffect, useRef, useState } from "react";

import {
  CountdownTrack,
  Dots,
  FullPageMessage,
  StatusBox,
  buttonStyle,
  digestStyle,
  metaStyle,
} from "./FullPageMessage";

/**
 * Shown when the positions page fails to load.
 *
 * Retrying goes through `unstable_retry`, never `reset`. `reset` only
 * clears the boundary's state and re-renders the same RSC payload — and
 * when a Server Component's fetch is what failed, that payload IS the
 * error, so it throws again immediately. The button would look like it
 * does nothing, precisely in the case this page exists for: the backend
 * has just finished waking up and a second request would succeed.
 *
 * The page also retries once on its own. After the backend has slept, the
 * first request times out by construction — 15s timeout against a cold
 * start measured in tens of seconds — so landing here is the ordinary
 * path, not an anomaly, and making the user discover the button is making
 * them absorb a platform trait.
 */

const COUNTDOWN_SECONDS = 10;

/**
 * When auto-retry last fired, or null if it hasn't in this window.
 *
 * Module scope, not component state, because component state here is not
 * reliably preserved OR reliably cleared — it depends on which failure path
 * you are on, and the budget has to hold across both.
 *
 * When the retry throws during render, that render never commits, so React
 * reconciles against the committed tree, finds this same component, and
 * keeps its hooks. When the page is navigated to afresh or reloaded, it
 * mounts clean. A `useRef` guard is therefore blank on some failures and
 * not others, and on the blank ones "retry once" becomes an unbounded loop
 * against a machine that is still starting.
 *
 * A timestamp rather than a boolean: a tab left open all day is the normal
 * case here and the backend sleeps after 15 idle minutes, so second and
 * third cold starts are ordinary. A boolean would make auto-retry useful
 * exactly once per page load. Nothing on the success path can clear this —
 * PositionsTable is not a client component and page.tsx is a Server
 * Component — so elapsed time is the only reset signal available.
 */
let lastAutoRetryAt: number | null = null;

const BUDGET_WINDOW_MS = 5 * 60_000;

function autoRetryAvailable(now: number): boolean {
  return lastAutoRetryAt === null || now - lastAutoRetryAt > BUDGET_WINDOW_MS;
}

/** Test-only: clears the module-level budget between cases.
 *
 * Exported rather than left to `vi.resetModules()` on purpose — resetting
 * modules would give each test a fresh copy of `lastAutoRetryAt`, quietly
 * removing the single-module-instance premise that the budget tests exist
 * to verify. */
export function __resetAutoRetryForTests(): void {
  lastAutoRetryAt = null;
}

export default function ErrorPage({
  error,
  unstable_retry,
}: {
  error: Error & { digest?: string };
  reset: () => void;
  unstable_retry: () => void;
}) {
  const [secondsLeft, setSecondsLeft] = useState<number | null>(() =>
    autoRetryAvailable(Date.now()) ? COUNTDOWN_SECONDS : null,
  );
  // Held in a ref so the manual button can stop the countdown without
  // waiting for the next tick to notice.
  const cancelled = useRef(false);
  // Which error we last fired a retry for. `retrying` is derived from it
  // rather than stored, which is what makes the reset automatic: a new
  // error object means the retry we were waiting on came back failing, and
  // the comparison goes false on its own.
  //
  // That matters because the failure path REUSES this component instead of
  // remounting it — the throw happens during a render that never commits,
  // so React reconciles against the committed tree and keeps our hooks. A
  // plain `retrying` boolean would stay true and leave the button disabled
  // for good, stuck on "重试中" in precisely the case this page exists for.
  // Deriving it avoids needing an effect or a previous-prop ref to undo,
  // both of which this repo's lint rules reject anyway.
  //
  // Not useTransition: unstable_retry already wraps refresh in its own
  // startTransition, so an outer isPending reflects nothing this component
  // scheduled.
  const [retriedFor, setRetriedFor] = useState<Error | null>(null);
  const retrying = retriedFor === error;

  useEffect(() => {
    if (secondsLeft === null || secondsLeft <= 0) return;
    const timer = setInterval(() => {
      setSecondsLeft((n) => (n === null ? null : n - 1));
    }, 1_000);
    return () => clearInterval(timer);
    // Re-armed each second so it stops at zero rather than ticking on into
    // negatives for as long as the page stays open.
  }, [secondsLeft]);

  useEffect(() => {
    if (secondsLeft !== 0 || cancelled.current) return;
    cancelled.current = true;
    lastAutoRetryAt = Date.now();
    setRetriedFor(error);
    unstable_retry();
  }, [secondsLeft, unstable_retry, error]);

  function retryNow() {
    // Cancelling first is what keeps a click during the countdown from
    // producing two requests: one now, one when the timer runs out.
    cancelled.current = true;
    setSecondsLeft(null);
    setRetriedFor(error);
    unstable_retry();
  }

  const counting = secondsLeft !== null && secondsLeft > 0;
  // No countdown on offer and nothing in flight means the automatic
  // attempt is already behind us and did not help. That is the only
  // state that earns the red treatment.
  const spent = !counting && !retrying;

  return (
    <FullPageMessage
      title="连接不上后端"
      body={spent ? "自动重试过一次，还是没取回来。" : "持仓数据没能取回来。页面会自己再试一次。"}
    >
      {retrying ? (
        <StatusBox
          tone="neutral"
          title="正在重试…"
          body="后端如果刚醒过来，这一次就会成功。最多再等 15 秒。"
        />
      ) : spent ? (
        <StatusBox
          tone="danger"
          title="重试之后仍然失败"
          body="这就不像是在唤醒了。可以再点一次重试；如果一直这样，去部署平台看后端服务和 SERVICE_TOKEN 是否正常。"
        />
      ) : (
        <StatusBox
          tone="neutral"
          title="多半是后端在唤醒"
          body="后端休眠后冷启动需要几十秒，而单次请求最多等 15 秒 —— 休眠之后第一次访问超时是常态，不是故障。"
        />
      )}
      {retrying ? <Dots /> : null}
      {counting ? <CountdownTrack fraction={secondsLeft / COUNTDOWN_SECONDS} /> : null}
      <button type="button" onClick={retryNow} disabled={retrying} style={buttonStyle(retrying)}>
        {retrying ? "重试中" : counting ? `${secondsLeft} 秒后自动重试 · 立即重试` : "重试"}
      </button>
      {/* Only the digest survives to production — the message is replaced
          with a generic string — so it is the one thing here worth
          printing. Rendered conditionally: an identifier line with nothing
          after it is worse than no line. */}
      {error.digest ? (
        <p style={metaStyle}>
          错误标识 <span style={digestStyle}>{error.digest}</span> · 用它在服务端日志里定位这次失败。
        </p>
      ) : null}
    </FullPageMessage>
  );
}
