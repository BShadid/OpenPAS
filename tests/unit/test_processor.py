from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

import pytest

from openpas import EngineError, evaluate
from openpas.contract import (
    ElectIncome,
    FullSurrender,
    ReportDeath,
    Reversal,
    Withdrawal,
)
from openpas.engine.state import Status
from openpas.market import MarketData
from openpas.product.model import ProductVersion

from .conftest import at, make_contract


def test_issue_values(product: ProductVersion, market: MarketData) -> None:
    v = evaluate(make_contract(), [], product, market, date(2020, 1, 15)).values
    assert v.account_value == Decimal("100000.00")
    assert v.protected_income_value == Decimal("120000.00")
    assert v.free_withdrawal_remaining == Decimal("10000.00")
    assert v.surrender_value == Decimal("91000.00")  # 10% on the 90,000 above the free amount


def test_rejects_contract_pinned_to_other_version(
    product: ProductVersion, market: MarketData
) -> None:
    contract = replace(make_contract(), product_version=2)
    with pytest.raises(EngineError, match="pinned"):
        evaluate(contract, [], product, market, date(2021, 1, 1))


def test_income_before_50th_birthday_is_refused(
    product: ProductVersion, market: MarketData
) -> None:
    contract = make_contract(births=(date(1975, 6, 1),))
    t = ElectIncome(
        id="I",
        effective_date=date(2025, 5, 31),
        recorded_at=at(date(2025, 5, 31)),
        frequency="monthly",
    )
    with pytest.raises(EngineError, match="50th birthday"):
        evaluate(contract, [t], product, market, date(2025, 6, 30))
    t2 = replace(t, effective_date=date(2025, 6, 1))
    v = evaluate(contract, [t2], product, market, date(2025, 6, 30)).values
    assert v.locked_payout_rate == Decimal("0.040")


def test_joint_income_uses_younger_life(product: ProductVersion, market: MarketData) -> None:
    contract = make_contract(births=(date(1950, 1, 1), date(1958, 1, 1)))
    t = ElectIncome(
        id="I",
        effective_date=date(2020, 1, 15),
        recorded_at=at(date(2020, 1, 15)),
        frequency="annual",
    )
    v = evaluate(contract, [t], product, market, date(2020, 2, 1)).values
    assert v.locked_payout_rate == Decimal("0.045")  # younger life is 62, joint band 60-64


def test_biweekly_payments_every_14_days(product: ProductVersion, market: MarketData) -> None:
    t = ElectIncome(
        id="I",
        effective_date=date(2020, 1, 15),
        recorded_at=at(date(2020, 1, 15)),
        frequency="biweekly",
    )
    r = evaluate(make_contract(), [t], product, market, date(2020, 3, 1))
    pays = [e.date for e in r.ledger if e.kind == "INCOME_PAYMENT"]
    assert pays == [date(2020, 1, 15), date(2020, 1, 29), date(2020, 2, 12), date(2020, 2, 26)]
    assert r.values.income_payment == Decimal("253.85")  # 120,000 x 5.5% / 26


def test_income_never_decreases_in_a_flat_year(product: ProductVersion, market: MarketData) -> None:
    t = ElectIncome(
        id="I",
        effective_date=date(2020, 1, 15),
        recorded_at=at(date(2020, 1, 15)),
        frequency="annual",
    )
    v = evaluate(
        make_contract(allocation={"PTP_CAP": "1"}), [t], product, market, date(2021, 1, 15)
    ).values
    # 2020-2021 index year is -8%: PIV falls from payments, income is held.
    assert v.annual_income == Decimal("6600.00")
    flexible = replace(product, rider=replace(product.rider, income_never_decreases=False))
    v2 = evaluate(
        make_contract(allocation={"PTP_CAP": "1"}), [t], flexible, market, date(2021, 1, 15)
    ).values
    assert v2.annual_income is not None and v2.annual_income < Decimal("6600.00")


