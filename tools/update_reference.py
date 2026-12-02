"""Rewrite the stored reference ledgers from the current engine.

Only run this after a change that is meant to move reference numbers, and say
why in the pull request. With --print-values, also print each case's values at
every anniversary, to help write new [[expected]] blocks.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.reference.harness import (
    LEDGER_HORIZON,
    LEDGERS,
    case_files,
    ledger_csv,
    load,
    run,
)


def main() -> None:
    LEDGERS.mkdir(parents=True, exist_ok=True)
    for path in case_files():
        text = ledger_csv(run(load(path), LEDGER_HORIZON))
        out = LEDGERS / f"{path.stem}.csv"
        changed = not out.exists() or out.read_text() != text
        out.write_text(text)
        print(f"{'updated' if changed else 'same   '} {out.relative_to(LEDGERS.parent)}")


if __name__ == "__main__":
    main()
