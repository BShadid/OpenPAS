"""OpenPAS: an open-source policy administration engine.

The first slice is a pure calculation engine for one Fixed Indexed Annuity
product. ``openpas.evaluate`` is the entry point.
"""

from openpas.engine.processor import ContractValues, EngineError, Result, evaluate

__all__ = ["ContractValues", "EngineError", "Result", "evaluate"]
__version__ = "0.1.0.dev0"
