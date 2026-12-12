/**
 * A colour written as `var(--color-x)` in a style attribute only works if
 * Tailwind emitted that variable, and Tailwind emits a theme variable only
 * when a CLASS NAME mentions it. An inline `var()` is invisible to the
 * scanner.
 *
 * The composition page's bucket cut built its fills as
 * `var(--color-cat${rank + 1})`. `--color-cat1` survived, because
 * `text-cat1` and `border-cat1` exist elsewhere; cat2 through cat7 were
 * shaken out of the production CSS, so those bands and arcs rendered with
 * no colour at all. Measured on a real build:
 *
 *     --color-cat1  emitted
 *     --color-cat2  ** TREE-SHAKEN **   ... through cat7
 *
 * Dev builds emit everything, so the page looked right locally and on every
 * rendering test -- jsdom loads no stylesheet, and the variables are present
 * in globals.css either way. Nothing behavioural can see this. A static
 * assertion is the only shape that reaches it.
 */

import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const APP = join(process.cwd(), "app");

function sources(dir: string): { file: string; src: string }[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory()
      ? sources(join(dir, e.name))
      : e.name.endsWith(".tsx") || e.name.endsWith(".ts")
        ? [{ file: join(dir, e.name), src: readFileSync(join(dir, e.name), "utf8") }]
        : [],
  );
}

/** Comments stripped, as the sibling URL guard does. The comment explaining
 *  why a construction is banned spells the construction out, and a guard that
 *  trips on its own rationale is not a guard. */
const strip = (src: string) => src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");

const FILES = sources(APP).map(({ file, src }) => ({ file, src: strip(src) }));
const ALL = FILES.map((f) => f.src).join("\n");
const rel = (file: string) => file.replaceAll("\\", "/").split("/app/")[1];

describe("inline theme variables survive the production build", () => {
  it("never assembles a variable name at runtime", () => {
    // An assembled name cannot appear in any class, so Tailwind cannot know
    // to keep it -- and this test cannot check it either. Colours chosen by
    // index come from the token module, which ships real values.
    const assembled = FILES.filter(({ src }) => /var\(--color-[a-z0-9-]*\$\{/.test(src)).map(
      ({ file }) => rel(file),
    );

    expect(assembled).toEqual([]);
  });

  // A second assertion was drafted here -- "every inline var() is mentioned
  // by some class name" -- and dropped, because its premise does not survive
  // measurement. `--color-rest` is referenced by no class anywhere in the app
  // and by nothing inside globals.css, yet the production build emits it,
  // while cat2 through cat7 are dropped. Whatever decides that, it is not the
  // rule that assertion assumed, and a guard resting on a mechanism I cannot
  // demonstrate would flag honest code. The assertion above needs no theory:
  // a name assembled at runtime cannot be a candidate under ANY scanning
  // rule, which is why it is the one that failed here.
});
