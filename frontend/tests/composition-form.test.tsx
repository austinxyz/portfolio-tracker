/**
 * The date form, and the reason it is not just an <input> and a button.
 *
 * A GET form rewrites the whole query string from its own fields. Anything
 * without an input here is dropped, silently, and the page comes back
 * looking like the user changed two things. The trades page shipped exactly
 * that: changing a date cleared the bucket filter, three URL-building exits
 * had been enumerated by hand, and the one that was missing conditions was
 * the date form -- while both other exits' tests stayed green.
 *
 * So the carried fields are ONE component, and the guard counts forms
 * against uses of it rather than listing what each form ought to carry.
 */

import { render, screen, cleanup } from "@testing-library/react";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { afterEach, describe, expect, it } from "vitest";

import { DayForm } from "../app/composition/DayForm";

afterEach(cleanup);

const hidden = (name: string) =>
  document.querySelector<HTMLInputElement>(`input[type="hidden"][name="${name}"]`);

describe("the date form carries the rest of the view", () => {
  it("submits the dimension and the axis alongside the date", () => {
    render(<DayForm view={{ dim: "account", axis: "abs", day: "2026-06-12" }} />);

    expect(hidden("dim")?.value).toBe("account");
    expect(hidden("axis")?.value).toBe("abs");
  });

  it("carries them on the other cut too", () => {
    render(<DayForm view={{ dim: "bucket", axis: "share", day: null }} />);

    expect(hidden("dim")?.value).toBe("bucket");
    expect(hidden("axis")?.value).toBe("share");
  });

  it("offers the current day as the field's starting value", () => {
    render(<DayForm view={{ dim: "bucket", axis: "share", day: "2026-06-12" }} />);

    const field = screen.getByLabelText("日期") as HTMLInputElement;
    expect(field.getAttribute("name")).toBe("day");
    expect(field.defaultValue).toBe("2026-06-12");
  });

  it("submits back to this page", () => {
    const { container } = render(
      <DayForm view={{ dim: "bucket", axis: "share", day: null }} />,
    );

    expect(container.querySelector("form")?.getAttribute("action")).toBe("/composition");
  });
});

describe("every form on this page carries the hidden fields", () => {
  const DIR = join(process.cwd(), "app", "composition");

  it("has as many forms as uses of the carried-fields component", () => {
    const sources = readdirSync(DIR)
      .filter((f) => f.endsWith(".tsx"))
      .map((f) => readFileSync(join(DIR, f), "utf8"))
      .join("\n");

    const forms = sources.match(/<form[\s>]/g) ?? [];
    const carried = sources.match(/<CarriedFields[\s/>]/g) ?? [];

    // Counted, not listed. A list of what each form should carry is the
    // thing that was already got wrong once; a count notices a new form
    // that carries nothing.
    expect(forms).toHaveLength(carried.length);
    expect(forms.length).toBeGreaterThan(0);
  });
});
