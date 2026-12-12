"""Re-export of app.services.cost_basis.

The replay lives in the backend package because the annual aggregation
needs it too, and a second copy here would be one implementation plus a
future divergence — which this repo met once already, when a duplicate
matcher silently kept the first of two rows that its twin refused.

scripts/ already puts backend/ on sys.path (see each script's bootstrap and
scripts/tests/conftest.py), so importing it costs nothing.
"""

from app.services.cost_basis import (  # noqa: F401
    UnwindNotSelfConsistent,
    _final_state,
    _walk,
    replay_sale_costs,
    solve_opening_cost,
)
