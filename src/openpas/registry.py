"""What the engine can be configured with, described as data.

Two things live here:

* ``MODULES``: every versioned rule module (crediting methods, the income
  rider, the Market Value Adjustment), with the product-file inputs it reads
  and, for crediting methods, the declared-rate parameters it expects in
  ``rates.toml``.
* ``PRODUCT_SECTIONS``: the other tables of ``product.toml`` (issue limits,
  surrender charges, free withdrawals, minimum value, rounding).

Tools such as a product configuration screen, validators and documentation
generators read this instead of hard-coding the file format. A test keeps it
in step with the loader (tests/unit/test_registry.py).

Adding a module: register its function where the engine looks it up (for
example ``CREDITING_METHODS``), then add a ``ModuleSpec`` here.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal

from openpas.engine import crediting, mva, rider
from openpas.money import ONE, ZERO
from openpas.product.model import FREQUENCIES_PER_YEAR

ParamType = Literal["decimal", "int", "bool", "string", "date", "list[decimal]", "list[string]"]
Unit = Literal["rate", "money", "years", "age", "count", "none"]
Kind = Literal["crediting", "rider", "mva"]


@dataclass(frozen=True)
class Parameter:
    """One input in a product file."""

    name: str
    type: ParamType
    description: str
    unit: Unit = "none"
    required: bool = True
    default: Any = None
    minimum: Decimal | None = None
    maximum: Decimal | None = None
    choices: tuple[str, ...] | None = None


@dataclass(frozen=True)
class ModuleSpec:
    """A versioned rule module, as a product file refers to it (``name@version``)."""

    name: str
    kind: Kind
    title: str
    description: str
    product_table: str  # where its inputs live in product.toml
    product_inputs: tuple[Parameter, ...] = ()
    declared_rate_parameters: tuple[Parameter, ...] = ()  # rates.toml `parameters`
    implementation: Callable[..., Any] | None = field(default=None, compare=False)

    @property
    def version(self) -> int:
        return int(self.name.rsplit("@", 1)[1])


@dataclass(frozen=True)
class Section:
    """A product.toml table that is not tied to one module."""

    table: str
    title: str
    description: str
    parameters: tuple[Parameter, ...]
    optional: bool = False


_STRATEGY_COMMON = (
    Parameter("id", "string", "Strategy id used in allocations and rates.toml"),
    Parameter("name", "string", "Display name"),
    Parameter("method", "string", "Crediting module name and version"),
    Parameter("term_years", "int", "Crediting term length in years", "years", default=1),
)

MODULES: dict[str, ModuleSpec] = {
    spec.name: spec
    for spec in (
        ModuleSpec(
            name="annual_point_to_point_cap@1",
            kind="crediting",
            title="Annual point-to-point, capped",
            description=(
                "Credited rate = min(cap, max(floor, index at term end / index at term "
                "start - 1)), applied to the segment's value at term end."
            ),
            product_table="strategies",
            product_inputs=(
                *_STRATEGY_COMMON,
                Parameter("index", "string", "Market data series name for the index"),
                Parameter("floor", "decimal", "Minimum credited rate", "rate", default="0"),
                Parameter(
                    "guaranteed_min_cap",
                    "decimal",
                    "Declared caps below this are refused",
                    "rate",
                    required=False,
                    minimum=ZERO,
                    maximum=ONE,
                ),
            ),
            declared_rate_parameters=(
                Parameter(
                    "cap",
                    "decimal",
                    "Maximum credited rate for the term",
                    "rate",
                    minimum=ZERO,
                    maximum=ONE,
                ),
            ),
            implementation=crediting.annual_point_to_point_cap_v1,
        ),
        ModuleSpec(
            name="fixed_declared@1",
            kind="crediting",
            title="Fixed account, declared rate",
            description="Credits the rate declared for the term, at term end.",
            product_table="strategies",
            product_inputs=(
                *_STRATEGY_COMMON,
                Parameter(
                    "guaranteed_min_rate",
                    "decimal",
                    "Declared rates below this are refused",
                    "rate",
                    required=False,
                    minimum=ZERO,
                    maximum=ONE,
                ),
            ),
            declared_rate_parameters=(
                Parameter(
                    "rate",
                    "decimal",
                    "Annual rate credited for the term",
                    "rate",
                    minimum=ZERO,
                    maximum=ONE,
                ),
            ),
            implementation=crediting.fixed_declared_v1,
        ),
        ModuleSpec(
            name=rider.MODULE,
            kind="rider",
            title="Protected Income Value lifetime income rider",
            description=(
                "PIV starts at premium x (1 + bonus) and is credited at the AV's rate x "
                "multiplier. Lifetime income = locked payout % x PIV, paid for life even "
                "after the AV reaches zero."
            ),
            product_table="rider",
            product_inputs=(
                Parameter("module", "string", "Rider module name and version"),
                Parameter(
                    "piv_bonus", "decimal", "PIV bonus at issue", "rate", minimum=ZERO, maximum=ONE
                ),
                Parameter("piv_credit_multiplier", "decimal", "PIV rate = AV rate x this", "count"),
                Parameter(
                    "charge_annual_rate", "decimal", "Rider charge a year, taken monthly", "rate"
                ),
                Parameter("min_election_age", "int", "Income from this birthday", "age"),
                Parameter(
                    "max_election_age", "int", "Income must start before this birthday", "age"
                ),
                Parameter(
                    "death_piv_wait_years",
                    "int",
                    "Years before the PIV is available on death",
                    "years",
                ),
                Parameter(
                    "income_frequencies",
                    "list[string]",
                    "Payment frequencies offered",
                    choices=tuple(FREQUENCIES_PER_YEAR),
                ),
                Parameter(
                    "income_payments_reduce_piv",
                    "bool",
                    "Each scheduled payment cuts the PIV by PIV x payment / AV",
                    default=True,
                    required=False,
                ),
                Parameter(
                    "income_never_decreases",
                    "bool",
                    "Anniversary recalculation never lowers income",
                    default=False,
                    required=False,
                ),
                Parameter(
                    "max_charge_annual_rate",
                    "decimal",
                    "Guaranteed maximum rider charge a year. Without it the charge can "
                    "never change; with it, rates.toml [[rider_charge]] rows may raise "
                    "or lower the charge up to this maximum",
                    "rate",
                    required=False,
                    minimum=ZERO,
                    maximum=ONE,
                ),
            ),
            implementation=None,
        ),
        ModuleSpec(
            name=mva.MODULE,
            kind="mva",
            title="Market Value Adjustment on a reference rate",
            description=(
                "During the surrender period, money above the free amount is adjusted by "
                "((1 + i) / (1 + j + spread)) ** (months remaining / 12) - 1."
            ),
            product_table="mva",
            product_inputs=(
                Parameter("enabled", "bool", "Turn the MVA on", default=False),
                Parameter("module", "string", "MVA module name and version"),
                Parameter("reference_rate", "string", "Market data series for the reference rate"),
                Parameter("spread", "decimal", "Added to the current rate", "rate"),
                Parameter(
                    "applies_to_income_excess",
                    "bool",
                    "Also adjust excess withdrawals during income",
                    default=True,
                    required=False,
                ),
            ),
            implementation=mva.factor,
        ),
    )
}

# Repeated table inside [rider]: payout percentage bands.
PAYOUT_BAND = (
    Parameter("min_age", "int", "First age in the band", "age"),
    Parameter("max_age", "int", "Last age in the band (inclusive)", "age"),
    Parameter(
        "single", "decimal", "Single-life payout percentage", "rate", minimum=ZERO, maximum=ONE
    ),
    Parameter(
        "joint", "decimal", "Joint-life payout percentage", "rate", minimum=ZERO, maximum=ONE
    ),
)

PRODUCT_SECTIONS: tuple[Section, ...] = (
    Section(
        "product",
        "Product",
        "Identity. Contracts pin code + version.",
        (
            Parameter("code", "string", "Product code"),
            Parameter("version", "int", "Product version", "count"),
            Parameter("name", "string", "Display name"),
            Parameter("made_up", "bool", "Example product with made-up values", required=False),
            Parameter("states", "string", "Where it is sold", required=False),
        ),
    ),
    Section(
        "issue",
        "Issue limits",
        "Who and what can be issued.",
        (
            Parameter("min_issue_age", "int", "Youngest age at issue", "age"),
            Parameter("max_issue_age", "int", "Oldest age at issue", "age"),
            Parameter("min_premium", "decimal", "Smallest single premium", "money"),
            Parameter("max_premium", "decimal", "Largest single premium", "money"),
        ),
    ),
    Section(
        "surrender_charges",
        "Surrender charges",
        "Charge rate by contract year; none after the last.",
        (Parameter("by_contract_year", "list[decimal]", "Rate for years 1, 2, ...", "rate"),),
    ),
    Section(
        "free_withdrawal",
        "Free withdrawals",
        "Penalty-free amount before income.",
        (
            Parameter(
                "percent_of_av",
                "decimal",
                "Share of the AV at the start of each contract year",
                "rate",
                minimum=ZERO,
                maximum=ONE,
            ),
        ),
    ),
    Section(
        "minimum_value",
        "Minimum guaranteed surrender value",
        "A full surrender never pays less than this.",
        (
            Parameter(
                "percent_of_premium",
                "decimal",
                "Starting share of premium",
                "rate",
                minimum=ZERO,
                maximum=ONE,
            ),
            Parameter("accumulation_rate", "decimal", "Credited each anniversary", "rate"),
        ),
        optional=True,
    ),
    Section(
        "rounding",
        "Rounding",
        "How money is rounded at each posting.",
        (
            Parameter("money_places", "int", "Decimal places", "count", default=2),
            Parameter(
                "mode",
                "string",
                "Python decimal rounding mode",
                default="ROUND_HALF_UP",
                choices=("ROUND_HALF_UP", "ROUND_HALF_EVEN", "ROUND_DOWN", "ROUND_UP"),
            ),
        ),
        optional=True,
    ),
)


# Repeated tables in rates.toml. Rows are only ever appended; each takes effect
# for terms or contract years starting on or after its effective date.
RATES_SECTIONS: tuple[Section, ...] = (
    Section(
        "rate",
        "Declared crediting rates",
        "A new cap or fixed rate for crediting terms starting on or after effective_from. "
        "The keys under `parameters` are the strategy module's declared_rate_parameters.",
        (
            Parameter("strategy", "string", "Strategy id from product.toml"),
            Parameter("effective_from", "date", "First term start date it applies to"),
            Parameter(
                "parameters", "string", "Inline table of the module's declared-rate parameters"
            ),
        ),
    ),
    Section(
        "rider_charge",
        "Rider charge changes",
        "A new annual rider charge for policies already in force and for new ones. It "
        "applies from each contract's first anniversary on or after effective_from, and "
        "to contracts issued on or after it. Needs [rider] max_charge_annual_rate; rows "
        "above that maximum are refused.",
        (
            Parameter("effective_from", "date", "Contract years starting on or after this date"),
            Parameter(
                "annual_rate",
                "decimal",
                "Rider charge a year, taken monthly",
                "rate",
                minimum=ZERO,
                maximum=ONE,
            ),
        ),
        optional=True,
    ),
)


def modules(kind: Kind | None = None) -> list[ModuleSpec]:
    return [m for m in MODULES.values() if kind is None or m.kind == kind]


def module(name: str) -> ModuleSpec:
    try:
        return MODULES[name]
    except KeyError:
        raise LookupError(f"Unknown module {name!r}; known: {sorted(MODULES)}") from None
