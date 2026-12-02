"""Plain-language names and formatting for the validation report.

The engine and the case files use short technical names (``account_value``,
``ref-006-mva-rising-rates``). The report shows people friendlier names, money
with thousands separators, rates as percentages and a change column, and lists
setting changes by their form labels rather than as a TOML diff.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from openpas.gui import catalog, schema

# Engine value name -> (label, kind). Kinds: money, rate, date, count, text.
VALUES: dict[str, tuple[str, str]] = {
    "status": ("Policy status", "text"),
    "contract_year": ("Contract year", "count"),
    "account_value": ("Account value", "money"),
    "protected_income_value": ("Protected Income Value (PIV)", "money"),
    "market_value_adjustment": ("Market value adjustment", "money"),
    "minimum_guaranteed_value": ("Minimum guaranteed value", "money"),
    "surrender_value": ("Surrender value", "money"),
    "free_withdrawal_remaining": ("Free withdrawal left this year", "money"),
    "locked_payout_rate": ("Locked income percentage", "rate"),
    "annual_income": ("Annual income", "money"),
    "income_payment": ("Income payment", "money"),
    "next_income_date": ("Next income date", "date"),
    "death_claim.piv_available": ("Death claim: PIV available", "text"),
    "death_claim.annuitization_basis": ("Death claim: amount to annuitize", "money"),
    "death_claim.lump_sum": ("Death claim: lump sum", "money"),
}

STATUS_LABELS = {
    "changed": "Results change",
    "unchanged": "No change",
    "error": "Could not run",
}


def value_label(key: str) -> str:
    return VALUES.get(key, (key.replace("_", " ").capitalize(), "text"))[0]


def _dec(text: str) -> Decimal | None:
    try:
        value = Decimal(text)
    except (InvalidOperation, TypeError):
        return None
    return value if value.is_finite() else None


def money(value: Decimal) -> str:
    return f"{value:,.2f}"


def percent(value: Decimal) -> str:
    """0.055 -> '5.5%'."""
    shown = (value * 100).normalize()
    text = f"{shown:f}"
    return f"{text}%"


def nice_date(text: str) -> str:
    try:
        d = date.fromisoformat(text)
    except ValueError:
        return text
    return f"{d:%b} {d.day}, {d.year}"


def format_value(key: str, text: str) -> str:
    if text == "":
        return "-"
    kind = VALUES.get(key, ("", "text"))[1]
    number = _dec(text)
    if kind == "money" and number is not None:
        return money(number)
    if kind == "rate" and number is not None:
        return percent(number)
    if kind == "date":
        return nice_date(text)
    if text in ("true", "false"):
        return "Yes" if text == "true" else "No"
    return text.replace("_", " ")


def change(key: str, before: str, after: str) -> str:
    """'+5,000.00 (+4.17%)' for numbers; '' when a difference makes no sense."""
    kind = VALUES.get(key, ("", "text"))[1]
    a, b = _dec(before), _dec(after)
    if kind not in ("money", "rate") or a is None or b is None:
        return ""
    diff = b - a
    if kind == "rate":
        return f"{'+' if diff > 0 else ''}{(diff * 10000).normalize():f} bp"
    text = f"{'+' if diff > 0 else ''}{money(diff)}"
    if a != 0:
        pct = (diff / abs(a) * 100).quantize(Decimal("0.01"))
        text += f" ({'+' if pct > 0 else ''}{pct}%)"
    return text


# ------------------------------------------------------------ setting changes


@dataclass
class SettingChange:
    section: str
    setting: str
    before: str
    after: str


_MONEY_FIELDS = {"min_premium", "max_premium"}
_PLAIN_DECIMALS = {"piv_credit_multiplier"}


def setting_value(f: schema.Field, value: Any) -> str:
    if value in ("", None) or value == []:
        return "-"
    if f.kind == "bool":
        return "Yes" if value else "No"
    if f.kind == "multi":
        return ", ".join(str(v) for v in value)
    if f.kind == "choice" and f.choices in catalog.KINDS:
        info = catalog.find(str(value))
        return f"{info.summary} ({value})" if info else str(value)
    if f.kind == "decimal":
        number = _dec(str(value))
        if number is None:
            return str(value)
        key = f.key.split(".")[-1]
        if key in _MONEY_FIELDS:
            return money(number)
        if key in _PLAIN_DECIMALS:
            return f"{number.normalize():f} times"
        return f"{percent(number)} ({value})"
    if f.kind == "date":
        return nice_date(str(value))
    return str(value)


def _row_key(section: schema.Section, row: dict[str, Any], index: int) -> tuple[str, str]:
    """A stable identity for a row and how to name it."""
    if section.id == "strategies":
        return f"id:{row.get('id')}", f"Strategy {row.get('id')}"
    if section.id == "rates":
        when = nice_date(str(row.get("effective_from")))
        return (
            f"rate:{row.get('strategy')}:{row.get('effective_from')}",
            f"{row.get('strategy')} rate from {when}",
        )
    if section.id == "payout":
        return f"ages:{row.get('min_age')}-{row.get('max_age')}", (
            f"Ages {row.get('min_age')} to {row.get('max_age')}"
        )
    return f"row:{index}", f"Year {index + 1}"


def _row_summary(fields: tuple[schema.Field, ...], row: dict[str, Any]) -> str:
    parts = [
        f"{f.label} {setting_value(f, row.get(f.key))}"
        for f in fields
        if row.get(f.key) not in ("", None, False, [])
    ]
    return "; ".join(parts)


def setting_changes(
    before: dict[str, dict[str, Any]], after: dict[str, dict[str, Any]]
) -> list[SettingChange]:
    """Differences between two versions' files, by section and form label.

    ``before`` and ``after`` map "product.toml" and "rates.toml" to plain data.
    """
    params = catalog.declared_parameters()
    out: list[SettingChange] = []
    for s in schema.SECTIONS:
        fields = schema.fields_for(s, params)
        name = f"{s.file}.toml"
        a = schema.read_section(before[name], s, fields)
        b = schema.read_section(after[name], s, fields)
        if s.kind == "table":
            if a.present != b.present:
                out.append(
                    SettingChange(
                        s.title,
                        "Section",
                        "Included" if a.present else "Not included",
                        "Included" if b.present else "Not included",
                    )
                )
                if not b.present:
                    continue
            for f in fields:
                if f.key == "version":
                    continue
                old, new = a.values.get(f.key), b.values.get(f.key)
                same_choices = (
                    f.kind == "multi"
                    and isinstance(old, list)
                    and isinstance(new, list)
                    and set(old) == set(new)
                )
                if same_choices:
                    continue
                if old != new or not a.present:
                    if not a.present and new in ("", None, False, []):
                        continue
                    shown_old = setting_value(f, old) if a.present else "-"
                    out.append(SettingChange(s.title, f.label, shown_old, setting_value(f, new)))
            continue
        old_rows = {_row_key(s, r, i)[0]: (r, _row_key(s, r, i)[1]) for i, r in enumerate(a.rows)}
        new_rows = {_row_key(s, r, i)[0]: (r, _row_key(s, r, i)[1]) for i, r in enumerate(b.rows)}
        for key, (row, label) in new_rows.items():
            if key not in old_rows:
                out.append(
                    SettingChange(s.title, f"{label} (added)", "-", _row_summary(fields, row))
                )
                continue
            old_row = old_rows[key][0]
            for f in fields:
                if old_row.get(f.key) != row.get(f.key):
                    setting = label if s.kind == "list" else f"{label}: {f.label}"
                    out.append(
                        SettingChange(
                            s.title,
                            setting,
                            setting_value(f, old_row.get(f.key)),
                            setting_value(f, row.get(f.key)),
                        )
                    )
        for key, (row, label) in old_rows.items():
            if key not in new_rows:
                out.append(
                    SettingChange(s.title, f"{label} (removed)", _row_summary(fields, row), "-")
                )
    return out
