from fastapi import FastAPI

from app.config import settings  # noqa: F401 — imported for its fail-fast side effect at startup
from app.mcp_server import mount_mcp
from app.routers import (
    accounts,
    buckets,
    composition,
    portfolio,
    positions,
    prices,
    ticker_history,
    trades,
    trend,
)

# docs_url / redoc_url / openapi_url are closed, and FastAPI opens all three
# by default. They answered 200 in production for as long as this service has
# existed. No holdings leak through them -- every business endpoint checks the
# token -- but they publish the complete shape of the API to anyone who asks,
# and a service with exactly one user has no reason to.
#
# Closing openapi_url does NOT cost the MCP tools: fastapi-mcp builds its tool
# table by calling get_openapi() over the route table, not by fetching this
# route. That was measured, and tests/test_public_surface.py holds it, because
# the failure under a future version of that library would be tools quietly
# disappearing far from whatever caused it.
#
# /health stays open on purpose -- Render's health check needs it, and it
# answers {"status": "ok"} and nothing else.
app = FastAPI(
    title="stock-positions",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.include_router(positions.router)
app.include_router(trades.router)
app.include_router(portfolio.router)
# Routers must all be registered before mount_mcp: FastApiMCP snapshots the
# route table at mount time, so anything included afterwards is invisible to
# the MCP tool list.
app.include_router(accounts.router)
app.include_router(prices.router)
app.include_router(buckets.router)
app.include_router(trend.router)
app.include_router(ticker_history.router)
app.include_router(composition.router)
mount_mcp(app)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
