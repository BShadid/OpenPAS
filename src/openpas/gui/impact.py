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
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from openpas.casefile import Case, load_case
from openpas.engine.processor import EngineError, Result, evaluate
from openpas.gui.checks import check_product
from openpas.gui.workspace import Draft, Workspace, try_load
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
                f"No reference contracts are pinned to version {self.base_version}, "
                "so the change cannot be checked. Add one in tests/reference/cases/."
            )
        for c in self.cases:
            if c.error:
                reasons.append(f"Reference contract {c.stem} fails on the draft: {c.error}")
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
    path: Path, base: ProductVersion, draft: ProductVersion, market: MarketData, root: Path
) -> CaseImpact:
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
        diff = difflib.unified_diff(
            ledger_before, ledger_after, "before", "after", lineterm="", n=0
        )
        impact.ledger_diff = list(diff)[:LEDGER_DIFF_LINES]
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
                f"{c.stem} does not match its own expected values on version "
                f"{draft.base_version} (as of {bad[0].as_of}). The reference suite may be failing."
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
    lines = [
        f"# Validation report: {report.product_dir} version {report.target_version}",
        "",
        f"* Based on version {report.base_version}",
        f"* Validated {report.created_at}",
    ]
    if author:
        lines.append(f"* Published by {author}")
    if note:
        lines.append(f"* Change note: {note}")
    lines += ["", "## Changes to the product files", ""]
    for name, diff in report.file_diffs.items():
        if diff:
            lines += [f"### {name}", "", "```diff", *diff, "```", ""]
    if not report.has_changes:
        lines += ["No changes.", ""]
    if report.warnings:
        lines += ["## Warnings", "", *[f"* {w}" for w in report.warnings], ""]
    lines += ["## Reference contracts", ""]
    lines += ["| Contract | Result | Values that moved |", "| --- | --- | --- |"]
    for c in report.cases:
        lines.append(f"| {c.stem} | {c.status} | {', '.join(c.moved) or '-'} |")
    for c in report.changed_cases:
        lines += ["", f"### {c.stem}: {c.title}", ""]
        lines += ["| As of | Value | Before | After |", "| --- | --- | --- | --- |"]
        for p in c.points:
            for k in p.changed:
                lines.append(f"| {p.as_of} | {k} | {p.before.get(k, '')} | {p.after.get(k, '')} |")
        if c.ledger_changed:
            lines.append("")
            lines.append(
                f"Ledger to {LEDGER_HORIZON}: {c.ledger_rows_before} rows before, "
                f"{c.ledger_rows_after} after."
            )
    return "\n".join(lines) + "\n"
