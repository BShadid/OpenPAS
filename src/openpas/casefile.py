"""Read a contract and its transactions from a TOML case file.

Case files are how reference contracts and worked examples are written down.
They are an input format for tools and tests; the engine itself only sees the
Python objects. See tests/reference/cases/ for examples.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Any

from openpas.contract import (
    ChangeAllocation,
    Contract,
    CoveredLife,
    ElectIncome,
    FullSurrender,
    ReportDeath,
    Reversal,
    Transaction,
    Withdrawal,
)
from openpas.money import to_decimal


@dataclass(frozen=True)
class Case:
    title: str
    description: str
    contract: Contract
    transactions: list[Transaction]
    expected: list[dict[str, Any]]


def _recorded(value: Any, effective: date) -> datetime:
    if value is None:
        return datetime.combine(effective, time(12, 0))
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time(12, 0))
    raise ValueError(f"recorded_at must be a TOML date or datetime, got {value!r}")


def _transaction(raw: dict[str, Any]) -> Transaction:
    kind = raw["type"]
    common: dict[str, Any] = {
        "id": raw["id"],
        "effective_date": raw["effective_date"],
        "recorded_at": _recorded(raw.get("recorded_at"), raw["effective_date"]),
    }
    if kind == "withdrawal":
        return Withdrawal(**common, amount=to_decimal(raw["amount"], f"{raw['id']}.amount"))
    if kind == "full_surrender":
        return FullSurrender(**common)
    if kind == "elect_income":
        return ElectIncome(**common, frequency=raw["frequency"])
    if kind == "change_allocation":
        return ChangeAllocation(**common, allocation=_allocation(raw["allocation"]))
    if kind == "report_death":
        return ReportDeath(**common, life_id=raw["life_id"])
    if kind == "reversal":
        return Reversal(**common, reverses=raw["reverses"])
    raise ValueError(f"Unknown transaction type {kind!r}")


def _allocation(raw: dict[str, Any]) -> dict[str, Decimal]:
    return {k: to_decimal(v, f"allocation.{k}") for k, v in raw.items()}


def load_case(path: str | Path) -> Case:
    with Path(path).open("rb") as fh:
        data = tomllib.load(fh)
    c = data["contract"]
    contract = Contract(
        id=c["id"],
        product_code=c["product"],
        product_version=int(c["product_version"]),
        issue_date=c["issue_date"],
        premium=to_decimal(c["premium"], "contract.premium"),
        allocation=_allocation(c["allocation"]),
        covered_lives=tuple(
            CoveredLife(id=life["id"], birth_date=life["birth_date"]) for life in c["covered_lives"]
        ),
    )
    return Case(
        title=data.get("title", contract.id),
        description=data.get("description", ""),
        contract=contract,
        transactions=[_transaction(t) for t in data.get("transactions", [])],
        expected=list(data.get("expected", [])),
    )
