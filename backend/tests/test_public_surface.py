"""What this service is willing to answer to an unauthenticated caller.

FastAPI opens /docs, /redoc and /openapi.json by default, and nothing here
had ever closed them: all three answered 200 in production. They do not leak
holdings -- every business endpoint checks the token -- but they publish the
complete shape of the API, and a single-user service has no reason to.

WHY THIS FILE DOES NOT USE TestClient FOR THE MCP CHECK. `mount_mcp()` runs
once at import of app.main and stores a singleton session manager on the
shared `app`; that manager binds a background task to whichever event loop
first reaches /mcp. A second TestClient with its own loop reuses the task
bound to the closed one and fails with "Task group is not initialized" --
see the module docstring of test_mcp_server.py, which exists because of it.
So the tool-table check builds its own FastAPI instance in-process and reads
the tool list directly, never issuing an HTTP request to /mcp.

For the same reason the route checks below use TestClient WITHOUT the
context manager: they need no lifespan, and running one would start that
same session manager.
"""

from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastapi_mcp import FastApiMCP

from app.main import app
from app.mcp_server import TARGET_OPERATIONS
from app.routers import accounts, buckets, portfolio, positions, prices, trades

client = TestClient(app)


class TestDocumentationIsClosed:
    """The three FastAPI opens for you."""

    def test_swagger_ui_is_absent(self):
        assert client.get("/docs").status_code == 404

    def test_redoc_is_absent(self):
        assert client.get("/redoc").status_code == 404

    def test_openapi_schema_is_absent(self):
        # The load-bearing one of the three. /docs and /redoc are viewers;
        # this is the document, and it is what a scripted caller would take.
        assert client.get("/openapi.json").status_code == 404


class TestWhatStaysOpen:
    """Closing the docs must not close these.

    Positive assertions, not "did not 500". A health check that answers 404
    and a business endpoint that answers 404 both look like "not broken" to
    an assertion that only rules things out.
    """

    def test_health_answers_without_credentials(self):
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}

    def test_business_endpoint_still_demands_a_token(self):
        assert client.get("/api/accounts").status_code == 401

    def test_a_second_business_endpoint_still_demands_a_token(self):
        assert client.get("/api/positions").status_code == 401


def _app_with_docs_closed() -> FastAPI:
    """A fresh instance configured the way app.main configures its own."""
    fresh = FastAPI(
        title="stock-positions",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    for router in (positions, trades, portfolio, accounts, prices, buckets):
        fresh.include_router(router.router)
    return fresh


class TestClosingDocsKeepsEveryMcpTool:
    """fastapi-mcp builds its tools from get_openapi() over the route table
    rather than by fetching /openapi.json, so closing the route is safe. That
    was measured, and this test is for the version of the library that
    changes it: the failure would be tools quietly disappearing, far from the
    line that removed them.
    """

    def test_tool_names_match_the_allowlist_exactly(self):
        mcp = FastApiMCP(
            _app_with_docs_closed(),
            name="stock-positions",
            description="probe",
            include_operations=TARGET_OPERATIONS,
        )
        # Set equality, deliberately. "mount did not raise" and "more than
        # zero tools" both pass while half the table is missing.
        assert sorted(t.name for t in mcp.tools) == sorted(TARGET_OPERATIONS)
