import { test, expect, type Page, type Locator } from "@playwright/test";

/**
 * The four rings, in a browser that actually lays them out.
 *
 * Deliberately data-independent. The arithmetic -- which denominator, how
 * the fold works, what happens with nine groups -- is pinned in the vitest
 * suite against fixtures built to separate those cases. Repeating it here
 * against whatever the database holds today would be slower and weaker,
 * and would start failing on a price move rather than on a defect.
 *
 * What these assert instead is the class of requirement jsdom cannot see
 * at all: rendered geometry. Every pixel figure in this change was checked
 * by hand once; a hand check does not run again next week. This repo has
 * already shipped a row-height regression past 46 green tests, and an
 * alignment bug that three separate mechanisms could not reach.
 */

/** jsdom-free colour comparison: an inline `background` comes back as
 *  `rgb(...)` while an SVG `stroke` attribute stays hex, so both sides go
 *  through the browser's own parser. */
async function normalise(page: Page, value: string): Promise<string> {
  return page.evaluate((v) => {
    const el = document.createElement("div");
    el.style.color = v;
    return el.style.color;
  }, value);
}

async function dotColor(page: Page, row: Locator): Promise<string | null> {
  const dot = row.locator("[data-dot]");
  if ((await dot.count()) === 0) return null;
  return normalise(page, await dot.first().evaluate((el) => getComputedStyle(el).backgroundColor));
}

async function arcFor(page: Page, ring: string, key: string) {
  const arc = page.locator(`[data-ring='${ring}'] [data-slice="${key}"]`);
  if ((await arc.count()) === 0) return null;
  return {
    color: await normalise(page, (await arc.first().getAttribute("stroke"))!),
    share: Number((await arc.first().getAttribute("stroke-dasharray"))!.split(" ")[0]),
  };
}

async function noHorizontalOverflow(page: Page) {
  const [scrollWidth, clientWidth] = await page.evaluate(() => [
    document.documentElement.scrollWidth,
    document.documentElement.clientWidth,
  ]);
  expect(scrollWidth, "page must not scroll sideways").toBeLessThanOrEqual(clientWidth);
}

/** Every row that has a dot points at an arc of the same colour, and every
 *  row without one has no arc to point at. Both halves, because asserting
 *  only the first passes an implementation that draws a dot beside a group
 *  with no arc -- the exact defect D4 exists to prevent. */
async function dotsMatchArcs(page: Page, ring: string, rowAttr: string) {
  const rows = page.locator(`[${rowAttr}]`);
  const count = await rows.count();
  expect(count, `expected some ${rowAttr} rows`).toBeGreaterThan(0);

  let withDot = 0;
  for (let i = 0; i < count; i++) {
    const row = rows.nth(i);
    const key = (await row.getAttribute(rowAttr))!;
    const dot = await dotColor(page, row);
    const arc = await arcFor(page, ring, key);

    if (dot === null) {
      expect(arc, `${key} has no dot, so it must have no arc`).toBeNull();
    } else {
      withDot++;
      expect(arc, `${key} has a dot, so it must have an arc`).not.toBeNull();
      expect(dot, `${key}: dot colour must equal its arc`).toBe(arc!.color);
    }
  }
  // Guards the guard: if nothing had a dot, every assertion above would
  // hold vacuously.
  expect(withDot, "at least one row must carry a dot").toBeGreaterThan(0);
}

/** The arcs are a whole ring, or one of them is being drawn from a
 *  different denominator than the others. */
async function arcsFillTheRing(page: Page, ring: string) {
  const shares = await page
    .locator(`[data-ring='${ring}'] [data-slice]`)
    .evaluateAll((els) =>
      els.map((el) => Number(el.getAttribute("stroke-dasharray")!.split(" ")[0])),
    );
  expect(shares.length).toBeGreaterThan(0);
  expect(shares.reduce((a, b) => a + b, 0)).toBeCloseTo(100, 1);
}

async function ringBox(page: Page, ring: string) {
  return (await page.locator(`[data-ring='${ring}'] svg`).first().boundingBox())!;
}

