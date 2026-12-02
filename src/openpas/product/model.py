"""Product version data model.

A ``ProductVersion`` is immutable. A contract is pinned to one product code and
version at issue and is always evaluated against that version, so changing a
product means publishing a new version, never editing an old one. Declared
renewal rates (caps, fixed rates) are effective-dated data inside the version,
because carriers change them without filing a new product.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from openpas.money import Rounding

FREQUENCIES_PER_YEAR: dict[str, int] = {
    "annual": 1,
    "semiannual": 2,
    "quarterly": 4,
    "monthly": 12,
    "biweekly": 26,
}


@dataclass(frozen=True)
class StrategyDef:
    """One allocation option, such as the capped point-to-point index strategy."""

    id: str
    name: str
    method: str  # crediting module name and version, e.g. "annual_point_to_point_cap@1"
    term_years: int
    index: str | None = None
    floor: Decimal = Decimal(0)
    guaranteed_min_cap: Decimal | None = None
    guaranteed_min_rate: Decimal | None = None


@dataclass(frozen=True)
class RateDeclaration:
    """A declared rate for a strategy, effective for terms starting on or after a date."""

    strategy: str
    effective_from: date
    parameters: dict[str, Decimal]


@dataclass(frozen=True)
class RiderChargeDeclaration:
    """A new rider charge rate for in-force and new contracts, from a date."""

    effective_from: date
    annual_rate: Decimal


@dataclass(frozen=True)
class PayoutBand:
    min_age: int
    max_age: int  # inclusive
    single: Decimal
    joint: Decimal


@dataclass(frozen=True)
class RiderTerms:
    module: str
    piv_bonus: Decimal
    piv_credit_multiplier: Decimal
    charge_annual_rate: Decimal
    min_election_age: int  # income may start on or after this birthday
    max_election_age: int  # income must start before this birthday
    death_piv_wait_years: int
    income_frequencies: tuple[str, ...]
    payout_bands: tuple[PayoutBand, ...]
    # Product options for how scheduled income interacts with the PIV.
    income_payments_reduce_piv: bool = True
    income_never_decreases: bool = False
    # Guaranteed maximum rider charge. None means the charge can never change.
    max_charge_annual_rate: Decimal | None = None
    # Declared changes to the charge (rates.toml [[rider_charge]]), oldest first.
    charge_declarations: tuple[RiderChargeDeclaration, ...] = ()

    def charge_rate_for_year_starting(self, year_start: date) -> Decimal:
        """Charge rate for a contract year that starts on ``year_start``.

        A declared change applies from each contract's first anniversary on or
        after its effective date (and to contracts issued on or after it), the
        same way a new crediting term picks up a newly declared cap.
        """
        rate = self.charge_annual_rate
        for decl in self.charge_declarations:
            if decl.effective_from <= year_start:
                rate = decl.annual_rate
        return rate

    def payout_rate(self, age: int, joint: bool) -> Decimal:
        for band in self.payout_bands:
            if band.min_age <= age <= band.max_age:
                return band.joint if joint else band.single
        raise LookupError(f"No payout percentage for age {age}")


@dataclass(frozen=True)
class MvaTerms:
    """Market Value Adjustment inputs. The rule is in ``openpas.engine.mva``."""

    module: str
    reference_rate: str  # market data series holding the reference interest rate
    spread: Decimal
    applies_to_income_excess: bool = True


@dataclass(frozen=True)
class MinimumValueTerms:
    """Minimum guaranteed surrender value (state nonforfeiture law).

    Starts at ``percent_of_premium`` x premium, grows at ``accumulation_rate``
    each anniversary and falls by every amount taken out.
    """

    percent_of_premium: Decimal
    accumulation_rate: Decimal


@dataclass(frozen=True)
class ProductVersion:
    code: str
    version: int
    name: str
    made_up: bool
    min_issue_age: int
    max_issue_age: int
    min_premium: Decimal
    max_premium: Decimal
    surrender_charges: tuple[Decimal, ...]  # by contract year, 1-based; 0 afterwards
    free_withdrawal_rate: Decimal
    strategies: dict[str, StrategyDef]
    rate_declarations: tuple[RateDeclaration, ...]
    rider: RiderTerms
    rounding: Rounding
    mva: MvaTerms | None = None  # None: no Market Value Adjustment
    minimum_value: MinimumValueTerms | None = None  # None: no minimum value floor

    @property
    def surrender_period_years(self) -> int:
        return len(self.surrender_charges)

    def surrender_charge_rate(self, contract_year: int) -> Decimal:
        if 1 <= contract_year <= len(self.surrender_charges):
            return self.surrender_charges[contract_year - 1]
        return Decimal(0)

    def declared(self, strategy_id: str, on: date) -> dict[str, Decimal]:
        """Rate parameters declared for a term starting on ``on``."""
        candidates = [
            d
            for d in self.rate_declarations
            if d.strategy == strategy_id and d.effective_from <= on
        ]
        if not candidates:
            raise LookupError(f"No declared rate for {strategy_id} on {on}")
        return max(candidates, key=lambda d: d.effective_from).parameters
