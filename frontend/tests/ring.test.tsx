/**
 * The ring, as a thing that only draws.
 *
 * Four rings ship in this console at three sizes (190 on the overview, 280
 * under each table, 196 in each detail panel), with different centre text
 * and different denominators behind them. What they share is the arc
 * geometry, and that is all this component knows: it is handed segments
 * that already carry their colour and their share, and it draws them.
 *
 * Keeping the size a parameter is the point of the extraction. A component
 * that draws one size is not shared, it is copied.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

// This repo runs vitest with globals: false, so testing-library's automatic
// cleanup never registers. Without this the previous case's DOM is still
// mounted when the next one queries.
afterEach(cleanup);

import { Ring } from "@/app/Ring";

const THREE = [
  { key: "a", label: "Roth IRA", value: 40286.75, share: 50, color: "#0f766e" },
  { key: "b", label: "Chase 个人", value: 24172.05, share: 30, color: "#1d4ed8" },
  { key: "c", label: "Fidelity 401k", value: 16114.7, share: 20, color: "#7c3aed" },
];

describe("draws one arc per segment", () => {
  it("renders an arc for each, carrying its key and its colour", () => {
    const { container } = render(
      <Ring segments={THREE} size={280} centerLabel="总市值" centerValue="$80,573.50" />,
    );

    const arcs = [...container.querySelectorAll("[data-slice]")];

    expect(arcs.map((a) => a.getAttribute("data-slice"))).toEqual(["a", "b", "c"]);
    expect(arcs.map((a) => a.getAttribute("stroke"))).toEqual([
      "#0f766e",
      "#1d4ed8",
      "#7c3aed",
    ]);
  });

  it("puts the caller's centre text in the middle", () => {
    const { container } = render(
      <Ring segments={THREE} size={280} centerLabel="七桶市值" centerValue="$94,656.65" />,
    );

    expect(container.textContent).toContain("七桶市值");
    expect(container.textContent).toContain("$94,656.65");
  });
});

describe("where the arcs start", () => {
  it("walks them from twelve o'clock, each beginning where the last ended", () => {
    // Nothing else in this file reads strokeDashoffset, and nothing in the
    // overview's own suite does either -- moving the starting point from 25
    // (twelve o'clock on a circumference of 100) to 0 left every test in
    // the repo green. A ring whose arcs all start in the same place still
    // renders three arcs of the right colours and the right lengths; it is
    // only wrong to look at.
    const { container } = render(
      <Ring segments={THREE} size={280} centerLabel="总市值" centerValue="$1.00" />,
    );

    expect(
      [...container.querySelectorAll("[data-slice]")].map((a) =>
        a.getAttribute("stroke-dashoffset"),
      ),
      // 25, then 25-50, then 45-30 -- wrapped into [0,100).
    ).toEqual(["25", "75", "45"]);
  });
});

describe("the size is the caller's", () => {
  // One case per size that actually ships. A hard-coded component passes
  // whichever single size it was written against, so asserting only one of
  // these would not tell a shared component from a copied one.
  it.each([280, 196, 190])("renders at %ipx when asked for it", (size) => {
    const { container } = render(
      <Ring segments={THREE} size={size} centerLabel="总市值" centerValue="$1.00" />,
    );
    const svg = container.querySelector("svg")!;

    expect(svg.getAttribute("width")).toBe(String(size));
    expect(svg.getAttribute("height")).toBe(String(size));
  });
});

describe("reachability", () => {
  it("exposes an arc with an href as a link, named for its segment", () => {
    // The overview's arcs navigate. role, not the href attribute: a
    // role="img" wrapper keeps href in the DOM and prunes the link from the
    // accessibility tree, so asserting the attribute would stay green while
    // the arc became mouse-only.
    const { getByRole } = render(
      <Ring
        segments={[{ ...THREE[0], href: "/accounts?account=Roth%20IRA" }]}
        size={190}
        centerLabel="总市值"
        centerValue="$1.00"
      />,
    );

    expect(getByRole("link", { name: /Roth IRA/ })).toHaveAttribute(
      "href",
      "/accounts?account=Roth%20IRA",
    );
  });

  it("draws a plain arc when there is nowhere to go", () => {
    // The four new rings carry no links: the table beside them already
    // navigates, and an arc that looks clickable and is not is worse than
    // one that plainly is not.
    const { container, queryByRole } = render(
      <Ring segments={THREE} size={280} centerLabel="总市值" centerValue="$1.00" />,
    );

    expect(queryByRole("link")).toBeNull();
    expect(container.querySelectorAll("[data-slice]")).toHaveLength(3);
  });
});
