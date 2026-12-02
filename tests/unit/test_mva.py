from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from openpas import evaluate
from openpas.contract import Contract, ReportDeath, Withdrawal
from openpas.engine.mva import factor, months_remaining
from openpas.market import MarketData
from openpas.product.loader import load_product
from openpas.product.model import ProductVersion

from .conftest import ROOT, at, make_contract


@pytest.fixture(scope="module")
def product_v2() -> ProductVersion:
    return load_product(ROOT / "products" / "opas-fia-piv" / "2")


def v2_contract(issue: date) -> Contract:
    return replace(make_contract(issue=issue), product_version=2)


def test_months_remaining() -> None:
    issue = date(2019, 1, 15)
    assert months_remaining(issue, 10, issue) == 120
    assert months_remaining(issue, 10, date(2019, 1, 16)) == 119
    assert months_remaining(issue, 10, date(2029, 1, 15)) == 0


def test_factor_sign_follows_rates() -> None:
    up = factor(Decimal("0.03"), Decimal("0.04"), Decimal(0), 60)
    down = factor(Decimal("0.04"), Decimal("0.03"), Decimal(0), 60)
    assert up < 0 < down
    assert factor(Decimal("0.03"), Decimal("0.03"), Decimal(0), 60) == 0
    assert factor(Decimal("0.03"), Decimal("0.05"), Decimal(0), 0) == 0
    # (1.03 / 1.04) ** 5 - 1
    assert round(up, 6) == Decimal("-0.047161")


def test_v2_loads_mva_and_v1_has_none(product: ProductVersion, product_v2: ProductVersion) -> None:
    assert product.mva is None and product.minimum_value is None
    assert product_v2.mva is not None
    assert product_v2.mva.spread == Decimal("0.0025")
    assert product_v2.minimum_value is not None


def test_withdrawal_inside_free_amount_has_no_mva(
    product_v2: ProductVersion, market: MarketData
) -> None:
    c = v2_contract(issue=date(2019, 1, 15))
    w = Withdrawal(
        id="W",
        effective_date=date(2019, 6, 15),
        recorded_at=at(date(2019, 6, 15)),
        amount=Decimal("5000"),
    )
    r = evaluate(c, [w], product_v2, market, date(2019, 6, 15))
    assert not [e for e in r.ledger if e.kind == "MARKET_VALUE_ADJUSTMENT"]


def test_no_mva_after_surrender_period(product_v2: ProductVersion, market: MarketData) -> None:
    c = v2_contract(issue=date(2019, 1, 15))
    v = evaluate(c, [], product_v2, market, date(2029, 2, 15)).values
    assert v.market_value_adjustment == 0
    assert v.surrender_value == v.account_value


def test_mva_waived_on_death(product_v2: ProductVersion, market: MarketData) -> None:
    c = v2_contract(issue=date(2019, 1, 15))
    d = ReportDeath(
        id="D", effective_date=date(2020, 1, 20), recorded_at=at(date(2020, 1, 21)), life_id="A"
    )
    r = evaluate(c, [d], product_v2, market, date(2020, 2, 1))
    claim = r.values.death_claim
    assert claim is not None and claim.lump_sum == r.values.account_value
    assert not [e for e in r.ledger if e.kind == "MARKET_VALUE_ADJUSTMENT"]


def test_full_surrender_never_below_minimum_value(
    product_v2: ProductVersion, market: MarketData
) -> None:
    c = v2_contract(issue=date(2019, 1, 15))
    for month in range(1, 12):
        v = evaluate(c, [], product_v2, market, date(2019, month, 15)).values
        assert v.minimum_guaranteed_value is not None
        assert v.surrender_value >= v.minimum_guaranteed_value
