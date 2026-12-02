"""Keeps the registry in step with the engine and the example product files."""

import tomllib
from pathlib import Path

import pytest

from openpas import registry
from openpas.engine.crediting import CREDITING_METHODS
from openpas.examples import examples_root

PRODUCTS = sorted((examples_root() / "products").glob("*/*/product.toml"))


def test_every_crediting_method_is_registered() -> None:
    assert set(CREDITING_METHODS) == {m.name for m in registry.modules("crediting")}
    for spec in registry.modules("crediting"):
        assert spec.implementation is CREDITING_METHODS[spec.name]


def test_module_versions_parse() -> None:
    for spec in registry.modules():
        assert spec.version >= 1


def test_unknown_module_message() -> None:
    with pytest.raises(LookupError, match="known"):
        registry.module("nope@1")


@pytest.mark.parametrize("path", PRODUCTS, ids=lambda p: "/".join(p.parts[-3:-1]))
def test_every_product_key_is_described(path: Path) -> None:
    data = tomllib.loads(path.read_text())
    sections = {s.table: {p.name for p in s.parameters} for s in registry.PRODUCT_SECTIONS}
    for table, keys in sections.items():
        assert set(data.get(table, {})) <= keys, f"undescribed keys in [{table}]"
    for strategy in data["strategies"]:
        spec = registry.module(strategy["method"])
        assert set(strategy) <= {p.name for p in spec.product_inputs}
    rider_spec = registry.module(data["rider"]["module"])
    rider_keys = {p.name for p in rider_spec.product_inputs} | {"payout_rates"}
    assert set(data["rider"]) <= rider_keys
    assert set(data["rider"]["payout_rates"][0]) == {p.name for p in registry.PAYOUT_BAND}
    if "mva" in data:
        assert set(data["mva"]) <= {
            p.name for p in registry.module(data["mva"]["module"]).product_inputs
        }
    described = set(sections) | {"strategies", "rider", "mva"}
    assert set(data) <= described


@pytest.mark.parametrize("path", PRODUCTS, ids=lambda p: "/".join(p.parts[-3:-1]))
def test_declared_rate_parameters_match(path: Path) -> None:
    data = tomllib.loads(path.read_text())
    rates = tomllib.loads(path.with_name("rates.toml").read_text())
    methods = {s["id"]: s["method"] for s in data["strategies"]}
    for row in rates["rate"]:
        spec = registry.module(methods[row["strategy"]])
        assert set(row["parameters"]) == {p.name for p in spec.declared_rate_parameters}
