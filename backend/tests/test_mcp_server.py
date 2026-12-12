"""Round-trip tests for the MCP endpoint mounted at /mcp.

These use `with TestClient(app) as client:` (a real context manager) so the
ASGI lifespan actually runs and fastapi-mcp's session manager background
task stays bound to one live event loop for the whole test. The previous
version of this file used `TestClient(app)` WITHOUT the context manager,
which never runs the lifespan; a real request in that mode 500s even though
the earlier `resp.status_code != 404` assertion happily passed. That bug is
the whole reason this file exists in its current form — don't drop the
`with` again.

All three round trips (tools/list, an authenticated tools/call, an
unauthenticated tools/call) live in ONE test function sharing ONE
TestClient/event loop, not three separate test functions. This isn't just
style: `mount_mcp()` runs once at module import and stores a *singleton*
`FastApiHttpSessionManager` on the shared `app` object. That manager lazily
starts a background asyncio task bound to whichever event loop made the
first request to `/mcp`. If a second test spins up its own `TestClient`
(its own event loop) and hits `/mcp`, the manager sees `_manager_started`
already `True` and reuses the task bound to the *first* test's now-closed
loop, which blows up with `RuntimeError: Task group is not initialized`.
Splitting this into separate test functions was tried and reproduces that
exact failure — keep it as one test.
"""

from datetime import date, timedelta
from unittest.mock import patch

import jwt
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select
from sqlalchemy.pool import StaticPool

from app.main import app
from app.db import get_session
from app.market_calendar import market_today
from app.market_data import FetchResult
from app.services.prices import upsert_prices
from app.models import Account, Lot, LotStatus, TaxType
from app.config import settings

MCP_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
}


def _token(user_id: str = "u1") -> str:
    return jwt.encode(
        {"sub": user_id, "aud": "authenticated"},
        settings.supabase_jwt_secret,
        algorithm="HS256",
    )


def _seeded_client() -> TestClient:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    account = Account(user_id="u1", name="Chase", tax_type=TaxType.taxable)
    session.add(account)
    session.commit()
    session.refresh(account)
    lot = Lot(
        user_id="u1",
        account_id=account.id,
        ticker="NVDA",
        current_shares=10,
        avg_cost=100.0, avg_cost_source="markdown",
        status=LotStatus.active,
    )
    session.add(lot)
    session.commit()
    upsert_prices(session, [("NVDA", market_today(), 150.0)])

    app.dependency_overrides[get_session] = lambda: session
    # Note: get_current_user_id is deliberately NOT overridden here — the
    # MCP tool call goes through the real auth dependency via the header
    # fastapi-mcp forwards, which is exactly what this test exercises.
    return TestClient(app)


