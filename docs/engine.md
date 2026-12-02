# How the engine works

This page describes the first slice of the OpenPAS calculation engine: what it
takes in, what it gives back, the order it processes things in, and every rule
of the example product. Rules marked **[Guess]** are our assumptions where the
spec is silent; please challenge them.

## Inputs and outputs

```python
evaluate(contract, transactions, product, market, as_of, known_at=None) -> Result
```

| Input | What it is |
| --- | --- |
| `contract` | Issue data: product code and version, issue date, premium, initial allocation, one or two covered lives |
| `transactions` | Everything that has happened since issue, append-only. Each has an `effective_date` and a `recorded_at` time |
| `product` | The pinned `ProductVersion`, loaded from `products/<code>/<version>/` |
| `market` | Index values (`MarketData`) |
| `as_of` | The business date to value the contract on |
| `known_at` | Optional. Ignore transactions recorded after this moment, to reproduce an earlier answer |

`Result.values` holds the contract's values on `as_of`; `Result.ledger` holds
every posting the history produced, in order. The engine does no I/O and keeps
nothing between calls: storing transactions and ledgers is a later slice.

Each call replays the contract from issue. A 25-year contract with monthly
income takes about 10 ms on one core. Nightly batch will start from stored
snapshots rather than replaying from issue.

## Transactions

| Type | Effect |
| --- | --- |
| `Withdrawal(amount)` | Gross partial withdrawal; any surrender charge comes out of it. An amount at or above the AV is a full surrender |
| `FullSurrender` | Pays the AV less any surrender charge and closes the contract |
| `ElectIncome(frequency)` | Starts lifetime income |
| `ChangeAllocation(allocation)` | New split between strategies, applied at the next anniversary |
| `ReportDeath(life_id)` | A covered life died on the effective date |
| `Reversal(reverses)` | Cancels an earlier transaction as if it never happened |

## Order of processing on one date

1. **Monthiversary.** Rider charge.
2. **Anniversary** (every 12th monthiversary). Term-end credits for the AV and
   the PIV; new terms at the rates declared for that date; any pending
   allocation change; the new contract year's free withdrawal amount; the income
   amount is recalculated.
3. **Scheduled income payment** due that day.
4. **Customer transactions** effective that day, in the order they were
   recorded.

**[Guess]** This order is ours. It lives in one place
(`ContractRun.replay` in `engine/processor.py`) so it is easy to find and change.

## Contract statuses

| Status | Meaning |
| --- | --- |
| `active` | Accumulating, no income yet |
| `income` | Income elected, AV still above zero |
| `guaranteed_income` | AV is zero; the rider's lifetime guarantee pays |
| `surrendered` | Fully surrendered |
| `death_claim` | Death claim opened; values frozen at the date of death |
| `terminated` | Guaranteed income ended at the last covered death |

## Product rules

Confirmed rules come from the product spec agreed on 2 December 2026.

### Issue

* AV = single premium, split by the chosen allocation. Confirmed.
* PIV = premium x (1 + 20% bonus). Confirmed.
* Issue ages 40 to 85 and premium $10,000 to $2,000,000. Made up.

### Crediting (each anniversary)

* **Index strategy:** annual point-to-point, capped, 0% floor:
  `rate = min(cap, max(0, index at term end / index at term start - 1))`.
  The cap is the one declared for the term's start date. Confirmed method.
* **Fixed account:** the declared rate for the term, credited at term end.
  **[Guess]** Real fixed accounts often credit daily; the spec credits on the
  same dates as the index.
* The credit applies to each segment's value at term end, after that year's
  rider charges and withdrawals, so charges reduce the credited dollars.
  Confirmed.
* **[Guess]** Withdrawals during a term reduce the segment and no partial credit
  is given for the withdrawn money.
* **PIV credit** = PIV x (AV credited rate x 2.0). With two strategies, the AV
  credited rate is the value-weighted average of their rates. Confirmed rule;
  **[Guess]** weighting.

### Rider charge

* AV x 0.7% / 12 on each monthiversary, from the AV only, pro rata across
  strategies. Continues during income. Confirmed.

### Rider charge changes on policies in force

* A product may declare new rider charges in `rates.toml` as `[[rider_charge]]`
  rows (`effective_from`, `annual_rate`), up to the guaranteed
  `max_charge_annual_rate` in `product.toml`. Without a maximum the charge can
  never change. Confirmed 2 December 2026.
* A new charge applies to each policy from its first contract anniversary on or
  after `effective_from`, and to policies issued on or after it. The monthly
  charges in that contract year use it, and nothing dated earlier changes. The
  ledger shows `RIDER_CHARGE_RATE_CHANGED` on the anniversary it takes effect.
  Confirmed timing.
