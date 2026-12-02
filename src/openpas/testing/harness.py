"""Run engine steps one at a time on a state you set up directly.

A full ``evaluate`` call issues a policy and replays every month of its
history. To test one rule (a rider charge, an anniversary credit, a withdrawal
in year 7, an MVA quote) you usually only want the contract in a known state
and that one step::

    h = StepHarness().given(segments={"FIXED": "80000"}, piv="110000", contract_year=4)
    posted = h.withdraw("2023-06-15", "5000")
    assert h.piv == Decimal("103125.00")

Each step returns the ledger entries it posted.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from openpas.contract import Contract, Transaction
from openpas.dates import anniversary
from openpas.engine.processor import ContractRun, ContractValues
from openpas.engine.state import (
    IncomeState,
    LedgerEntry,
    Segment,
    State,
    Status,
    SurrenderQuote,
)
from openpas.examples import example_product
from openpas.market import MarketData
from openpas.product.model import ProductVersion
from openpas.testing import builders
from openpas.testing.builders import DateLike, Num, d, dec


@dataclass(frozen=True)
class IncomeSpec:
    """Income already in payment, for ``StepHarness.given(income=...)``."""

    locked_rate: Num
    annual_amount: Num
    frequency: str = "annual"
    next_payment: DateLike | None = None  # default: the next anniversary
    election_date: DateLike | None = None  # default: the issue date
    joint: bool = False
    payments_made: int = 0


class StepHarness:
    def __init__(
        self,
        *,
        product: ProductVersion | None = None,
        market: MarketData | None = None,
        contract: Contract | None = None,
    ) -> None:
        version = product.version if product else (contract.product_version if contract else 2)
        self.contract = contract or builders.contract(product_version=version)
        self.product = product or example_product(self.contract.product_version)
        self.market = market or builders.market()
        self.run = ContractRun(self.contract, self.product, self.market)

    # ---------------------------------------------------------------- setup
    def issued(self) -> StepHarness:
        """Start from a freshly issued contract (premium, PIV bonus, free amount)."""
        self.run.issue()
        return self

    def given(
        self,
        *,
        segments: dict[str, Num],
        piv: Num = "0",
        status: Status | str = Status.ACTIVE,
        contract_year: int = 1,
        allocation: dict[str, Num] | None = None,
        free_remaining: Num | None = None,
        declared: dict[str, dict[str, Num]] | None = None,
        income: IncomeSpec | None = None,
        living: list[str] | None = None,
        mva_issue_rate: Num | None = None,
        minimum_value: Num | None = None,
        rider_charge_rate: Num | None = None,
    ) -> StepHarness:
        """Put the contract straight into a state, skipping issue and replay.

        Segment terms start on the anniversary that began ``contract_year`` and
        use the product's declared rates for that date unless ``declared`` says
        otherwise. ``allocation`` defaults to each segment's share of the AV.
        """
        c, p = self.contract, self.product
        term_start = anniversary(c.issue_date, contract_year - 1)
        values = {k: p.rounding.money(dec(v)) for k, v in segments.items()}
        total = sum(values.values(), Decimal(0))
        s = State()
        s.status = Status(status)
        s.contract_year = contract_year
        s.segments = {
            sid: Segment(
                sid,
                value,
                term_start,
                {k: dec(v) for k, v in declared[sid].items()}
                if declared and sid in declared
                else p.declared(sid, term_start),
            )
            for sid, value in values.items()
        }
        s.piv = p.rounding.money(dec(piv))
        if allocation is not None:
            s.allocation = {k: dec(v) for k, v in allocation.items()}
        elif total > 0:
            s.allocation = {k: v / total for k, v in values.items()}
        else:
            s.allocation = {k: Decimal(1) / len(values) for k in values}
        s.living = living if living is not None else [life.id for life in c.covered_lives]
        if free_remaining is not None:
            s.free_remaining = dec(free_remaining)
        elif s.status is Status.ACTIVE:
            s.free_remaining = p.rounding.money(total * p.free_withdrawal_rate)
        if income is not None:
            s.income = IncomeState(
                election_date=d(income.election_date) if income.election_date else c.issue_date,
                frequency=income.frequency,
                joint=income.joint,
                locked_rate=dec(income.locked_rate),
                annual_amount=dec(income.annual_amount),
                next_payment=d(income.next_payment)
                if income.next_payment
                else anniversary(c.issue_date, contract_year),
                payments_made=income.payments_made,
            )
        s.rider_charge_rate = (
            dec(rider_charge_rate)
            if rider_charge_rate is not None
            else p.rider.charge_rate_for_year_starting(term_start)
        )
        if p.mva is not None:
            s.mva_issue_rate = (
                dec(mva_issue_rate)
                if mva_issue_rate is not None
                else self.market.index_value(p.mva.reference_rate, c.issue_date)
            )
        if minimum_value is not None:
            s.minimum_value = dec(minimum_value)
        self.run.s = s
        return self

    # ----------------------------------------------------------------- steps
    def _posted(self, before: int) -> list[LedgerEntry]:
        return self.run.ledger[before:]

    def charge_rider(self, on: DateLike) -> list[LedgerEntry]:
        n = len(self.run.ledger)
        self.run.charge_rider(d(on))
        return self._posted(n)

    def anniversary(self, on: DateLike | None = None) -> list[LedgerEntry]:
        """End the current contract year (credits, renewals, income recalculation).

        Rider charges are not taken; call ``charge_rider`` first if you want
        the 12th month's charge, as the engine does.
        """
        year = self.run.s.contract_year
        day = d(on) if on else anniversary(self.contract.issue_date, year)
        n = len(self.run.ledger)
        self.run.anniversary(day, year)
        return self._posted(n)

    def pay_income(self, on: DateLike | None = None) -> list[LedgerEntry]:
        s = self.run.s
        day = d(on) if on else (s.income.next_payment if s.income else None)
        if day is None:
            raise ValueError("No income in payment; give StepHarness.given(income=...)")
        n = len(self.run.ledger)
        self.run.pay_income(day)
        return self._posted(n)

    def apply(self, transaction: Transaction) -> list[LedgerEntry]:
        n = len(self.run.ledger)
        self.run.apply(transaction)
        return self._posted(n)

    def withdraw(self, on: DateLike, amount: Num) -> list[LedgerEntry]:
        return self.apply(builders.withdrawal(on, amount))

    def surrender(self, on: DateLike) -> list[LedgerEntry]:
        return self.apply(builders.surrender(on))

    def elect_income(self, on: DateLike, frequency: str = "annual") -> list[LedgerEntry]:
        return self.apply(builders.elect_income(on, frequency))

    def quote(self, on: DateLike, amount: Num | None = None) -> SurrenderQuote:
        """Price a withdrawal (or, with no amount, a full surrender) without doing it."""
        return self.run.quote(d(on), None if amount is None else dec(amount))

    def values(self, on: DateLike) -> ContractValues:
        return self.run.values(d(on))

    # ---------------------------------------------------------------- reads
    @property
    def state(self) -> State:
        return self.run.s

    @property
    def av(self) -> Decimal:
        return self.run.s.account_value

    @property
    def piv(self) -> Decimal:
        return self.run.s.piv

    @property
    def ledger(self) -> list[LedgerEntry]:
        return list(self.run.ledger)

    def postings(self, kind: str) -> list[LedgerEntry]:
        return [e for e in self.run.ledger if e.kind == kind]

    def segment(self, strategy_id: str) -> Decimal:
        return self.run.s.segments[strategy_id].value


def on(day: DateLike) -> date:
    """Shorthand for turning an ISO string into a date in assertions."""
    return d(day)