def _empty_session() -> Session:
    """A second, completely empty database for the bootstrap-chain check.

    Swapped in via dependency_overrides partway through the single test below
    rather than by building a second TestClient: a new client means a new event
    loop, and mount_mcp's session manager is a singleton bound to the first
    loop that touched /mcp (see module docstring).
    """
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def _call_tool(client: TestClient, session_id: str, request_id: int, name: str, arguments: dict):
    return client.post(
        "/mcp",
        headers={
            **MCP_HEADERS,
            "mcp-session-id": session_id,
            "Authorization": f"Bearer {_token()}",
        },
        json={
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    )


def _initialize(client: TestClient) -> str:
    """Perform the MCP `initialize` handshake, return the session id."""
    resp = client.post(
        "/mcp",
        headers=MCP_HEADERS,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "test-client", "version": "0.1"},
            },
        },
    )
    assert resp.status_code == 200, resp.text
    session_id = resp.headers.get("mcp-session-id")
    assert session_id, "server did not return an mcp-session-id"

    # The `initialized` notification has no `id` and gets a bare 202.
    notify_resp = client.post(
        "/mcp",
        headers={**MCP_HEADERS, "mcp-session-id": session_id},
        json={"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
    )
    assert notify_resp.status_code == 202, notify_resp.text
    return session_id


def test_mcp_endpoint_full_roundtrip():
    client = _seeded_client()
    with client:
        session_id = _initialize(client)

        # 1. tools/list must expose exactly the ten allowlisted operations
        # (confirms mcp_server.py's TARGET_OPERATIONS filter still works —
        # not, say, every route including /health).
        list_resp = client.post(
            "/mcp",
            headers={**MCP_HEADERS, "mcp-session-id": session_id},
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        )
        assert list_resp.status_code == 200, list_resp.text
        tool_names = {tool["name"] for tool in list_resp.json()["result"]["tools"]}
        assert tool_names == {
            "get_positions",
            "get_position",
            "record_trade",
            "get_portfolio_summary",
            "create_account",
            "get_accounts",
            "record_prices",
            "refresh_prices",
            "set_position_targets",
            "get_trades",
            "set_ticker_bucket",
        }
        assert "health" not in tool_names

        # The action filter has to be discoverable from the tool description
        # itself. A caller reading tools/list is the whole audience for that
        # text -- if the parameter is only in the OpenAPI schema, the filter
        # exists and nobody knows.
        by_name = {tool["name"]: tool for tool in list_resp.json()["result"]["tools"]}

        # A sale from a lot with no recorded cost is refused, and
        # cost_basis_per_share is the way out. A caller that only learns
        # this from the 400 has already failed once; the description is
        # what lets it get the call right the first time.
        record_trade_desc = by_name["record_trade"].get("description", "")
        assert "cost_basis_per_share" in record_trade_desc

        get_trades_desc = by_name["get_trades"].get("description", "")
        # Asserted as `action=buy` / `action=sell` rather than as the bare
        # words. The description already said "`action` says which way the
        # money went" about the RESPONSE field, so the loose version of this
        # check passed before the filter was documented at all -- green for
        # a sentence that has nothing to do with filtering.
        assert "action=buy" in get_trades_desc
        assert "action=sell" in get_trades_desc

        # 2. An authenticated tools/call reaches real data. fastapi-mcp
        # forwards the `authorization` header from this outer MCP request to
        # the underlying REST call, so get_current_user_id resolves "u1" and
        # the seeded NVDA/Chase lot comes back in the tool's text content.
        # The price is seeded into the prices table rather than mocked:
        # the read path reads the database now, so patching the lookup would
        # verify the mock instead of the transport round trip this test is
        # actually about. No network call happens either way.
        call_resp = _call_tool(client, session_id, 3, "get_positions", {})
        assert call_resp.status_code == 200, call_resp.text
        result = call_resp.json()["result"]
        assert result.get("isError") is not True, result
        text = result["content"][0]["text"]
        assert "NVDA" in text
        assert "Chase" in text

        # 2b. The whole point of this change: a brand-new empty database can be
        # bootstrapped over MCP alone — create the account, record a buy into
        # it, then see the position — without anyone opening a SQL client.
        # Before create_account existed, record_trade rejected every account
        # name because no account could be created in the first place.
        # Bind ONE session — `lambda: _empty_session()` would hand every
        # request its own fresh empty database, so record_trade would never see
        # the account create_account had just written.
        bootstrap_session = _empty_session()
        app.dependency_overrides[get_session] = lambda: bootstrap_session

        create_resp = _call_tool(
            client, session_id, 5, "create_account", {"name": "Chase", "tax_type": "taxable"}
        )
        assert create_resp.status_code == 200, create_resp.text
        assert create_resp.json()["result"].get("isError") is not True, create_resp.text

        trade_resp = _call_tool(
            client,
            session_id,
            6,
            "record_trade",
            {
                "ticker": "NVDA",
                "account": "Chase",
                "action": "buy",
                "shares": 10,
                "price": 100.0,
                "trade_date": "2026-01-01",
            },
        )
        assert trade_resp.status_code == 200, trade_resp.text
        assert trade_resp.json()["result"].get("isError") is not True, trade_resp.text

        # record_prices must actually be callable, not merely listed. Its
        # body is wrapped in an object for exactly this reason: MCP tool
        # arguments are an object by protocol and fastapi-mcp forwards them
        # as the body verbatim, so a top-level array endpoint 422s here
        # while still showing up in tools/list.
        # The repair path has to survive a real MCP call, not just appear in
        # the schema. record_prices is the cautionary tale directly above:
        # listed correctly, 422 on every invocation.
        gap_lot = Lot(
            user_id="u1",
            account_id=bootstrap_session.exec(select(Account)).first().id,
            ticker="KWEB",
            current_shares=200,
            avg_cost=0, avg_cost_source="markdown",
        )
        bootstrap_session.add(gap_lot)
        bootstrap_session.commit()

        # Sells the whole position on purpose: this test function shares one
        # database with the assertions further down, and a lot left open
        # would push position_count from 1 to 2 there.
        refused = _call_tool(
            client, session_id, 61, "record_trade",
            {"ticker": "KWEB", "account": "Chase", "action": "sell", "shares": 200,
             "price": 28.11, "trade_date": "2026-05-18"},
        )
        assert refused.status_code == 200, refused.text
        assert refused.json()["result"].get("isError") is True, refused.text

        repaired = _call_tool(
            client, session_id, 62, "record_trade",
            {"ticker": "KWEB", "account": "Chase", "action": "sell", "shares": 200,
             "price": 28.11, "trade_date": "2026-05-18", "cost_basis_per_share": 22.40},
        )
        assert repaired.status_code == 200, repaired.text
        # Asserted as "not an error" rather than "not 422": a 422 here would
        # surface as isError, and so would anything else that went wrong.
        assert repaired.json()["result"].get("isError") is not True, repaired.text
        assert bootstrap_session.exec(
            select(Lot).where(Lot.ticker == "KWEB")
        ).one().avg_cost == 22.40

        record_resp = _call_tool(
            client,
            session_id,
            11,
            "record_prices",
            {"prices": [{"ticker": "NVDA", "price": 111.0, "as_of_date": "2026-08-01"}]},
        )
        assert record_resp.status_code == 200, record_resp.text
        record_result = record_resp.json()["result"]
        assert record_result.get("isError") is not True, record_result
        assert '"written":1' in record_result["content"][0]["text"].replace(" ", "")

        # Without a price the position exists but is worth nothing yet --
        # refresh_prices is what closes that gap, and it is reachable over
        # MCP so a fresh deployment can fill its own prices table without
        # waiting on an external fetcher.
        # CALLED WITH ARGUMENTS, not merely listed. refresh_prices changed
        # meaning in this change -- it takes a window now and writes a row
        # per trading day -- and a tool whose semantics moved is exactly
        # where "it appears in tools/list" proves nothing. record_prices is
        # the cautionary tale in this same file: listed, and 422 on every
        # call, because MCP arguments are an object by protocol while that
        # endpoint wanted a top-level array.
        #
        # The window is asserted where it lands (the fetch call), not just
        # accepted: a handler that ignored start and end would answer 200
        # either way.
        #
        # Folded into this test rather than given its own, because
        # fastapi-mcp's session manager can only be initialised once per
        # process -- a second `with client:` anywhere in the file fails with
        # "Task group is not initialized".
        with patch("app.services.prices.fetch_closes") as fetch:
            fetch.return_value = [
                ("NVDA", market_today(), 150.0),
                ("NVDA", market_today() - timedelta(days=1), 149.0),
            ]
            refresh_resp = _call_tool(
                client, session_id, 7, "refresh_prices",
                {"start": "2026-08-11", "end": "2026-08-12"},
            )
        assert refresh_resp.status_code == 200, refresh_resp.text
        refresh_result = refresh_resp.json()["result"]
        assert refresh_result.get("isError") is not True, refresh_result
        refresh_text = refresh_result["content"][0]["text"]
        assert "NVDA" in refresh_text
        assert fetch.call_args.args[1] == date(2026, 8, 11)
        assert fetch.call_args.args[2] == date(2026, 8, 12)
        assert '"trading_days":2' in refresh_text.replace(" ", "")

        chain_positions = _call_tool(client, session_id, 8, "get_positions", {})
        assert chain_positions.status_code == 200, chain_positions.text
        chain_result = chain_positions.json()["result"]
        assert chain_result.get("isError") is not True, chain_result
        chain_text = chain_result["content"][0]["text"]
        assert "NVDA" in chain_text

        # The action filter, called for real rather than merely listed.
        # record_prices taught this file the difference: it appeared in
        # tools/list and 422'd on every call, because MCP arguments are an
        # object by protocol and that endpoint wanted a top-level array.
        # A query parameter is far less likely to break that way, but
        # "listed" and "callable" are still two different claims.
        buys = _call_tool(client, session_id, 12, "get_trades", {"action": "buy"})
        assert buys.status_code == 200, buys.text
        buys_result = buys.json()["result"]
        assert buys_result.get("isError") is not True, buys_result
        buys_text = buys_result["content"][0]["text"]
        assert '"buy"' in buys_text
        assert '"sell"' not in buys_text

        # And a value it does not know still comes back as an error rather
        # than silently returning everything.
        bad = _call_tool(client, session_id, 13, "get_trades", {"action": "nonsense"})
        assert bad.status_code == 200, bad.text
        bad_result = bad.json()["result"]
        # Asserted as a conjunction, not `A or B`. An `or` here would pass
        # on either half, so a tool that returned every trade with a 400
        # somewhere in its text would look identical to one that refused.
        bad_text = str(bad_result)
        assert "400" in bad_text, bad_text
        assert "nonsense" in bad_text, bad_text
        assert '"ticker"' not in bad_text, "a rejected filter must not also return rows"
        assert "Chase" in chain_text
        # 10 shares at 150 -- the market value only exists because
        # refresh_prices ran a moment ago.
        assert "1500" in chain_text.replace(".0", "")

        # get_accounts sees the account it just created, counted as one open
        # position.
        accounts_resp = _call_tool(client, session_id, 9, "get_accounts", {})
        assert accounts_resp.status_code == 200, accounts_resp.text
        accounts_result = accounts_resp.json()["result"]
        assert accounts_result.get("isError") is not True, accounts_result
        accounts_text = accounts_result["content"][0]["text"]
        assert "Chase" in accounts_text
        assert '"position_count":1' in accounts_text.replace(" ", "")

        # 2c. set_position_targets must be callable, not merely listed --
        # and its partial-update rule has to survive the MCP hop. Setting
        # target1 first, then sending only `stop`, proves the omitted field
        # is left alone rather than nulled by the round trip.
        _call_tool(client, session_id, 13, "set_position_targets",
                   {"ticker": "NVDA", "target1": 180.0})
        targets_resp = _call_tool(client, session_id, 14, "set_position_targets",
                                  {"ticker": "NVDA", "stop": 95.0})
        assert targets_resp.status_code == 200, targets_resp.text
        targets_result = targets_resp.json()["result"]
        assert targets_result.get("isError") is not True, targets_result
        targets_text = targets_result["content"][0]["text"].replace(" ", "")
        assert '"stop":95' in targets_text, targets_text
        assert '"target1":180' in targets_text, targets_text

        # The description is the only thing telling a caller not to volunteer
        # every field, so it has to actually reach the tool listing.
        listed = client.post(
            "/mcp",
            headers={**MCP_HEADERS, "mcp-session-id": session_id},
            json={"jsonrpc": "2.0", "id": 15, "method": "tools/list", "params": {}},
        ).json()["result"]["tools"]
        targets_tool = next(t for t in listed if t["name"] == "set_position_targets")
        assert "null" in targets_tool.get("description", "").lower(), targets_tool

        # 2d. A misspelled argument must not read as success over MCP. This
        # is the path that matters most for the guard: a model that gets 200
        # back has no reason to try again.
        typo_resp = _call_tool(client, session_id, 17, "set_position_targets",
                               {"ticker": "NVDA", "stpo": 42.0})
        assert typo_resp.status_code == 200, typo_resp.text
        assert typo_resp.json()["result"].get("isError") is True, typo_resp.text
        after_typo = _call_tool(client, session_id, 18, "get_position",
                                {"ticker": "NVDA"})
        assert '"stop":95' in after_typo.json()["result"]["content"][0]["text"].replace(" ", "")

        # 2d-bis. The order state over MCP, called for real. A field the
        # service accepts is still absent from the tool until the request
        # model declares it, and every service-level test stays green
        # while it is.
        order_resp = _call_tool(client, session_id, 19, "set_position_targets",
                                {"ticker": "NVDA", "stop": 23.0,
                                 "stop_order": "live",
                                 "order_as_of": "2026-10-17"})
        assert order_resp.status_code == 200, order_resp.text
        order_result = order_resp.json()["result"]
        assert order_result.get("isError") is not True, order_result
        order_text = order_result["content"][0]["text"].replace(" ", "")
        assert '"stop_order":"live"' in order_text, order_text
        assert '"order_as_of":"2026-10-17"' in order_text, order_text

        # An unrecognised state must read as a failure, not as success. A
        # model handed 200 has no reason to try again.
        bad_state = _call_tool(client, session_id, 20, "set_position_targets",
                               {"ticker": "NVDA", "stop_order": "resting"})
        assert bad_state.status_code == 200, bad_state.text
        assert bad_state.json()["result"].get("isError") is True, bad_state.text
        still = _call_tool(client, session_id, 21, "get_position",
                           {"ticker": "NVDA"})
        assert '"stop_order":"live"' in still.json()["result"]["content"][0]["text"].replace(" ", "")

        # 2e. The ledger read, called for real rather than merely listed.
        # record_prices was in tools/list and still failed 422 on every
        # call, so a name in the listing proves nothing on its own.
        # get_trades takes no body, but the round trip is what is being
        # checked -- that the tool a model would reach for actually
        # answers.
        ledger_resp = _call_tool(client, session_id, 19, "get_trades", {})
        assert ledger_resp.status_code == 200, ledger_resp.text
        ledger_result = ledger_resp.json()["result"]
        assert ledger_result.get("isError") is not True, ledger_result
        ledger_text = ledger_result["content"][0]["text"]
        assert "NVDA" in ledger_text, ledger_text
        assert "gross_amount" in ledger_text, ledger_text

        # Filters have to survive the MCP argument encoding too, and an
        # inverted range has to stay an error rather than an empty ledger.
        filtered = _call_tool(client, session_id, 20, "get_trades", {"ticker": "ZZZZ"})
        assert filtered.json()["result"].get("isError") is not True
        assert "NVDA" not in filtered.json()["result"]["content"][0]["text"]

        inverted = _call_tool(client, session_id, 21, "get_trades",
                              {"from": "2026-06-01", "to": "2026-01-01"})
        assert inverted.json()["result"].get("isError") is True, inverted.text

        # The ordering caveat has to reach the tool listing -- a model
        # deciding whether it can replay this ledger reads the description
        # and nothing else.
        listed_again = client.post(
            "/mcp",
            headers={**MCP_HEADERS, "mcp-session-id": session_id},
            json={"jsonrpc": "2.0", "id": 22, "method": "tools/list", "params": {}},
        ).json()["result"]["tools"]
        trades_tool = next(t for t in listed_again if t["name"] == "get_trades")
        assert "created_at" in trades_tool.get("description", "").lower(), trades_tool

        # 2f. set_ticker_bucket, called for real. A tool that appears in
        # tools/list and fails on every call is a shape this repository has
        # shipped before: record_prices took a top-level JSON array, which
        # REST accepted and MCP could not produce, so the tool listed fine
        # and returned 422 forever. Only a real tools/call sees that.
        bucket_resp = _call_tool(
            client, session_id, 23, "set_ticker_bucket",
            {"ticker": "NVDA", "bucket": "blue_chip"},
        )
        assert bucket_resp.status_code == 200, bucket_resp.text
        assert bucket_resp.json()["result"].get("isError") is not True, bucket_resp.text
        assert "blue_chip" in bucket_resp.json()["result"]["content"][0]["text"]

        # And the value check answers 400 through MCP too, rather than
        # arriving at the database and surfacing as a 500.
        bad_bucket = _call_tool(
            client, session_id, 24, "set_ticker_bucket",
            {"ticker": "NVDA", "bucket": "other"},
        )
        assert bad_bucket.json()["result"].get("isError") is True, bad_bucket.text

        # 3. Missing Authorization on a tools/call must not blow up the
        # JSON-RPC transport — the underlying 401 from get_current_user_id
        # propagates as an MCP-level tool error (isError: true in a 200
        # response), not an HTTP-level 401 on the /mcp endpoint itself.
        unauth_resp = client.post(
            "/mcp",
            headers={**MCP_HEADERS, "mcp-session-id": session_id},
            json={
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "get_positions", "arguments": {}},
            },
        )

        # The new tools go through the same auth path, not a bypass: no
        # Authorization header means the underlying 401 comes back as an
        # MCP-level tool error too.
        unauth_targets = client.post(
            "/mcp",
            headers={**MCP_HEADERS, "mcp-session-id": session_id},
            json={
                "jsonrpc": "2.0",
                "id": 16,
                "method": "tools/call",
                "params": {
                    "name": "set_position_targets",
                    "arguments": {"ticker": "NVDA", "stop": 1.0},
                },
            },
        )

        unauth_record = client.post(
            "/mcp",
            headers={**MCP_HEADERS, "mcp-session-id": session_id},
            json={
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {
                    "name": "record_prices",
                    "arguments": {
                        "prices": [
                            {"ticker": "NVDA", "price": 1.0, "as_of_date": "2026-08-01"}
                        ]
                    },
                },
            },
        )

        unauth_refresh = client.post(
            "/mcp",
            headers={**MCP_HEADERS, "mcp-session-id": session_id},
            json={
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {"name": "refresh_prices", "arguments": {}},
            },
        )

        unauth_accounts = client.post(
            "/mcp",
            headers={**MCP_HEADERS, "mcp-session-id": session_id},
            json={
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {"name": "get_accounts", "arguments": {}},
            },
        )

    assert unauth_resp.status_code == 200, unauth_resp.text
    unauth_result = unauth_resp.json()["result"]
    assert unauth_result["isError"] is True
    assert "401" in unauth_result["content"][0]["text"]

    assert unauth_accounts.status_code == 200, unauth_accounts.text
    unauth_accounts_result = unauth_accounts.json()["result"]
    assert unauth_accounts_result["isError"] is True
    assert "401" in unauth_accounts_result["content"][0]["text"]

    assert unauth_refresh.status_code == 200, unauth_refresh.text
    unauth_refresh_result = unauth_refresh.json()["result"]
    assert unauth_refresh_result["isError"] is True
    assert "401" in unauth_refresh_result["content"][0]["text"]

    assert unauth_record.status_code == 200, unauth_record.text
    unauth_record_result = unauth_record.json()["result"]
    assert unauth_record_result["isError"] is True
    assert "401" in unauth_record_result["content"][0]["text"]

    assert unauth_targets.status_code == 200, unauth_targets.text
    unauth_targets_result = unauth_targets.json()["result"]
    assert unauth_targets_result["isError"] is True
    assert "401" in unauth_targets_result["content"][0]["text"]
