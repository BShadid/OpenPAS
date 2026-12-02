from __future__ import annotations

import shutil
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient

from openpas.gui.app import create_app
from openpas.gui.workspace import Settings, Workspace

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A throwaway copy of the product, market and reference folders."""
    for name in ("products", "market-data"):
        shutil.copytree(ROOT / name, tmp_path / name)
    for name in ("cases", "ledgers"):
        shutil.copytree(
            ROOT / "tests" / "reference" / name, tmp_path / "tests" / "reference" / name
        )
    return tmp_path


@pytest.fixture
def ws(root: Path) -> Workspace:
    return Workspace(Settings.from_root(root))


@pytest.fixture
def client(root: Path) -> TestClient:
    return TestClient(create_app(Settings.from_root(root)))
