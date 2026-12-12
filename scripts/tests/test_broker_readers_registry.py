"""The reader package's seams: the registry, and the compatibility shell.

`scripts/broker_gl.py` stays as a re-export so existing imports keep
working. That shell is convenient and it is also a trap: changing the
package while forgetting the shell produces no error anywhere, and the two
just drift. So the assertion is IDENTITY -- `is`, not equality -- because a
second copy of a function compares equal to nothing useful and would pass
any weaker check.
"""

from datetime import date

import broker_gl
import broker_readers
from broker_readers import GainLossRow, etrade


def _string_literals(module) -> set[str]:
    """Every string constant in a module EXCEPT its docstrings.

    A grep over the source cannot tell "this module reads that column" from
    "this module's docstring explains why it does not", and both parsers
    here deliberately document the columns they refuse to touch.
    """
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(module))
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef)):
            body = getattr(node, "body", None)
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                docstrings.add(id(body[0].value))
    return {
        n.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant)
        and isinstance(n.value, str)
        and id(n) not in docstrings
    }


class TestTheShellReExportsRatherThanReimplementing:
    def test_parse_gain_loss_is_the_same_object(self):
        assert broker_gl.parse_gain_loss is etrade.parse_gain_loss

    def test_read_gain_loss_is_the_same_object(self):
        assert broker_gl.read_gain_loss is etrade.read_gain_loss

    def test_weighted_by_sale_date_is_the_same_object(self):
        # Format-agnostic, so it lives in the contract module rather than
        # inside any one broker's reader.
        assert broker_gl.weighted_by_sale_date is broker_readers.weighted_by_sale_date

    def test_the_exception_type_is_the_same_object(self):
        # If these ever diverge, an `except BrokerGLUnusable` in the caller
        # silently stops catching what the reader raises.
        assert broker_gl.BrokerGLUnusable is broker_readers.BrokerGLUnusable

    def test_gain_loss_row_is_the_same_object(self):
        assert broker_gl.GainLossRow is GainLossRow


class TestTheRegistry:
    def test_all_three_readers_are_registered(self):
        # Set EQUALITY, not membership. `"etrade" in READERS` passes with two
        # of the three missing, and a registry missing a format fails as
        # "unknown format", which reads like a typo in the argument rather
        # than a reader that never got wired up.
        assert set(broker_readers.READERS) == {"etrade", "chase", "fidelity"}

    def test_every_entry_is_callable(self):
        for name, reader in broker_readers.READERS.items():
            assert callable(reader), name


class TestNoBrokerBranchingDownstream:
    """The point of the registry, asserted rather than only intended.

    A chain of `if fmt == "fidelity"` is how one broker's quirks reach
    another's code path. The spec forbids it; this reads the source.
    """

    def test_the_shared_modules_never_name_a_broker(self):
        import inspect

        for module in (broker_readers, broker_gl):
            source = inspect.getsource(module)
            # Docstrings legitimately name brokers when explaining why the
            # package is shaped this way; code must not.
            code = "\n".join(
                line for line in source.splitlines()
                if not line.lstrip().startswith("#")
            )
            for broker in ("chase", "fidelity"):
                # Allowed only as a registry key, never in a conditional.
                assert f'== "{broker}"' not in code, (module.__name__, broker)
                assert f"== '{broker}'" not in code, (module.__name__, broker)


class TestEtradeFillsTheContract:
    """The reader must produce rows the contract accepts, with the acquired
    date read rather than invented, and the cost taken from the adjusted
    column for BOTH plan types.

    Reading the unadjusted column is wrong for each of them and wrong in the
    same direction: an RSU's acquisition cost is 0 (basis is the vest-date
    market value), and an ESPP's is the discounted price with the discount
    recognised separately. Both mistakes overstate gain and both produce an
    ordinary-looking positive number.
    """

    def test_rows_carry_the_acquired_date_and_a_derived_term(self, etrade_workbook):
        rows = etrade.parse_gain_loss(etrade.read_gain_loss(etrade_workbook))
        assert rows, "no rows parsed"
        for row in rows:
            assert isinstance(row.acquired_date, date)
            assert row.term in ("short", "long")

    def test_an_rsu_takes_the_adjusted_column(self, etrade_workbook):
        rows = etrade.parse_gain_loss(etrade.read_gain_loss(etrade_workbook))
        rsu = next(r for r in rows if r.plan_type == "RS")
        # 63.84 is Adjusted; Acquisition for this row is 0, which the
        # contract would refuse outright -- so a reader taking the wrong
        # column here fails loudly rather than quietly, by construction.
        assert rsu.cost_per_share == 63.84

    def test_an_espp_takes_the_adjusted_column(self, etrade_workbook):
        rows = etrade.parse_gain_loss(etrade.read_gain_loss(etrade_workbook))
        espp = next(r for r in rows if r.plan_type == "ESPP")
        # Acquisition is 32.9035 and the discount 5.8065; Adjusted (38.71)
        # already has the discount added back. Taking Acquisition here would
        # understate basis by exactly the discount and NOT be refused --
        # which is why this case is separate from the RSU one.
        assert espp.cost_per_share == 38.71

    def test_the_term_is_derived_from_dates_not_from_the_status_column(self):
        # Every sample row says "Long" in Capital Gains Status. One of them
        # was acquired 2025-03-15 and sold 2026-04-06 -- 387 days, long by
        # the dates too, so agreeing with the column proves nothing on its
        # own. What this asserts is that the column is never READ.
        #
        # Via the AST rather than a grep over the source: the module's
        # docstring names the column while explaining that it is ignored,
        # and a grep cannot tell that apart from using it.
        assert "Capital Gains Status" not in _string_literals(etrade)

    def test_the_status_column_check_would_notice(self):
        # The control for the assertion above. Docstrings are excluded from
        # what it inspects, so it must still see a real literal -- otherwise
        # it would pass against a parser that reads the column all day.
        assert "Adjusted Cost Basis Per Share" in _string_literals(etrade)
