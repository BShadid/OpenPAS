"""What the GUI can edit in a product version, and how a form maps to TOML.

Each ``Section`` describes one part of ``product.toml`` or ``rates.toml``: a
plain table, a list of values, or a list of rows (an array of tables). The
editor pages are generated from these descriptions, so adding an input to the
product file format usually means adding one ``Field`` here.

Edits are applied to a ``tomlkit`` document, which keeps the file's comments
and layout. A value the GUI changes gets its trailing comment replaced with
``[Changed in draft]``, because the old note (for example ``[Confirmed]``) no
longer describes the new value.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

import tomlkit
from tomlkit.items import AoT, Array, Item, Table

from openpas.product.model import FREQUENCIES_PER_YEAR

CHANGED_NOTE = "[Changed in draft]"

ROUNDING_MODES = (
    "ROUND_HALF_UP",
    "ROUND_HALF_EVEN",
    "ROUND_HALF_DOWN",
    "ROUND_DOWN",
    "ROUND_UP",
    "ROUND_FLOOR",
    "ROUND_CEILING",
)


@dataclass(frozen=True)
class Field:
    key: str  # key in the table; "a.b" reaches into an inline table
    label: str
    kind: str  # text | int | decimal | bool | date | choice | multi
    help: str = ""
    choices: str | None = None  # name of a choice source, see Choices
    optional: bool = False  # blank removes the key
    readonly: bool = False


@dataclass(frozen=True)
class Section:
    id: str
    title: str
    file: str  # "product" or "rates"
    path: tuple[str, ...]  # table path; for "list" the last item is the array key
    kind: str  # table | list | rows
    fields: tuple[Field, ...]
    help: str = ""
    optional: bool = False  # the whole table may be left out
    logic: bool = False  # chooses logic modules


# Choice sources are resolved at render time: module names come from the
# catalog, index names from the market data folder, strategy ids from the draft.
Choices = Mapping[str, list[str]]


def _dec(key: str, label: str, help: str = "", optional: bool = False) -> Field:
    return Field(key, label, "decimal", help, optional=optional)


SECTIONS: tuple[Section, ...] = (
    Section(
        "identity",
        "Product",
        "product",
        ("product",),
        "table",
        (
            Field("code", "Product code", "text", "Contracts pin code + version.", readonly=True),
            Field("version", "Version", "int", "Set when the draft is published.", readonly=True),
            Field("name", "Name", "text"),
            Field("states", "States", "text", "Where the product is sold.", optional=True),
            Field("made_up", "Example product", "bool", "Tick for made-up example products."),
        ),
    ),
    Section(
        "issue",
        "Issue limits",
        "product",
        ("issue",),
        "table",
        (
            Field("min_issue_age", "Minimum issue age", "int", "Age last birthday."),
            Field("max_issue_age", "Maximum issue age", "int", "Age last birthday."),
            _dec("min_premium", "Minimum premium"),
            _dec("max_premium", "Maximum premium"),
        ),
    ),
    Section(
        "surrender",
        "Surrender charges",
        "product",
        ("surrender_charges", "by_contract_year"),
        "list",
        (_dec("rate", "Charge rate"),),
        help="One row per contract year, year 1 first. No charge after the last row. "
        "The number of rows is the surrender charge period, which the MVA also uses.",
    ),
    Section(
        "free_withdrawal",
        "Free withdrawals",
        "product",
        ("free_withdrawal",),
        "table",
        (
            _dec(
                "percent_of_av",
                "Share of AV",
                "Share of the AV at the start of each contract year that can be taken "
                "without a surrender charge, before income starts.",
            ),
        ),
    ),
    Section(
        "strategies",
        "Allocation strategies",
        "product",
        ("strategies",),
        "rows",
        (
            Field("id", "Id", "text", "Used by contracts and rates; avoid renaming."),
            Field("name", "Name", "text"),
            Field("method", "Crediting method", "choice", choices="crediting"),
            Field("term_years", "Term (years)", "int"),
            Field("index", "Index", "choice", choices="index", optional=True),
            _dec("floor", "Floor", optional=True),
            _dec("guaranteed_min_cap", "Guaranteed min cap", optional=True),
            _dec("guaranteed_min_rate", "Guaranteed min rate", optional=True),
        ),
        help="Each strategy picks a registered crediting method. Index strategies need "
        "an index from the market data folder.",
        logic=True,
    ),
    Section(
        "rates",
        "Declared rates",
        "rates",
        ("rate",),
        "rows",
        (
            Field("strategy", "Strategy", "choice", choices="strategy"),
            Field("effective_from", "Effective from", "date"),
            # Parameter columns are added at render time from the catalog.
        ),
        help="A term uses the latest declaration effective on or before its start date. "
        "Fill in the parameters the strategy's crediting method needs.",
    ),
    Section(
        "rider_charges",
        "Rider charge changes",
        "rates",
        ("rider_charge",),
        "rows",
        (
            Field("effective_from", "Effective from", "date"),
            _dec("annual_rate", "Charge a year"),
        ),
        help="A changed charge applies to each policy from its first contract anniversary on "
        "or after the effective date, up to the guaranteed maximum in the rider section.",
    ),
    Section(
        "rider",
        "Income rider",
        "product",
        ("rider",),
        "table",
        (
            Field("module", "Rider module", "choice", choices="rider"),
            _dec("piv_bonus", "PIV bonus", "PIV at issue = premium x (1 + bonus)."),
            _dec("piv_credit_multiplier", "PIV credit multiplier", "PIV rate = AV rate x this."),
            _dec(
                "charge_annual_rate", "Rider charge a year", "At issue; taken monthly from the AV."
            ),
            _dec(
                "max_charge_annual_rate",
                "Maximum rider charge a year",
                "Guaranteed maximum. Leave blank if the charge can never change.",
                optional=True,
            ),
            Field("min_election_age", "Income from age", "int", "On or after this birthday."),
            Field("max_election_age", "Income before age", "int", "Before this birthday."),
            Field("death_piv_wait_years", "Years before PIV on death", "int"),
            Field("income_frequencies", "Income frequencies", "multi", choices="frequency"),
            Field(
                "income_payments_reduce_piv",
                "Income payments reduce the PIV",
                "bool",
                "Each scheduled payment cuts the PIV by PIV x payment / AV.",
            ),
            Field(
                "income_never_decreases",
                "Income never decreases",
                "bool",
                "The anniversary recalculation never lowers income.",
            ),
        ),
        logic=True,
    ),
    Section(
        "payout",
        "Payout percentages",
        "product",
        ("rider", "payout_rates"),
        "rows",
        (
            Field("min_age", "From age", "int"),
            Field("max_age", "To age (incl.)", "int"),
            _dec("single", "Single life"),
            _dec("joint", "Joint life"),
        ),
        help="Bands by age at election (youngest living covered life for joint). "
        "They must cover every election age with no gaps.",
    ),
    Section(
        "mva",
        "Market Value Adjustment",
        "product",
        ("mva",),
        "table",
        (
            Field("enabled", "Apply an MVA", "bool"),
            Field("module", "MVA module", "choice", choices="mva"),
            Field("reference_rate", "Reference rate series", "choice", choices="index"),
            _dec("spread", "Spread"),
            Field(
                "applies_to_income_excess",
                "Applies to excess withdrawals during income",
                "bool",
            ),
        ),
        help="Adjusts money taken out above the free amount during the surrender period.",
        optional=True,
        logic=True,
    ),
    Section(
        "minimum_value",
        "Minimum guaranteed surrender value",
        "product",
        ("minimum_value",),
        "table",
        (
            _dec("percent_of_premium", "Share of premium"),
            _dec("accumulation_rate", "Accumulation rate", "Credited each anniversary."),
        ),
        help="A full surrender never pays less than this value.",
        optional=True,
    ),
    Section(
        "rounding",
        "Rounding",
        "product",
        ("rounding",),
        "table",
        (
            Field("money_places", "Decimal places for money", "int"),
            Field("mode", "Rounding mode", "choice", choices="rounding"),
        ),
    ),
)

SECTIONS_BY_ID = {s.id: s for s in SECTIONS}

STATIC_CHOICES: dict[str, list[str]] = {
    "frequency": list(FREQUENCIES_PER_YEAR),
    "rounding": list(ROUNDING_MODES),
}


def rate_fields(parameters: list[str]) -> tuple[Field, ...]:
    """The declared-rates section with one optional column per rate parameter."""
    base = SECTIONS_BY_ID["rates"].fields
    return base + tuple(_dec(f"parameters.{p}", p, optional=True) for p in parameters)


def fields_for(section: Section, parameters: list[str]) -> tuple[Field, ...]:
    return rate_fields(parameters) if section.id == "rates" else section.fields


# --------------------------------------------------------------------- reading


def _get(container: Any, path: tuple[str, ...]) -> Any:
    node = container
    for key in path:
        if not isinstance(node, Mapping) or key not in node:
            return None
        node = node[key]
    return node


def _cell(row: Mapping[str, Any], key: str) -> Any:
    return _get(row, tuple(key.split(".")))


def display(value: Any) -> Any:
    """A TOML value as the form shows it."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return value
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, list):
        return [str(v) for v in value]
    return str(value)


