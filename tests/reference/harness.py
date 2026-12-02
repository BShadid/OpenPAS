"""Shared helpers for the reference contract tests and tools/update_reference.py."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any

from openpas.casefile import Case, load_case
from openpas.cli import default_market
from openpas.engine.processor import Result, evaluate
from openpas.product.loader import load_product

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "tests" / "reference" / "cases"
LEDGERS = ROOT / "tests" / "reference" / "ledgers"

# Each case's full ledger is checked up to this date.
LEDGER_HORIZON = date(2046, 1, 15)

VALUE_FIELDS = (
    "status",
    "contract_year",
    "account_value",
    "protected_income_value",
    "market_value_adjustment",
    "minimum_guaranteed_value",
    "surrender_value",
    "free_withdrawal_remaining",
    "locked_payout_rate",
    "annual_income",
    "income_payment",
    "next_income_date",
)
CLAIM_FIELDS = ("piv_available", "annuitization_basis", "lump_sum")


def case_files() -> list[Path]:
    return sorted(CASES.glob("*.toml"))


def run(case: Case, as_of: date, known_at: datetime | None = None) -> Result:
    c = case.contract
    product = load_product(ROOT / "products" / c.product_code.lower() / str(c.product_version))
    return evaluate(c, case.transactions, product, default_market(ROOT), as_of, known_at)


def observed(result: Result) -> dict[str, str]:
    """Values as strings, the same form the case files use."""
    v = result.values
    out: dict[str, str] = {}
    for name in VALUE_FIELDS:
        value: Any = getattr(v, name)
        out[name] = "" if value is None else str(value)
    if v.death_claim is not None:
        for name in CLAIM_FIELDS:
            out[f"death_claim.{name}"] = str(getattr(v.death_claim, name)).lower()
    return out


def ledger_csv(result: Result) -> str:
    lines = ["date,kind,amount,account_value,protected_income_value,transaction_id,note"]
    for e in result.ledger:
        lines.append(
            f"{e.date},{e.kind},{e.amount},{e.account_value},{e.protected_income_value},"
            f"{e.transaction_id or ''},{e.note.replace(',', ';')}"
        )
    return "\n".join(lines) + "\n"


def load(path: Path) -> Case:
    return load_case(path)
