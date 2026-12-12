from fastapi import FastAPI
from fastapi_mcp import FastApiMCP

# Explicit allowlist of REST operation_ids to expose as MCP tools.
#
# fastapi-mcp auto-generates one MCP tool per FastAPI route by default, which
# would also expose /health as a tool, and by default derives operation_ids
# like "get_positions_api_positions_get" (function name + path suffix) rather
# than the plain names skills expect. Each route below sets an explicit
# `operation_id` (see app/routers/*.py) so the generated tool names match
# exactly: get_positions, get_position, record_trade, get_trades,
# get_portfolio_summary, create_account, get_accounts, record_prices,
# refresh_prices, set_position_targets. `include_operations` then limits
# the MCP surface to just those ten. Keep this enumeration in the same
# order as TARGET_OPERATIONS below -- the two are meant to be read
# side by side, and a reordering hides an addition as easily as an
# omission does.
#
# create_account and get_accounts are what make a fresh deployment usable at
# all: without them the database can only be seeded by hand-writing SQL, since
# record_trade rejects any account name that doesn't already exist.
#
# record_prices and refresh_prices are the only way anything gets into the
# prices table, and the read path returns no market value without it. Both
# exist on purpose: record_prices lets an external fetcher push quotes it
# already has, refresh_prices lets this deployment fill its own table without
# depending on that fetcher being wired up.
#
# set_position_targets is the only way to set a stop or target at all -- those
# columns have existed since 0001_init.sql with nothing able to write them.
# Its description carries the partial-update rule (omit to keep, null to
# clear), which is the sole guard against a caller wiping levels it did not
# mean to touch.
#
# get_trades is the only way to read the ledger back; record_trade has been
# writing into it since 0001_init.sql with nothing able to read it. Its
# description carries the ordering caveat -- same-day order comes from
# created_at, which is insertion time, not execution time -- because a
# caller deciding whether it can replay the ledger sees the description and
# nothing else.
TARGET_OPERATIONS = [
    "get_positions",
    "get_position",
    "record_trade",
    "get_trades",
    "get_portfolio_summary",
    "create_account",
    "get_accounts",
    "record_prices",
    "refresh_prices",
    "set_position_targets",
    # A position bought through record_trade has no bucket until somebody
    # says so, and the console is read-only -- this is the only way to say
    # it. Without it a new ticker stays in the unclassified line forever,
    # which is visible but not fixable from inside a Claude session.
    "set_ticker_bucket",
]


def mount_mcp(app: FastAPI) -> None:
    mcp = FastApiMCP(
        app,
        name="stock-positions",
        description="Portfolio positions/transactions for rwh-overlay skills",
        include_operations=TARGET_OPERATIONS,
    )
    # `mount()` defaults to the deprecated two-endpoint SSE transport (a
    # long-lived GET stream at /mcp plus a separate POST /mcp/messages/),
    # which both hangs a synchronous `client.get("/mcp")` test call waiting
    # for the stream to end, and doesn't match a single JSON-RPC POST to
    # /mcp. `mount_http` uses the modern streamable-HTTP transport, which
    # handles JSON-RPC POSTs directly at /mcp.
    mcp.mount_http(mount_path="/mcp")