@dataclass
class FormData:
    """A section's values in display form: one dict for a table, a list of
    dicts for rows and lists."""

    present: bool = True
    values: dict[str, Any] = field(default_factory=dict)
    rows: list[dict[str, Any]] = field(default_factory=list)


def read_section(data: Mapping[str, Any], section: Section, fields: tuple[Field, ...]) -> FormData:
    """Current values of a section, from a plain (unwrapped) TOML document."""
    node = _get(data, section.path)
    if section.kind == "table":
        if node is None:
            return FormData(present=False, values={f.key: display(None) for f in fields})
        return FormData(values={f.key: display(_cell(node, f.key)) for f in fields})
    if section.kind == "list":
        return FormData(rows=[{"rate": display(v)} for v in (node or [])])
    return FormData(rows=[{f.key: display(_cell(r, f.key)) for f in fields} for r in node or []])


# --------------------------------------------------------------------- parsing


class FormErrors(dict[str, str]):
    """Field name in the form -> message."""


def _parse(f: Field, raw: Any, name: str, errors: FormErrors, choices: Choices) -> Any:
    if f.kind == "bool":
        return raw in ("on", "true", "1", True)
    if f.kind == "multi":
        values = [str(v) for v in raw] if isinstance(raw, list) else []
        options = choices.get(f.choices or "", [])
        bad = [v for v in values if options and v not in options]
        if bad:
            errors[name] = f"Unknown choice(s): {', '.join(bad)}"
        return values
    text = str(raw or "").strip()
    if text == "":
        if not f.optional:
            errors[name] = "Required"
        return None
    if f.kind == "int":
        try:
            return int(text)
        except ValueError:
            errors[name] = "Whole number expected"
            return None
    if f.kind == "decimal":
        try:
            value = Decimal(text)
        except InvalidOperation:
            errors[name] = "Number expected, such as 0.055"
            return None
        if not value.is_finite():
            errors[name] = "Number expected, such as 0.055"
            return None
        return text  # kept as the exact string the user typed
    if f.kind == "date":
        try:
            return date.fromisoformat(text)
        except ValueError:
            errors[name] = "Date expected, YYYY-MM-DD"
            return None
    if f.kind == "choice":
        options = choices.get(f.choices or "", [])
        if options and text not in options:
            errors[name] = f"Choose one of: {', '.join(options)}"
        return text
    return text


