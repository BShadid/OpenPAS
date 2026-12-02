"""Product checks beyond what the loader enforces.

The loader refuses files it cannot read (floats, gaps in payout bands, rates
below guarantees). These checks catch inputs that load but cannot work, such
as a crediting method that is not registered, or that look like typing
mistakes, such as a 55% surrender charge. Errors block publishing; warnings
are shown for review.

[Guess] The warning thresholds are our own sanity limits, not regulatory ones.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from openpas.gui import catalog
from openpas.product.model import ProductVersion


@dataclass
class Findings:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def check_product(p: ProductVersion, index_names: list[str]) -> Findings:
    f = Findings()
    crediting = catalog.names("crediting")

    if p.min_issue_age > p.max_issue_age:
        f.errors.append("Minimum issue age is above the maximum issue age.")
    if p.min_premium > p.max_premium:
        f.errors.append("Minimum premium is above the maximum premium.")
    for year, rate in enumerate(p.surrender_charges, start=1):
        if not Decimal(0) <= rate < 1:
            f.errors.append(f"Surrender charge for year {year} must be from 0 up to 1.")
        elif rate > Decimal("0.20"):
            f.warnings.append(f"Surrender charge for year {year} is {rate:%}. Is that right?")
    if not Decimal(0) <= p.free_withdrawal_rate <= 1:
        f.errors.append("Free withdrawal share must be between 0 and 1.")

    for s in p.strategies.values():
        if s.method not in crediting:
            f.errors.append(f"Strategy {s.id}: crediting method {s.method!r} is not registered.")
            continue
        info = catalog.find(s.method)
        needs = info.declared_parameters if info else ()
        if s.index is not None and s.index not in index_names:
            f.errors.append(f"Strategy {s.id}: no market data for index {s.index!r}.")
        if "cap" in needs and s.index is None:
            f.errors.append(f"Strategy {s.id}: {s.method} needs an index.")
        declarations = [d for d in p.rate_declarations if d.strategy == s.id]
        if not declarations:
            f.errors.append(f"Strategy {s.id}: no declared rates.")
        for d in declarations:
            missing = [n for n in needs if n not in d.parameters]
            if missing:
                f.errors.append(
                    f"Strategy {s.id}, rate from {d.effective_from}: missing {', '.join(missing)}."
                )
            extra = [n for n in d.parameters if n not in needs]
            if extra:
                f.warnings.append(
                    f"Strategy {s.id}, rate from {d.effective_from}: {', '.join(extra)} "
                    f"is not used by {s.method}."
                )
            for name, value in d.parameters.items():
                if not Decimal(0) <= value <= Decimal("0.5"):
                    f.warnings.append(
                        f"Strategy {s.id}, rate from {d.effective_from}: {name} = {value}. "
                        "Rates are fractions, so 5.5% is 0.055."
                    )
        dates = [d.effective_from for d in declarations]
        if len(dates) != len(set(dates)):
            f.errors.append(f"Strategy {s.id}: two declarations share an effective date.")

    r = p.rider
    if r.module not in catalog.names("rider"):
        f.errors.append(f"Rider module {r.module!r} is not registered.")
    if not r.income_frequencies:
        f.errors.append("Choose at least one income frequency.")
    if r.min_election_age >= r.max_election_age:
        f.errors.append("Income start ages: the first age must be below the second.")
    for b in r.payout_bands:
        for label, value in (("single", b.single), ("joint", b.joint)):
            if not Decimal(0) < value < Decimal("0.25"):
                f.warnings.append(
                    f"Payout percentage ages {b.min_age}-{b.max_age} {label} is {value}. "
                    "Percentages are fractions, so 5.5% is 0.055."
                )
    if r.charge_annual_rate > Decimal("0.05"):
        f.warnings.append(f"Rider charge is {r.charge_annual_rate:%} a year. Is that right?")

    if p.mva is not None:
        if p.mva.module not in catalog.names("mva"):
            f.errors.append(f"MVA module {p.mva.module!r} is not registered.")
        if p.mva.reference_rate not in index_names:
            f.errors.append(f"MVA: no market data for reference rate {p.mva.reference_rate!r}.")
    if p.minimum_value is not None and not (Decimal(0) < p.minimum_value.percent_of_premium <= 1):
        f.errors.append("Minimum value share of premium must be above 0 and at most 1.")
    return f