test.describe("the accounts page", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/accounts");
    await page.locator("[data-ring='accounts'] [data-slice]").first().waitFor();
  });

  test("draws a 280px ring whose arcs fill it", async ({ page }) => {
    const box = await ringBox(page, "accounts");
    expect(Math.round(box.width)).toBe(280);
    expect(Math.round(box.height)).toBe(280);
    await arcsFillTheRing(page, "accounts");
  });

  test("gives every row a dot matching its arc, and none to a row without one", async ({
    page,
  }) => {
    await dotsMatchArcs(page, "accounts", "data-account-row");
  });

  test("agrees with its own share column, row by row", async ({ page }) => {
    // The share a row prints and the share its arc draws are the same
    // number or the page contradicts itself. Data-independent: it compares
    // two renderings of one figure rather than either against a constant.
    const rows = page.locator("[data-account-row]");
    for (let i = 0; i < (await rows.count()); i++) {
      const row = rows.nth(i);
      const key = (await row.getAttribute("data-account-row"))!;
      const arc = await arcFor(page, "accounts", key);
      if (arc === null) continue;
      const printed = (await row.locator('[data-col="share"]').innerText()).trim();
      expect(printed, key).toBe(`${arc.share.toFixed(1)}%`);
    }
  });

  test("states its denominator", async ({ page }) => {
    await expect(page.locator("[data-ring='accounts'] [data-ring-denominator]")).toContainText(
      "全部账户的已定价市值",
    );
  });

  test("shrinks to 200px at 375 without pushing the page sideways", async ({ page }) => {
    // The requirement that no unit test in this repo can reach: jsdom does
    // not lay out, so the ring's size and the page's overflow are both
    // invisible to it.
    await page.setViewportSize({ width: 375, height: 812 });
    await page.reload();
    await page.locator("[data-ring='accounts'] [data-slice]").first().waitFor();

    const box = await ringBox(page, "accounts");
    expect(Math.round(box.width)).toBe(200);
    await noHorizontalOverflow(page);
  });
});

test.describe("the buckets page", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/buckets");
    await page.locator("[data-ring='buckets'] [data-slice]").first().waitFor();
  });

  test("draws a 280px ring whose arcs fill it", async ({ page }) => {
    const box = await ringBox(page, "buckets");
    expect(Math.round(box.width)).toBe(280);
    await arcsFillTheRing(page, "buckets");
  });

  test("gives every bucket row a dot matching its arc", async ({ page }) => {
    await dotsMatchArcs(page, "buckets", "data-bucket-row");
  });

  test("leaves unclassified without an arc and without a dot", async ({ page }) => {
    const unclassified = page.locator("[data-unclassified]");
    test.skip(
      (await unclassified.count()) === 0,
      "nothing unfiled in this database -- the row does not render",
    );

    await expect(unclassified.locator("[data-dot]")).toHaveCount(0);
    await expect(page.locator("[data-ring='buckets'] [data-slice='__unclassified__']")).toHaveCount(
      0,
    );
  });

  test("names its denominator and the overview's", async ({ page }) => {
    const note = page.locator("[data-ring='buckets'] [data-ring-denominator]");
    await expect(note).toContainText("七桶");
    // The one thing a reader cannot work out from this page alone.
    await expect(note).toContainText("总览");
  });

  test("shrinks to 200px at 375 without pushing the page sideways", async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await page.reload();
    await page.locator("[data-ring='buckets'] [data-slice]").first().waitFor();

    expect(Math.round((await ringBox(page, "buckets")).width)).toBe(200);
    await noHorizontalOverflow(page);
  });
});

test.describe("the detail panels", () => {
  test("the account panel draws a 196px ring inside its own width", async ({ page }) => {
    await page.goto("/accounts");
    await page.locator("[data-account-row] a").first().click();
    await page.locator("[data-ring='holdings'] [data-slice]").first().waitFor();

    expect(Math.round((await ringBox(page, "holdings")).width)).toBe(196);
    await arcsFillTheRing(page, "holdings");
    await expect(
      page.locator("[data-ring='holdings'] [data-ring-denominator]"),
    ).toContainText("这个账户");

    const panel = page.locator("[data-ring='holdings']").locator("xpath=ancestor::aside[1]");
    const [scroll, client] = await panel.evaluate((el) => [el.scrollWidth, el.clientWidth]);
    expect(scroll, "panel must not scroll sideways").toBeLessThanOrEqual(client);
    await noHorizontalOverflow(page);
  });

  test("the bucket panel draws a 196px ring over its own denominator", async ({ page }) => {
    await page.goto("/buckets");
    await page.locator("[data-bucket-row] a").first().click();
    await page.locator("[data-ring='bucket-accounts'] [data-slice]").first().waitFor();

    expect(Math.round((await ringBox(page, "bucket-accounts")).width)).toBe(196);
    await arcsFillTheRing(page, "bucket-accounts");
    await expect(
      page.locator("[data-ring='bucket-accounts'] [data-ring-denominator]"),
    ).toContainText("这个桶");
    await noHorizontalOverflow(page);
  });
});

