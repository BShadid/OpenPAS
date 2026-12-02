"""The logic modules the GUI can offer, grouped by kind.

A product version chooses its logic by naming registered, versioned modules
(``name@version``) in its product file. The GUI never edits module code: new
logic is written in Python, reviewed and tested, and then appears here.

The catalog reads the engine's module registry (``openpas.registry``) when it
is installed. [Stop-gap] Until that registry lands, it falls back to the
engine's module tables and a short list of declared-rate parameters.
"""

from __future__ import annotations

import importlib
import inspect
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

from openpas.engine import crediting, mva, rider

KINDS: dict[str, str] = {
    "crediting": "Crediting method",
    "rider": "Income rider",
    "mva": "Market Value Adjustment",
}

# [Stop-gap] Rate parameters each crediting method reads from rates.toml.
_DECLARED: dict[str, tuple[str, ...]] = {
    "annual_point_to_point_cap@1": ("cap",),
    "fixed_declared@1": ("rate",),
}


@dataclass(frozen=True)
class ModuleInfo:
    name: str  # "name@version", as written in product files
    kind: str  # a key of KINDS
    summary: str  # first line of the docstring
    doc: str
    declared_parameters: tuple[str, ...]  # rates.toml parameters it needs
    source: Callable[..., Any] | ModuleType  # what to show as source

    @property
    def source_file(self) -> str:
        path = inspect.getsourcefile(self.source) or "?"
        try:
            return str(Path(path).relative_to(Path(crediting.__file__).parents[3]))
        except ValueError:
            return path

    def source_code(self) -> str:
        return inspect.getsource(self.source)


def _info(name: str, kind: str, obj: Callable[..., Any] | ModuleType) -> ModuleInfo:
    doc = inspect.cleandoc(obj.__doc__ or "").replace("``", "")
    return ModuleInfo(
        name=name,
        kind=kind,
        summary=doc.splitlines()[0] if doc else name,
        doc=doc,
        declared_parameters=_DECLARED.get(name, ()),
        source=obj,
    )


def _from_registry() -> list[ModuleInfo] | None:
    try:
        registry: Any = importlib.import_module("openpas.registry")
    except ImportError:
        return None
    engine_modules: dict[str, ModuleType] = {"crediting": crediting, "rider": rider, "mva": mva}
    found = []
    for spec in registry.MODULES.values():
        # Rider and MVA rules span a whole engine module; show all of it.
        whole = spec.kind in ("rider", "mva") or spec.implementation is None
        source = engine_modules.get(spec.kind, crediting) if whole else spec.implementation
        found.append(
            ModuleInfo(
                name=spec.name,
                kind=spec.kind,
                summary=spec.title,
                doc=spec.description,
                declared_parameters=tuple(p.name for p in spec.declared_rate_parameters),
                source=source,
            )
        )
    return found


def modules() -> list[ModuleInfo]:
    from_registry = _from_registry()
    if from_registry is not None:
        return from_registry
    found = [_info(n, "crediting", fn) for n, fn in crediting.CREDITING_METHODS.items()]
    found.append(_info(rider.MODULE, "rider", rider))
    found.append(_info(mva.MODULE, "mva", mva))
    return found


def names(kind: str) -> list[str]:
    return [m.name for m in modules() if m.kind == kind]


def find(name: str) -> ModuleInfo | None:
    return next((m for m in modules() if m.name == name), None)


def declared_parameters() -> list[str]:
    """Every rate parameter any crediting method reads, in a stable order."""
    seen: list[str] = []
    for m in modules():
        for p in m.declared_parameters:
            if p not in seen:
                seen.append(p)
    return seen
