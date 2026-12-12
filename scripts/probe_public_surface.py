"""What this deployment answers to a caller with no credentials.

INVOCATION (a test runs exactly this):

    cd backend && uv run python ../scripts/probe_public_surface.py \\
        --backend https://<render-host> --frontend https://<vercel-host>

Exit code: 0 everything ran and matched, 1 something did not match,
2 nothing failed but something did not run.

WHY THIS IS A SCRIPT AND NOT A COMMAND TYPED EACH TIME. Assembling this at
the prompt went wrong twice in one afternoon: once because PowerShell binds
`curl` to Invoke-WebRequest, where `-s` is read as `-SessionVariable`, and
once because /mcp was probed by status code -- an unauthenticated MCP tool
call answers HTTP 200 by design, so that check could never fail. Both times
the probe was broken and its output looked like a conclusion.

CREDENTIALS come from PROBE_BASIC_USER and PROBE_BASIC_PASSWORD, and are
never printed. Without them the credentialed entry is SKIPPED and the exit
code is 2 -- that entry is the only one that can tell a working gate apart
from an unconfigured one, because the gate fails closed and both answer 401
with identical headers.

READ ONLY. The single POST is the MCP handshake, and the tool it calls is a
read.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# Running this file directly puts scripts/ on sys.path and nothing else; the
# working directory is NOT added. Same guard as the other scripts here.
_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from public_surface.manifest import build_manifest
from public_surface.runner import run_manifest
from public_surface.transport import HttpTransport


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Check what this deployment exposes without credentials. "
            "Exit 0 = all matched, 1 = a mismatch, 2 = something was skipped."
        )
    )
    parser.add_argument(
        "--backend", required=True, help="base URL of the FastAPI service"
    )
    parser.add_argument(
        "--frontend", required=True, help="base URL of the Next.js deployment"
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=60,
        help="seconds per request; Render's free tier cold-starts in tens of them",
    )
    return parser


def _credentials() -> tuple[str, str] | None:
    user = os.environ.get("PROBE_BASIC_USER")
    password = os.environ.get("PROBE_BASIC_PASSWORD")
    if not user or not password:
        return None
    return user, password


def main(argv: list[str] | None = None) -> int:
    # A Windows console is cp1252 by default and cannot encode the report's
    # symbols; the UnicodeEncodeError would be raised from inside print,
    # after every check had already run, and read as the probe crashing.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    args = build_parser().parse_args(argv)
    report = run_manifest(
        build_manifest(),
        transport=HttpTransport(
            backend=args.backend, frontend=args.frontend, timeout=args.timeout
        ),
        credentials=_credentials(),
    )
    print(report.render())
    return report.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