test.describe("across the two surfaces", () => {
  test("an account keeps one colour on the overview and on the accounts page", async ({
    page,
  }) => {
    // The cross-page contract, checked against real data rather than a
    // fixture. The two order their rows differently -- the overview by
    // value, the table by name -- so this is the case a row-indexed
    // palette breaks.
    await page.goto("/");
    await page.locator("[data-slice]").first().waitFor();
    const overview = new Map<string, string>();
    for (const el of await page.locator("[data-slice]").all()) {
      const key = (await el.getAttribute("data-slice"))!;
      overview.set(key, await normalise(page, (await el.getAttribute("stroke"))!));
    }

    await page.goto("/accounts");
    await page.locator("[data-ring='accounts'] [data-slice]").first().waitFor();

    let compared = 0;
    for (const el of await page.locator("[data-ring='accounts'] [data-slice]").all()) {
      const key = (await el.getAttribute("data-slice"))!;
      const there = overview.get(key);
      if (!there) continue;
      compared++;
      expect(await normalise(page, (await el.getAttribute("stroke"))!), key).toBe(there);
    }
    expect(compared, "no account appeared on both surfaces").toBeGreaterThan(0);
  });
});


test.describe("the trend page", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/trend");
    await page.locator("svg[aria-label='组合与基准的累计收益曲线']").first().waitFor();
  });

  test("fills its card rather than sitting letterboxed inside it", async ({ page }) => {
    // The defect this catches was invisible to 594 unit tests: a fixed
    // 700-wide viewBox inside a fluid card scaled uniformly and left dead
    // space on both sides. jsdom lays nothing out, so only a browser can
    // say how wide the drawing actually is.
    //
    // Measured on the ZERO AXIS rather than on the line, because the line
    // depends on the data -- a database with one comparable trading day
    // draws a single point of no width, and this assertion would then
    // either fail for the wrong reason or be skipped into uselessness.
    // The axis is drawn whatever the data.
    const svg = page.locator("svg[aria-label='组合与基准的累计收益曲线']").first();
    const box = (await svg.boundingBox())!;
    const axis = (await svg.locator("line").first().boundingBox())!;

    // The axis runs from the chart's left padding to its right padding, so
    // stretched it covers nearly the whole card. Letterboxed at the widths
    // this card reaches, it covered about two thirds.
    expect(axis.width / box.width).toBeGreaterThan(0.9);
  });

  test("keeps the line an even weight while the chart stretches", async ({ page }) => {
    // preserveAspectRatio="none" scales strokes anisotropically unless
    // non-scaling-stroke is set, and a line that thins as the window
    // widens is not something any assertion on the markup would notice.
    const line = page.locator("[data-line='portfolio']").first();
    test.skip((await line.count()) === 0, "no comparable trading days");

    const width = await line.evaluate((el) => getComputedStyle(el).strokeWidth);

    expect(width).toBe("2.5px");
  });

  test("names a benchmark on every excess figure", async ({ page }) => {
    // `toContainText("超额")` used to be enough, when there was one
    // benchmark and therefore one meaning. With two on screen that can
    // carry opposite signs a bare label is ambiguous, and the loose
    // matcher would not notice one reappearing.
    const card = page.locator("main");

    await expect(card).toContainText("组合");
    await expect(card).toContainText("pp");

    const text = (await card.innerText()).replace(/\s+/g, " ");
    const bare = [...text.matchAll(/超额/g)].filter(
      (m) => !/^超额 vs \S+/.test(text.slice(m.index!)),
    );
    expect(bare, `bare 超额 in: ${text.slice(0, 300)}`).toHaveLength(0);
  });

  test("draws a line for exactly the benchmarks the legend names", async ({ page }) => {
    // An invariant rather than a count: it holds whether the window has
    // two benchmarks, one, or none, so it does not depend on what the
    // database happens to hold today. A chart drawing SPY while the legend
    // announces SPY and QQQ passes every assertion made on either one
    // alone.
    const drawn = await page.locator("[data-benchmark]").evaluateAll((els) =>
      [...new Set(els.map((e) => e.getAttribute("data-benchmark")))].sort(),
    );
    const named = await page
      .locator("main [data-legend-benchmark]")
      .evaluateAll((els) => els.map((e) => e.textContent!.trim()).sort());

    expect(drawn).toEqual(named);
  });

  test("keeps month ticks out of the SVG and clear of each other", async ({ page }) => {
    // Inside the SVG a label would be stretched by preserveAspectRatio and
    // pruned from the accessibility tree by role="img"; neither shows up
    // in a rendering test, and neither is visible here either -- so what
    // is checked here is the part only a browser knows: that the labels do
    // not collide once laid out.
    const ticks = page.locator("[data-month-tick]");
    const count = await ticks.count();

    for (let i = 0; i < count; i++) {
      expect(await ticks.nth(i).evaluate((el) => el.closest("svg") === null)).toBe(true);
    }

    test.skip(count < 2, "series spans fewer than two months in this database");

    const boxes = [];
    for (let i = 0; i < count; i++) boxes.push((await ticks.nth(i).boundingBox())!);
    boxes.sort((a, b) => a.x - b.x);
    for (let i = 1; i < boxes.length; i++) {
      expect(
        boxes[i].x - (boxes[i - 1].x + boxes[i - 1].width),
        `tick ${i} overlaps its neighbour`,
      ).toBeGreaterThan(0);
    }
  });

  test("always discloses the dividend gap, with its direction", async ({ page }) => {
    // The one caveat whose absence would make the headline misleading
    // rather than merely incomplete.
    const main = page.locator("main");

    await expect(main).toContainText("不含股息");
    await expect(main).toContainText("优于");
  });

  test("does not scroll sideways at 375", async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await page.reload();
    await page.locator("svg[aria-label='组合与基准的累计收益曲线']").first().waitFor();

    await noHorizontalOverflow(page);
  });
});

