"""Reference contract helpers shared by the test suite, tools and the GUI.

A reference contract is a case file (see ``openpas.casefile``) with expected
values. These helpers turn an engine result into the same string form the case
files use, and render a full ledger as CSV, so values can be compared exactly.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from openpas.engine.processor import Result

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
    "rider_charge_rate",
)
CLAIM_FIELDS = ("piv_available", "annuitization_basis", "lump_sum")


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
