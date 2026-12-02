# OpenPAS

OpenPAS is a free, open-source policy administration system for life insurance
and annuities, licensed under Apache-2.0. It starts with Fixed Indexed Annuities
(FIAs), products that stay in force for decades and that no open-source system
handles today.

> **Status: pre-alpha.** This first slice is a pure calculation engine for one
> example product. There is no API, database or user interface yet. All rates,
> charges and index values in this repository are **made up** for testing. They
> are not a real product's terms and must not be used to price or administer real
> business.

## What is here

| Path | What it is |
| --- | --- |
| `src/openpas/engine/` | The calculation engine: crediting, rider charges, withdrawals, income, death |
| `src/openpas/product/` | Product version model and the TOML loader |
| `src/openpas/gui/` | Product configuration GUI: edit a draft, validate it against the reference contracts, publish a new version ([docs](docs/product-configuration-gui.md)) |
| `products/opas-fia-piv/1/` | The example product: single-premium FIA with a Protected Income Value rider |
| `products/opas-fia-piv/2/` | Version 2 of it, adding a Market Value Adjustment and a minimum surrender value |
| `market-data/` | A made-up index standing in for the S&P 500 (real data needs a licence) and a made-up reference interest rate |
| `tests/reference/cases/` | Reference contracts with expected values, run on every change |
| `src/openpas/testing/` | Testing toolkit: rule tables, a step harness and builders |
| `src/openpas/registry.py` | Every rule module and product-file input, described as data |
| `docs/` | How the engine works, the product file format, testing and worked examples |

## The example product

* Single premium, allocated between an annual point-to-point capped index
  strategy (0% floor) and a fixed account.
* A lifetime income rider with a **Protected Income Value (PIV)**: the PIV
  starts at the premium plus a 20% bonus, and on each anniversary it is credited
  at twice the rate the Account Value (AV) earned.
* A rider charge of 0.7% a year, taken monthly from the AV only.
* Income can start from the 50th birthday until before the 90th, single or joint
  life, at a payout percentage locked at election. Payments continue for life,
  even after the AV runs out.
* Version 2 adds a Market Value Adjustment on money taken out above the free
  amount during the surrender period, with a minimum guaranteed surrender value.
* On death, beneficiaries can annuitize the PIV if death is at least 5 years
  after issue; before that, the AV.

The full rules, with which values are confirmed and which are made up, are in
[docs/engine.md](docs/engine.md).

## Design rules

1. **Inputs are data, rules are code.** Rates, schedules, payout tables and
   index values come from versioned product files or a data feed. The rules that
   use them live in small, versioned, tested Python modules.
2. **The engine is pure.** Contract history, product version, market data and a
   date go in; ledger entries and values come out. No files, network or
   database inside the engine, so every answer can be reproduced.
3. **History is append-only and bitemporal.** Every transaction has an effective
   date and a recorded time. Corrections are reversals, never edits, so you can
   ask "what were the values as we knew them on 3 March?"
4. **Contracts are pinned to a product version.** Changing a product means a new
   version; contracts already issued keep theirs.
5. **Money is `Decimal`,** rounded to cents at every posting. Floats are refused
   in product and contract files.
6. **Reference contracts guard every change.** Each case in
   `tests/reference/cases/` lists expected values; CI fails if any value moves.

## Quick start

Requires Python 3.11 or later.

```bash
python -m pip install -e ".[dev]"
pytest                                    # unit tests and reference contracts
openpas run tests/reference/cases/ref-001-index-only.toml --as-of 2025-01-15
```

`openpas run` prints the contract's ledger and values on the chosen date.
`openpas rules tests/rules` checks the rule tables. To test one rule or one
step without a whole policy, see [docs/testing.md](docs/testing.md).

To change a product with forms instead of editing TOML by hand, start the
product configuration GUI with `openpas-gui` (see
[docs/product-configuration-gui.md](docs/product-configuration-gui.md)).

Using the engine from Python:

```python
from datetime import date
from openpas import evaluate
from openpas.casefile import load_case
from openpas.cli import default_market
from openpas.product import load_product

case = load_case("tests/reference/cases/ref-001-index-only.toml")
product = load_product("products/opas-fia-piv/1")
result = evaluate(case.contract, case.transactions, product, default_market(), date(2025, 1, 15))
print(result.values.account_value, result.values.protected_income_value)
```

## Not yet built

APIs, events, storage, batch scheduling, death claim payout pricing (SOA 2012
IAR with Scale G2), required minimum distributions and tax reporting, and
integrations for carriers working in VBA or COBOL. These come in later slices.

## Contributing

Run `ruff check .`, `ruff format --check .`, `mypy` and `pytest` before opening
a pull request. A change that moves a reference value must explain why in the
pull request and update the case file in the same commit.

## Licence

Apache-2.0. See [LICENSE](LICENSE).
