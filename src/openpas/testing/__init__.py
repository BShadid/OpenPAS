"""Testing toolkit for people who maintain or extend OpenPAS products and rules.

Three levels, from smallest to largest:

1. **Rule tables** (``openpas.testing.rules``): one rule, many input rows, no
   Python needed. ``openpas rules path/to/tables``.
2. **Step harness** (``StepHarness``): put a contract straight into a state and
   run one engine step (a rider charge, an anniversary, a withdrawal, an MVA
   quote) without issuing it and replaying its history.
3. **Builders** (``contract``, ``withdrawal``, ``annual_index``, ``market``,
   ``product``, ``with_rider`` ...) for short full-history tests with
   ``openpas.evaluate``.

Installing OpenPAS also registers a pytest plugin with fixtures
(``openpas_product``, ``openpas_market``, ``step_harness``); see
``openpas.testing.pytest_plugin``. Guide: docs/testing.md.
"""

from openpas.testing.assertions import assert_money, assert_postings, assert_rate, kinds
from openpas.testing.builders import (
    annual_index,
    change_allocation,
    constant_series,
    contract,
    death,
    elect_income,
    market,
    product,
    reversal,
    series,
    surrender,
    with_rates,
    with_rider,
    withdrawal,
)
from openpas.testing.harness import IncomeSpec, StepHarness

__all__ = [
    "IncomeSpec",
    "StepHarness",
    "annual_index",
    "assert_money",
    "assert_postings",
    "assert_rate",
    "change_allocation",
    "constant_series",
    "contract",
    "death",
    "elect_income",
    "kinds",
    "market",
    "product",
    "reversal",
    "series",
    "surrender",
    "with_rates",
    "with_rider",
    "withdrawal",
]
