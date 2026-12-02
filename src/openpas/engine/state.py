"""Working state of one contract during a replay, and the ledger entries it emits."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum

from openpas.money import ZERO


class Status(StrEnum):
    ACTIVE = "active"  # accumulating, no income yet
    INCOME = "income"  # income elected, AV still positive
    GUARANTEED_INCOME = "guaranteed_income"  # AV is zero, the rider pays
    SURRENDERED = "surrendered"
    DEATH_CLAIM = "death_claim"
    TERMINATED = "terminated"  # income ended at the last covered death

    @property
    def is_closed(self) -> bool:
        return self in (Status.SURRENDERED, Status.DEATH_CLAIM, Status.TERMINATED)


@dataclass
class Segment:
    """Money in one strategy for one crediting term. In the guaranteed-income
    phase segments hold zero and act as the notional allocation."""

    strategy_id: str
    value: Decimal
    term_start: date
    declared: dict[str, Decimal]
    last_rate: Decimal = ZERO


@dataclass
class IncomeState:
    election_date: date
    frequency: str
    joint: bool
    locked_rate: Decimal
    annual_amount: Decimal
    next_payment: date
    payments_made: int = 0


@dataclass(frozen=True)
class DeathClaim:
    date_of_death: date
    account_value: Decimal
    protected_income_value: Decimal
    piv_available: bool
    annuitization_basis: Decimal  # PIV if death is after the wait, otherwise AV
    lump_sum: Decimal  # [Guess] a lump sum of the AV is always available


@dataclass(frozen=True)
class SurrenderQuote:
    """What taking ``gross`` out of the AV pays, step by step."""

    gross: Decimal  # amount taken from the AV
    charged: Decimal  # part above the free amount
    surrender_charge: Decimal
    mva_factor: Decimal
    market_value_adjustment: Decimal  # signed: negative pays less
    minimum_value_top_up: Decimal  # added so a full surrender pays the minimum value
    net: Decimal  # paid out


@dataclass
class State:
    status: Status = Status.ACTIVE
    contract_year: int = 1
    segments: dict[str, Segment] = field(default_factory=dict)
    piv: Decimal = ZERO
    allocation: dict[str, Decimal] = field(default_factory=dict)
    pending_allocation: dict[str, Decimal] | None = None
    living: list[str] = field(default_factory=list)
    free_remaining: Decimal = ZERO
    income: IncomeState | None = None
    death_claim: DeathClaim | None = None
    rider_charge_rate: Decimal | None = None  # annual rate for the current contract year
    mva_issue_rate: Decimal | None = None  # reference rate on the issue date
    minimum_value: Decimal | None = None  # minimum guaranteed surrender value

    @property
    def account_value(self) -> Decimal:
        return sum((seg.value for seg in self.segments.values()), ZERO)


@dataclass(frozen=True)
class LedgerEntry:
    """One posting. The engine only ever appends these."""

    date: date
    kind: str
    amount: Decimal
    account_value: Decimal
    protected_income_value: Decimal
    transaction_id: str | None = None
    note: str = ""
