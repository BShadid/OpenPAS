"""Rule tables: test one rule against a table of inputs and expected outputs.

A rule table is a TOML file. It names a rule from ``RULES`` and lists cases::

    rule = "mva.factor"
    places = 6                      # compare decimals to 6 places (default: exact)

    [[case]]
    name = "rates up 1%, 5 years left"
    issue_rate = "0.03"
    current_rate = "0.04"
    spread = "0"
    months = 60
    expected = "-0.047161"

A case can expect an error instead: ``error = "part of the message"``.

Tables need no Python, so actuaries and product staff can add cases, and a
product configuration screen can run them. Run them with pytest (see
tests/rules/) or from the command line: ``openpas rules tests/rules``.
"""

from __future__ import annotations

import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from openpas.dates import age_last_birthday, contract_year
from openpas.engine import crediting, mva, rider, withdrawals
from openpas.examples import example_product
from openpas.market import IndexSeries, MarketData
from openpas.money import Rounding, to_decimal
from openpas.product.model import RiderTerms, StrategyDef
from openpas.registry import Parameter


@dataclass(frozen=True)
class RuleSpec:
    name: str
    description: str
    inputs: tuple[Parameter, ...]
    function: Callable[..., Any] = field(compare=False)


def _terms(**overrides: Any) -> RiderTerms:
    return replace(example_product(2).rider, **overrides)


def _r(places: int) -> Rounding:
    return Rounding(places)


def _ptp(index_start: Decimal, index_end: Decimal, cap: Decimal, floor: Decimal) -> Decimal:
    t0, t1 = date(2000, 1, 1), date(2001, 1, 1)
    market = MarketData({"X": IndexSeries("X", (t0, t1), (index_start, index_end))})
    strategy = StrategyDef("S", "S", "annual_point_to_point_cap@1", 1, index="X", floor=floor)
    return crediting.annual_point_to_point_cap_v1(strategy, {"cap": cap}, market, t0, t1)


def P(name: str, type_: Any, description: str, default: Any = None) -> Parameter:
    return Parameter(name, type_, description, required=default is None, default=default)


MONEY_PLACES = P("money_places", "int", "Decimal places for money results", 2)

