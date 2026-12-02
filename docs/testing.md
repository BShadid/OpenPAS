# Testing rules and products

OpenPAS gives you three ways to test, from the smallest piece to the whole
contract. Pick the smallest one that answers your question.

| Level | Use it for | Needs Python? |
| --- | --- | --- |
| Rule tables | One formula, many input rows (a cap, a charge, an MVA factor) | No |
| Step harness | One engine step on a contract in a chosen state (a year-7 withdrawal, one anniversary, an MVA quote) | A little |
| Builders + `evaluate` | A short history from issue (elect income, then withdraw) | A little |
| Reference contracts | Long, fully checked histories that guard every change | No (TOML) |

Everything is in `openpas.testing`. Installing OpenPAS also gives pytest the
fixtures `openpas_product`, `openpas_product_v1`, `openpas_market` and
`step_harness`.

## 1. Rule tables

A rule table is a TOML file. It names a rule and lists cases, each with its
inputs and the expected result:

```toml
rule = "mva.factor"
places = 6                      # compare to 6 decimal places (default: exact)

[[case]]
name = "rates up 1%, 5 years left"
issue_rate = "0.03"
current_rate = "0.04"
spread = "0"
months = 60
expected = "-0.047161"

[[case]]
name = "no rate at 49"          # a case can expect an error instead
error = "No payout percentage"
```

Write decimals as strings. Dates are TOML dates (`2021-03-15`).

Run them:

```bash
openpas rules tests/rules                 # every table in a folder
openpas rules tests/rules/mva.toml --failures-only
pytest tests/rules                        # the same cases under pytest
```

Available rules (`openpas.testing.rules.RULES` lists their inputs):

| Rule | Inputs |
| --- | --- |
| `crediting.point_to_point_cap` | `index_start`, `index_end`, `cap`, `floor` (default 0) |
| `crediting.fixed_declared` | `rate` |
| `rider.initial_piv` | `premium`, `piv_bonus` |
| `rider.monthly_charge` | `account_value`, `charge_annual_rate` |
| `rider.piv_credit` | `piv`, `av_credited_rate`, `multiplier` |
| `rider.proportional_reduction` | `piv`, `amount`, `account_value_before` |
| `rider.annual_income` | `piv`, `locked_rate` |
| `rider.grow_guaranteed_income` | `annual_income`, `credited_rate`, `multiplier` |
| `withdrawals.free_amount` | `account_value`, `percent_of_av` |
| `withdrawals.surrender_charge` | `amount`, `rate` |
| `mva.factor` | `issue_rate`, `current_rate`, `spread`, `months` |
| `mva.months_remaining` | `issue_date`, `surrender_years`, `on` |
| `product.payout_rate` | `age`, `joint`, `product_version` (default 2) |
| `product.surrender_charge_rate` | `contract_year`, `product_version` (default 2) |
| `dates.contract_year` | `issue_date`, `on` |
| `dates.age_last_birthday` | `birth_date`, `on` |

Money rules also take `money_places` (default 2). A new rule is one entry in
`RULES` in `src/openpas/testing/rules.py`.

## 2. Step harness

`StepHarness` puts a contract straight into a state and runs one engine step,
without issuing it and replaying its history. Each step returns the ledger
entries it posted.

```python
from openpas.testing import StepHarness, assert_money, kinds


def test_withdrawal_in_year_four():
    h = StepHarness().given(segments={"FIXED": "80000"}, piv="110000", contract_year=4)
    posted = h.withdraw("2023-06-15", "5000")
    assert kinds(posted) == ["WITHDRAWAL", "PIV_REDUCTION"]
    assert_money(h.piv, "103125.00")
```

`given(...)` takes:

| Argument | Meaning | Default |
| --- | --- | --- |
| `segments` | Value in each strategy, e.g. `{"PTP_CAP": "60000", "FIXED": "40000"}` | required |
| `piv` | Protected Income Value | 0 |
| `status` | `active`, `income`, `guaranteed_income` ... | `active` |
| `contract_year` | Current contract year | 1 |
| `allocation` | Allocation shares | each segment's share of the AV |
| `free_remaining` | Free withdrawal amount left this year | 10% of the AV when active |
| `declared` | Rates for the current term, e.g. `{"PTP_CAP": {"cap": "0.07"}}` | the product's declared rates |
| `income` | `IncomeSpec(locked_rate, annual_amount, frequency, next_payment, ...)` | none |
| `living` | Ids of living covered lives | all |
| `mva_issue_rate` | Reference rate at issue | market rate on the issue date |
| `minimum_value` | Minimum guaranteed surrender value | none |

Steps: `charge_rider(on)`, `anniversary(on=None)`, `pay_income(on=None)`,
`withdraw(on, amount)`, `surrender(on)`, `elect_income(on, frequency)`,
`apply(transaction)`. To read without changing anything: `quote(on, amount=None)`
prices a withdrawal or full surrender (charge, MVA, minimum value top-up, net),
and `values(on)` returns the contract values. `h.av`, `h.piv`, `h.state`,
`h.segment(id)` and `h.postings(kind)` read the state.

Use `StepHarness().issued()` to start from a freshly issued contract instead.

## 3. Builders

Builders have defaults for everything, so a test states only what matters:

```python
from datetime import date
from openpas import evaluate
from openpas.testing import (
    contract,
    elect_income,
    withdrawal,
    market,
    annual_index,
    product,
    with_rates,
)

p = with_rates(product(2), PTP_CAP="0.08")  # change declared caps
idx = annual_index("2020-01-15", ["0.12", "-0.05"])  # +12% then -5%
c = contract(premium="50000", allocation={"PTP_CAP": "1"})
result = evaluate(c, [elect_income("2021-01-15")], p, market(idx, rate="0.03"), date(2022, 1, 15))
```

| Builder | What it makes |
| --- | --- |
| `contract(...)` | A contract on the example product (`premium`, `issue_date`, `birth_dates`, `allocation`, `product_version`) |
| `withdrawal`, `surrender`, `elect_income`, `change_allocation`, `death`, `reversal` | Transactions; ids and recorded times are filled in |
| `product(version, **fields)` | The example product with top-level fields replaced (e.g. `mva=None`) |
| `with_rider(p, **terms)` | Replace rider terms (e.g. `piv_bonus=Decimal("0.10")`) |
| `with_rates(p, STRATEGY="value")` | Replace every declared cap or rate for a strategy |
| `annual_index(start, changes)` | An index moving by the given change each contract year |
| `series(name, {date: value})`, `constant_series(name, value)` | Any market series |
| `market(*series, rate="0.03")` | Market data; fills a constant index and reference rate if missing |

Assertions: `assert_money(actual, "123.45")` compares to the cent,
`assert_rate(actual, "0.04", places=6)` compares rates,
`assert_postings(entries, [("WITHDRAWAL", "5000.00"), ...])` checks kinds and
amounts in order.

## 4. Reference contracts

Long histories with expected values live in `tests/reference/cases/` and are
described in [engine.md](engine.md) and [worked-examples.md](worked-examples.md).
They compare every ledger posting, so they catch any change in behaviour.
