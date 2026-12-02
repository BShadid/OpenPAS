"""The testing toolkit, used the way a product maintainer would use it.

These double as examples for docs/testing.md.
"""

from datetime import date
from decimal import Decimal

import pytest

from openpas import evaluate
from openpas.engine.state import Status
from openpas.market import MarketData
from openpas.product.model import ProductVersion
from openpas.testing import (
    IncomeSpec,
    StepHarness,
    annual_index,
    assert_money,
    assert_postings,
    assert_rate,
    contract,
    elect_income,
    kinds,
    market,
    product,
    with_rates,
    with_rider,
    withdrawal,
)
from openpas.testing.rules import RULES, run_case


# ---------------------------------------------------------- step harness
def test_withdrawal_in_year_four_without_replaying_history() -> None:
    h = StepHarness().given(segments={"FIXED": "80000"}, piv="110000", contract_year=4)
    # Year 4 free amount is 10% of 80,000; 5,000 fits inside it.
    posted = h.withdraw("2023-06-15", "5000")
    assert kinds(posted) == ["WITHDRAWAL", "PIV_REDUCTION"]
    assert_money(h.av, "75000.00")
    assert_money(h.piv, "103125.00")  # 110,000 x (1 - 5,000 / 80,000)


def test_one_rider_charge() -> None:
    h = StepHarness().given(segments={"PTP_CAP": "60000", "FIXED": "40000"}, piv="120000")
    assert_postings(h.charge_rider("2020-02-15"), [("RIDER_CHARGE", "58.33")])
    assert_money(h.segment("PTP_CAP") + h.segment("FIXED"), "99941.67")


def test_anniversary_credit_with_controlled_index() -> None:
    idx = annual_index("2020-01-15", ["0.10"])  # index up 10% in year 1
    h = StepHarness(market=market(idx)).given(
        segments={"PTP_CAP": "100000"}, piv="120000", declared={"PTP_CAP": {"cap": "0.07"}}
    )
    posted = h.anniversary()
    assert_postings(
        posted,
        [("INTEREST_CREDIT", "7000.00"), ("PIV_CREDIT", "16800.00")],
    )


def test_guaranteed_income_grows_when_the_av_is_gone() -> None:
    idx = annual_index("2020-01-15", ["0.03"])
    h = StepHarness(market=market(idx)).given(
        segments={"PTP_CAP": "0"},
        status="guaranteed_income",
        allocation={"PTP_CAP": "1"},
        income=IncomeSpec(locked_rate="0.055", annual_amount="6600.00"),
    )
    h.anniversary()
    assert_money(h.state.income.annual_amount if h.state.income else None, "6996.00")
    posted = h.pay_income()
    assert posted[0].note == "from AV 0.00, from guarantee 6996.00"


def test_quote_a_surrender_with_mva_without_doing_it() -> None:
    rising = market(rate="0.05")  # reference rate 5% on every date
    h = StepHarness(market=rising).given(
        segments={"FIXED": "100000"}, contract_year=2, mva_issue_rate="0.03"
    )
    q = h.quote("2021-01-15")
    assert q.charged == Decimal("90000.00")
    assert_money(q.surrender_charge, "8100.00")  # 9% in year 2
    assert q.market_value_adjustment < 0
    assert_money(h.av, "100000.00")  # nothing was taken


def test_harness_refuses_income_payment_without_income() -> None:
    h = StepHarness().issued()
    with pytest.raises(ValueError, match="No income"):
        h.pay_income()


# ---------------------------------------------------------- builders
def test_short_full_history_with_builders() -> None:
    p = with_rates(product(1), FIXED="0.04")
    c = contract(premium="50000", birth_dates=("1955-06-01",), product_version=1)
    result = evaluate(
        c,
        [elect_income("2021-01-15", "annual"), withdrawal("2021-06-15", "1000")],
        p,
        market(),
        date(2022, 1, 15),
    )
    assert result.values.status is Status.INCOME
    assert "MARKET_VALUE_ADJUSTMENT" not in kinds(result.ledger)  # v1 has no MVA


def test_with_rider_changes_one_term(openpas_product: ProductVersion) -> None:
    lower = with_rider(openpas_product, piv_bonus=Decimal("0.10"))
    h = StepHarness(product=lower).issued()
    assert_money(h.piv, "110000.00")


def test_plugin_fixtures(openpas_product: ProductVersion, openpas_market: MarketData) -> None:
    assert openpas_product.version == 2
    assert openpas_market.index_value("MADEUP_TSY10", date(2019, 1, 15))


# ---------------------------------------------------------- rules and assertions
def test_rule_runner_reports_a_wrong_expectation() -> None:
    result = run_case(
        "rider.monthly_charge",
        {"name": "x", "account_value": "1000", "charge_annual_rate": "0.012", "expected": "9.99"},
    )
    assert not result.passed
    assert result.actual == "1.00"


def test_rule_runner_rejects_unknown_inputs() -> None:
    result = run_case("rider.monthly_charge", {"name": "x", "acount_value": "1", "expected": "0"})
    assert not result.passed and "unknown" in result.actual


def test_every_rule_documents_its_inputs() -> None:
    for spec in RULES.values():
        assert spec.description and all(p.description for p in spec.inputs)


def test_assert_rate_places() -> None:
    assert_rate(Decimal("0.0400038"), "0.04", places=4)
    with pytest.raises(AssertionError):
        assert_rate(Decimal("0.0400038"), "0.04", places=6)