RULES: dict[str, RuleSpec] = {
    r.name: r
    for r in (
        RuleSpec(
            "crediting.point_to_point_cap",
            "Capped, floored index change over a term",
            (
                P("index_start", "decimal", "Index at term start"),
                P("index_end", "decimal", "Index at term end"),
                P("cap", "decimal", "Declared cap"),
                P("floor", "decimal", "Floor", "0"),
            ),
            lambda index_start, index_end, cap, floor="0": _ptp(
                index_start, index_end, cap, to_decimal(floor, "floor")
            ),
        ),
        RuleSpec(
            "crediting.fixed_declared",
            "Declared fixed rate (never below zero)",
            (P("rate", "decimal", "Declared rate"),),
            lambda rate: crediting.fixed_declared_v1(
                StrategyDef("F", "F", "fixed_declared@1", 1),
                {"rate": rate},
                MarketData(),
                date.min,
                date.min,
            ),
        ),
        RuleSpec(
            "rider.initial_piv",
            "PIV at issue = premium x (1 + bonus)",
            (P("premium", "decimal", "Premium"), P("piv_bonus", "decimal", "Bonus"), MONEY_PLACES),
            lambda premium, piv_bonus, money_places=2: rider.initial_piv(
                premium, _terms(piv_bonus=piv_bonus), _r(money_places)
            ),
        ),
        RuleSpec(
            "rider.monthly_charge",
            "Monthly rider charge = AV x annual rate / 12",
            (
                P("account_value", "decimal", "AV"),
                P("charge_annual_rate", "decimal", "Annual charge"),
                MONEY_PLACES,
            ),
            lambda account_value, charge_annual_rate, money_places=2: rider.monthly_charge(
                account_value, _terms(charge_annual_rate=charge_annual_rate), _r(money_places)
            ),
        ),
        RuleSpec(
            "rider.piv_credit",
            "PIV credit = PIV x AV credited rate x multiplier",
            (
                P("piv", "decimal", "PIV before credit"),
                P("av_credited_rate", "decimal", "AV's credited rate"),
                P("multiplier", "decimal", "PIV credit multiplier"),
                MONEY_PLACES,
            ),
            lambda piv, av_credited_rate, multiplier, money_places=2: rider.piv_credit(
                piv, av_credited_rate, _terms(piv_credit_multiplier=multiplier), _r(money_places)
            ),
        ),
        RuleSpec(
            "rider.proportional_reduction",
            "PIV cut = PIV x amount / AV before",
            (
                P("piv", "decimal", "PIV before"),
                P("amount", "decimal", "Amount taken"),
                P("account_value_before", "decimal", "AV just before"),
                MONEY_PLACES,
            ),
            lambda piv, amount, account_value_before, money_places=2: rider.proportional_reduction(
                piv, amount, account_value_before, _r(money_places)
            ),
        ),
        RuleSpec(
            "rider.annual_income",
            "Annual income = PIV x locked payout rate",
            (P("piv", "decimal", "PIV"), P("locked_rate", "decimal", "Locked rate"), MONEY_PLACES),
            lambda piv, locked_rate, money_places=2: rider.annual_income(
                piv, locked_rate, _r(money_places)
            ),
        ),
        RuleSpec(
            "rider.grow_guaranteed_income",
            "After the AV is gone: income x (1 + credited rate x multiplier)",
            (
                P("annual_income", "decimal", "Income before"),
                P("credited_rate", "decimal", "Notional credited rate"),
                P("multiplier", "decimal", "PIV credit multiplier"),
                MONEY_PLACES,
            ),
            lambda annual_income, credited_rate, multiplier, money_places=2: (
                rider.grow_guaranteed_income(
                    annual_income,
                    credited_rate,
                    _terms(piv_credit_multiplier=multiplier),
                    _r(money_places),
                )
            ),
        ),
        RuleSpec(
            "withdrawals.free_amount",
            "Free amount for a contract year = AV at year start x percent",
            (
                P("account_value", "decimal", "AV at year start"),
                P("percent_of_av", "decimal", "Free percentage"),
                MONEY_PLACES,
            ),
            lambda account_value, percent_of_av, money_places=2: withdrawals.free_amount_for_year(
                account_value, percent_of_av, _r(money_places)
            ),
        ),
        RuleSpec(
            "withdrawals.surrender_charge",
            "Surrender charge = charged amount x rate",
            (P("amount", "decimal", "Charged amount"), P("rate", "decimal", "Rate"), MONEY_PLACES),
            lambda amount, rate, money_places=2: withdrawals.surrender_charge(
                amount, rate, _r(money_places)
            ),
        ),
        RuleSpec(
            "mva.factor",
            "((1 + i) / (1 + j + spread)) ** (months / 12) - 1",
            (
                P("issue_rate", "decimal", "Reference rate at issue"),
                P("current_rate", "decimal", "Reference rate now"),
                P("spread", "decimal", "Spread"),
                P("months", "int", "Whole months left in the surrender period"),
            ),
            mva.factor,
        ),
        RuleSpec(
            "mva.months_remaining",
            "Whole months from a date to the end of the surrender period",
            (
                P("issue_date", "date", "Issue date"),
                P("surrender_years", "int", "Surrender period in years"),
                P("on", "date", "Transaction date"),
            ),
            mva.months_remaining,
        ),
        RuleSpec(
            "product.payout_rate",
            "Payout percentage for an age at election from the example product",
            (
                P("age", "int", "Age of the youngest covered life"),
                P("joint", "bool", "Joint life"),
                P("product_version", "int", "Example product version", 2),
            ),
            lambda age, joint, product_version=2: example_product(
                product_version
            ).rider.payout_rate(age, joint),
        ),
        RuleSpec(
            "product.surrender_charge_rate",
            "Surrender charge rate for a contract year from the example product",
            (
                P("contract_year", "int", "Contract year, from 1"),
                P("product_version", "int", "Example product version", 2),
            ),
            lambda contract_year, product_version=2: example_product(
                product_version
            ).surrender_charge_rate(contract_year),
        ),
        RuleSpec(
            "dates.contract_year",
            "Contract year containing a date",
            (P("issue_date", "date", "Issue date"), P("on", "date", "Date")),
            contract_year,
        ),
        RuleSpec(
            "dates.age_last_birthday",
            "Age in whole years",
            (P("birth_date", "date", "Birth date"), P("on", "date", "Date")),
            age_last_birthday,
        ),
    )
}


