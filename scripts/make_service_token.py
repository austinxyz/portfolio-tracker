"""Print the long-lived SERVICE_TOKEN the frontend uses to call the backend.

The secret never leaves this machine: it is read from the environment (or from
backend/.env), signed locally, and only the resulting token is printed.

Usage:

    # reads SUPABASE_JWT_SECRET from backend/.env
    cd backend && uv run python ../scripts/make_service_token.py

    # or point it at the production secret without writing it to a file
    SUPABASE_JWT_SECRET=<prod secret> uv run python ../scripts/make_service_token.py

The printed token goes into Vercel's SERVICE_TOKEN environment variable.

`sub` is an opaque, stable user identifier — it is stored verbatim in the
user_id columns of accounts/lots/daily_snapshots, so changing it makes existing
rows invisible to the app. `aud` must stay "authenticated" to match what
backend/app/auth.py verifies.
"""

import argparse
import os
import sys
from pathlib import Path

import jwt
from dotenv import load_dotenv

DEFAULT_SUBJECT = "owner"
AUDIENCE = "authenticated"


def load_secret() -> str:
    secret = os.environ.get("SUPABASE_JWT_SECRET")
    if secret:
        return secret

    backend_env = Path(__file__).resolve().parent.parent / "backend" / ".env"
    load_dotenv(backend_env)
    secret = os.environ.get("SUPABASE_JWT_SECRET")
    if not secret:
        sys.exit(
            f"SUPABASE_JWT_SECRET is not set and was not found in {backend_env}.\n"
            "Copy it from Supabase: Project Settings -> API -> JWT Secret."
        )
    return secret


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sub",
        default=DEFAULT_SUBJECT,
        help=f"subject claim stored as user_id (default: {DEFAULT_SUBJECT})",
    )
    args = parser.parse_args()

    secret = load_secret()
    if len(secret) < 32:
        print(
            f"warning: secret is {len(secret)} bytes; HS256 wants at least 32. "
            "A short secret is fine for local development but not for production.",
            file=sys.stderr,
        )

    print(jwt.encode({"sub": args.sub, "aud": AUDIENCE}, secret, algorithm="HS256"))


if __name__ == "__main__":
    main()
