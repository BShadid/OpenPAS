from datetime import date
from decimal import Decimal

from openpas.engine import rider, withdrawals
from openpas.engine.crediting import annual_point_to_point_cap_v1
from openpas.market import IndexSeries, MarketData
from openpas.money import Rounding
from openpas.product.model import ProductVersion, StrategyDef

R = Rounding(2)


def _market(start: str, end: str) -> MarketData:
    series = IndexSeries(
        "X", (date(2020, 1, 15), date(2021, 1, 15)), (Decimal(start), Decimal(end))
    )
    return MarketData({"X": series})


STRATEGY = StrategyDef("S", "S", "annual_point_to_point_cap@1", 1, index="X")
CAP = {"cap": Decimal("0.06")}
T0, T1 = date(2020, 1, 15), date(2021, 1, 15)


def test_point_to_point_cap_floor_and_plain() -> None:
    assert annual_point_to_point_cap_v1(STRATEGY, CAP, _market("100", "112"), T0, T1) == Decimal(
        "0.06"
    )
    assert annual_point_to_point_cap_v1(STRATEGY, CAP, _market("100", "90"), T0, T1) == 0
    assert annual_point_to_point_cap_v1(STRATEGY, CAP, _market("100", "104"), T0, T1) == Decimal(
        "0.04"
    )


def test_index_lookup_uses_prior_value_within_lookback() -> None:
    series = IndexSeries("X", (date(2020, 1, 10),), (Decimal("5"),))
    assert series.value_on(date(2020, 1, 13)) == Decimal("5")


def test_rider_rules(product: ProductVersion) -> None:
    terms = product.rider
    assert rider.initial_piv(Decimal("100000"), terms, R) == Decimal("120000.00")
    assert rider.monthly_charge(Decimal("100000"), terms, R) == Decimal("58.33")
    # PIV credit uses 2x the AV's rate, not 2x the AV's dollars.
    assert rider.piv_credit(Decimal("120000"), Decimal("0.05"), terms, R) == Decimal("12000.00")
    assert rider.proportional_reduction(
        Decimal("120000"), Decimal("10000"), Decimal("100000"), R
    ) == Decimal("12000.00")
    assert rider.grow_guaranteed_income(Decimal("5000"), Decimal("0.03"), terms, R) == Decimal(
        "5300.00"
    )


def test_pro_rata_split_adds_up_exactly() -> None:
    parts = withdrawals.split_pro_rata(
        Decimal("100.00"),
        {"A": Decimal("33333.33"), "B": Decimal("33333.33"), "C": Decimal("33333.34")},
        R,
    )
    assert sum(parts.values()) == Decimal("100.00")