# ------------------------------------------------------------------- runner
@dataclass(frozen=True)
class CaseResult:
    table: str
    rule: str
    name: str
    passed: bool
    expected: str
    actual: str

    def __str__(self) -> str:
        mark = "PASS" if self.passed else "FAIL"
        return f"{mark}  {self.table} / {self.name}: expected {self.expected}, got {self.actual}"


def _coerce(param: Parameter, raw: Any, where: str) -> Any:
    if param.type == "decimal":
        return to_decimal(raw, where)
    if param.type == "int":
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise TypeError(f"{where}: expected a whole number")
        return raw
    if param.type == "bool":
        if not isinstance(raw, bool):
            raise TypeError(f"{where}: expected true or false")
        return raw
    if param.type == "date":
        if not isinstance(raw, date):
            raise TypeError(f"{where}: expected a TOML date such as 2021-03-15")
        return raw
    return raw


def _format(value: Any) -> str:
    return str(value).lower() if isinstance(value, bool) else str(value)


def run_case(
    rule_name: str, case: dict[str, Any], places: int | None = None, table: str = ""
) -> CaseResult:
    """Run one case. ``case`` holds the inputs plus ``expected`` or ``error``."""
    spec = RULES.get(rule_name)
    name = str(case.get("name", "?"))
    if spec is None:
        return CaseResult(
            table, rule_name, name, False, "a known rule", f"unknown rule {rule_name!r}"
        )
    known = {p.name for p in spec.inputs} | {"name", "expected", "error", "places", "note"}
    unknown = set(case) - known
    if unknown:
        return CaseResult(
            table, rule_name, name, False, "known inputs", f"unknown {sorted(unknown)}"
        )
    kwargs: dict[str, Any] = {}
    try:
        for p in spec.inputs:
            if p.name in case:
                kwargs[p.name] = _coerce(p, case[p.name], f"{name}.{p.name}")
            elif p.required:
                raise KeyError(f"missing input {p.name!r}")
        actual = spec.function(**kwargs)
    except Exception as exc:  # a case may expect an error
        if "error" in case and str(case["error"]) in str(exc):
            return CaseResult(table, rule_name, name, True, f"error ~ {case['error']}", str(exc))
        return CaseResult(
            table,
            rule_name,
            name,
            False,
            str(case.get("expected", case.get("error"))),
            f"error: {exc}",
        )
    if "error" in case:
        return CaseResult(
            table, rule_name, name, False, f"error ~ {case['error']}", _format(actual)
        )
    expected_raw = case.get("expected")
    case_places = case.get("places", places)
    if isinstance(actual, Decimal):
        expected = to_decimal(expected_raw, f"{name}.expected")
        if case_places is not None:
            q = Decimal(1).scaleb(-int(case_places))
            passed = actual.quantize(q) == expected.quantize(q)
            shown = str(actual.quantize(q))
        else:
            passed = actual == expected
            shown = str(actual)
        return CaseResult(table, rule_name, name, passed, str(expected), shown)
    passed = _format(actual) == _format(expected_raw)
    return CaseResult(table, rule_name, name, passed, _format(expected_raw), _format(actual))


def load_table(path: str | Path) -> tuple[str, int | None, list[dict[str, Any]]]:
    with Path(path).open("rb") as fh:
        data = tomllib.load(fh)
    return data["rule"], data.get("places"), list(data.get("case", []))


def check_table(path: str | Path) -> list[CaseResult]:
    rule, places, cases = load_table(path)
    return [run_case(rule, c, places, Path(path).stem) for c in cases]


def table_files(directory: str | Path) -> list[Path]:
    return sorted(Path(directory).rglob("*.toml"))


def table_cases(directory: str | Path) -> list[tuple[Path, int]]:
    """(file, case index) pairs, for ``pytest.mark.parametrize``."""
    return [(p, i) for p in table_files(directory) for i in range(len(load_table(p)[2]))]
