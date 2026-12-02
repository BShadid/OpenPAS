"""Small builders for contracts, transactions, products and market data.

Every builder has sensible defaults so a test only states what matters to it::

    c = contract(premium="50000", allocation={"FIXED": "1"})
    txns = [withdrawal("2021-03-15", "2500"), elect_income("2022-01-15")]
"""

from __future__ import annotations

import itertools
from dataclasses import replace
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from openpas.contract import (
    ChangeAllocation,
    Contract,
    CoveredLife,
    ElectIncome,
    FullSurrender,
    ReportDeath,
    Reversal,
    Withdrawal,
)
from openpas.examples import EXAMPLE_PRODUCT_CODE, example_product
from openpas.market import IndexSeries, MarketData
from openpas.money import to_decimal
from openpas.product.model import ProductVersion

DateLike = date | str
Num = Decimal | str | int

_ids = itertools.count(1)


def d(value: DateLike) -> date:
    """Accept a date or an ISO string such as "2021-03-15"."""
    return value if isinstance(value, date) else date.fromisoformat(value)


def dec(value: Num) -> Decimal:
    return to_decimal(value, "value")


def _common(on: DateLike, id: str | None, recorded_at: datetime | None) -> dict[str, Any]:
    day = d(on)
    return {
        "id": id or f"T{next(_ids)}",
        "effective_date": day,
        "recorded_at": recorded_at or datetime.combine(day, time(12)),
    }


# --------------------------------------------------------------- contracts
def contract(
    *,
    premium: Num = "100000.00",
    issue_date: DateLike = "2020-01-15",
    birth_dates: tuple[DateLike, ...] = ("1955-01-01",),
    allocation: dict[str, Num] | None = None,
    product_version: int = 2,
    id: str = "TEST",
) -> Contract:
    """A contract on the example product. One birth date is single life, two is joint."""
    return Contract(
        id=id,
        product_code=EXAMPLE_PRODUCT_CODE,
        product_version=product_version,
        issue_date=d(issue_date),
        premium=dec(premium),
        allocation={k: dec(v) for k, v in (allocation or {"FIXED": "1"}).items()},
        covered_lives=tuple(
            CoveredLife(chr(ord("A") + i), d(b)) for i, b in enumerate(birth_dates)
        ),
    )


# ------------------------------------------------------------ transactions
def withdrawal(
    on: DateLike, amount: Num, *, id: str | None = None, recorded_at: datetime | None = None
) -> Withdrawal:
    return Withdrawal(**_common(on, id, recorded_at), amount=dec(amount))


def surrender(
    on: DateLike, *, id: str | None = None, recorded_at: datetime | None = None
) -> FullSurrender:
    return FullSurrender(**_common(on, id, recorded_at))


def elect_income(
    on: DateLike,
    frequency: str = "annual",
    *,
    id: str | None = None,
    recorded_at: datetime | None = None,
) -> ElectIncome:
    return ElectIncome(**_common(on, id, recorded_at), frequency=frequency)


def change_allocation(
    on: DateLike,
    allocation: dict[str, Num],
    *,
    id: str | None = None,
    recorded_at: datetime | None = None,
) -> ChangeAllocation:
    return ChangeAllocation(
        **_common(on, id, recorded_at), allocation={k: dec(v) for k, v in allocation.items()}
    )


def death(
    on: DateLike, life_id: str = "A", *, id: str | None = None, recorded_at: datetime | None = None
) -> ReportDeath:
    return ReportDeath(**_common(on, id, recorded_at), life_id=life_id)


def reversal(
    on: DateLike, reverses: str, *, id: str | None = None, recorded_at: datetime | None = None
) -> Reversal:
    return Reversal(**_common(on, id, recorded_at), reverses=reverses)


# ---------------------------------------------------------------- products
def product(version: int = 2, **overrides: Any) -> ProductVersion:
    """The example product with any top-level field replaced, e.g.
    ``product(free_withdrawal_rate=Decimal("0"))`` or ``product(mva=None)``."""
    return replace(example_product(version), **overrides)


def with_rider(base: ProductVersion, **overrides: Any) -> ProductVersion:
    """Replace rider terms, e.g. ``with_rider(p, piv_bonus=Decimal("0.10"))``."""
    return replace(base, rider=replace(base.rider, **overrides))


def with_rates(base: ProductVersion, **caps_or_rates: Num) -> ProductVersion:
    """Replace every declared rate for the named strategies with one value, e.g.
    ``with_rates(p, PTP_CAP="0.08", FIXED="0.02")``."""
    declarations = []
    for decl in base.rate_declarations:
        if decl.strategy in caps_or_rates:
            key = next(iter(decl.parameters))
            decl = replace(decl, parameters={key: dec(caps_or_rates[decl.strategy])})
        declarations.append(decl)
    return replace(base, rate_declarations=tuple(declarations))


# ------------------------------------------------------------------ market
FOREVER = 100_000  # days of lookback that make a one-point series constant


def constant_series(name: str, value: Num, since: DateLike = "1900-01-01") -> IndexSeries:
    """A series with the same value on every date from ``since``."""
    return IndexSeries(name, (d(since),), (dec(value),), max_lookback_days=FOREVER)


def series(name: str, points: dict[DateLike, Num], lookback_days: int = 400) -> IndexSeries:
    """A series from a few dated points; a date uses the latest point on or before it.

    Put points on the contract's anniversaries to control each year's index
    change exactly: ``series("MADEUP500", {"2020-01-15": 100, "2021-01-15": 110})``.
    """
    items = sorted((d(k), dec(v)) for k, v in points.items())
    return IndexSeries(name, tuple(k for k, _ in items), tuple(v for _, v in items), lookback_days)


def annual_index(
    start: DateLike, changes: list[Num], *, name: str = "MADEUP500", level: Num = "1000"
) -> IndexSeries:
    """An index that moves by ``changes[n]`` (e.g. "0.08", "-0.05") in year n from ``start``."""
    from openpas.dates import add_months

    first = d(start)
    value = dec(level)
    points: dict[DateLike, Num] = {first: value}
    for n, change in enumerate(changes, start=1):
        value = value * (1 + dec(change))
        points[add_months(first, 12 * n)] = value
    return series(name, points)


def market(*series_list: IndexSeries, rate: Num | None = "0.03") -> MarketData:
    """Market data from the given series. Unless a ``MADEUP_TSY10`` series is
    given, a constant reference rate (default 3%) is added so the MVA has one."""
    by_name = {s.name: s for s in series_list}
    if "MADEUP_TSY10" not in by_name and rate is not None:
        by_name["MADEUP_TSY10"] = constant_series("MADEUP_TSY10", rate)
    if "MADEUP500" not in by_name:
        by_name["MADEUP500"] = constant_series("MADEUP500", "1000")
    return MarketData(by_name)
