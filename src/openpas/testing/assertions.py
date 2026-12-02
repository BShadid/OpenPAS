"""Assertion helpers with clear failure messages for money and ledgers."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from decimal import Decimal

from openpas.engine.state import LedgerEntry
from openpas.testing.builders import Num, dec


def assert_money(actual: Decimal | None, expected: Num, what: str = "amount") -> None:
    """Exact comparison to the cent. Write the expected value as a string."""
    if actual is None or actual != dec(expected):
        raise AssertionError(f"{what}: expected {dec(expected)}, got {actual}")


def assert_rate(actual: Decimal, expected: Num, places: int = 6, what: str = "rate") -> None:
    """Compare a rate rounded to ``places`` decimal places."""
    q = Decimal(1).scaleb(-places)
    if actual.quantize(q) != dec(expected).quantize(q):
        raise AssertionError(f"{what}: expected {expected} to {places} places, got {actual}")


def kinds(entries: Iterable[LedgerEntry]) -> list[str]:
    return [e.kind for e in entries]


def assert_postings(entries: Sequence[LedgerEntry], expected: Sequence[tuple[str, Num]]) -> None:
    """Check posting kinds and amounts in order, e.g.
    ``assert_postings(posted, [("WITHDRAWAL", "5000.00"), ("PIV_REDUCTION", "6875.00")])``."""
    got = [(e.kind, e.amount) for e in entries]
    want = [(k, dec(a)) for k, a in expected]
    if got != want:
        lines = "\n".join(f"  {k:<26} {a}" for k, a in got)
        raise AssertionError(f"Postings differ.\nExpected: {want}\nGot:\n{lines}")
