# Worked example: reference contract REF-001

`tests/reference/cases/ref-001-index-only.toml`. All numbers are made up.

* Issued 15 January 2019, single premium $100,000, 100% in the capped
  point-to-point strategy. No withdrawals.
* PIV at issue: 100,000 x 1.20 = **120,000.00**.
* Cap 6.00% for terms starting before 2023, then 5.50%. Floor 0%.

## Year 1: monthly rider charges

Each monthiversary the charge is AV x 0.007 / 12, rounded to cents.

| Month | Charge | AV after |
| --- | ---: | ---: |
| 1 | 58.33 | 99,941.67 |
| 2 | 58.30 | 99,883.37 |
| 3 | 58.27 | 99,825.10 |
| ... | ... | ... |
| 11 | 57.99 | 99,360.20 |
| 12 | 57.96 | 99,302.24 |

## Anniversary credits

| Anniversary | Index start → end | Index change | Credited rate | AV before credit | AV credit | AV after | PIV credit (2 x rate) | PIV after |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2020-01-15 | 1,000.00 → 1,120.00 | +12.00% | 6.00% (cap) | 99,302.24 | 5,958.13 | 105,260.37 | 14,400.00 | 134,400.00 |
| 2021-01-15 | 1,120.00 → 1,030.40 | −8.00% | 0.00% (floor) | 104,525.91 | 0.00 | 104,525.91 | 0.00 | 134,400.00 |
| 2022-01-15 | 1,030.40 → 1,071.62 | +4.0004% | 4.0004% | 103,796.58 | 4,152.27 | 107,948.85 | 10,753.04 | 145,153.04 |
| 2023-01-15 | 1,071.62 → 1,146.63 | +6.9997% | 6.00% (cap) | 107,195.63 | 6,431.74 | 113,627.37 | 17,418.36 | 162,571.40 |
| 2024-01-15 | 1,146.63 → 974.63 | −15.00% | 0.00% (5.5% cap) | 112,834.52 | 0.00 | 112,834.52 | 0.00 | 162,571.40 |

Checks for the first anniversary:

* AV credit: 99,302.24 x 0.06 = 5,958.13 (charges reduced the credited dollars).
* PIV credit: 120,000.00 x (0.06 x 2.0) = 14,400.00 (twice the rate, not
  twice the dollars).

These figures were recomputed with an independent spreadsheet-style script
and match the engine to the cent. The full ledger is in
`tests/reference/ledgers/ref-001-index-only.csv`.

The other reference contracts cover split allocations, withdrawals inside and
beyond the free amount, an allocation change, full surrender, single and joint
income, an excess withdrawal during income, the AV running out, deaths before
and after the 5-year wait, and a corrected (reversed) transaction.
