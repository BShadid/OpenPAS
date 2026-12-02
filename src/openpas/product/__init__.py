"""Product definitions: the inputs that differ between products and versions."""

from openpas.product.loader import load_product
from openpas.product.model import (
    MinimumValueTerms,
    MvaTerms,
    PayoutBand,
    ProductVersion,
    RateDeclaration,
    RiderTerms,
    StrategyDef,
)

__all__ = [
    "MinimumValueTerms",
    "MvaTerms",
    "PayoutBand",
    "ProductVersion",
    "RateDeclaration",
    "RiderTerms",
    "StrategyDef",
    "load_product",
]