test.describe("the composition page", () => {
  test("stacks its layers and does not push the page sideways at 390", async ({
    page,
  }) => {
    // Geometry, so only a browser answers it. What is measured is
    // data-independent: however many layers the database yields, the page
    // itself must not scroll and the SVG must hold no text.
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/composition");

    const layers = page.locator("[data-layer]");
    // No skip: if the database has no priced holdings at all the page says
    // so instead, and that is a different assertion -- spelled out rather
    // than hidden behind a skip, because a skip reads exactly like a pass.
    const drawn = await layers.count();
    if (drawn === 0) {
      await expect(page.getByText("没有可画的报价")).toBeVisible();
      return;
    }
    expect(drawn).toBeGreaterThan(0);

    const geometry = await page.evaluate(() => {
      const svg = document.querySelector("svg[aria-label]")!;
      return {
        pageScrolls: document.body.scrollWidth > window.innerWidth,
        textInSvg: svg.querySelectorAll("text").length,
      };
    });
    expect(geometry.pageScrolls).toBe(false);
    // preserveAspectRatio="none" squashes SVG text horizontally and it
    // stays readable, so nothing but this assertion catches it.
    expect(geometry.textInSvg).toBe(0);
  });

  test("keeps the dimension when the axis switch is used", async ({ page }) => {
    // The two switches share a page, and this repository has shipped one
    // query key consumed by two things.
    await page.goto("/composition?dim=account&axis=share");
    await page.getByRole("link", { name: "绝对额" }).click();

    await expect(page).toHaveURL(/dim=account/);
    await expect(page).toHaveURL(/axis=abs/);
  });
});

