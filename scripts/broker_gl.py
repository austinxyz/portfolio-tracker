"""Compatibility shell. The implementation moved to `broker_readers`.

E*TRADE was the only format when this module was written, so its reading
lived here. Two more brokers arrived with incompatible layouts and a term
column that is right in one of them and wrong in the other, and the reading
became a package: one contract, one module per broker.

This file re-exports so existing imports keep working. It defines nothing.
A test asserts each name here IS the object in the package -- identity, not
equality -- because the failure mode of a shell is a second copy that drifts
without anything reporting it.
"""

from broker_readers import (  # noqa: F401
    BrokerGLUnusable,
    GainLossRow,
    classify_term,
    weighted_by_sale_date,
)
from broker_readers.etrade import (  # noqa: F401
    parse_gain_loss,
    read_gain_loss,
)
