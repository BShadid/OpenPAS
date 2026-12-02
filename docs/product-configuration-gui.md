# Product configuration GUI

A small web app for the carrier's technical team to change what the engine
runs: product inputs (rates, schedules, payout bands, MVA and rider settings)
and the choice of logic modules. It never edits a published version. Every
change goes through a draft, is checked against the reference contracts, and is
published as a new, locked version.

```bash
python -m pip install -e ".[gui]"
openpas-gui                       # http://127.0.0.1:8000/
openpas-gui --root /srv/openpas --port 8080
```

`--root` is a folder holding `products/`, `market-data/` and
`tests/reference/` (the default is this repository). Drafts are kept in
`<root>/.openpas/drafts/` unless `--drafts` says otherwise.

## Two kinds of change

Configuration changes are, by default, one of two kinds (owner rule,
2026-12-02):

| Kind | What it covers | How it works |
| --- | --- | --- |
| **Go-forward** | Declared renewal rates (caps and fixed-account rates) and the rider charge | *Change rates going forward* adds new rows to the versions already in force, effective from a future date. A crediting term uses the rate in effect when it starts. A rider charge change applies from each policy's first contract anniversary on or after the effective date (owner decision 2026-12-02), never above the version's `max_charge_annual_rate`; a version without a maximum keeps its charge. |
| **New business only** | Everything else | A draft published as a new version (below). Only new issues get it; policies already issued keep their version. |

A go-forward change is checked before it is applied. Every effective date
must be after today, and the rates must load and respect the guaranteed
minimums. Every test policy on each affected version is run with and without the
new rates, and the change is refused if any result dated before the effective
date moves. Applying the change appends the rows to `rates.toml` (existing rows
are never edited), records it in `products/<code>/<version>/changes/<id>.toml`
and `.md`, and updates the expected values and stored ledgers of test policies
whose later results move, with a comment saying why. By default it applies to
every version in force it can apply to.

## The new-business-only flow

1. **Start a draft** from any published version. The draft is a copy of that
   version's `product.toml` and `rates.toml`, aimed at the next version number.
2. **Edit** it section by section with forms, or edit the TOML directly. Each
   save is checked: a value that isn't a number or a choice that isn't
   registered is refused, and the draft page shows whether the files still load
   and any problems the extra checks find (an unregistered module, an index
   with no market data, a strategy with no declared rates, a rate that looks
   like a percentage typed as a whole number).
3. **Check your changes** (validate). Every reference contract ("test policy") pinned to the base version runs twice,
   on the base version and on the draft, at each date in its case file and over
   its whole ledger. The report lists the settings you changed by their form
   names (version N-1 vs your draft), shows how many test policies get
   different results, and for each one lists every result that moves, with
   amounts formatted and the change in dollars and percent. The exact TOML
   diff and the differing transaction history entries are one click away.
4. **Publish.** Needs a fresh validation with nothing blocking, your name and a
   change note. It writes `products/<code>/<N>/` with `product.toml`,
   `rates.toml`, `release.toml` (who, when, why, based on which version) and
   `validation-report.md`. By default it also copies the base version's
   reference contracts as new contracts pinned to version N, with the
   validated values as their expected values, so CI guards the new version.
   Nothing is committed to git: commit the new files through your usual review.

## What it can change, and what it can't

| Section | File | Notes |
| --- | --- | --- |
| Product, issue limits | product.toml | Code and version are fixed |
| Surrender charges, free withdrawals | product.toml | One row per contract year |
| Allocation strategies | product.toml | Picks a registered crediting method per strategy |
| Declared rates | rates.toml | Parameter columns come from the crediting methods |
| Income rider, payout percentages | product.toml | Picks the rider module |
| Market Value Adjustment | product.toml | Optional; picks the MVA module and reference rate series |
| Minimum guaranteed surrender value | product.toml | Optional |
| Rounding | product.toml | |

**Logic is chosen, not written, in the GUI** (decided 2026-12-02). The *Logic
modules* page lists every registered module with its description, the products
that use it and its source code (read only). To change a rule, add a new
module version in Python with tests; it then appears as a choice. Products
pinned to the old version keep it.

The forms are generated from `src/openpas/gui/schema.py`, so a new product
file input usually needs one `Field` there.

## Guesses to confirm

* **No login yet.** The app listens on this machine only and refuses form
  posts from other sites. The publisher's name is typed in. A shared server
  needs single sign-on and probably a maker-checker step (one person
  publishes, another approves).
* **Copied reference contracts** hold values the engine produced. They freeze
  the reviewed results; they don't independently prove them.
* The warning limits in `src/openpas/gui/checks.py` (for example a surrender
  charge above 20%) are our own sanity limits, not regulatory ones.