def parse_form(
    section: Section,
    fields: tuple[Field, ...],
    form: Callable[[str], list[Any]],
    choices: Choices,
) -> tuple[FormData, dict[str, Any] | list[Any] | None, FormErrors]:
    """Read a submitted form.

    ``form(name)`` returns every value submitted under ``name``. Returns the
    values in display form (to redisplay on error), the parsed values (None for
    an optional table that was switched off) and any errors.
    """
    errors = FormErrors()
    if section.kind == "table":
        present = not section.optional or form("_present") == ["on"]
        shown: dict[str, Any] = {}
        parsed: dict[str, Any] = {}
        for f in fields:
            if f.readonly:
                continue
            raw: Any = form(f.key) if f.kind == "multi" else (form(f.key) or [""])[0]
            if f.kind == "bool":
                raw = "on" if "on" in form(f.key) else ""
            shown[f.key] = (raw == "on") if f.kind == "bool" else raw
            if present:
                parsed[f.key] = _parse(f, raw, f.key, errors, choices)
        return FormData(present=present, values=shown), (parsed if present else None), errors

    # Each row posts a hidden "_row" token; its inputs are named "<token>.<key>".
    # Tokens keep rows apart when rows are added or removed in the browser.
    rows_shown: list[dict[str, Any]] = []
    rows_parsed: list[Any] = []
    for i in form("_row"):
        shown_row: dict[str, Any] = {}
        parsed_row: dict[str, Any] = {}
        row_errors = FormErrors()
        for f in fields:
            name = f"{i}.{f.key}"
            raw = (form(name) or [""])[0]
            if f.kind == "bool":
                raw = "on" if "on" in form(name) else ""
            shown_row[f.key] = (raw == "on") if f.kind == "bool" else raw
            parsed_row[f.key] = _parse(f, raw, name, row_errors, choices)
        if all(v in ("", False) for v in shown_row.values()):
            continue  # a blank row the user added and left empty
        errors.update(row_errors)
        rows_shown.append(shown_row)
        rows_parsed.append(parsed_row["rate"] if section.kind == "list" else parsed_row)
    if section.kind == "list" and not rows_parsed:
        errors["_rows"] = "At least one row is needed"
    return FormData(rows=rows_shown), rows_parsed, errors


