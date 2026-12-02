"""Runs every rule table in this folder. Add a .toml file to add cases."""

from __future__ import annotations

from pathlib import Path

import pytest

from openpas.testing.rules import load_table, run_case, table_cases

HERE = Path(__file__).parent


@pytest.mark.parametrize(
    ("path", "index"),
    table_cases(HERE),
    ids=lambda x: x.stem if isinstance(x, Path) else str(x),
)
def test_rule_table_case(path: Path, index: int) -> None:
    rule, places, cases = load_table(path)
    result = run_case(rule, cases[index], places, path.stem)
    assert result.passed, str(result)
