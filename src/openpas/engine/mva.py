"""Market Value Adjustment, version 1 (``mva_reference_rate@1``).

During the surrender charge period, money taken out above the free amount is
adjusted for the change in a reference interest rate since issue:

    factor = ((1 + i) / (1 + j + spread)) ** (months remaining / 12) - 1

* ``i``: reference rate on the issue date
* ``j``: reference rate on the transaction date
* ``spread``: product input
* months remaining: whole months left in the surrender charge period

Rates up since issue give a negative adjustment (less paid out); rates down give
a positive one. The reference rate, spread and on/off switch come from the
product file; this module only holds the rule.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from openpas.dates import add_months
from openpas.money import ONE, ZERO

MODULE = "mva_reference_rate@1"


def months_remaining(issue_date: date, surrender_years: int, on: date) -> int:
    """Whole months from ``on`` to the end of the surrender charge period.

    [Guess] Part months are dropped, so the adjustment is a little smaller than
    with exact days.
    """
    end = add_months(issue_date, 12 * surrender_years)
    if on >= end:
        return 0
    months = (end.year - on.year) * 12 + end.month - on.month
    if add_months(on, months) > end:
        months -= 1
    return max(months, 0)


def factor(issue_rate: Decimal, current_rate: Decimal, spread: Decimal, months: int) -> Decimal:
    if months <= 0:
        return ZERO
    years = Decimal(months) / 12
    result: Decimal = ((ONE + issue_rate) / (ONE + current_rate + spread)) ** years - ONE
    return result
