"""The only part of the probe that touches the network.

Kept apart from the judging so the judging can be tested without one. No
test in this repository exercises this module against a real host; the
Migration Plan has the owner run the script instead.

MCP_HEADERS IS COPIED, NOT REMEMBERED. It is verbatim from
backend/tests/test_mcp_server.py, and a test asserts the two still agree
character for character. Probing /mcp by hand against production returned
406 (wrong Accept) and then 400 (GET against streamable-HTTP) -- both
refused by the transport before authentication was ever consulted, so both
proved nothing while looking like answers.
"""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Mapping

from public_surface.manifest import Request

# Verbatim from backend/tests/test_mcp_server.py. Do not "tidy" it.
MCP_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
}

DEFAULT_TIMEOUT = 60  # Render's free tier cold-starts in tens of seconds.


@dataclass(frozen=True)
class HttpResponse:
    """Just enough for the checkers, and nothing they should not see.

    `headers` is here rather than bolted on afterwards because the MCP
    handshake needs one of them (mcp-session-id) and the checkers must not
    have to know that.
    """

    status_code: int
    text: str
    headers: Mapping[str, str] = field(default_factory=dict)

    def json(self) -> Any:
        return json.loads(self.text)


class HttpTransport:
    """urllib, deliberately -- the probe must run from a plain checkout."""

    def __init__(self, *, backend: str, frontend: str, timeout: int = DEFAULT_TIMEOUT):
        self.bases = {"backend": backend.rstrip("/"), "frontend": frontend.rstrip("/")}
        self.timeout = timeout

    def send(
        self, request: Request, *, credentials: tuple[str, str] | None = None
    ) -> HttpResponse:
        if request.mcp_tool is not None:
            return self._mcp_tool_call(request)
        return self._plain(request, credentials=credentials)

    # --- plain ------------------------------------------------------------

    def _plain(
        self, request: Request, *, credentials: tuple[str, str] | None
    ) -> HttpResponse:
        headers = dict(request.headers)
        if credentials is not None:
            raw = f"{credentials[0]}:{credentials[1]}".encode("utf-8")
            headers["Authorization"] = "Basic " + base64.b64encode(raw).decode("ascii")
        return self._fetch(
            self.bases[request.base] + request.path,
            method=request.method,
            headers=headers,
            body=json.dumps(request.json_body).encode() if request.json_body else None,
        )

    # --- mcp --------------------------------------------------------------

    def _mcp_tool_call(self, request: Request) -> HttpResponse:
        """initialize, then one tools/call. Both without credentials.

        Two steps because streamable-HTTP requires a session id, which the
        initialize response returns in a header. A single POST straight to
        tools/call is refused before authentication is reached.
        """
        url = self.bases[request.base] + request.path
        init = self._fetch(
            url,
            method="POST",
            headers=MCP_HEADERS,
            body=json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "public-surface-probe", "version": "1"},
                    },
                }
            ).encode(),
        )
        session_id = init.headers.get("mcp-session-id")
        headers = dict(MCP_HEADERS)
        if session_id:
            headers["mcp-session-id"] = session_id

        return self._fetch(
            url,
            method="POST",
            headers=headers,
            body=json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": request.mcp_tool, "arguments": {}},
                }
            ).encode(),
        )

    # --- the one place urllib is called -----------------------------------

    def _fetch(
        self,
        url: str,
        *,
        method: str,
        headers: dict[str, str],
        body: bytes | None = None,
    ) -> HttpResponse:
        req = urllib.request.Request(url, method=method, data=body)
        for key, value in headers.items():
            req.add_header(key, value)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return HttpResponse(
                    status_code=resp.status,
                    text=resp.read().decode("utf-8", errors="replace"),
                    headers={k.lower(): v for k, v in resp.headers.items()},
                )
        except urllib.error.HTTPError as exc:
            # A 401 or 404 IS the answer here, not an error. urllib raising on
            # them is the single most likely way for this probe to report a
            # transport failure where the gate is working perfectly.
            return HttpResponse(
                status_code=exc.code,
                text=exc.read().decode("utf-8", errors="replace"),
                headers={k.lower(): v for k, v in exc.headers.items()},
            )
