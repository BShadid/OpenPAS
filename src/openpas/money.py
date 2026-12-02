"""Decimal arithmetic rules.

All money is ``decimal.Decimal``. Floats are never accepted from product files
or contract inputs. Money is rounded to the product's ``money_places`` with the
product's rounding mode at every posting; rates are kept at full precision.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Context, Decimal, localcontext
from typing import Final

ZERO: Final = Decimal(0)
ONE: Final = Decimal(1)

# 28 digits is Python's default; we pin it so results do not depend on a
# caller's global decimal context.
ENGINE_PRECISION: Final = 28


def engine_context() -> Context:
    ctx = Context(prec=ENGINE_PRECISION, rounding=ROUND_HALF_UP)
    return ctx


class Rounding:
    """Money rounding policy, built from the product file."""

    def __init__(self, places: int = 2, mode: str = ROUND_HALF_UP) -> None:
        self.places = places
        self.mode = mode
        self._quantum = Decimal(1).scaleb(-places)

    def money(self, value: Decimal) -> Decimal:
        with localcontext(engine_context()):
            return value.quantize(self._quantum, rounding=self.mode)


def to_decimal(value: object, field: str) -> Decimal:
    """Convert an input value to Decimal, refusing floats (they cannot hold cents exactly)."""
    if isinstance(value, bool):
        raise TypeError(f"{field}: expected a decimal string, got a boolean")
    if isinstance(value, float):
        raise TypeError(
            f"{field}: got the float {value!r}. Write decimal values as strings, "
            f'for example "{value}", so they are read exactly.'
        )
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int | str):
        try:
            return Decimal(value)
        except Exception as exc:
            raise ValueError(f"{field}: {value!r} is not a decimal number") from exc
    raise TypeError(f"{field}: expected a decimal string, got {type(value).__name__}")
