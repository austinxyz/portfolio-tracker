/**
 * The console's design tokens, lifted from Portfolio Console.dc.html.
 *
 * This is the TypeScript half. The other half is the `@theme` block in
 * globals.css, which is what Tailwind compiles into utility classes.
 * tests/tokens-consistency.test.ts asserts the two agree, key by key --
 * neither can be generated from the other without adding a build step, and
 * a silent drift between them looks like "the error page and the console
 * are two different products" rather than like a failure.
 *
 * Naming maps mechanically: `navLine` here is `--color-nav-line` there.
 *
 * Note the page is LIGHT (`page`) and only the sidebar is dark (`nav`).
 * The full-page error and loading screens use the dark side, which is why
 * they share `nav` / `navFg` / `line` with the sidebar rather than owning
 * their own values.
 */
export const TOKENS = {
  // ---- light side: the console itself ----
  page: "#f1f5f9",
  surface: "#ffffff",
  surface2: "#f8fafc",
  ink: "#020817",
  muted: "#64748b",
  muted2: "#94a3b8",
  hair: "#e2e8f0",
  hair2: "#f1f5f9",

  // ---- dark side: sidebar, and the full-page error/loading screens ----
  nav: "#0f172a",
  navLine: "#1e293b",
  navFg: "#f8fafc",
  navBody: "#e2e8f0",
  navMuted: "#94a3b8",
  navDim: "#475569",
  navEdge: "#020817",
  navLine2: "#334155",

  // ---- semantic ----
  brand: "#16a34a",
  gain: "#15803d",
  loss: "#ce2222",
  sel: "#f0fdf4",

  // Stale quote / missing quote. Amber rather than red on purpose: a stale
  // price is the normal state of this deployment (nothing calls
  // refresh_prices automatically), not a fault.
  warnBg: "#fef3c7",
  warnFg: "#92400e",
  warnBd: "#f59e0b",

  // Reserved for "we already retried and it did not help" on the error
  // screen. Red here carries information precisely because the ordinary
  // cold-start timeout does not use it.
  dangerBd: "#7f1d1d",
  dangerBg: "rgba(206,34,34,.14)",
  dangerFg: "#fca5a5",

  // ---- categorical ----
  //
  // The console's first palette that means NOTHING. Every colour above
  // carries a judgement -- green is "up", red is "down", amber is "stale" --
  // and a bucket or an account painted in one of them would read as a claim
  // about that group rather than as a way to tell it from its neighbour.
  // Until this round nothing needed them: AccountBars paints every bar the
  // same brand green and tells them apart by label and length.
  //
  // Distinct hues rather than one hue's ramp, chosen by the owner: adjacent
  // slices separate better. The cost is that ORDER CARRIES NO MEANING here
  // (a lightness ramp would have encoded size), and that blue and violet sit
  // close together for a red-green colour-blind reader.
  cat1: "#0f766e",
  cat2: "#1d4ed8",
  cat3: "#7c3aed",
  cat4: "#0891b2",
  cat5: "#4f46e5",
  cat6: "#0e7490",
  cat7: "#6d28d9",

  // The "other N" segment a ring falls back to when there are more groups
  // than categorical colours. Neutral on purpose: it is not a category, and
  // an eighth hue would read as one. It also must not be mistaken for the
  // warn amber, which means "attend to this" rather than "several things".
  rest: "#cbd5e1",
} as const;

/**
 * The categorical palette, in the order slices are assigned.
 *
 * Built out of TOKENS on purpose: the `it.each(Object.entries(TOKENS))` in
 * tokens-consistency iterates that object, so a palette declared beside it
 * would never be checked against globals.css at all.
 *
 * Seven entries because there are seven buckets. Accounts reuse the same
 * list, and production has eight of them.
 *
 * Nothing wraps around this list any more. It used to, back when every
 * ring carried a legend naming each slice -- a repeated colour was
 * readable then, because the name was right there. The rings added beside
 * the tables have NO legend: a coloured dot on each row is the only thing
 * tying a row to an arc, so two arcs in one colour leave a reader with no
 * way to tell which row an arc belongs to. Past seven groups the largest
 * keep their colour and the tail becomes one neutral segment; see
 * `ringSegments` in app/palette.ts, which is the only thing that should be
 * assigning from this list.
 */
export const CATEGORICAL = [
  TOKENS.cat1, TOKENS.cat2, TOKENS.cat3, TOKENS.cat4,
  TOKENS.cat5, TOKENS.cat6, TOKENS.cat7,
] as const;

/**
 * Font stacks with system fallbacks.
 *
 * The fallbacks are load-bearing, not decoration: error.tsx and loading.tsx
 * can render before the webfonts have loaded — that is the entire scenario
 * they exist for — and must still look like this product rather than like
 * the browser default.
 */
export const SANS =
  '"Noto Sans SC", system-ui, -apple-system, "Segoe UI", sans-serif';
export const MONO =
  '"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace';

/** How old a quote may be before the console calls it stale.
 *
 * Four, not three. `price_age_days` is plain calendar-day subtraction, so a
 * Friday close read on a normal Monday is already 3 days old, and 4 on the
 * Tuesday after a Monday holiday — of which the US market has about six a
 * year. Since nothing refreshes prices automatically, staleness is the
 * usual state rather than a fault, and an indicator that cries wolf six
 * times a year stops being read at all.
 */
export const STALE_AFTER_DAYS = 4;

/** How close to a stop or target counts as "approaching", as a fraction.
 *
 * Inherited from the design source, which offers no justification for it.
 * It lives here so that changing it is a one-line edit rather than a hunt.
 */
export const NEAR_BAND = 0.08;
