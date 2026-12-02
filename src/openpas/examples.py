"""Where the example product files and made-up market data live.

In a source checkout they are the repository's ``products/`` and
``market-data/`` folders. In an installed wheel they are packaged under
``openpas/_examples/``.
"""

from __future__ import annotations

from pathlib import Path

from openpas.market import IndexSeries, MarketData
from openpas.product.loader import load_product
from openpas.product.model import ProductVersion

EXAMPLE_PRODUCT_CODE = "OPAS-FIA-PIV"


def examples_root() -> Path:
    here = Path(__file__).resolve().parent
    source_checkout = here.parents[1]
    if (source_checkout / "products").is_dir() and (source_checkout / "market-data").is_dir():
        return source_checkout
    packaged = here / "_examples"
    if packaged.is_dir():
        return packaged
    raise FileNotFoundError("Example product files are not available in this installation")


def example_product(version: int = 2) -> ProductVersion:
    """Load the made-up example product. Version 2 adds the MVA."""
    return load_product(examples_root() / "products" / EXAMPLE_PRODUCT_CODE.lower() / str(version))


def example_market(root: Path | None = None) -> MarketData:
    """The made-up index (MADEUP500) and reference rate (MADEUP_TSY10)."""
    data = (root or examples_root()) / "market-data"
    return MarketData(
        {
            "MADEUP500": IndexSeries.from_csv("MADEUP500", data / "MADEUP500.csv"),
            # Monthly made-up rates: allow a month's lookback so any date has a rate.
            "MADEUP_TSY10": IndexSeries.from_csv(
                "MADEUP_TSY10", data / "MADEUP_TSY10.csv", max_lookback_days=31
            ),
        }
    )
