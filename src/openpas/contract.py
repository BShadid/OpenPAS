"""Contract inputs: issue data plus the append-only list of transactions.

Each transaction carries two times, which makes the history bitemporal:

* ``effective_date``: when it takes effect on the contract (business time).
* ``recorded_at``: when the carrier learned of it (knowledge time).

Corrections are new ``Reversal`` transactions, never edits, so the engine can
replay "what did we know on date X" exactly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal


@dataclass(frozen=True)
class CoveredLife:
    id: str
    birth_date: date


@dataclass(frozen=True)
class Contract:
    id: str
    product_code: str
    product_version: int
    issue_date: date
    premium: Decimal
    allocation: dict[str, Decimal]  # strategy id -> share of AV, summing to 1
    covered_lives: tuple[CoveredLife, ...]  # first is the annuitant; two means joint rider

    @property
    def joint(self) -> bool:
        return len(self.covered_lives) == 2


@dataclass(frozen=True, kw_only=True)
class Transaction:
    id: str
    effective_date: date
    recorded_at: datetime


@dataclass(frozen=True, kw_only=True)
class Withdrawal(Transaction):
    """Partial withdrawal of a gross amount. Any surrender charge comes out of it."""

    amount: Decimal


@dataclass(frozen=True, kw_only=True)
class FullSurrender(Transaction):
    pass


@dataclass(frozen=True, kw_only=True)
class ElectIncome(Transaction):
    frequency: str


@dataclass(frozen=True, kw_only=True)
class ChangeAllocation(Transaction):
    """New allocation, applied at the next contract anniversary."""

    allocation: dict[str, Decimal] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class ReportDeath(Transaction):
    """A covered life died on ``effective_date``."""

    life_id: str


@dataclass(frozen=True, kw_only=True)
class Reversal(Transaction):
    """Cancels an earlier transaction as if it never happened."""

    reverses: str
