import Link from "next/link";

/**
 * The account filter segment. Rendered on both the positions page and the
 * trades page.
 *
 * Both write `acct` into the URL. The trades page has no selection param to
 * collide with and could have used `account` to match the API, but the same
 * thing under two names across two URLs is worse than a URL name that
 * differs from the API's — the mapping happens once, at the page boundary.
 */
export function AccountSegment({
  basePath,
  accounts,
  counts,
  total,
  active,
  carry,
}: {
  basePath: string;
  accounts: string[];
  counts: Record<string, number>;
  total: number;
  active?: string;
  /** The other filters, carried through unchanged so switching account does
   *  not silently clear them. */
  carry: Record<string, string | undefined>;
}) {
  const href = (account?: string) => {
    const sp = new URLSearchParams();
    for (const [k, v] of Object.entries(carry)) if (v) sp.set(k, v);
    // Omitted, never `acct=`. An empty value filters to an account literally
    // named "", which matches nothing — an empty table that reads as data
    // loss rather than as "no filter".
    if (account) sp.set("acct", account);
    const s = sp.toString();
    return s ? `${basePath}?${s}` : basePath;
  };

  const seg = (on: boolean) =>
    "inline-flex h-[30px] flex-none items-center gap-1.5 whitespace-nowrap rounded-md px-[11px] text-[12.5px] " +
    (on ? "bg-surface font-medium text-ink shadow-sm" : "text-muted");

  return (
    <div className="flex flex-none items-center rounded-lg border border-hair bg-page p-0.5 max-md:max-w-full max-md:overflow-x-auto">
      <Link
        href={href(undefined)}
        aria-current={active === undefined ? true : undefined}
        className={seg(active === undefined)}
      >
        全部
        <span className="font-mono text-[10.5px] text-muted2">{total}</span>
      </Link>
      {accounts.map((a) => (
        <Link
          key={a}
          href={href(a)}
          aria-current={active === a ? true : undefined}
          className={seg(active === a)}
        >
          {a}
          <span className="font-mono text-[10.5px] text-muted2">{counts[a]}</span>
        </Link>
      ))}
    </div>
  );
}
