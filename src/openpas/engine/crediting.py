"""Crediting methods. Each method is a small, versioned function registered under
``name@version``; a product file picks one per strategy. A changed method gets a
new version so contracts already pinned to the old one keep their behaviour."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from decimal import Decimal

from openpas.market import MarketData
from openpas.money import ZERO
from openpas.product.model import StrategyDef

CreditingMethod = Callable[[StrategyDef, dict[str, Decimal], MarketData, date, date], Decimal]


def annual_point_to_point_cap_v1(
    strategy: StrategyDef,
    declared: dict[str, Decimal],
    market: MarketData,
    term_start: date,
    term_end: date,
) -> Decimal:
    """Index change from term start to term end, floored and capped.

    rate = min(cap, max(floor, end / start - 1))
    """
    if strategy.index is None:
        raise ValueError(f"{strategy.id}: point-to-point strategy needs an index")
    start = market.index_value(strategy.index, term_start)
    end = market.index_value(strategy.index, term_end)
    change = end / start - 1
    return min(declared["cap"], max(strategy.floor, change))


def fixed_declared_v1(
    strategy: StrategyDef,
    declared: dict[str, Decimal],
    market: MarketData,
    term_start: date,
    term_end: date,
) -> Decimal:
    """Declared annual rate for the term, credited at term end. [Guess] Real fixed
    accounts often credit daily; the spec credits on the same dates as the index."""
    return max(ZERO, declared["rate"])


CREDITING_METHODS: dict[str, CreditingMethod] = {
    "annual_point_to_point_cap@1": annual_point_to_point_cap_v1,
    "fixed_declared@1": fixed_declared_v1,
}


def crediting_method(name: str) -> CreditingMethod:
    try:
        return CREDITING_METHODS[name]
    except KeyError:
        raise LookupError(f"Unknown crediting method {name!r}") from None
