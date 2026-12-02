"""Rider charge changes on policies in force (go-forward, from the next anniversary)."""

import shutil
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from openpas import evaluate
from openpas.examples import examples_root
from openpas.product.loader import ProductFileError, load_product
from openpas.product.model import ProductVersion, RiderChargeDeclaration
from openpas.testing import StepHarness, assert_money, contract, market, product, with_rider

RAISE_2023 = (RiderChargeDeclaration(date(2023, 7, 1), Decimal("0.0100")),)


def raised(base: ProductVersion | None = None) -> ProductVersion:
    return with_rider(base or product(2), charge_declarations=RAISE_2023)


def charges(result_ledger: tuple, kind: str = "RIDER_CHARGE") -> dict[date, Decimal]:
    return {e.date: e.amount for e in result_ledger if e.kind == kind}


def test_rate_for_year_start(openpas_product: ProductVersion) -> None:
    rider = raised(openpas_product).rider
    assert rider.charge_rate_for_year_starting(date(2023, 6, 30)) == Decimal("0.007")
    assert rider.charge_rate_for_year_starting(date(2023, 7, 1)) == Decimal("0.0100")


def test_change_waits_for_each_contracts_next_anniversary() -> None:
    c = contract(issue_date="2020-01-15", allocation={"FIXED": "1"})
    before = evaluate(c, [], product(2), market(), date(2026, 1, 15))
    after = evaluate(c, [], raised(), market(), date(2026, 1, 15))
    old, new = charges(before.ledger), charges(after.ledger)
    # Nothing before the first anniversary on or after 1 July 2023 changes.
    assert {k: v for k, v in old.items() if k <= date(2024, 1, 15)} == {
        k: v for k, v in new.items() if k <= date(2024, 1, 15)
    }
    # The month after that anniversary is charged at 1.00% a year.
    first_new = date(2024, 2, 15)
    av_before = next(e.account_value for e in reversed(after.ledger) if e.date < first_new)
    assert new[first_new] == (av_before * Decimal("0.01") / 12).quantize(Decimal("0.01"))
    assert "RIDER_CHARGE_RATE_CHANGED" in {e.kind for e in after.ledger}
    assert after.values.rider_charge_rate == Decimal("0.0100")


def test_contract_issued_after_the_change_starts_on_the_new_rate() -> None:
    c = contract(issue_date="2023-09-15", allocation={"FIXED": "1"})
    r = evaluate(c, [], raised(), market(), date(2023, 10, 15))
    assert_money(charges(r.ledger)[date(2023, 10, 15)], "83.33")  # 100,000 x 1% / 12


def test_step_harness_uses_the_rate_for_the_year() -> None:
    h = StepHarness(product=raised()).given(segments={"FIXED": "120000"}, contract_year=5)
    # Year 5 of a 2020-01-15 contract starts 2024-01-15, after the change.
    assert_money(h.charge_rider("2024-02-15")[0].amount, "100.00")


def _copy(tmp_path: Path) -> Path:
    target = tmp_path / "p"
    shutil.copytree(examples_root() / "products" / "opas-fia-piv" / "2", target)
    return target


def test_loader_reads_rider_charge_rows(tmp_path: Path) -> None:
    d = _copy(tmp_path)
    with (d / "rates.toml").open("a") as fh:
        fh.write('\n[[rider_charge]]\neffective_from = 2030-01-01\nannual_rate = "0.0085"\n')
    p = load_product(d)
    assert p.rider.charge_declarations == (
        RiderChargeDeclaration(date(2030, 1, 1), Decimal("0.0085")),
    )


def test_loader_refuses_a_charge_above_the_maximum(tmp_path: Path) -> None:
    d = _copy(tmp_path)
    with (d / "rates.toml").open("a") as fh:
        fh.write('\n[[rider_charge]]\neffective_from = 2030-01-01\nannual_rate = "0.02"\n')
    with pytest.raises(ProductFileError, match="guaranteed maximum"):
        load_product(d)


def test_loader_refuses_changes_without_a_maximum(tmp_path: Path) -> None:
    d = _copy(tmp_path)
    f = d / "product.toml"
    f.write_text("\n".join(line for line in f.read_text().splitlines() if "max_charge" not in line))
    with (d / "rates.toml").open("a") as fh:
        fh.write('\n[[rider_charge]]\neffective_from = 2030-01-01\nannual_rate = "0.0085"\n')
    with pytest.raises(ProductFileError, match="cannot change"):
        load_product(d)


def test_v1_charge_is_fixed(openpas_product_v1: ProductVersion) -> None:
    assert openpas_product_v1.rider.max_charge_annual_rate is None
    assert openpas_product_v1.rider.charge_declarations == ()
