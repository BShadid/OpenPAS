from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path

import pytest

from openpas.cli import default_market
from openpas.contract import Contract, CoveredLife
from openpas.market import MarketData
from openpas.product.loader import load_product
from openpas.product.model import ProductVersion

ROOT = Path(__file__).resolve().parents[2]
PRODUCT_DIR = ROOT / "products" / "opas-fia-piv" / "1"


@pytest.fixture(scope="session")
def product() -> ProductVersion:
    return load_product(PRODUCT_DIR)


@pytest.fixture(scope="session")
def market() -> MarketData:
    return default_market(ROOT)


def make_contract(
    premium: str = "100000.00",
    issue: date = date(2020, 1, 15),
    births: tuple[date, ...] = (date(1955, 1, 1),),
    allocation: dict[str, str] | None = None,
) -> Contract:
    return Contract(
        id="T",
        product_code="OPAS-FIA-PIV",
        product_version=1,
        issue_date=issue,
        premium=Decimal(premium),
        allocation={k: Decimal(v) for k, v in (allocation or {"FIXED": "1"}).items()},
        covered_lives=tuple(CoveredLife(chr(65 + i), b) for i, b in enumerate(births)),
    )


def at(d: date) -> datetime:
    return datetime.combine(d, time(12))
