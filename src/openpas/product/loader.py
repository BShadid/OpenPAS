"""Load a product version from a directory of TOML files.

Layout::

    products/<code>/<version>/product.toml   terms, schedules, rider, payout table
    products/<code>/<version>/rates.toml     effective-dated declared rates

Every decimal value must be written as a string ("0.06"), never a TOML float.
See docs/product-file-format.md.
"""

from __future__ import annotations

import tomllib
from datetime import date
from pathlib import Path
from typing import Any

from openpas.money import Rounding, to_decimal
from openpas.product.model import (
    FREQUENCIES_PER_YEAR,
    MinimumValueTerms,
    MvaTerms,
    PayoutBand,
    ProductVersion,
    RateDeclaration,
    RiderChargeDeclaration,
    RiderTerms,
    StrategyDef,
)


class ProductFileError(ValueError):
    pass


def _read(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as fh:
            return tomllib.load(fh)
    except FileNotFoundError as exc:
        raise ProductFileError(f"Missing product file: {path}") from exc


def _dec(table: dict[str, Any], key: str, where: str) -> Any:
    if key not in table:
        raise ProductFileError(f"{where}: missing '{key}'")
    try:
        return to_decimal(table[key], f"{where}.{key}")
    except (TypeError, ValueError) as exc:
        raise ProductFileError(str(exc)) from exc


def _opt_dec(table: dict[str, Any], key: str, where: str) -> Any:
    return _dec(table, key, where) if key in table else None


def load_product(directory: str | Path) -> ProductVersion:
    directory = Path(directory)
    data = _read(directory / "product.toml")
    rates = _read(directory / "rates.toml")

    p = data["product"]
    issue = data["issue"]
    strategies = {}
    for s in data["strategies"]:
        where = f"strategies[{s.get('id')}]"
        strategies[s["id"]] = StrategyDef(
            id=s["id"],
            name=s["name"],
            method=s["method"],
            term_years=int(s.get("term_years", 1)),
            index=s.get("index"),
            floor=_dec(s, "floor", where) if "floor" in s else to_decimal("0", where),
            guaranteed_min_cap=_opt_dec(s, "guaranteed_min_cap", where),
            guaranteed_min_rate=_opt_dec(s, "guaranteed_min_rate", where),
        )

    declarations = []
    for i, r in enumerate(rates.get("rate", [])):
        where = f"rates.toml rate[{i}]"
        if r["strategy"] not in strategies:
            raise ProductFileError(f"{where}: unknown strategy {r['strategy']!r}")
        eff = r["effective_from"]
        if not isinstance(eff, date):
            raise ProductFileError(f"{where}: effective_from must be a TOML date")
        params = {k: _dec(r["parameters"], k, where) for k in r["parameters"]}
        _check_guarantees(strategies[r["strategy"]], params, where)
        declarations.append(RateDeclaration(r["strategy"], eff, params))

    rd = data["rider"]
    frequencies = tuple(rd["income_frequencies"])
    for f in frequencies:
        if f not in FREQUENCIES_PER_YEAR:
            raise ProductFileError(f"rider.income_frequencies: unknown frequency {f!r}")
    bands = tuple(
        PayoutBand(
            min_age=int(b["min_age"]),
            max_age=int(b["max_age"]),
            single=_dec(b, "single", "rider.payout_rates"),
            joint=_dec(b, "joint", "rider.payout_rates"),
        )
        for b in rd["payout_rates"]
    )
    rider = RiderTerms(
        module=rd["module"],
        piv_bonus=_dec(rd, "piv_bonus", "rider"),
        piv_credit_multiplier=_dec(rd, "piv_credit_multiplier", "rider"),
        charge_annual_rate=_dec(rd, "charge_annual_rate", "rider"),
        min_election_age=int(rd["min_election_age"]),
        max_election_age=int(rd["max_election_age"]),
        death_piv_wait_years=int(rd["death_piv_wait_years"]),
        income_frequencies=frequencies,
        payout_bands=bands,
        income_payments_reduce_piv=_flag(rd, "income_payments_reduce_piv", True),
        income_never_decreases=_flag(rd, "income_never_decreases", False),
        max_charge_annual_rate=_opt_dec(rd, "max_charge_annual_rate", "rider"),
        charge_declarations=_charge_declarations(rates, rd),
    )
    if rider.max_charge_annual_rate is not None and (
        rider.charge_annual_rate > rider.max_charge_annual_rate
    ):
        raise ProductFileError("rider.charge_annual_rate is above rider.max_charge_annual_rate")
    _check_bands(rider)

    mva = None
    mva_table = data.get("mva")
    if mva_table is not None and _flag_in(mva_table, "enabled", "mva", False):
        mva = MvaTerms(
            module=mva_table["module"],
            reference_rate=mva_table["reference_rate"],
            spread=_dec(mva_table, "spread", "mva"),
            applies_to_income_excess=_flag_in(mva_table, "applies_to_income_excess", "mva", True),
        )
    minimum_value = None
    if "minimum_value" in data:
        mv = data["minimum_value"]
        minimum_value = MinimumValueTerms(
            percent_of_premium=_dec(mv, "percent_of_premium", "minimum_value"),
            accumulation_rate=_dec(mv, "accumulation_rate", "minimum_value"),
        )

    rounding_table = data.get("rounding", {})
    return ProductVersion(
        code=p["code"],
        version=int(p["version"]),
        name=p["name"],
        made_up=bool(p.get("made_up", False)),
        min_issue_age=int(issue["min_issue_age"]),
        max_issue_age=int(issue["max_issue_age"]),
        min_premium=_dec(issue, "min_premium", "issue"),
        max_premium=_dec(issue, "max_premium", "issue"),
        surrender_charges=tuple(
            to_decimal(v, "surrender_charges.by_contract_year")
            for v in data["surrender_charges"]["by_contract_year"]
        ),
        free_withdrawal_rate=_dec(data["free_withdrawal"], "percent_of_av", "free_withdrawal"),
        strategies=strategies,
        rate_declarations=tuple(declarations),
        rider=rider,
        rounding=Rounding(
            places=int(rounding_table.get("money_places", 2)),
            mode=str(rounding_table.get("mode", "ROUND_HALF_UP")),
        ),
        mva=mva,
        minimum_value=minimum_value,
    )


def _flag(table: dict[str, Any], key: str, default: bool) -> bool:
    return _flag_in(table, key, "rider", default)


def _flag_in(table: dict[str, Any], key: str, where: str, default: bool) -> bool:
    value = table.get(key, default)
    if not isinstance(value, bool):
        raise ProductFileError(f"{where}.{key} must be true or false")
    return value


def _charge_declarations(
    rates: dict[str, Any], rider_table: dict[str, Any]
) -> tuple[RiderChargeDeclaration, ...]:
    rows = rates.get("rider_charge", [])
    if not rows:
        return ()
    if "max_charge_annual_rate" not in rider_table:
        raise ProductFileError(
            "rates.toml has [[rider_charge]] rows but product.toml [rider] has no "
            "max_charge_annual_rate, so this product's rider charge cannot change"
        )
    maximum = _dec(rider_table, "max_charge_annual_rate", "rider")
    out = []
    for i, row in enumerate(rows):
        where = f"rates.toml rider_charge[{i}]"
        eff = row.get("effective_from")
        if not isinstance(eff, date):
            raise ProductFileError(f"{where}: effective_from must be a TOML date")
        rate = _dec(row, "annual_rate", where)
        if rate < 0:
            raise ProductFileError(f"{where}: annual_rate cannot be negative")
        if rate > maximum:
            raise ProductFileError(
                f"{where}: annual_rate {rate} is above the guaranteed maximum {maximum}"
            )
        out.append(RiderChargeDeclaration(eff, rate))
    dates = [d.effective_from for d in out]
    if len(dates) != len(set(dates)):
        raise ProductFileError("rates.toml: two [[rider_charge]] rows share an effective_from")
    return tuple(sorted(out, key=lambda d: d.effective_from))


def _check_guarantees(s: StrategyDef, params: dict[str, Any], where: str) -> None:
    if s.guaranteed_min_cap is not None and params.get("cap", s.guaranteed_min_cap) < (
        s.guaranteed_min_cap
    ):
        raise ProductFileError(f"{where}: cap is below the guaranteed minimum cap")
    if s.guaranteed_min_rate is not None and params.get("rate", s.guaranteed_min_rate) < (
        s.guaranteed_min_rate
    ):
        raise ProductFileError(f"{where}: rate is below the guaranteed minimum rate")


def _check_bands(rider: RiderTerms) -> None:
    ages = sorted(rider.payout_bands, key=lambda b: b.min_age)
    expected = rider.min_election_age
    for b in ages:
        if b.min_age != expected:
            raise ProductFileError(f"rider.payout_rates: gap or overlap at age {expected}")
        expected = b.max_age + 1
    if expected < rider.max_election_age:
        raise ProductFileError(
            f"rider.payout_rates: no rate for ages {expected} to {rider.max_election_age - 1}"
        )
