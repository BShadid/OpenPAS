import shutil
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from openpas.product.loader import ProductFileError, load_product
from openpas.product.model import ProductVersion

from .conftest import PRODUCT_DIR


def test_loads_example_product(product: ProductVersion) -> None:
    assert product.code == "OPAS-FIA-PIV"
    assert product.rider.piv_bonus == Decimal("0.20")
    assert product.rider.piv_credit_multiplier == Decimal("2.0")
    assert product.surrender_charge_rate(1) == Decimal("0.10")
    assert product.surrender_charge_rate(11) == Decimal(0)
    assert product.rider.payout_rate(66, joint=False) == Decimal("0.055")
    assert product.rider.payout_rate(89, joint=True) == Decimal("0.065")


def test_declared_rate_uses_latest_effective_declaration(product: ProductVersion) -> None:
    assert product.declared("PTP_CAP", date(2022, 12, 31))["cap"] == Decimal("0.06")
    assert product.declared("PTP_CAP", date(2023, 1, 1))["cap"] == Decimal("0.055")


def _copy(tmp_path: Path) -> Path:
    target = tmp_path / "p"
    shutil.copytree(PRODUCT_DIR, target)
    return target


def test_float_in_product_file_is_rejected(tmp_path: Path) -> None:
    d = _copy(tmp_path)
    f = d / "product.toml"
    f.write_text(f.read_text().replace('piv_bonus = "0.20"', "piv_bonus = 0.20"))
    with pytest.raises(ProductFileError, match="float"):
        load_product(d)


def test_cap_below_guaranteed_minimum_is_rejected(tmp_path: Path) -> None:
    d = _copy(tmp_path)
    f = d / "rates.toml"
    f.write_text(f.read_text().replace('cap = "0.0500"', 'cap = "0.0050"'))
    with pytest.raises(ProductFileError, match="guaranteed minimum cap"):
        load_product(d)


def test_payout_table_gap_is_rejected(tmp_path: Path) -> None:
    d = _copy(tmp_path)
    f = d / "product.toml"
    f.write_text(f.read_text().replace("min_age = 55", "min_age = 56"))
    with pytest.raises(ProductFileError, match="gap or overlap"):
        load_product(d)