# -------------------------------------------------------------------- applying


def _note(item: Item) -> Item:
    item.comment(CHANGED_NOTE)
    return item


def _table_at(doc: Any, path: tuple[str, ...], create: bool) -> Any:
    node = doc
    for key in path:
        if key not in node:
            if not create:
                return None
            node.append(key, tomlkit.table())
        node = node[key]
    return node


def _row_table(row: dict[str, Any], fields: tuple[Field, ...]) -> Table:
    t = tomlkit.table()
    for f in fields:
        value = row.get(f.key)
        if value is None:
            continue
        if "." in f.key:
            outer, inner = f.key.split(".", 1)
            if outer not in t:
                t.append(outer, tomlkit.inline_table())
            t[outer][inner] = value
        else:
            t.append(f.key, value)
    return t


def apply(
    doc: Any, section: Section, fields: tuple[Field, ...], parsed: Any, changed_note: bool = True
) -> bool:
    """Write parsed form values into a tomlkit document. Returns True if anything changed."""
    plain = doc.unwrap()
    if section.kind == "table":
        if parsed is None:  # optional table switched off
            parent = _table_at(doc, section.path[:-1], create=False) if section.path[:-1] else doc
            if parent is not None and section.path[-1] in parent:
                del parent[section.path[-1]]
                return True
            return False
        table = _table_at(doc, section.path, create=True)
        changed = False
        for f in fields:
            if f.readonly or f.key not in parsed:
                continue
            new = parsed[f.key]
            old = table.get(f.key)
            old_plain = old.unwrap() if hasattr(old, "unwrap") else old
            if new is None:
                if f.key in table:
                    del table[f.key]
                    changed = True
                continue
            if old_plain == new or (
                f.kind == "multi" and isinstance(old_plain, list) and set(old_plain) == set(new)
            ):
                continue  # unchanged (the order of ticked choices does not matter)
            item = tomlkit.item(new)
            if isinstance(item, Array):
                item.multiline(False)
            table[f.key] = _note(item) if changed_note and f.key in table else item
            changed = True
        return changed

    old_value = _get(plain, section.path)
    if section.kind == "list":
        if old_value == parsed:
            return False
        parent = _table_at(doc, section.path[:-1], create=True)
        array = tomlkit.array()
        array.extend(parsed)
        parent[section.path[-1]] = _note(array) if changed_note else array
        return True

    new_rows = [_row_table(r, fields) for r in parsed]
    if old_value == [t.unwrap() for t in new_rows] or (not new_rows and not old_value):
        return False
    if not new_rows:  # every row removed: drop the key rather than write an empty list
        parent = _table_at(doc, section.path[:-1], create=False) if section.path[:-1] else doc
        del parent[section.path[-1]]
        return True
    aot = AoT(new_rows)
    if new_rows:
        new_rows[-1].add(tomlkit.nl())
    parent = _table_at(doc, section.path[:-1], create=True) if section.path[:-1] else doc
    if section.path[-1] in parent:
        parent[section.path[-1]] = aot
    else:
        parent.append(section.path[-1], aot)
    return True
