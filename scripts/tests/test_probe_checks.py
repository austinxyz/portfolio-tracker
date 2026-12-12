"""The probe's verdict objects, exercised against fabricated responses.

NO NETWORK. Every response here is a stub. The probe's transport is a
separate concern; what is tested here is whether a given response is judged
correctly, because that is where being wrong is invisible.

THE POINT OF THIS FILE is the pair at the bottom. An unauthenticated MCP
tool call is *supposed* to answer HTTP 200 -- the underlying 401 comes back
as an MCP-level tool error carried inside a successful JSON-RPC response
(see backend/tests/test_mcp_server.py, which asserts exactly that). So:

    StatusIs(401)   against /mcp is false no matter what
    StatusIs(200)   against /mcp is TRUE no matter what, including when
                    authentication has stopped working entirely

Both read as perfectly ordinary checks. One of them passes forever. The test
`test_status_only_check_passes_on_an_auth_failure` feeds an authentication
failure to the weaker checker and asserts it reports success -- that is what
holds the two apart, and without it the manifest could quietly be switched
to the cheaper one.
"""

from dataclasses import dataclass
from typing import Any

import pytest

from public_surface.checks import McpToolCallDenied, StatusIs
from public_surface.manifest import build_manifest


@dataclass
class FakeResponse:
    """The minimum a checker is allowed to depend on."""

    status_code: int
    body: Any = None
    text: str = ""

    def json(self) -> Any:
        if self.body is None:
            raise ValueError("no JSON body")
        return self.body


def _mcp_body(*, is_error: bool, text: str) -> dict:
    """The shape fastapi-mcp returns for a tools/call."""
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {"isError": is_error, "content": [{"type": "text", "text": text}]},
    }


class TestStatusIs:
    def test_passes_when_the_code_matches(self):
        assert StatusIs(404).judge(FakeResponse(status_code=404)).ok

    def test_fails_when_the_code_differs(self):
        assert not StatusIs(404).judge(FakeResponse(status_code=200)).ok

    def test_the_failure_names_both_numbers(self):
        # A verdict that says "failed" without saying what it wanted and what
        # it got sends the reader back to the code to find out.
        outcome = StatusIs(404).judge(FakeResponse(status_code=200))
        assert "404" in outcome.expected
        assert "200" in outcome.actual


class TestMcpToolCallDenied:
    def test_passes_when_the_tool_error_carries_a_401(self):
        resp = FakeResponse(
            status_code=200,
            body=_mcp_body(is_error=True, text="Error calling get_positions: 401"),
        )
        assert McpToolCallDenied().judge(resp).ok

    def test_fails_when_the_call_succeeded(self):
        # Authentication is not working: an anonymous caller got data.
        resp = FakeResponse(
            status_code=200,
            body=_mcp_body(is_error=False, text='[{"ticker": "NVDA"}]'),
        )
        assert not McpToolCallDenied().judge(resp).ok

    def test_fails_when_the_error_is_not_about_authentication(self):
        # isError alone is not enough -- a malformed request is also an
        # error, and it would let a broken probe read as a working gate.
        resp = FakeResponse(
            status_code=200,
            body=_mcp_body(is_error=True, text="Unknown tool: nope"),
        )
        assert not McpToolCallDenied().judge(resp).ok

    def test_fails_when_the_body_is_not_json(self):
        resp = FakeResponse(status_code=406, text="Not Acceptable")
        assert not McpToolCallDenied().judge(resp).ok


class TestTheTwoCheckersAreNotInterchangeable:
    """The control pair. Same response, opposite verdicts."""

    AUTH_HAS_FAILED = FakeResponse(
        status_code=200,
        body=_mcp_body(is_error=False, text='[{"ticker": "NVDA"}]'),
    )

    def test_the_body_check_catches_it(self):
        assert not McpToolCallDenied().judge(self.AUTH_HAS_FAILED).ok

    def test_status_only_check_passes_on_an_auth_failure(self):
        # THIS ASSERTION IS THE POINT. A status-only checker reports success
        # while an anonymous caller is reading the portfolio, because 200 is
        # the correct status for this endpoint either way.
        assert StatusIs(200).judge(self.AUTH_HAS_FAILED).ok


class TestManifest:
    """The list has to be a list -- enumerable, and inspectable without
    reading control flow. Assertions scattered through main() are not a
    manifest: nothing can tell whether an entry is missing.
    """

    @pytest.fixture
    def manifest(self):
        return build_manifest()

    def test_every_entry_is_fully_populated(self):
        for check in build_manifest():
            assert check.name
            assert check.request is not None
            assert check.expect is not None
            # `why` is not decoration. Every entry here exists because
            # something was once open that should not have been, and the
            # next person deserves to know which.
            assert check.why

    @pytest.mark.parametrize(
        "path",
        ["/docs", "/redoc", "/openapi.json", "/health", "/mcp"],
    )
    def test_backend_surface_is_listed(self, manifest, path):
        assert any(c.request.path == path for c in manifest), path

    def test_a_business_endpoint_is_listed(self, manifest):
        assert any(c.request.path.startswith("/api/") for c in manifest)

    def test_the_frontend_root_is_listed(self, manifest):
        roots = [c for c in manifest if c.request.base == "frontend" and c.request.path == "/"]
        assert roots, [c.name for c in manifest]

    def test_the_mcp_entry_does_not_use_a_status_check(self, manifest):
        # Guards the specific regression this whole file is about: someone
        # simplifying the manifest to "everything is a status code".
        mcp = next(c for c in manifest if c.request.path == "/mcp")
        assert isinstance(mcp.expect, McpToolCallDenied)

    def test_names_are_unique(self, manifest):
        names = [c.name for c in manifest]
        assert len(names) == len(set(names))
