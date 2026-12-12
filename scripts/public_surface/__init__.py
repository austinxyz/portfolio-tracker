"""What this deployment answers to an unauthenticated caller, and how to check.

`checks` holds the verdict objects; `manifest` holds the enumerated list of
surfaces. Both are pure -- the transport lives in scripts/probe_public_surface.py
-- so the judging can be tested without a network.
"""