* Version 2 of the example product has a made-up maximum of 1.5%. Version 1 has
  no maximum, so its charge is fixed.

### Withdrawals before income

* AV falls dollar for dollar. PIV falls by PIV x withdrawal / AV just before
  (free withdrawals included). Confirmed.
* Free amount: 10% of the AV at the start of each contract year, not
  cumulative. Surrender charge applies to the part above the free amount.
  **[Guess / made up]**
* Surrender charges 10%, 9%, ... 1% over 10 contract years. Made up. Version 2
  adds a Market Value Adjustment (below).

### Market Value Adjustment (product version 2)

Added 2 December 2026 at the owner's request. Version 1 has no MVA, and
contracts issued on version 1 keep their terms.

* Applies to money taken out above the free amount during the surrender charge
  period: partial withdrawals, full surrenders, and excess withdrawals during
  income. Not applied to scheduled income payments, death benefits or anything
  after the surrender period.
* `factor = ((1 + i) / (1 + j + spread)) ** (months remaining / 12) - 1`,
  where `i` is the reference rate on the issue date and `j` the rate on the
  transaction date. MVA = amount above the free amount x factor. Rates up since
  issue make it negative; rates down make it positive. A common industry form.
* The reference rate is the made-up `MADEUP_TSY10` series (standing in for a
  published index such as the 10-year Treasury yield). Spread 0.25%. Made up;
  the owner accepted these defaults on 2 December 2026.
* **[Guess]** Months remaining counts whole months only. The MVA applies to
  excess withdrawals during income too (`applies_to_income_excess`).
* There is no cap on a positive MVA. Confirmed 2 December 2026.
* **[Guess]** On a partial withdrawal the charge plus a negative MVA can take at
  most the whole withdrawal.

### Minimum guaranteed surrender value (product version 2)

* A full surrender never pays less than the minimum value; any shortfall is
  posted as `MINIMUM_VALUE_TOP_UP`.
* Minimum value = 87.5% of premium, credited at 1% each anniversary, and
  reduced dollar for dollar by every withdrawal and income payment. Accepted
  as the default on 2 December 2026; real terms depend on state nonforfeiture
  law and need actuarial input.

### Income

* Elect on or after the 50th birthday and before the 90th, using the youngest
  living covered life. Confirmed.
* Payout percentage from the product's table, locked at election. Joint rate if
  two covered lives are living. Confirmed rule; made-up table.
* Annual income = locked % x PIV. Payment = annual income / payments per year,
  rounded to cents. First payment on the election date. **[Guess]** timing.
* Each payment cuts the AV dollar for dollar and the PIV by PIV x payment / AV
  (`income_payments_reduce_piv = true`). Confirmed.
* On each anniversary the income is recalculated as locked % x PIV, but never
  below the previous amount (`income_never_decreases = true`). Confirmed
  2 December 2026.
* Any withdrawal during income is excess. No free amount; the surrender charge
  applies to the whole excess. PIV falls by PIV x excess / AV, and income is
  reset to locked % x reduced PIV (this can lower it). An excess at or above the
  AV is a full surrender and ends the guarantee. Confirmed default.

### When the AV reaches zero

* The contract has no cash value; the PIV is set to zero; payments continue for
  life under the guarantee (`guaranteed_income`). Confirmed.
* On each anniversary the payment grows by (notional credited rate x 2.0),
  using the allocation's declared rates and the 0% floor. The owner can still
  change the allocation. Confirmed.
* Rider charges stop (there is no AV to charge). **[Guess]**

### Death

* Joint income continues while one covered life lives. Confirmed.
* **[Guess]** Before income, the death of the second covered life (not the
  annuitant) leaves the contract in force on the annuitant alone.
* Otherwise a death claim opens. If death is on or after the 5th anniversary,
  the PIV is available to annuitize; before that, the AV. Confirmed.
* **[Guess]** The AV is also available as a lump sum. Values freeze at the date
  of death until the claim is processed.
* Death in `guaranteed_income` with no surviving covered life ends the payments.
* Payout pricing (10-year certain, life, 10-year certain plus life;
  SOA 2012 IAR with Scale G2) is **not built yet**.

### Rounding

* Money is rounded to cents, half up, at every posting. Rates are kept at full
  precision (28 significant digits). **[Guess]** rounding mode.

## Versioned rule modules

Strategies name a crediting method such as `annual_point_to_point_cap@1`, and
the rider names `piv_lifetime_income@1`. When a rule changes, the new code gets
a new version and products opt in through a new product version, so contracts
already issued keep the rule they were sold with.
