"""Regenerate market-data/MADEUP_TSY10.csv, a made-up reference interest rate used
by the Market Value Adjustment (it stands in for a published index such as the
10-year Treasury constant maturity yield).

One value on the 15th of each month, moving in straight lines between the
anchor points below, chosen to give rising-rate years (negative MVAs) and
falling-rate years (positive MVAs).
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from itertools import pairwise
from pathlib import Path

ANCHORS = [
    (date(2019, 1, 15), "0.0250"),
    (date(2020, 1, 15), "0.0400"),
    (date(2021, 1, 15), "0.0450"),
    (date(2022, 1, 15), "0.0500"),
    (date(2023, 1, 15), "0.0450"),
    (date(2024, 1, 15), "0.0350"),
    (date(2025, 1, 15), "0.0300"),
    (date(2026, 1, 15), "0.0250"),
    (date(2027, 1, 15), "0.0200"),
    (date(2030, 1, 15), "0.0300"),
    (date(2063, 12, 15), "0.0300"),
]


def months_between(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + b.month - a.month


def main() -> None:
    rows = ["date,value"]
    for (d0, v0), (d1, v1) in pairwise(ANCHORS):
        span = months_between(d0, d1)
        for m in range(span):
            y, mo = divmod(d0.month - 1 + m, 12)
            d = date(d0.year + y, mo + 1, 15)
            value = Decimal(v0) + (Decimal(v1) - Decimal(v0)) * m / span
            rows.append(f"{d.isoformat()},{value.quantize(Decimal('0.00001'), ROUND_HALF_UP)}")
    d_last, v_last = ANCHORS[-1]
    rows.append(f"{d_last.isoformat()},{Decimal(v_last).quantize(Decimal('0.00001'))}")
    out = Path(__file__).resolve().parent.parent / "market-data" / "MADEUP_TSY10.csv"
    out.write_text("\n".join(rows) + "\n")


if __name__ == "__main__":
    main()
