"""Validate a draft: load it, check it, and run the reference contracts before
and after the change.

Every reference contract pinned to the draft's base version is evaluated twice:
on the base version ("before") and on the draft ("after"), at each date its
case file lists expected values, and over its whole ledger. The report shows
which values move. A change that moves nothing is refused, and so is a draft
whose reference contracts fail to run.
"""

from __future__ import annotations

import difflib
import json
import tomllib
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from openpas.casefile import Case, load_case
from openpas.engine.processor import EngineError, Result, evaluate
from openpas.gui.checks import check_product
from openpas.gui.present import (
    STATUS_LABELS,
    change,
    format_value,
    logic_changes,
    nice_date,
    setting_changes,
    value_label,
)
from openpas.gui.workspace import PRODUCT_FILES, Draft, Workspace, try_load
from openpas.market import MarketData
from openpas.product.model import ProductVersion
from openpas.reference import LEDGER_HORIZON, ledger_csv, observed

LEDGER_DIFF_LINES = 80


@dataclass
class Point:
    as_of: str
    known_at: str
    note: str
    expected: dict[str, str]  # what the case file says, for the base version
    before: dict[str, str]
    after: dict[str, str]

    @property
    def changed(self) -> list[str]:
        keys = list(dict.fromkeys([*self.before, *self.after]))
        return [k for k in keys if self.before.get(k) != self.after.get(k)]

    @property
    def base_mismatches(self) -> list[str]:
        return [k for k, v in self.expected.items() if self.before.get(k) != v]


@dataclass
class CaseImpact:
    path: str
    stem: str
    title: str
    contract_id: str
    points: list[Point] = field(default_factory=list)
    ledger_changed: bool = False
    ledger_rows_before: int = 0
    ledger_rows_after: int = 0
    ledger_diff: list[str] = field(default_factory=list)
    ledger_rows_changed: int = 0  # entries added, removed or different
    # Go-forward changes only: results dated before the effective date that moved.
    changed_before_cutoff: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def moved(self) -> list[str]:
        """Value names that change at any expected-values date."""
        return list(dict.fromkeys(k for p in self.points for k in p.changed))

    @property
    def status(self) -> str:
        if self.error:
            return "error"
        if self.ledger_changed or any(p.changed for p in self.points):
            return "changed"
        return "unchanged"


@dataclass
class Report:
    draft_id: str
    digest: str
    product_dir: str
    base_version: int
    target_version: int
    created_at: str
    load_error: str | None = None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    cases: list[CaseImpact] = field(default_factory=list)
    file_diffs: dict[str, list[str]] = field(default_factory=dict)
    # Setting changes by section and form label: section, setting, before, after.
    settings: list[dict[str, str]] = field(default_factory=list)
    # Formula changes: a different registered module chosen somewhere.
    logic: list[dict[str, Any]] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        return any(self.file_diffs.values())

    @property
    def blocking(self) -> list[str]:
        """Reasons the draft cannot be published."""
        reasons = []
        if self.load_error:
            reasons.append(f"The draft does not load: {self.load_error}")
        reasons.extend(self.errors)
        if not self.has_changes:
            reasons.append("The draft is the same as the version it started from.")
        if not self.cases and not self.load_error:
            reasons.append(
                f"There are no test policies (reference contracts) on version "
                f"{self.base_version}, so the change can't be checked. "
                "Add one in tests/reference/cases/."
            )
        for c in self.cases:
            if c.error:
                reasons.append(
                    f"Test policy {c.contract_id} ({c.title}) fails on the draft: {c.error}"
                )
        return reasons

    @property
    def ok(self) -> bool:
        return not self.blocking

    @property
    def changed_cases(self) -> list[CaseImpact]:
        return [c for c in self.cases if c.status == "changed"]

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=1)

    @classmethod
    def from_json(cls, text: str) -> Report:
        raw = json.loads(text)
        cases = []
        for c in raw.pop("cases"):
            points = [Point(**p) for p in c.pop("points")]
            cases.append(CaseImpact(**c, points=points))
        return cls(**raw, cases=cases)


def _known_at(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time(23, 59, 59))
    raise ValueError(f"known_at must be a date or datetime, got {value!r}")


