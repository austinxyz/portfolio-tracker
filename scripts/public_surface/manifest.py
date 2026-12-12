"""The list of surfaces this deployment exposes, and what each should answer.

A LIST, not a principle. "Have a probe for anything we say is off" cannot
fail against a system, and a requirement that cannot fail is worse than
none -- it implies a protection that is not there. An enumerated manifest
fails when an entry is missing, extra, or wrong about what it expects.

Every `why` below names something that was actually open. They are not
commentary; they are the reason the entry exists, and the next person
deciding whether an entry is still needed reads them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from public_surface.checks import Check, McpToolCallDenied, StatusIs

Base = Literal["backend", "frontend"]


@dataclass(frozen=True)
class Request:
    """What to send. `base` selects which deployment, resolved by the runner."""

    base: Base
    path: str
    method: str = "GET"
    json_body: dict | None = None
    headers: dict[str, str] = field(default_factory=dict)
    # Entries that can only be answered with credentials. The runner SKIPS
    # these when none are configured, and says so -- a silently omitted
    # check and a passing one look identical otherwise.
    needs_credentials: bool = False
    # The MCP entry needs an initialize handshake before it can call a tool.
    mcp_tool: str | None = None


@dataclass(frozen=True)
class SurfaceCheck:
    name: str
    request: Request
    expect: Check
    why: str


def build_manifest() -> list[SurfaceCheck]:
    """Every surface, with its expectation.

    Takes no base URLs. Each entry names which deployment it belongs to
    (`Request.base`) and the transport resolves that to a host, so the same
    manifest runs against localhost and against production -- a probe that
    only works in one place gets run in neither.

    An earlier version accepted `backend` and `frontend` and discarded them.
    A parameter that looks like it configures something and configures
    nothing is the same failure this whole change is about, one size down.
    """
    return [
        SurfaceCheck(
            name="backend /docs",
            request=Request(base="backend", path="/docs"),
            expect=StatusIs(404),
            why=(
                "FastAPI opens Swagger UI by default. It answered 200 in "
                "production and lets anyone drive the API interactively."
            ),
        ),
        SurfaceCheck(
            name="backend /redoc",
            request=Request(base="backend", path="/redoc"),
            expect=StatusIs(404),
            why="Same default as /docs, read-only viewer.",
        ),
        SurfaceCheck(
            name="backend /openapi.json",
            request=Request(base="backend", path="/openapi.json"),
            expect=StatusIs(404),
            why=(
                "The load-bearing one of the three: /docs and /redoc are "
                "viewers, this is the document a scripted caller would take."
            ),
        ),
        SurfaceCheck(
            name="backend /health",
            request=Request(base="backend", path="/health"),
            expect=StatusIs(200),
            why=(
                "Deliberately open -- Render's health check needs it and it "
                "answers {'status': 'ok'} and nothing else. Listed so that "
                "closing it by accident is caught too."
            ),
        ),
        SurfaceCheck(
            name="backend /api/accounts without a token",
            request=Request(base="backend", path="/api/accounts"),
            expect=StatusIs(401),
            why="Every business endpoint requires the service token.",
        ),
        SurfaceCheck(
            name="backend /api/positions without a token",
            request=Request(base="backend", path="/api/positions"),
            expect=StatusIs(401),
            why=(
                "A second endpoint, because one passing endpoint does not "
                "establish that the dependency is wired everywhere."
            ),
        ),
        SurfaceCheck(
            name="backend /mcp tool call without a token",
            request=Request(
                base="backend",
                path="/mcp",
                method="POST",
                mcp_tool="get_positions",
            ),
            expect=McpToolCallDenied(),
            why=(
                "Read-only tool, on purpose. And judged by BODY: an "
                "unauthenticated MCP call is supposed to answer HTTP 200 "
                "with the 401 inside it, so a status check here can never "
                "fail. Probing this by status code returned 406 and 400 "
                "against production, both rejected by transport before "
                "authentication was consulted -- neither meant anything."
            ),
        ),
        SurfaceCheck(
            name="frontend / without credentials",
            request=Request(base="frontend", path="/"),
            expect=StatusIs(401),
            why=(
                "The site served the whole portfolio to anyone until "
                "2026-08-13. The backend had a door; the browser walked "
                "past it."
            ),
        ),
        SurfaceCheck(
            name="frontend /_next/static without credentials",
            request=Request(base="frontend", path="/_next/static/chunks/main.js"),
            expect=StatusIs(401),
            why=(
                "The gate has no matcher, so static assets are behind it "
                "too. A matcher added later would open exactly these paths."
            ),
        ),
        SurfaceCheck(
            name="frontend / with correct credentials",
            request=Request(base="frontend", path="/", needs_credentials=True),
            expect=StatusIs(200),
            why=(
                "The only entry that can tell 'authentication works' apart "
                "from 'the variables are missing'. proxy.ts fails closed, so "
                "both answer 401 and even the headers match. Verifying a "
                "fail-closed gate needs BOTH halves: strangers out, owner in."
            ),
        ),
    ]
