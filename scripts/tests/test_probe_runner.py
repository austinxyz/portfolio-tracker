"""The probe's runner: what it does with the verdicts, and how it exits.

Still no network. The transport is injected, so these tests hand the runner
a stub that returns whatever response the case needs.

THE EXIT CODE IS THREE-VALUED on purpose. Folding SKIP into success would
let a run that checked half the manifest report the same thing as a run that
checked all of it -- and the half it skips is the credentialed half, the only
entry that can tell "authentication works" apart from "the variables are
missing". That distinction is the entire reason the credentialed entry
exists, so losing it silently would be the worst available outcome.
"""

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from public_surface.checks import McpToolCallDenied, StatusIs
from public_surface.manifest import Request, SurfaceCheck
from public_surface.runner import Status, run_manifest


@dataclass
class FakeResponse:
    status_code: int
    body: Any = None

    def json(self) -> Any:
        if self.body is None:
            raise ValueError("no JSON body")
        return self.body


class StubTransport:
    """Answers from a table keyed by (base, path). Records what it was asked."""

    def __init__(self, table: dict[tuple[str, str], FakeResponse]):
        self.table = table
        self.calls: list[tuple[str, str, str]] = []

    def send(self, request: Request, *, credentials=None) -> FakeResponse:
        self.calls.append((request.base, request.path, request.method))
        return self.table[(request.base, request.path)]


def _check(name: str, path: str, expect, *, needs_credentials: bool = False):
    return SurfaceCheck(
        name=name,
        request=Request(base="backend", path=path, needs_credentials=needs_credentials),
        expect=expect,
        why="test fixture",
    )


OPEN_DOCS = _check("docs closed", "/docs", StatusIs(404))
HEALTH = _check("health open", "/health", StatusIs(200))
OWNER_IN = _check("owner gets in", "/", StatusIs(200), needs_credentials=True)


class TestExitCodes:
    def test_everything_matching_exits_zero(self):
        transport = StubTransport(
            {("backend", "/docs"): FakeResponse(404),
             ("backend", "/health"): FakeResponse(200)}
        )
        report = run_manifest([OPEN_DOCS, HEALTH], transport=transport, credentials=None)
        assert report.exit_code == 0
        assert all(r.status is Status.PASS for r in report.results)

    def test_one_mismatch_exits_one(self):
        transport = StubTransport(
            {("backend", "/docs"): FakeResponse(200),   # still open
             ("backend", "/health"): FakeResponse(200)}
        )
        report = run_manifest([OPEN_DOCS, HEALTH], transport=transport, credentials=None)
        assert report.exit_code == 1

    def test_the_failure_names_the_entry_and_both_values(self):
        transport = StubTransport({("backend", "/docs"): FakeResponse(200)})
        report = run_manifest([OPEN_DOCS], transport=transport, credentials=None)
        rendered = report.render()
        assert "docs closed" in rendered
        assert "404" in rendered   # expected
        assert "200" in rendered   # actual

    def test_a_skip_exits_two_not_zero(self):
        # The case this exit code exists for: without credentials the run
        # cannot distinguish a working gate from an unconfigured one, and
        # reporting 0 would say it had.
        transport = StubTransport({("backend", "/health"): FakeResponse(200)})
        report = run_manifest([HEALTH, OWNER_IN], transport=transport, credentials=None)
        assert report.exit_code == 2
        assert any(r.status is Status.SKIP for r in report.results)

    def test_a_failure_outranks_a_skip(self):
        transport = StubTransport({("backend", "/docs"): FakeResponse(200)})
        report = run_manifest([OPEN_DOCS, OWNER_IN], transport=transport, credentials=None)
        assert report.exit_code == 1

    def test_credentials_present_means_the_entry_runs(self):
        transport = StubTransport({("backend", "/"): FakeResponse(200)})
        report = run_manifest(
            [OWNER_IN], transport=transport, credentials=("owner", "pw")
        )
        assert report.exit_code == 0
        assert transport.calls == [("backend", "/", "GET")]


class TestSkipIsVisible:
    def test_a_skipped_entry_appears_in_the_output(self):
        transport = StubTransport({("backend", "/health"): FakeResponse(200)})
        rendered = run_manifest(
            [HEALTH, OWNER_IN], transport=transport, credentials=None
        ).render()
        assert "SKIP" in rendered
        assert "owner gets in" in rendered

    def test_a_skipped_entry_is_not_counted_as_a_pass(self):
        transport = StubTransport({("backend", "/health"): FakeResponse(200)})
        report = run_manifest([HEALTH, OWNER_IN], transport=transport, credentials=None)
        assert report.passed == 1
        assert report.skipped == 1


class TestReadOnly:
    def test_no_entry_in_the_real_manifest_writes(self):
        from public_surface.manifest import build_manifest

        for check in build_manifest():
            if check.request.method != "GET":
                # The one POST is the MCP handshake; its tool must be a read.
                assert check.request.mcp_tool == "get_positions", check.name


class TestMcpTransportShape:
    """Headers copied from backend/tests/test_mcp_server.py, not remembered.

    Probing /mcp by hand against production returned 406 (Accept wrong) and
    then 400 (GET against streamable-HTTP). Both were refused by the
    transport before authentication was consulted, so both proved nothing.
    """

    def test_headers_match_the_backend_test_verbatim(self):
        from public_surface.transport import MCP_HEADERS

        backend_test = (
            Path(__file__).resolve().parents[2]
            / "backend" / "tests" / "test_mcp_server.py"
        ).read_text(encoding="utf-8")
        for key, value in MCP_HEADERS.items():
            assert f'"{key}": "{value}"' in backend_test, (key, value)

    def test_the_manifest_entry_posts_and_names_a_read_only_tool(self):
        from public_surface.manifest import build_manifest

        mcp = next(c for c in build_manifest() if c.request.path == "/mcp")
        assert mcp.request.method == "POST"
        assert mcp.request.mcp_tool == "get_positions"
        assert isinstance(mcp.expect, McpToolCallDenied)


class TestTheDocumentedInvocation:
    def test_the_command_in_the_docstring_actually_runs(self):
        # Through subprocess, from backend/, the way the Migration Plan says
        # to run it. Structural correctness is not execution: the last script
        # to promise an invocation failed on sys.path while every test passed
        # via conftest.
        repo = Path(__file__).resolve().parents[2]
        result = subprocess.run(
            [sys.executable, str(repo / "scripts" / "probe_public_surface.py"), "--help"],
            cwd=repo / "backend",
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
        assert "--backend" in result.stdout
        assert "--frontend" in result.stdout
