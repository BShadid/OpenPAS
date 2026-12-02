"""Go-forward rate changes: new declared rates for versions already in force.

Configuration changes come in two kinds (owner rule, 2026-12-02):

* **New business only.** A draft published as a new product version. Only
  contracts issued on that version see it. See ``openpas.gui.publish``.
* **Go-forward.** A change that also reaches contracts already in force, but
  only from an effective date on. Today that means declared renewal rates
  (caps and fixed-account rates): a crediting term uses the declaration in
  effect on the day it starts, so adding a row effective on a future date
  changes terms that start on or after that date and nothing before it.

A go-forward change is checked before it is applied:

* every effective date must be after today, so no term that has already started
  can be affected;
* the rates must load (guaranteed minimum caps and rates are enforced) and
  pass the product checks;
* every test policy on each affected version is run before and after, and the
  change is refused if any result dated before the effective date moves.

Applying it appends the rows to each version's ``rates.toml`` (existing rows
are never edited), records the change in ``changes/<id>.toml`` and ``.md`` in
the version folder, and updates the expected values and stored ledgers of the
test policies whose later results move, with a comment saying why.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import tomllib
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import tomlkit

from openpas.casefile import load_case
from openpas.gui import catalog
from openpas.gui.checks import check_product
from openpas.gui.impact import CaseImpact, Point, compare_case, run_case
from openpas.gui.present import change, format_value, nice_date, percent, value_label
from openpas.gui.workspace import SAFE_NAME, Workspace, WorkspaceError, try_load
from openpas.reference import LEDGER_HORIZON, ledger_csv, observed

RIDER_CHARGE = "rider_charge"


@dataclass
class RateRow:
    """A declared rate for a strategy (kind "rate"), or a rider charge change
    (kind "rider_charge", parameters {"annual_rate": ...}, no strategy)."""

    strategy: str
    effective_from: str  # ISO date
    parameters: dict[str, str]
    kind: str = "rate"

    @property
    def label(self) -> str:
        return "Rider charge" if self.kind == RIDER_CHARGE else self.strategy

    def describe(self) -> str:
        values = ", ".join(param_text(k, v) for k, v in self.parameters.items())
        return f"{self.label} from {nice_date(self.effective_from)}: {values}"


PARAM_LABELS = {"annual_rate": "charge"}


def param_text(name: str, value: str) -> str:
    return f"{PARAM_LABELS.get(name, name)} {percent_text(value)}"


def percent_text(value: str) -> str:
    return f"{percent(Decimal(value))} ({value})"


@dataclass
class VersionPlan:
    version: int
    rates_digest: str
    rows: list[RateRow] = field(default_factory=list)
    current: dict[str, str] = field(default_factory=dict)  # strategy -> rate before the change
    skipped: list[str] = field(default_factory=list)  # strategies this version doesn't have
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    cases: list[CaseImpact] = field(default_factory=list)

    @property
    def earliest(self) -> str:
        return min(r.effective_from for r in self.rows) if self.rows else ""

    @property
    def changed_cases(self) -> list[CaseImpact]:
        return [c for c in self.cases if c.status == "changed"]

    @property
    def retroactive(self) -> list[str]:
        return [
            f"{c.contract_id} ({c.title}): {', '.join(c.changed_before_cutoff)}"
            for c in self.cases
            if c.changed_before_cutoff
        ]


@dataclass
class RateChangePlan:
    id: str
    product_dir: str
    created_at: str
    today: str
    rows: list[RateRow]
    versions: list[VersionPlan] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def blocking(self) -> list[str]:
        reasons = list(self.errors)
        for v in self.versions:
            reasons += [f"Version {v.version}: {e}" for e in v.errors]
            reasons += [
                f"Version {v.version}: this would change results dated before "
                f"{nice_date(v.earliest)} for {r}. A go-forward change must not."
                for r in v.retroactive
            ]
            reasons += [
                f"Version {v.version}: test policy {c.contract_id} fails: {c.error}"
                for c in v.cases
                if c.error
            ]
        if not any(v.rows for v in self.versions):
            reasons.append("None of the chosen versions has the strategies in these rates.")
        return reasons

    @property
    def ok(self) -> bool:
        return not self.blocking

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=1)

    @classmethod
    def from_json(cls, text: str) -> RateChangePlan:
        raw = json.loads(text)
        rows = [RateRow(**r) for r in raw.pop("rows")]
        versions = []
        for v in raw.pop("versions"):
            v_rows = [RateRow(**r) for r in v.pop("rows")]
            cases = []
            for c in v.pop("cases"):
                points = [Point(**p) for p in c.pop("points")]
                cases.append(CaseImpact(**c, points=points))
            versions.append(VersionPlan(**v, rows=v_rows, cases=cases))
        return cls(**raw, rows=rows, versions=versions)


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rows_toml(rows: list[RateRow], heading: str) -> str:
    """The rows as TOML text to append to rates.toml."""
    lines = ["", f"# {heading}"]
    for r in rows:
        if r.kind == RIDER_CHARGE:
            lines += [
                "[[rider_charge]]",
                f"effective_from = {r.effective_from}",
                f'annual_rate = "{r.parameters["annual_rate"]}"',
                "",
            ]
            continue
        params = ", ".join(f'{k} = "{v}"' for k, v in r.parameters.items())
        lines += [
            "[[rate]]",
            f'strategy = "{r.strategy}"',
            f"effective_from = {r.effective_from}",
            f"parameters = {{ {params} }}",
            "",
        ]
    return "\n".join(lines)


def _current_rates(data: dict[str, Any], on: str, product: dict[str, Any]) -> dict[str, str]:
    """The rate in effect just before ``on``, per strategy (and "Rider charge"),
    for display."""
    out: dict[str, str] = {}
    charges = [r for r in data.get(RIDER_CHARGE, []) if r["effective_from"].isoformat() < on]
    if charges:
        latest_charge = max(charges, key=lambda r: r["effective_from"])
        out["Rider charge"] = param_text("annual_rate", str(latest_charge["annual_rate"]))
    elif "charge_annual_rate" in product.get("rider", {}):
        out["Rider charge"] = param_text("annual_rate", str(product["rider"]["charge_annual_rate"]))
    for strategy in {str(r["strategy"]) for r in data.get("rate", [])}:
        earlier = [
            r
            for r in data.get("rate", [])
            if r["strategy"] == strategy and r["effective_from"].isoformat() < on
        ]
        if earlier:
            latest = max(earlier, key=lambda r: r["effective_from"])
            out[strategy] = ", ".join(
                param_text(k, str(v)) for k, v in latest["parameters"].items()
            )
    return out


def check(
    ws: Workspace,
    product_dir: str,
    versions: list[int],
    rows: list[RateRow],
    today: date | None = None,
) -> RateChangePlan:
    today = today or date.today()
    created = datetime.now(UTC).replace(microsecond=0)
    plan = RateChangePlan(
        id=f"{product_dir}-rates-{created:%Y%m%d-%H%M%S}",
        product_dir=product_dir,
        created_at=created.astimezone().isoformat(),
        today=today.isoformat(),
        rows=rows,
    )
    if not rows:
        plan.errors.append("Add at least one rate.")
    if not versions:
        plan.errors.append("Choose at least one version.")
    for r in rows:
        if r.effective_from <= today.isoformat():
            plan.errors.append(
                f"{r.label} from {nice_date(r.effective_from)}: the effective date must be "
                f"after today ({nice_date(today.isoformat())}), so no term that has already "
                "started is affected."
            )
    keys = [(r.kind, r.strategy, r.effective_from) for r in rows]
    if len(keys) != len(set(keys)):
        plan.errors.append("Two rows have the same strategy and effective date.")
    market = ws.market()
    for number in versions:
        info = ws.version(product_dir, number)
        rates_path = info.path / "rates.toml"
        data = tomllib.loads((info.path / "product.toml").read_text())
        strategies = {str(s["id"]): str(s["method"]) for s in data.get("strategies", [])}
        vp = VersionPlan(version=number, rates_digest=_digest(rates_path))
        for r in rows:
            if r.kind == RIDER_CHARGE:
                if "max_charge_annual_rate" not in data.get("rider", {}):
                    vp.skipped.append("Rider charge (this version has no maximum charge)")
                else:
                    vp.rows.append(r)
                continue
            if r.strategy not in strategies:
                vp.skipped.append(r.strategy)
                continue
            module = catalog.find(strategies[r.strategy])
            needs = set(module.declared_parameters) if module else set()
            if needs and set(r.parameters) != needs:
                vp.errors.append(
                    f"{r.strategy} uses {strategies[r.strategy]}, which needs "
                    f"{', '.join(sorted(needs))}; got {', '.join(sorted(r.parameters)) or 'none'}."
                )
            vp.rows.append(r)
        plan.versions.append(vp)
        if not vp.rows or vp.errors:
            continue
        vp.current = _current_rates(tomllib.loads(rates_path.read_text()), vp.earliest, data)
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copyfile(info.path / "product.toml", Path(tmp) / "product.toml")
            (Path(tmp) / "rates.toml").write_text(
                rates_path.read_text() + _rows_toml(vp.rows, "Proposed go-forward rates")
            )
            after, error = try_load(Path(tmp))
        if after is None:
            vp.errors.append(f"The rates don't load: {error}")
            continue
        findings = check_product(after, ws.index_names())
        vp.errors += [e for e in findings.errors]
        vp.warnings += [w for w in findings.warnings if "is not used by" not in w]
        before = ws.load_version(product_dir, number)
        cutoff = date.fromisoformat(vp.earliest)
        for path in ws.reference_cases(before.code, number):
            vp.cases.append(compare_case(path, before, after, market, ws.s.root, cutoff))
        if not vp.cases:
            vp.warnings.append(
                "No test policies are pinned to this version, so its results weren't checked."
            )
    for r in rows:
        if versions and not any(r in vp.rows for vp in plan.versions):
            what = "a maximum rider charge" if r.kind == RIDER_CHARGE else f"strategy {r.strategy}"
            plan.errors.append(f"None of the chosen versions has {what}.")
    return plan


def plan_dir(ws: Workspace, plan_id: str) -> Path:
    if not SAFE_NAME.match(plan_id):
        raise WorkspaceError(f"Invalid change id: {plan_id!r}")
    return ws.s.rate_changes_dir / plan_id


def save(ws: Workspace, plan: RateChangePlan) -> None:
    folder = plan_dir(ws, plan.id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "plan.json").write_text(plan.to_json())


def load(ws: Workspace, plan_id: str) -> RateChangePlan:
    path = plan_dir(ws, plan_id) / "plan.json"
    if not path.exists():
        raise WorkspaceError(f"No rate change {plan_id}")
    return RateChangePlan.from_json(path.read_text())


def discard(ws: Workspace, plan_id: str) -> None:
    shutil.rmtree(plan_dir(ws, plan_id), ignore_errors=True)


@dataclass
class Applied:
    plan: RateChangePlan
    files: list[Path] = field(default_factory=list)


def apply(
    ws: Workspace, plan_id: str, author: str, note: str, today: date | None = None
) -> Applied:
    author, note = author.strip(), note.strip()
    if not author:
        raise WorkspaceError("Enter your name so the change records who made it.")
    if not note:
        raise WorkspaceError("Enter a note saying why the rates are changing.")
    plan = load(ws, plan_id)
    if not plan.ok:
        raise WorkspaceError("The check found problems: " + " ".join(plan.blocking))
    today = today or date.today()
    if any(r.effective_from <= today.isoformat() for r in plan.rows):
        raise WorkspaceError("An effective date is no longer in the future. Check again.")
    for vp in plan.versions:
        rates = ws.version(plan.product_dir, vp.version).path / "rates.toml"
        if _digest(rates) != vp.rates_digest:
            raise WorkspaceError(
                f"Version {vp.version}'s rates changed since the check. Check again."
            )

    applied_at = datetime.now(UTC).replace(microsecond=0)
    heading = (
        f"Go-forward rates added {applied_at:%Y-%m-%d} by {author}: "
        f"{' '.join(note.split())} (change {plan.id})"
    )
    result = Applied(plan)
    market = ws.market()
    for vp in plan.versions:
        if not vp.rows:
            continue
        folder = ws.version(plan.product_dir, vp.version).path
        rates = folder / "rates.toml"
        expected = tomllib.loads(rates.read_text())
        text = rates.read_text().rstrip("\n") + "\n" + _rows_toml(vp.rows, heading)
        new_data = tomllib.loads(text)
        for key in ("rate", RIDER_CHARGE):
            old_rows = expected.get(key, [])
            if new_data.get(key, [])[: len(old_rows)] != old_rows:
                raise WorkspaceError("Existing rate rows would change; nothing was applied.")
        rates.write_text(text)
        result.files.append(rates)

        updated = _update_test_policies(ws, plan, vp, market, author, note, applied_at)
        result.files += updated
        changes = folder / "changes"
        changes.mkdir(exist_ok=True)
        record = tomlkit.document()
        t = tomlkit.table()
        t["id"] = plan.id
        t["kind"] = "go-forward rates"
        t["applied_at"] = applied_at
        t["applied_by"] = author
        t["note"] = note
        t["rates"] = [r.describe() for r in vp.rows]
        t["test_policies_updated"] = [p.name for p in updated if p.suffix == ".toml"]
        record["change"] = t
        (changes / f"{plan.id}.toml").write_text(tomlkit.dumps(record))
        (changes / f"{plan.id}.md").write_text(markdown(plan, vp, author, note))
        result.files += [changes / f"{plan.id}.toml", changes / f"{plan.id}.md"]
    discard(ws, plan.id)
    return result


def _update_test_policies(
    ws: Workspace,
    plan: RateChangePlan,
    vp: VersionPlan,
    market: Any,
    author: str,
    note: str,
    applied_at: datetime,
) -> list[Path]:
    product = ws.load_version(plan.product_dir, vp.version)
    written: list[Path] = []
    for c in vp.changed_cases:
        path = ws.s.root / c.path
        case = load_case(path)
        doc = tomlkit.parse(path.read_text())
        for exp in doc.get("expected", []):
            as_of = exp["as_of"]
            got = observed(run_case(case, product, market, as_of, exp.get("known_at")))
            for key in list(exp.keys()):
                if key in ("as_of", "known_at", "note"):
                    continue
                if key in got and str(exp[key]) != got[key]:
                    exp[key] = got[key]
        comment = (
            f"# Expected values from {vp.earliest} on were updated {applied_at:%Y-%m-%d} by "
            f"{author} for go-forward rate change {plan.id}: {' '.join(note.split())}\n"
        )
        path.write_text(comment + tomlkit.dumps(doc))
        ledger = ws.s.ledgers_dir / f"{path.stem}.csv"
        ledger.write_text(ledger_csv(run_case(case, product, market, LEDGER_HORIZON)))
        written += [path, ledger]
    return written


def markdown(plan: RateChangePlan, vp: VersionPlan, author: str, note: str) -> str:
    lines = [
        f"# Go-forward rate change for {plan.product_dir} version {vp.version}",
        "",
        f"* Applied by {author}",
        f"* Why: {note}",
        f"* Checked {plan.created_at}",
        "",
        "## Rates added",
        "",
        "| What | Effective from | New rate | Rate before |",
        "| --- | --- | --- | --- |",
    ]
    for r in vp.rows:
        values = ", ".join(param_text(k, v) for k, v in r.parameters.items())
        lines.append(
            f"| {r.label} | {nice_date(r.effective_from)} | {values} "
            f"| {vp.current.get(r.label, '-')} |"
        )
    lines += [
        "",
        f"No result dated before {nice_date(vp.earliest)} changed for any test policy.",
        "",
        "## Test policies whose later results change",
        "",
    ]
    if not vp.changed_cases:
        lines.append("None.")
    for c in vp.changed_cases:
        lines += [f"### {c.contract_id}: {c.title}", ""]
        lines += ["| Date | Result | Before | After | Change |", "| --- | --- | --- | --- | --- |"]
        for p in c.points:
            for k in p.changed:
                b, a = p.before.get(k, ""), p.after.get(k, "")
                lines.append(
                    f"| {nice_date(p.as_of)} | {value_label(k)} | {format_value(k, b)} "
                    f"| {format_value(k, a)} | {change(k, b, a)} |"
                )
        lines.append("")
    return "\n".join(lines) + "\n"
