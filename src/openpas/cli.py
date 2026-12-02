"""Command line: ``openpas run CASE.toml --as-of YYYY-MM-DD``.

Prints the contract's values and its ledger. Handy for checking a worked
example by hand.
"""

from __future__ import annotations

import argparse
from datetime import date, datetime
from pathlib import Path

from openpas.casefile import load_case
from openpas.engine.processor import evaluate
from openpas.market import IndexSeries, MarketData
from openpas.product.loader import load_product

REPO_ROOT = Path(__file__).resolve().parents[2]


def default_market(root: Path = REPO_ROOT) -> MarketData:
    data = root / "market-data"
    return MarketData(
        {
            "MADEUP500": IndexSeries.from_csv("MADEUP500", data / "MADEUP500.csv"),
            # Monthly made-up rates: allow a month's lookback so any date has a rate.
            "MADEUP_TSY10": IndexSeries.from_csv(
                "MADEUP_TSY10", data / "MADEUP_TSY10.csv", max_lookback_days=31
            ),
        }
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="openpas")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="evaluate a case file")
    run.add_argument("case", type=Path)
    run.add_argument("--as-of", type=date.fromisoformat, required=True)
    run.add_argument("--known-at", type=datetime.fromisoformat, default=None)
    run.add_argument("--products", type=Path, default=REPO_ROOT / "products")
    run.add_argument("--market-data", type=Path, default=REPO_ROOT)
    run.add_argument("--no-ledger", action="store_true")
    args = parser.parse_args(argv)

    case = load_case(args.case)
    c = case.contract
    product = load_product(args.products / c.product_code.lower() / str(c.product_version))
    result = evaluate(
        c, case.transactions, product, default_market(args.market_data), args.as_of, args.known_at
    )
    if not args.no_ledger:
        print(f"{'date':<10}  {'kind':<26} {'amount':>12} {'AV':>12} {'PIV':>12}  note")
        for e in result.ledger:
            print(
                f"{e.date}  {e.kind:<26} {e.amount:>12} {e.account_value:>12} "
                f"{e.protected_income_value:>12}  {e.note}"
            )
        print()
    v = result.values
    for name in (
        "as_of",
        "status",
        "contract_year",
        "account_value",
        "segments",
        "protected_income_value",
        "surrender_charge_rate",
        "market_value_adjustment",
        "minimum_guaranteed_value",
        "surrender_value",
        "free_withdrawal_remaining",
        "locked_payout_rate",
        "annual_income",
        "income_payment",
        "next_income_date",
        "death_claim",
    ):
        print(f"{name:<26} {getattr(v, name)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
