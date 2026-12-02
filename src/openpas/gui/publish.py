"""Publish a validated draft as a new product version.

Publishing:

1. Refuses unless the draft has a validation report for exactly its current
   files, and that report has nothing blocking.
2. Writes ``products/<code>/<N>/`` with the draft's ``product.toml`` and
   ``rates.toml``, plus ``release.toml`` (who, when, why, based on which
   version) and ``validation-report.md`` (the before/after report). The folder
   is written under a temporary name and renamed, and the rename fails if
   version N already exists, so a published version is never overwritten.
3. Optionally copies the reference contracts of the base version as new
   contracts pinned to version N, with expected values and ledgers taken from
   the draft's results, so CI guards the new version from then on.
   [Guess] These expected values come from the engine, not from an independent
   calculation: they freeze the reviewed results, they do not prove them.
4. Removes the draft.

Nothing is committed to git. The new files are left for the carrier's usual
review and commit process.
"""

from __future__ import annotations

import os
import shutil
import tomllib
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

import tomlkit

from openpas.casefile import load_case
from openpas.gui.impact import markdown, run_case, saved_report
from openpas.gui.schema import CHANGED_NOTE
from openpas.gui.workspace import Draft, Workspace, WorkspaceError
from openpas.reference import LEDGER_HORIZON, ledger_csv, observed


@dataclass
class Published:
    product_dir: str
    version: int
    path: Path
    files: list[Path] = field(default_factory=list)


def publish(
    ws: Workspace, draft: Draft, author: str, note: str, add_reference_cases: bool = True
) -> Published:
    author, note = author.strip(), note.strip()
    if not author:
        raise WorkspaceError("Enter your name so the release records who published it.")
    if not note:
        raise WorkspaceError("Enter a change note saying what changed and why.")
    report = saved_report(draft)
    if report is None or report.digest != draft.digest():
        raise WorkspaceError("The draft changed since it was validated. Validate it again.")
    if not report.ok:
        raise WorkspaceError("The validation report has problems: " + " ".join(report.blocking))
    version = ws.next_version(draft.product_dir)
    if version != report.target_version or draft.target_version != version:
        raise WorkspaceError(
            f"Version {report.target_version} was published by someone else meanwhile. "
            "Validate the draft again to target the next version."
        )

    folder = ws.s.products_dir / draft.product_dir
    final = folder / str(version)
    tmp = folder / f".publishing-{version}-{os.getpid()}"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir()
    try:
        changed_note = f"[Changed in v{version}]"
        product_text = draft.text("product.toml").replace(CHANGED_NOTE, changed_note)
        header = f"# Version {version}: {_one_line(note)} See release.toml.\n"
        (tmp / "product.toml").write_text(header + product_text)
        (tmp / "rates.toml").write_text(
            draft.text("rates.toml").replace(CHANGED_NOTE, changed_note)
        )
        (tmp / "validation-report.md").write_text(markdown(report, author, note))
        # Same product data as validated (only comments may differ).
        for name in ("product.toml", "rates.toml"):
            if tomllib.loads((tmp / name).read_text()) != draft.data(name):
                raise WorkspaceError(f"{name} changed while publishing; nothing was published.")
        case_files = _reference_cases(ws, draft, version, note) if add_reference_cases else []
        release = tomlkit.document()
        table = tomlkit.table()
        table["version"] = version
        table["based_on"] = draft.base_version
        table["published_at"] = datetime.now(UTC).replace(microsecond=0)
        table["published_by"] = author
        table["change_note"] = note
        table["draft_id"] = draft.id
        table["validation_report"] = "validation-report.md"
        table["reference_cases_added"] = [p.name for p, _ in case_files]
        release["release"] = table
        (tmp / "release.toml").write_text(tomlkit.dumps(release))
        if final.exists():
            raise WorkspaceError(f"Version {version} already exists; nothing was published.")
        os.rename(tmp, final)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise

    result = Published(draft.product_dir, version, final)
    result.files = [final / n for n in sorted(os.listdir(final))]
    for case_path, ledger_text in case_files:
        if case_path.exists():
            continue  # never overwrite a reference contract
        case_path.write_text(ledger_text[0])
        ledger_path = ws.s.ledgers_dir / f"{case_path.stem}.csv"
        ledger_path.write_text(ledger_text[1])
        result.files += [case_path, ledger_path]
    ws.delete_draft(draft.id)
    return result


def _one_line(text: str) -> str:
    line = " ".join(text.split())
    return line if line.endswith(".") else line + "."


def _reference_cases(
    ws: Workspace, draft: Draft, version: int, note: str
) -> list[tuple[Path, tuple[str, str]]]:
    """New case files pinned to ``version``: (path, (case text, ledger csv))."""
    product = ws.load_draft(draft)
    market = ws.market()
    base_code = product.code
    out = []
    for path in ws.reference_cases(base_code, draft.base_version):
        case = load_case(path)
        doc = tomlkit.parse(path.read_text())
        doc["contract"]["product_version"] = version
        doc["title"] = f"{case.title} (version {version})"
        doc["description"] = tomlkit.string(
            f"Copy of {path.stem}, pinned to version {version} when it was published "
            f"({_one_line(note)}). Expected values were produced by the engine at publish "
            "time and reviewed in the version's validation-report.md.\n\n"
            + case.description.strip()
            + "\n",
            multiline=True,
        )
        for exp in doc.get("expected", []):
            as_of = exp["as_of"]
            known_at = exp.get("known_at")
            got = observed(run_case(case, product, market, _as_date(as_of), known_at))
            for key in list(exp.keys()):
                if key in ("as_of", "known_at", "note"):
                    continue
                if key in got and str(exp[key]) != got[key]:
                    exp[key] = got[key]
        ledger = ledger_csv(run_case(case, product, market, LEDGER_HORIZON))
        new_path = path.with_name(f"{path.stem}-v{version}.toml")
        out.append((new_path, (tomlkit.dumps(doc), ledger)))
    return out


def _as_date(value: object) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raise WorkspaceError(f"as_of must be a TOML date, got {value!r}")
