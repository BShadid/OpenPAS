"""pytest fixtures, registered automatically when OpenPAS is installed.

* ``openpas_product``: the example product, version 2 (with MVA)
* ``openpas_product_v1``: version 1 (no MVA)
* ``openpas_market``: the made-up index and reference rate
* ``step_harness``: a factory, ``step_harness(product=..., market=..., contract=...)``

Imports are kept inside the fixtures so loading the plugin costs nothing for
projects that do not use it.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from openpas.market import MarketData
    from openpas.product.model import ProductVersion
    from openpas.testing.harness import StepHarness


@pytest.fixture(scope="session")
def openpas_product() -> ProductVersion:
    from openpas.examples import example_product

    return example_product(2)


@pytest.fixture(scope="session")
def openpas_product_v1() -> ProductVersion:
    from openpas.examples import example_product

    return example_product(1)


@pytest.fixture(scope="session")
def openpas_market() -> MarketData:
    from openpas.examples import example_market

    return example_market()


@pytest.fixture
def step_harness() -> Callable[..., StepHarness]:
    from openpas.testing.harness import StepHarness

    def make(**kwargs: Any) -> StepHarness:
        return StepHarness(**kwargs)

    return make
