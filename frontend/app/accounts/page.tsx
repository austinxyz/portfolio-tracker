import { fetchAccounts, fetchAnnualPerformance, fetchPositions } from "@/lib/api";
import { ConsoleShell } from "../ConsoleShell";
import { quoteStamp } from "../quote";
import { AccountsTable } from "./AccountsTable";
import { AccountDetail } from "./AccountDetail";

/**
 * The accounts view.
 *
 * Two endpoints, fetched concurrently. AccountOut carries no money by
 * design — filling it in would cost one price lookup per lot, making
 * "list my accounts" scale with position count rather than account count —
 * so the amounts come from the positions response and are joined by name.
 *
 * Joining on a name is usually a smell. Here it is safe and it is the only
 * option: `accounts` has unique(user_id, name), and the REST API never
 * hands out a lot's or an account's UUID.
 *
 * The two fetches run in parallel rather than in sequence. On a cold
 * Render instance they queue behind the same wake-up and finish together;
 * serialising them would add the second round trip on top of it.
 */

export const dynamic = "force-dynamic";

export default async function AccountsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const raw = params.account;
  const selectedName = Array.isArray(raw) ? raw[0] : raw;

  // Three now, still concurrent. /annual is the only endpoint that may
  // return money per account: account-management forbids the accounts
  // endpoint from carrying market value, cost or P&L, because it must not
  // trigger an external pricing call.
  const [accounts, positions, annual] = await Promise.all([
    fetchAccounts(),
    fetchPositions(),
    fetchAnnualPerformance(),
  ]);

  // A name that matches nothing leaves the panel closed. The URL is
  // external input, and a stale bookmark must not become an error page.
  const selected = accounts.find((a) => a.name === selectedName) ?? null;

  return (
    <ConsoleShell
      active="accounts"
      positionCount={positions.length}
      accountCount={accounts.length}
      stamp={quoteStamp(positions)}
      title="账户"
      count={`${accounts.length} 个账户`}
      subtitle="tax_type 在建账户时固定，不可改。点账户看它下面的持仓。"
    >
      <div className="flex min-h-0 flex-1 overflow-hidden max-md:flex-col max-md:overflow-auto">
        <div className="min-w-0 flex-1 overflow-auto bg-surface max-md:flex-none">
          <AccountsTable
        annual={annual}
            accounts={accounts}
            positions={positions}
            selected={selected?.name}
          />
        </div>
        {selected && (
          <div className="w-[380px] flex-none max-md:w-full">
            <AccountDetail account={selected} positions={positions} />
          </div>
        )}
      </div>
    </ConsoleShell>
  );
}
