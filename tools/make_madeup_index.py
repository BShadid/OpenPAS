"""Regenerate market-data/MADEUP500.csv, a made-up index for tests and examples.

The series has one value on the 15th of each month. Each year from 15 January
follows a fixed annual change, spread evenly (geometrically) over its months,
chosen to exercise the cap, the 0% floor and ordinary years.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal, getcontext
from pathlib import Path

getcontext().prec = 28

ANNUAL_CHANGES = ["0.12", "-0.08", "0.04", "0.07", "-0.15", "0.20", "0.02", "0.09", "0", "-0.03"]
START = date(2019, 1, 15)
YEARS = 45


def monthly_factor(annual: Decimal) -> Decimal:
    # Twelfth root via exp/ln keeps the math in Decimal.
    return ((1 + annual).ln() / 12).exp()


def main() -> None:
    level = Decimal("1000")
    rows = ["date,value"]
    year_start = level
    for y in range(YEARS):
        change = Decimal(ANNUAL_CHANGES[y % len(ANNUAL_CHANGES)])
        f = monthly_factor(change)
        for m in range(12):
            d = date(START.year + y, m + 1, 15)
            value = year_start * f**m
            if m == 0:
                value = year_start
            rows.append(f"{d.isoformat()},{value.quantize(Decimal('0.01'), ROUND_HALF_UP)}")
        year_start = year_start * (1 + change)
    out = Path(__file__).resolve().parent.parent / "market-data" / "MADEUP500.csv"
    out.write_text("\n".join(rows) + "\n")


if __name__ == "__main__":
    main()