test.describe("the ticker page", () => {
  test("marks a fill at the price it was filled at", async ({ page }) => {
    // Geometry, so only a browser can answer, and the relationship asserted
    // is data-independent: wherever the marker lands it must be on the same
    // vertical scale the chart uses.
    //
    // Walks to the first ticker that HAS a fill rather than taking whichever
    // row happens to be first. Taking the first row skipped whenever it led
    // to a position with no recorded trades -- and a skip reads exactly like
    // a pass. This skips only if the database has no fills at all.
    await page.goto("/positions");
    const hrefs = await page
      .locator("a[href*='ticker=']")
      .evaluateAll((els) =>
        [...new Set(els.map((e) => (e as HTMLAnchorElement).getAttribute("href")!))],
      );
    test.skip(hrefs.length === 0, "no positions in this database");

    let box: { x: number; y: number; width: number; height: number } | null = null;
    let marker: { x: number; y: number; width: number; height: number } | null = null;

    for (const href of hrefs.slice(0, 8)) {
      const ticker = new URL(href, "http://x").searchParams.get("ticker")!;
      await page.goto(`/ticker/${encodeURIComponent(ticker)}`);
      const chart = page.locator("svg[aria-label$='的收盘价与我的成交']").first();
      if ((await chart.count()) === 0) continue;
      const markers = page.locator("[data-fill]");
      if ((await markers.count()) === 0) continue;
      // WAIT for the streaming swap to land before measuring. Without
      // this, the real content sits in a `<div hidden>` with every rect at
      // zero, `boundingBox()` answers null, and the test SKIPS -- reading
      // exactly like a pass. It was doing that silently until a seeded
      // database made it deterministic.
      await expect(chart).toBeVisible();
      box = await chart.boundingBox();
      marker = await markers.first().boundingBox();
      break;
    }

    test.skip(marker === null, "no ticker in this database has a recorded fill");

    // Inside the chart's own box: a marker positioned off a different scale
    // than the line lands outside it.
    expect(marker!.y).toBeGreaterThanOrEqual(box!.y - 1);
    expect(marker!.y + marker!.height).toBeLessThanOrEqual(box!.y + box!.height + 1);
  });

  test("lists every marked fill in a table the page itself does not scroll for", async ({
    page,
  }) => {
    // Two things only a browser answers: that the table is really there
    // beside the markers, and that six monospace columns scroll INSIDE
    // their box rather than pushing the page sideways. jsdom lays nothing
    // out, so the overflow half is unreachable from vitest.
    //
    // Walks to the first ticker WITH fills. Taking the first row skipped
    // silently last round, and a skip is counted separately from a pass --
    // the green total hides it.
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/positions");
    const hrefs = await page
      .locator("a[href*='ticker=']")
      .evaluateAll((els) =>
        [...new Set(els.map((e) => (e as HTMLAnchorElement).getAttribute("href")!))],
      );
    test.skip(hrefs.length === 0, "no positions in this database");

    let markerCount = 0;
    for (const href of hrefs.slice(0, 8)) {
      const ticker = new URL(href, "http://x").searchParams.get("ticker")!;
      await page.goto(`/ticker/${encodeURIComponent(ticker)}`);
      markerCount = await page.locator("[data-fill]").count();
      if (markerCount > 0) break;
    }
    test.skip(markerCount === 0, "no ticker in this database has a recorded fill");

    // One row per marker: the table and the chart read the same fills.
    await expect(page.locator("[data-fill-row]")).toHaveCount(markerCount);
    // And WAIT for layout before measuring any of it. Until the streaming
    // swap lands, the real content sits in a `<div hidden>` where every
    // width reads 0 -- and `0 > 0` is false, so the overflow assertion
    // fails for a reason that has nothing to do with overflow.
    await expect(page.locator("[data-fill-row]").first()).toBeVisible();

    const overflow = await page.evaluate(() => {
      const table = document.querySelector("[data-fill-row]")!.closest("table")!;
      const box = table.parentElement!;
      return {
        page: document.body.scrollWidth > window.innerWidth,
        box: box.scrollWidth > box.clientWidth,
      };
    });
    expect(overflow.page).toBe(false);
    // And the box really is the thing absorbing it -- without this the
    // assertion above would also hold for a table that simply fits, which
    // would say nothing about the scroll container.
    expect(overflow.box).toBe(true);
  });

  test("keeps fill markers outside the stretched SVG", async ({ page }) => {
    // The stretch distorts polygon geometry, and shape is the buy/sell
    // encoding. Structural rather than pixel-based, so it holds whatever
    // the data is.
    await page.goto("/positions");
    const row = page.locator("a[href*='ticker=']").first();
    test.skip((await row.count()) === 0, "no positions in this database");
    await row.click();

    const link = page.locator("[data-ticker-link]").first();
    await link.waitFor();
    await link.click();
    const chart = page.locator("svg[aria-label$='的收盘价与我的成交']").first();
    await chart.waitFor();

    expect(await chart.locator("polygon").count()).toBe(0);
  });
});