def run_case(
    case: Case, product: ProductVersion, market: MarketData, as_of: date, known_at: Any = None
) -> Result:
    """Evaluate a case on ``product``, re-pinning the contract to that version."""
    contract = replace(case.contract, product_version=product.version)
    return evaluate(contract, case.transactions, product, market, as_of, _known_at(known_at))


def compare_case(
    path: Path,
    base: ProductVersion,
    draft: ProductVersion,
    market: MarketData,
    root: Path,
    cutoff: date | None = None,
) -> CaseImpact:
    """Run a case on ``base`` and on ``draft`` and compare.

    With ``cutoff`` (a go-forward change's effective date), also record every
    result dated before the cutoff that moved; a go-forward change must leave
    them all alone.
    """
    case = load_case(path)
    try:
        rel = str(path.relative_to(root))
    except ValueError:
        rel = str(path)
    impact = CaseImpact(rel, path.stem, case.title, case.contract.id)
    try:
        for exp in case.expected:
            exp = dict(exp)
            as_of = exp.pop("as_of")
            known_at = exp.pop("known_at", None)
            note = str(exp.pop("note", ""))
            before = observed(run_case(case, base, market, as_of, known_at))
            after = observed(run_case(case, draft, market, as_of, known_at))
            impact.points.append(
                Point(
                    as_of=str(as_of),
                    known_at="" if known_at is None else str(known_at),
                    note=note,
                    expected={k: str(v) for k, v in exp.items()},
                    before=before,
                    after=after,
                )
            )
        ledger_before = ledger_csv(run_case(case, base, market, LEDGER_HORIZON)).splitlines()
        ledger_after = ledger_csv(run_case(case, draft, market, LEDGER_HORIZON)).splitlines()
    except (EngineError, LookupError, ValueError, KeyError, ArithmeticError) as exc:
        impact.error = f"{type(exc).__name__}: {exc}"
        return impact
    impact.ledger_rows_before = len(ledger_before) - 1
    impact.ledger_rows_after = len(ledger_after) - 1
    if ledger_before != ledger_after:
        impact.ledger_changed = True
        diff = list(
            difflib.unified_diff(ledger_before, ledger_after, "before", "after", lineterm="", n=0)
        )
        impact.ledger_diff = diff[:LEDGER_DIFF_LINES]
        removed = sum(1 for line in diff if line.startswith("-") and not line.startswith("---"))
        added = sum(1 for line in diff if line.startswith("+") and not line.startswith("+++"))
        impact.ledger_rows_changed = max(removed, added)
    if cutoff is not None:
        early_before = [r for r in ledger_before[1:] if r[:10] < cutoff.isoformat()]
        early_after = [r for r in ledger_after[1:] if r[:10] < cutoff.isoformat()]
        if early_before != early_after:
            impact.changed_before_cutoff.append("transaction history")
        for p in impact.points:
            if p.as_of < cutoff.isoformat() and p.changed:
                impact.changed_before_cutoff.append(f"results on {nice_date(p.as_of)}")
    return impact


def file_diffs(base_dir: Path, draft: Draft) -> dict[str, list[str]]:
    out = {}
    for name in ("product.toml", "rates.toml"):
        before = (base_dir / name).read_text().splitlines()
        after = draft.text(name).splitlines()
        diff = list(
            difflib.unified_diff(
                before, after, f"version {draft.base_version}/{name}", f"draft/{name}", lineterm=""
            )
        )
        # The version number always differs; it is not a change to the product.
        meaningful = [
            line
            for line in diff
            if line.startswith(("+", "-"))
            and not line.startswith(("+++", "---"))
            and not line[1:].strip().startswith("version =")
        ]
        out[name] = diff if meaningful else []
    return out


