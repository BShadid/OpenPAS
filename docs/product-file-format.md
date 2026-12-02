# Product file format

A product version lives in its own folder:

```
products/<code in lower case>/<version>/
    product.toml   terms, schedules, strategies, rider, payout table, rounding
    rates.toml     declared renewal rates, effective-dated
```

A published version is never edited. Changing a term means a new version folder.
Declared rates are the exception: carriers add new rows to `rates.toml` as they
declare new caps and fixed rates, but never change existing rows.

The tables and keys below are also described as data in
`src/openpas/registry.py`, which tools (such as a configuration screen) read
instead of hard-coding the format. A test keeps it in step with the loader.

**Every decimal value is a string** (`"0.06"`, not `0.06`). The loader refuses
TOML floats because they cannot hold values like 0.1 exactly.

## product.toml

| Table | Key | Meaning |
| --- | --- | --- |
| `[product]` | `code`, `version`, `name` | Identity. Contracts pin `code` + `version` |
| | `made_up` | `true` for example products |
| `[issue]` | `min_issue_age`, `max_issue_age` | Age last birthday of every covered life at issue |
| | `min_premium`, `max_premium` | Single premium limits |
| `[surrender_charges]` | `by_contract_year` | Charge rate for contract years 1, 2, ...; zero afterwards |
| `[free_withdrawal]` | `percent_of_av` | Share of the AV at the start of each contract year that can be withdrawn without a charge, before income |
| `[[strategies]]` | `id`, `name` | One table per allocation option |
| | `method` | Crediting module, e.g. `annual_point_to_point_cap@1`, `fixed_declared@1` |
| | `term_years` | Term length (1 for now) |
| | `index` | Index name in the market data (index strategies) |
| | `floor` | Minimum credited rate (index strategies) |
| | `guaranteed_min_cap`, `guaranteed_min_rate` | Declared rates below these are refused |
| `[rider]` | `module` | Rider module, `piv_lifetime_income@1` |
| | `piv_bonus` | PIV = premium x (1 + bonus) |
| | `piv_credit_multiplier` | PIV rate = AV credited rate x this |
| | `charge_annual_rate` | Rider charge a year, taken monthly from the AV |
| | `min_election_age`, `max_election_age` | Income from the first birthday, before the second |
| | `death_piv_wait_years` | Years from issue before the PIV is available on death |
| | `income_frequencies` | Any of `biweekly`, `monthly`, `quarterly`, `semiannual`, `annual` |
| | `income_payments_reduce_piv` | `true`: each scheduled payment cuts the PIV in proportion |
| | `income_never_decreases` | `true`: anniversary recalculation never lowers income |
| | `max_charge_annual_rate` | Guaranteed maximum rider charge. Optional; without it the charge cannot change |
| `[[rider.payout_rates]]` | `min_age`, `max_age`, `single`, `joint` | Payout percentage bands. Must cover every election age with no gaps |
| `[mva]` (optional) | `enabled` | `true` turns the Market Value Adjustment on |
| | `module` | `mva_reference_rate@1` |
| | `reference_rate` | Market data series holding the reference interest rate |
| | `spread` | Added to the current rate in the formula |
| | `applies_to_income_excess` | Also adjust excess withdrawals during income |
| `[minimum_value]` (optional) | `percent_of_premium` | Starting minimum guaranteed surrender value as a share of premium |
| | `accumulation_rate` | Rate credited to the minimum value each anniversary |
| `[rounding]` | `money_places`, `mode` | Decimal places for money and a Python `decimal` rounding mode |

## rates.toml

```toml
[[rate]]
strategy = "PTP_CAP"
effective_from = 2023-01-01
parameters = { cap = "0.0550" }
```

Rider charge changes for policies in force (needs `max_charge_annual_rate` in
`[rider]`):

```toml
[[rider_charge]]
effective_from = 2030-01-01
annual_rate = "0.0085"
```

A contract year starting on or after `effective_from` uses the new rate.

A term uses the latest declaration whose `effective_from` is on or before the
term's start date. Index strategies take `cap`; the fixed account takes `rate`.

## Market data

`market-data/<SERIES>.csv` with columns `date,value`. Interest rate series use
the same format with the rate as a decimal (`0.0425`). A lookup uses the value
on the date, or the latest value up to 7 days before it (31 days for the
monthly made-up rate series).

The shipped `MADEUP500` index (`tools/make_madeup_index.py`) and
`MADEUP_TSY10` reference rate (`tools/make_madeup_rates.py`) are made up. Both
have one value on the 15th of each month, so example contracts are issued on
the 15th.

## Case files

Reference contracts and examples use a TOML case file: a `[contract]` table,
`[[transactions]]` (with `type` = `withdrawal`, `full_surrender`,
`elect_income`, `change_allocation`, `report_death` or `reversal`, plus
`effective_date` and optional `recorded_at`), and `[[expected]]` values. See
`tests/reference/cases/`.
