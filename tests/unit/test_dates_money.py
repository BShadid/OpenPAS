from datetime import date
from decimal import Decimal

import pytest

from openpas.dates import add_months, age_last_birthday, contract_year
from openpas.money import Rounding, to_decimal


def test_add_months_clamps_to_month_end() -> None:
    assert add_months(date(2021, 1, 31), 1) == date(2021, 2, 28)
    assert add_months(date(2024, 1, 31), 1) == date(2024, 2, 29)
    assert add_months(date(2021, 1, 31), 2) == date(2021, 3, 31)
    assert add_months(date(2021, 11, 15), 3) == date(2022, 2, 15)


def test_contract_year() -> None:
    issue = date(2020, 3, 15)
    assert contract_year(issue, issue) == 1
    assert contract_year(issue, date(2021, 3, 14)) == 1
    assert contract_year(issue, date(2021, 3, 15)) == 2


def test_age_last_birthday_including_leap_day() -> None:
    assert age_last_birthday(date(1960, 6, 1), date(2020, 5, 31)) == 59
    assert age_last_birthday(date(1960, 6, 1), date(2020, 6, 1)) == 60
    assert age_last_birthday(date(2000, 2, 29), date(2001, 2, 28)) == 1
    assert age_last_birthday(date(2000, 2, 29), date(2004, 2, 28)) == 3


def test_rounding_half_up() -> None:
    r = Rounding(2)
    assert r.money(Decimal("1.005")) == Decimal("1.01")
    assert r.money(Decimal("-1.005")) == Decimal("-1.01")


def test_floats_are_refused() -> None:
    with pytest.raises(TypeError, match="as strings"):
        to_decimal(0.1, "rate")
    assert to_decimal("0.1", "rate") == Decimal("0.1")
