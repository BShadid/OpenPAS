"""Protected Income Value lifetime income rider, version 1 (``piv_lifetime_income@1``).

Pure functions only. The numbers (bonus, multiplier, charge, ages, payout
table) come from the product file; the rules live here.
"""

from __future__ import annotations

from decimal import Decimal

from openpas.money import ONE, ZERO, Rounding
from openpas.product.model import RiderTerms

MODULE = "piv_lifetime_income@1"


def initial_piv(premium: Decimal, terms: RiderTerms, r: Rounding) -> Decimal:
    """PIV at issue = premium x (1 + bonus)."""
    return r.money(premium * (ONE + terms.piv_bonus))


def monthly_charge(
    account_value: Decimal,
    terms: RiderTerms,
    r: Rounding,
    annual_rate: Decimal | None = None,
) -> Decimal:
    """Rider charge = AV x annual rate / 12, from the AV only.

    ``annual_rate`` is the rate in force for the contract year; it defaults to
    the product's charge at issue.
    """
    if account_value <= ZERO:
        return ZERO
    rate = terms.charge_annual_rate if annual_rate is None else annual_rate
    return r.money(account_value * rate / 12)


def piv_credit(piv: Decimal, av_credited_rate: Decimal, terms: RiderTerms, r: Rounding) -> Decimal:
    """PIV credit = PIV x (AV credited rate x multiplier). The multiplier applies to
    the rate, not the dollars, so rider charges do not shrink it."""
    return r.money(piv * av_credited_rate * terms.piv_credit_multiplier)


def proportional_reduction(
    piv: Decimal, amount: Decimal, av_before: Decimal, r: Rounding
) -> Decimal:
    """PIV cut for a withdrawal or income payment = PIV x amount / AV just before."""
    if av_before <= ZERO:
        return ZERO
    return min(piv, r.money(piv * amount / av_before))


def annual_income(piv: Decimal, locked_rate: Decimal, r: Rounding) -> Decimal:
    return r.money(piv * locked_rate)


def grow_guaranteed_income(
    annual: Decimal, credited_rate: Decimal, terms: RiderTerms, r: Rounding
) -> Decimal:
    """After the AV reaches zero the payment grows like the PIV would:
    income x (1 + credited rate x multiplier)."""
    return r.money(annual * (ONE + credited_rate * terms.piv_credit_multiplier))
