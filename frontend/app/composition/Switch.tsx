import Link from "next/link";

/** A segmented control whose options are LINKS built by one function.
 *
 * Every href comes from `compositionHref`, so a switch can never drop the
 * other switch's value -- the failure this repository shipped when a
 * second URL-building site rewrote the query string from its own fields. */
export function Switch({
  label,
  options,
  current,
}: {
  label: string;
  options: { value: string; label: string; href: string }[];
  current: string;
}) {
  return (
    <span className="flex items-center gap-2.5">
      <span className="font-mono text-[10.5px] tracking-[.09em] text-muted2">{label}</span>
      <span className="inline-flex overflow-hidden rounded-[7px] border border-hair">
        {options.map((option, i) => (
          <Link
            key={option.value}
            href={option.href}
            aria-current={option.value === current ? "page" : undefined}
            className={
              "px-3 py-[5px] font-mono text-[11.5px] " +
              (i > 0 ? "border-l border-hair " : "") +
              (option.value === current
                ? "bg-ink text-white"
                : "bg-surface2 text-muted")
            }
          >
            {option.label}
          </Link>
        ))}
      </span>
    </span>
  );
}
