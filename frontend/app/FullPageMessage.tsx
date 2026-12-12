import type { CSSProperties, ReactNode } from "react";

import { MONO, SANS, TOKENS } from "./tokens";

/**
 * The whole-screen state shared by loading.tsx and error.tsx.
 *
 * One component so the two cannot drift into looking like different
 * products: during a cold start the user sees them back to back, and a
 * change of layout between them reads as a change of application.
 *
 * Values come from ./tokens, the same module the console's @theme block is
 * checked against — so these screens cannot drift away from the pages
 * behind them. They stay written as inline styles rather than Tailwind
 * classes: jsdom does not run the Tailwind build, so a class-based rewrite
 * would make every assertion in tokens.test.tsx read an empty string,
 * including the one deciding whether the status box is red or neutral.
 *
 * Referencing the tokens is not the same as following the console's
 * restyling. Anything structural here stays local on purpose.
 *
 * The font stacks fall back to system faces. That matters here more than
 * anywhere else: these screens render during a cold start, possibly before
 * the webfonts have loaded, and must still look like this product.
 */

const page: CSSProperties = {
  background: TOKENS.nav,
  color: TOKENS.navBody,
  fontFamily: SANS,
  minHeight: "100vh",
  display: "flex",
  alignItems: "center",
  justifyContent: "center",
  padding: 32,
};

/**
 * Three pulsing dots.
 *
 * The point of the loading screen is to say "something is happening" during
 * a wait that runs to 15 seconds; a page that says so and then sits
 * perfectly still reads as frozen, which is the impression it exists to
 * prevent. Keyframes need a real stylesheet — inline styles cannot express
 * them — so the rule ships next to the markup that uses it.
 */
export function Dots() {
  return (
    <div style={{ display: "flex", gap: 5, marginBottom: 22 }}>
      <style>{`@keyframes fpm-pulse{0%,80%,100%{opacity:.2}40%{opacity:1}}`}</style>
      {[0, 1, 2].map((i) => (
        <i
          key={i}
          style={{
            width: 6,
            height: 6,
            borderRadius: 99,
            background: TOKENS.brand,
            animation: "fpm-pulse 1.4s ease-in-out infinite",
            animationDelay: `${i * 0.16}s`,
          }}
        />
      ))}
    </div>
  );
}

/** How much of the countdown is left, as a bar. Gives the number in the
 *  button something to point at. */
export function CountdownTrack({ fraction }: { fraction: number }) {
  return (
    <div
      style={{
        height: 2,
        borderRadius: 99,
        background: TOKENS.navLine,
        overflow: "hidden",
        margin: "0 0 10px",
      }}
    >
      <div
        style={{
          height: 2,
          borderRadius: 99,
          background: TOKENS.brand,
          width: `${Math.round(fraction * 100)}%`,
        }}
      />
    </div>
  );
}

export function FullPageMessage({
  title,
  body,
  children,
}: {
  title: string;
  body: string;
  children?: ReactNode;
}) {
  return (
    <main style={page}>
      <div style={{ width: 392, maxWidth: "100%" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 9, marginBottom: 26 }}>
          <div
            style={{
              width: 24,
              height: 24,
              flex: "none",
              borderRadius: 6,
              background: TOKENS.brand,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              font: `600 12px/1 ${MONO}`,
              color: "#fff",
            }}
          >
            $
          </div>
          <div style={{ font: `600 15px/1.2 ${SANS}`, color: TOKENS.navFg }}>Positions</div>
          <div
            style={{
              font: `400 10.5px/1 ${MONO}`,
              color: TOKENS.navDim,
              letterSpacing: ".06em",
              paddingTop: 2,
            }}
          >
            READ-ONLY CONSOLE
          </div>
        </div>

        <h1
          style={{
            margin: "0 0 6px",
            font: `600 22px/1.3 ${SANS}`,
            color: TOKENS.navFg,
            letterSpacing: "-.01em",
          }}
        >
          {title}
        </h1>
        <p style={{ margin: "0 0 22px", font: `400 13px/1.6 ${SANS}`, color: TOKENS.navMuted }}>
          {body}
        </p>
        {children}
      </div>
    </main>
  );
}

/**
 * A bordered note inside the page.
 *
 * `tone` is the load-bearing prop. A cold-start timeout is this deployment
 * behaving normally, so it gets the neutral treatment; red is reserved for
 * "we already retried and it did not help", where it actually carries
 * information. Opening in red would put a warning in front of the owner
 * every morning for something that is working as designed.
 */
export function StatusBox({
  tone,
  title,
  body,
}: {
  tone: "neutral" | "danger";
  title: string;
  body: string;
}) {
  const danger = tone === "danger";
  return (
    <div
      data-status-box
      style={{
        borderStyle: "solid",
        borderWidth: 1,
        borderColor: danger ? TOKENS.dangerBd : TOKENS.navLine2,
        background: danger ? TOKENS.dangerBg : TOKENS.navLine,
        borderRadius: 8,
        padding: "12px 13px",
        marginBottom: 16,
      }}
    >
      <div
        style={{
          font: `500 13px/1.4 ${SANS}`,
          marginBottom: 3,
          color: danger ? TOKENS.dangerFg : TOKENS.navBody,
        }}
      >
        {title}
      </div>
      <div style={{ font: `400 12px/1.6 ${SANS}`, color: TOKENS.navMuted }}>{body}</div>
    </div>
  );
}

export const buttonStyle = (disabled: boolean): CSSProperties => ({
  display: "flex",
  alignItems: "center",
  justifyContent: "center",
  width: "100%",
  height: 44,
  borderRadius: 8,
  border: 0,
  cursor: disabled ? "default" : "pointer",
  font: `500 14px/1 ${SANS}`,
  background: disabled ? TOKENS.navLine : TOKENS.brand,
  color: disabled ? TOKENS.navMuted : "#fff",
});

export const metaStyle: CSSProperties = {
  marginTop: 18,
  paddingTop: 16,
  borderTop: `1px solid ${TOKENS.navLine}`,
  font: `400 11.5px/1.6 ${SANS}`,
  color: TOKENS.muted,
};

export const digestStyle: CSSProperties = {
  font: `400 11.5px/1 ${MONO}`,
  color: TOKENS.navDim,
  letterSpacing: ".02em",
};