def validate(ws: Workspace, draft: Draft) -> Report:
    target = ws.ensure_target_version(draft)
    base_info = ws.version(draft.product_dir, draft.base_version)
    report = Report(
        draft_id=draft.id,
        digest=draft.digest(),
        product_dir=draft.product_dir,
        base_version=draft.base_version,
        target_version=target,
        created_at=datetime.now().astimezone().replace(microsecond=0).isoformat(),
        file_diffs=file_diffs(base_info.path, draft),
    )
    before = {n: tomllib.loads((base_info.path / n).read_text()) for n in PRODUCT_FILES}
    after = {n: draft.data(n) for n in PRODUCT_FILES}
    report.settings = [asdict(c) for c in setting_changes(before, after)]
    report.logic = [asdict(c) for c in logic_changes(before["product.toml"], after["product.toml"])]
    product, error = try_load(draft.path)
    if product is None:
        report.load_error = error
        return report
    findings = check_product(product, ws.index_names())
    report.errors, report.warnings = findings.errors, findings.warnings
    base = ws.load_version(draft.product_dir, draft.base_version)
    market = ws.market()
    for path in ws.reference_cases(base.code, base.version):
        report.cases.append(compare_case(path, base, product, market, ws.s.root))
    for c in report.cases:
        bad = [p for p in c.points if p.base_mismatches]
        if bad:
            report.warnings.append(
                f"Test policy {c.contract_id} ({c.title}) already differs from its expected "
                f"values on version {draft.base_version} (as of {nice_date(bad[0].as_of)}), "
                "so the test suite may be failing before this change."
            )
    return report


def save_report(draft: Draft, report: Report) -> None:
    (draft.path / "validation.json").write_text(report.to_json())


def saved_report(draft: Draft) -> Report | None:
    path = draft.path / "validation.json"
    if not path.exists():
        return None
    try:
        return Report.from_json(path.read_text())
    except (ValueError, TypeError, KeyError):
        return None


def markdown(report: Report, author: str = "", note: str = "") -> str:
    """The report as Markdown, stored next to a published version."""
    base, new = f"Version {report.base_version}", f"Version {report.target_version}"
    lines = [
        f"# What changed in {report.product_dir} version {report.target_version}",
        "",
        f"* Based on version {report.base_version}",
        f"* Checked {report.created_at}",
    ]
    if author:
        lines.append(f"* Published by {author}")
    if note:
        lines.append(f"* Change note: {note}")
    lines += ["", "## Settings changed", ""]
    if report.settings:
        lines += [f"| Section | Setting | {base} | {new} |", "| --- | --- | --- | --- |"]
        for row in report.settings:
            lines.append(
                f"| {row['section']} | {row['setting']} | {row['before']} | {row['after']} |"
            )
    else:
        lines.append("No settings changed.")
    if report.logic:
        lines += ["", "## Formula changes", ""]
        for lc in report.logic:
            lines += [
                f"* {lc['where']}: {lc['before'] or 'none'} ({lc['before_summary']}) "
                f"-> {lc['after'] or 'none'} ({lc['after_summary']})"
            ]
    if report.warnings:
        lines += ["", "## Warnings", "", *[f"* {w}" for w in report.warnings]]
    lines += ["", "## Effect on the test policies", ""]
    lines += ["| Test policy | Result | Results that change |", "| --- | --- | --- |"]
    for c in report.cases:
        moved = ", ".join(value_label(k) for k in c.moved) or "-"
        result = STATUS_LABELS.get(c.status, c.status)
        lines.append(f"| {c.contract_id}: {c.title} | {result} | {moved} |")
    for c in report.changed_cases:
        lines += ["", f"### {c.contract_id}: {c.title}", ""]
        lines += [f"| Date | Result | {base} | {new} | Change |", "| --- | --- | --- | --- | --- |"]
        for p in c.points:
            for k in p.changed:
                b, a = p.before.get(k, ""), p.after.get(k, "")
                lines.append(
                    f"| {nice_date(p.as_of)} | {value_label(k)} | {format_value(k, b)} "
                    f"| {format_value(k, a)} | {change(k, b, a)} |"
                )
        if c.ledger_changed:
            lines += [
                "",
                f"Transaction history to {nice_date(str(LEDGER_HORIZON))}: "
                f"{c.ledger_rows_changed} of {c.ledger_rows_after} entries differ.",
            ]
    lines += ["", "## Exact file changes", ""]
    for name, diff in report.file_diffs.items():
        if diff:
            lines += [f"### {name}", "", "```diff", *diff, "```", ""]
    return "\n".join(lines) + "\n"
