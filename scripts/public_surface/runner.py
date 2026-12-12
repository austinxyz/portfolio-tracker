"""Walk the manifest, collect verdicts, decide the exit code.

No I/O of its own: the transport is passed in, so the whole of this module
is testable against stubs. Every failure mode worth catching here is a
reporting one, and reporting bugs are invisible in exactly the way that
matters -- a probe that says PASS is not read twice.

THE EXIT CODE HAS THREE VALUES.

    0   every entry ran and matched
    1   at least one entry did not match
    2   nothing failed, but something did not run

Folding 2 into 0 would make a half-run report the same thing as a full one,
and the half that gets skipped is the credentialed half. That entry is the
only one that can tell a working gate apart from an unconfigured one -- the
gate fails closed, so "authentication works" and "the variables are missing"
both answer 401 with identical headers. Losing it quietly is the worst
outcome available here.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import Iterable, Protocol, Sequence

from public_surface.checks import Outcome, ResponseLike
from public_surface.manifest import Request, SurfaceCheck


class Status(enum.Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    SKIP = "SKIP"


class Transport(Protocol):
    def send(
        self, request: Request, *, credentials: tuple[str, str] | None = None
    ) -> ResponseLike: ...


@dataclass(frozen=True)
class Result:
    check: SurfaceCheck
    status: Status
    outcome: Outcome | None
    note: str = ""


@dataclass(frozen=True)
class Report:
    results: Sequence[Result]

    @property
    def passed(self) -> int:
        return sum(1 for r in self.results if r.status is Status.PASS)

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if r.status is Status.FAIL)

    @property
    def skipped(self) -> int:
        return sum(1 for r in self.results if r.status is Status.SKIP)

    @property
    def exit_code(self) -> int:
        if self.failed:
            return 1
        if self.skipped:
            return 2
        return 0

    def render(self) -> str:
        lines = []
        for r in self.results:
            head = f"[{r.status.value:<4}] {r.check.name}"
            if r.status is Status.SKIP:
                lines.append(f"{head}\n         {r.note}")
            elif r.outcome is not None and r.status is Status.FAIL:
                lines.append(
                    f"{head}\n"
                    f"         expected: {r.outcome.expected}\n"
                    f"         actual:   {r.outcome.actual}\n"
                    f"         why this entry exists: {r.check.why}"
                )
            else:
                lines.append(head)

        lines.append("")
        lines.append(
            f"{self.passed} passed, {self.failed} failed, {self.skipped} skipped"
        )
        if self.skipped:
            # Said out loud. A skip that only shows up as a line among
            # thirty is a skip nobody registers.
            lines.append(
                "NOT a clean run: the skipped entries were not checked at all."
            )
        return "\n".join(lines)


def run_manifest(
    checks: Iterable[SurfaceCheck],
    *,
    transport: Transport,
    credentials: tuple[str, str] | None,
) -> Report:
    results: list[Result] = []
    for check in checks:
        if check.request.needs_credentials and credentials is None:
            results.append(
                Result(
                    check=check,
                    status=Status.SKIP,
                    outcome=None,
                    note=(
                        "no credentials configured "
                        "(PROBE_BASIC_USER / PROBE_BASIC_PASSWORD) -- this is "
                        "the only entry that distinguishes a working gate "
                        "from an unconfigured one"
                    ),
                )
            )
            continue

        try:
            response = transport.send(
                check.request,
                credentials=credentials if check.request.needs_credentials else None,
            )
        except Exception as exc:  # noqa: BLE001 -- a transport error is not a verdict
            results.append(
                Result(
                    check=check,
                    status=Status.FAIL,
                    outcome=Outcome(
                        ok=False,
                        expected=getattr(check.expect, "describe", lambda: "?")(),
                        actual=f"transport error: {type(exc).__name__}: {exc}",
                    ),
                )
            )
            continue

        outcome = check.expect.judge(response)
        results.append(
            Result(
                check=check,
                status=Status.PASS if outcome.ok else Status.FAIL,
                outcome=outcome,
            )
        )
    return Report(results=results)
