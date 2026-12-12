"""Verdicts about a single response.

Pure. A checker takes something response-shaped and returns an Outcome. It
does no I/O, so it can be tested against fabricated responses -- which
matters more here than usual, because a probe that judges wrongly reports
success and nobody looks again.

WHY THERE ARE TWO KINDS. Most surfaces are settled by a status code. One is
not: an unauthenticated MCP tool call is *supposed* to answer HTTP 200,
carrying the underlying 401 as an MCP-level tool error inside a successful
JSON-RPC envelope. Against /mcp:

    StatusIs(401)   false no matter what
    StatusIs(200)   TRUE no matter what, including when authentication has
                    stopped working entirely

Both read as ordinary checks and one of them can never fail. That is the
shape this module exists to keep out of the manifest.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class ResponseLike(Protocol):
    """The minimum a checker may depend on.

    Deliberately narrow so tests can hand over a stub without pulling in an
    HTTP library, and so a checker cannot quietly start depending on
    transport details.
    """

    status_code: int

    def json(self) -> Any: ...


@dataclass(frozen=True)
class Outcome:
    """A verdict, and enough of the reasoning to act on it.

    `expected` and `actual` are strings rather than raw values because they
    are printed side by side; a verdict that says "failed" without saying
    what it wanted sends the reader back into the code to find out.
    """

    ok: bool
    expected: str
    actual: str


class Check(Protocol):
    def judge(self, response: ResponseLike) -> Outcome: ...


@dataclass(frozen=True)
class StatusIs:
    """The response's status code is exactly this."""

    code: int

    def judge(self, response: ResponseLike) -> Outcome:
        actual = getattr(response, "status_code", None)
        return Outcome(
            ok=actual == self.code,
            expected=f"HTTP {self.code}",
            actual=f"HTTP {actual}",
        )

    def describe(self) -> str:
        return f"status == {self.code}"


@dataclass(frozen=True)
class McpToolCallDenied:
    """An unauthenticated MCP tool call was refused.

    Three things have to hold, and dropping any one of them produces a check
    that passes when it should not:

      the envelope parses            a 406 or 400 from the transport means
                                     the request never reached authentication
                                     -- that is an inconclusive probe, not a
                                     closed door, and both were seen while
                                     testing this against production by hand

      result.isError is true         false means an anonymous caller got data

      the error text mentions 401    isError alone is not enough. A malformed
                                     request is also an error, so a probe
                                     that had simply broken would read as a
                                     working gate
    """

    def judge(self, response: ResponseLike) -> Outcome:
        try:
            body = response.json()
        except Exception:  # noqa: BLE001 -- any parse failure is inconclusive
            return Outcome(
                ok=False,
                expected=self.describe(),
                actual=f"HTTP {getattr(response, 'status_code', '?')} with no JSON body",
            )

        result = body.get("result") if isinstance(body, dict) else None
        if not isinstance(result, dict):
            return Outcome(
                ok=False,
                expected=self.describe(),
                actual=f"no JSON-RPC result in {body!r:.120}",
            )

        is_error = result.get("isError") is True
        text = " ".join(
            part.get("text", "")
            for part in result.get("content", [])
            if isinstance(part, dict)
        )
        mentions_auth = "401" in text

        if is_error and mentions_auth:
            return Outcome(ok=True, expected=self.describe(), actual="refused with 401")
        if not is_error:
            # The failure this whole check exists for. Spelled out, because
            # the HTTP status beside it says 200 and looks reassuring.
            return Outcome(
                ok=False,
                expected=self.describe(),
                actual="the tool call SUCCEEDED -- an anonymous caller got data",
            )
        return Outcome(
            ok=False,
            expected=self.describe(),
            actual=f"tool error, but not about authentication: {text!r:.120}",
        )

    def describe(self) -> str:
        return "MCP tool error carrying 401 (NOT a status code -- 200 is correct here)"