def test_payments_that_do_not_cut_piv_exhaust_the_av(
    product: ProductVersion, market: MarketData
) -> None:
    variant = replace(product, rider=replace(product.rider, income_payments_reduce_piv=False))
    contract = make_contract(premium="20000.00", births=(date(1940, 1, 1),))
    t = ElectIncome(
        id="I",
        effective_date=date(2020, 1, 15),
        recorded_at=at(date(2020, 1, 15)),
        frequency="annual",
    )
    v = evaluate(contract, [t], variant, market, date(2040, 1, 15)).values
    assert v.status is Status.GUARANTEED_INCOME
    assert v.account_value == 0
    assert v.annual_income is not None and v.annual_income >= Decimal("1680.00")


def test_withdrawal_of_whole_av_is_a_full_surrender(
    product: ProductVersion, market: MarketData
) -> None:
    w = Withdrawal(
        id="W",
        effective_date=date(2020, 6, 1),
        recorded_at=at(date(2020, 6, 1)),
        amount=Decimal("999999"),
    )
    v = evaluate(make_contract(), [w], product, market, date(2020, 7, 1)).values
    assert v.status is Status.SURRENDERED


def test_transaction_after_close_is_refused(product: ProductVersion, market: MarketData) -> None:
    s = FullSurrender(id="S", effective_date=date(2020, 6, 1), recorded_at=at(date(2020, 6, 1)))
    w = Withdrawal(
        id="W",
        effective_date=date(2020, 7, 1),
        recorded_at=at(date(2020, 7, 1)),
        amount=Decimal("1"),
    )
    with pytest.raises(EngineError, match="closed"):
        evaluate(make_contract(), [s, w], product, market, date(2020, 8, 1))


def test_known_at_and_reversal(product: ProductVersion, market: MarketData) -> None:
    w = Withdrawal(
        id="W",
        effective_date=date(2020, 6, 1),
        recorded_at=datetime(2020, 6, 1, 9),
        amount=Decimal("5000"),
    )
    r = Reversal(
        id="R", effective_date=date(2020, 6, 1), recorded_at=datetime(2020, 6, 5, 9), reverses="W"
    )
    before = evaluate(
        make_contract(), [w, r], product, market, date(2020, 7, 1), datetime(2020, 6, 2)
    )
    after = evaluate(make_contract(), [w, r], product, market, date(2020, 7, 1))
    none = evaluate(make_contract(), [], product, market, date(2020, 7, 1))
    assert before.values.account_value < after.values.account_value
    assert after.values == none.values


def test_reversal_of_unknown_transaction(product: ProductVersion, market: MarketData) -> None:
    r = Reversal(
        id="R", effective_date=date(2020, 6, 1), recorded_at=at(date(2020, 6, 1)), reverses="nope"
    )
    with pytest.raises(EngineError, match="unknown"):
        evaluate(make_contract(), [r], product, market, date(2020, 7, 1))


def test_death_after_wait_uses_piv(product: ProductVersion, market: MarketData) -> None:
    d = ReportDeath(
        id="D", effective_date=date(2025, 1, 15), recorded_at=at(date(2025, 1, 20)), life_id="A"
    )
    claim = evaluate(make_contract(), [d], product, market, date(2025, 2, 1)).values.death_claim
    assert claim is not None and claim.piv_available
    assert claim.annuitization_basis == claim.protected_income_value
    early = replace(d, effective_date=date(2025, 1, 14))
    claim2 = evaluate(
        make_contract(), [early], product, market, date(2025, 2, 1)
    ).values.death_claim
    assert claim2 is not None and not claim2.piv_available


def test_same_inputs_same_outputs(product: ProductVersion, market: MarketData) -> None:
    a = evaluate(make_contract(), [], product, market, date(2030, 1, 15))
    b = evaluate(make_contract(), [], product, market, date(2030, 1, 15))
    assert a == b
