"""Shared helpers for the reference contract tests and tools/update_reference.py."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from openpas.casefile import Case, load_case
from openpas.cli import default_market
from openpas.engine.processor import Result, evaluate
from openpas.product.loader import load_product
from openpas.reference import CLAIM_FIELDS, LEDGER_HORIZON, VALUE_FIELDS, ledger_csv, observed

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "tests" / "reference" / "cases"
LEDGERS = ROOT / "tests" / "reference" / "ledgers"

__all__ = [
    "CLAIM_FIELDS",
    "LEDGERS",
    "LEDGER_HORIZON",
    "VALUE_FIELDS",
    "case_files",
    "ledger_csv",
    "load",
    "observed",
    "run",
]


def case_files() -> list[Path]:
    return sorted(CASES.glob("*.toml"))


def run(case: Case, as_of: date, known_at: datetime | None = None) -> Result:
    c = case.contract
    product = load_product(ROOT / "products" / c.product_code.lower() / str(c.product_version))
    return evaluate(c, case.transactions, product, default_market(ROOT), as_of, known_at)


def load(path: Path) -> Case:
    return load_case(path)
