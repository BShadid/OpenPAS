"""Index values. The engine only needs one number per index per date.

Real S&P 500 data needs a licence, so the repository ships a made-up index
(``MADEUP500``). Carriers plug in their own licensed feed by building an
``IndexSeries`` from it.
"""

from __future__ import annotations

import bisect
import csv
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from openpas.money import to_decimal


@dataclass(frozen=True)
class IndexSeries:
    """Closing values for one index. Lookups take the value on the date, or the
    latest value before it (weekends and holidays), within ``max_lookback_days``."""

    name: str
    dates: tuple[date, ...]
    values: tuple[Decimal, ...]
    max_lookback_days: int = 7

    def __post_init__(self) -> None:
        if list(self.dates) != sorted(set(self.dates)):
            raise ValueError(f"{self.name}: dates must be unique and ascending")

    def value_on(self, on: date) -> Decimal:
        i = bisect.bisect_right(self.dates, on) - 1
        if i < 0 or (on - self.dates[i]).days > self.max_lookback_days:
            raise LookupError(f"{self.name}: no index value on or shortly before {on}")
        return self.values[i]

    @classmethod
    def from_csv(cls, name: str, path: str | Path, max_lookback_days: int = 7) -> IndexSeries:
        rows: list[tuple[date, Decimal]] = []
        with Path(path).open(newline="") as fh:
            for row in csv.DictReader(fh):
                rows.append(
                    (date.fromisoformat(row["date"]), to_decimal(row["value"], "index value"))
                )
        rows.sort()
        return cls(name, tuple(r[0] for r in rows), tuple(r[1] for r in rows), max_lookback_days)


@dataclass(frozen=True)
class MarketData:
    indexes: dict[str, IndexSeries] = field(default_factory=dict)

    def index_value(self, index: str, on: date) -> Decimal:
        if index not in self.indexes:
            raise LookupError(f"No market data loaded for index {index!r}")
        return self.indexes[index].value_on(on)
