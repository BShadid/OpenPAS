"""Calendar helpers. Contract anniversaries and monthiversaries follow the issue day,
clamped to the last day of shorter months (a contract issued on 31 January has a
monthiversary on 28 or 29 February)."""

from __future__ import annotations

import calendar
from datetime import date


def add_months(start: date, months: int) -> date:
    """Return ``start`` moved by ``months`` calendar months, clamping the day."""
    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def monthiversary(issue_date: date, n: int) -> date:
    """The n-th monthiversary (n=0 is the issue date)."""
    return add_months(issue_date, n)


def anniversary(issue_date: date, n: int) -> date:
    """The n-th contract anniversary (n=0 is the issue date)."""
    return add_months(issue_date, 12 * n)


def contract_year(issue_date: date, on: date) -> int:
    """Contract year containing ``on``, counting from 1 at issue."""
    if on < issue_date:
        raise ValueError(f"{on} is before the issue date {issue_date}")
    year = 1
    while anniversary(issue_date, year) <= on:
        year += 1
    return year


def age_last_birthday(birth_date: date, on: date) -> int:
    """Age in whole years on ``on``. Someone born on 29 February has their birthday
    on 28 February in non-leap years."""
    age = on.year - birth_date.year
    if (on.month, on.day) < (birth_date.month, birth_date.day):
        age -= 1
    leap_birthday = birth_date.month == 2 and birth_date.day == 29
    if leap_birthday and not calendar.isleap(on.year) and (on.month, on.day) == (2, 28):
        age += 1
    return age


def birthday(birth_date: date, age: int) -> date:
    """The date of the given birthday (clamped for 29 February)."""
    return add_months(birth_date, 12 * age)
