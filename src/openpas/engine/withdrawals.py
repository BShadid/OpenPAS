"""Withdrawal and surrender charge rules (pure functions)."""

from __future__ import annotations

from decimal import Decimal

from openpas.money import ZERO, Rounding


def free_amount_for_year(av_at_year_start: Decimal, rate: Decimal, r: Rounding) -> Decimal:
    """Penalty-free amount for a contract year. [Guess] 10% of the AV at the start
    of the contract year, not cumulative, and none once income has started."""
    return r.money(av_at_year_start * rate)


def surrender_charge(charged_amount: Decimal, rate: Decimal, r: Rounding) -> Decimal:
    if charged_amount <= ZERO:
        return ZERO
    return r.money(charged_amount * rate)


def split_pro_rata(
    amount: Decimal, balances: dict[str, Decimal], r: Rounding
) -> dict[str, Decimal]:
    """Split a deduction across segments in proportion to their values.

    Rounding remainder goes to the largest segment so the parts add up exactly.
    """
    total = sum(balances.values(), ZERO)
    if amount > total:
        raise ValueError(f"Cannot deduct {amount} from {total}")
    if total == ZERO:
        return dict.fromkeys(balances, ZERO)
    parts = {k: r.money(amount * v / total) for k, v in balances.items()}
    largest = max(balances, key=lambda k: (balances[k], k))
    parts[largest] += amount - sum(parts.values(), ZERO)
    return parts
