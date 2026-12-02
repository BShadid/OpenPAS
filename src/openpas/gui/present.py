"""Plain-language names and formatting for the validation report.

The engine and the case files use short technical names (``account_value``,
``ref-006-mva-rising-rates``). The report shows people friendlier names, money
with thousands separators, rates as percentages and a change column, and lists
setting changes by their form labels rather than as a TOML diff.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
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
    "rider_charge_rate": ("Rider charge rate", "rate"),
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
        if pct == 0 and diff != 0:
            text += f" ({'+' if diff > 0 else '-'}<0.01%)"
        else:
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
    if section.id == "rider_charges":
        when = nice_date(str(row.get("effective_from")))
        return f"charge:{row.get('effective_from')}", f"Rider charge from {when}"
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


# ------------------------------------------------------------- logic changes


@dataclass
class LogicChange:
    """A product that switches which registered module (formula) it uses."""

    where: str  # e.g. "Strategy FIXED: crediting method"
    kind: str  # catalog kind label
    before: str  # module name, "" when there was none
    after: str
    before_summary: str = ""
    after_summary: str = ""
    before_doc: str = ""
    after_doc: str = ""
    code_diff: list[str] = field(default_factory=list)


def _module_pairs(before: dict[str, Any], after: dict[str, Any]) -> list[tuple[str, str, str, str]]:
    """(where, kind, old module, new module) for every module choice that differs."""
    out = []
    old_s = {str(s.get("id")): str(s.get("method", "")) for s in before.get("strategies", [])}
    new_s = {str(s.get("id")): str(s.get("method", "")) for s in after.get("strategies", [])}
    for sid in list(dict.fromkeys([*old_s, *new_s])):
        if old_s.get(sid, "") != new_s.get(sid, ""):
            out.append(
                (
                    f"Strategy {sid}: crediting method",
                    "crediting",
                    old_s.get(sid, ""),
                    new_s.get(sid, ""),
                )
            )
    old_r = str(before.get("rider", {}).get("module", ""))
    new_r = str(after.get("rider", {}).get("module", ""))
    if old_r != new_r:
        out.append(("Income rider: rider module", "rider", old_r, new_r))

    def mva(data: dict[str, Any]) -> str:
        t = data.get("mva")
        return str(t.get("module", "")) if t and t.get("enabled", False) else ""

    if mva(before) != mva(after):
        out.append(("Market Value Adjustment: MVA module", "mva", mva(before), mva(after)))
    return out


def logic_changes(before: dict[str, Any], after: dict[str, Any]) -> list[LogicChange]:
    """Formula changes between two product.toml documents (plain data)."""
    out = []
    for where, kind, old, new in _module_pairs(before, after):
        a, b = catalog.find(old) if old else None, catalog.find(new) if new else None
        old_code = a.source_code().splitlines() if a else []
        new_code = b.source_code().splitlines() if b else []
        diff = list(
            difflib.unified_diff(
                old_code, new_code, old or "(none)", new or "(none)", lineterm="", n=2
            )
        )
        out.append(
            LogicChange(
                where=where,
                kind=catalog.KINDS.get(kind, kind),
                before=old,
                after=new,
                before_summary=a.summary if a else ("Not used" if not old else "Not registered"),
                after_summary=b.summary if b else ("Not used" if not new else "Not registered"),
                before_doc=a.doc if a else "",
                after_doc=b.doc if b else "",
                code_diff=diff,
            )
        )
    return out
