"""Reference contracts. Each case file lists expected values at chosen dates, and
each case's full ledger is compared with a stored copy. Any change to a
reference number must be explained in the pull request that makes it.

To regenerate the stored ledgers after an intended change:
    python tools/update_reference.py
"""

from __future__ import annotations

from datetime import datetime, time
from pathlib import Path

import pytest

from tests.reference.harness import (
    LEDGER_HORIZON,
    LEDGERS,
    case_files,
    ledger_csv,
    load,
    observed,
    run,
)


def _expectations() -> list[tuple[Path, int]]:
    return [(p, i) for p in case_files() for i in range(len(load(p).expected))]


@pytest.mark.parametrize(
    ("path", "index"), _expectations(), ids=lambda x: x.stem if isinstance(x, Path) else str(x)
)
def test_expected_values(path: Path, index: int) -> None:
    case = load(path)
    exp = dict(case.expected[index])
    as_of = exp.pop("as_of")
    known_at = exp.pop("known_at", None)
    exp.pop("note", None)
    if known_at is not None and not isinstance(known_at, datetime):
        known_at = datetime.combine(known_at, time(23, 59, 59))
    got = observed(run(case, as_of, known_at))
    mismatches = {k: (v, got.get(k)) for k, v in exp.items() if str(v) != got.get(k)}
    assert not mismatches, f"{path.name} as of {as_of}: expected vs got {mismatches}"


@pytest.mark.parametrize("path", case_files(), ids=lambda p: p.stem)
def test_ledger_matches_stored_copy(path: Path) -> None:
    stored = LEDGERS / f"{path.stem}.csv"
    assert stored.exists(), f"No stored ledger for {path.name}; run tools/update_reference.py"
    assert ledger_csv(run(load(path), LEDGER_HORIZON)) == stored.read_text()


def test_every_case_has_expectations() -> None:
    for path in case_files():
        assert load(path).expected, f"{path.name} has no [[expected]] values"
