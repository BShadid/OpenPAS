"""Where product versions, drafts and reference contracts live on disk.

* Published versions: ``products/<code>/<version>/``. Never changed by the GUI.
* Drafts: ``<drafts dir>/<draft id>/`` holding ``product.toml``, ``rates.toml``
  and ``draft.toml`` (who started it, from which version). A draft is a
  working copy; it only becomes a product version when it is published.
* Reference contracts: ``tests/reference/cases/*.toml`` with stored ledgers in
  ``tests/reference/ledgers/``.

Publishing writes a new version folder in one step (written to a temporary
folder, then renamed), so a half-written version can never be loaded.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import tomllib
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import tomlkit

from openpas.cli import default_market
from openpas.market import MarketData
from openpas.product.loader import ProductFileError, load_product
from openpas.product.model import ProductVersion

SAFE_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}$")
PRODUCT_FILES = ("product.toml", "rates.toml")


class WorkspaceError(Exception):
    """A request the workspace refuses, with a message fit to show the user."""


@dataclass(frozen=True)
class Settings:
    root: Path
    products_dir: Path
    market_root: Path  # folder that holds market-data/
    cases_dir: Path
    ledgers_dir: Path
    drafts_dir: Path
    rate_changes_dir: Path

    @classmethod
    def from_root(cls, root: str | Path, drafts_dir: str | Path | None = None) -> Settings:
        root = Path(root).resolve()
        return cls(
            root=root,
            products_dir=root / "products",
            market_root=root,
            cases_dir=root / "tests" / "reference" / "cases",
            ledgers_dir=root / "tests" / "reference" / "ledgers",
            drafts_dir=Path(drafts_dir) if drafts_dir else root / ".openpas" / "drafts",
            rate_changes_dir=(
                Path(drafts_dir).parent / "rate-changes"
                if drafts_dir
                else root / ".openpas" / "rate-changes"
            ),
        )


@dataclass(frozen=True)
class VersionInfo:
    product_dir: str  # folder name, the product code in lower case
    version: int
    path: Path
    name: str
    code: str
    made_up: bool
    release: dict[str, Any] | None  # release.toml, for versions published from the GUI
    error: str | None  # set when the folder does not load


@dataclass(frozen=True)
class Draft:
    id: str
    path: Path
    meta: dict[str, Any]

    @property
    def product_dir(self) -> str:
        return str(self.meta["product_dir"])

    @property
    def base_version(self) -> int:
        return int(self.meta["base_version"])

    @property
    def title(self) -> str:
        return str(self.meta.get("title") or f"Changes to version {self.base_version}")

    def text(self, name: str) -> str:
        return (self.path / name).read_text()

    def document(self, name: str) -> tomlkit.TOMLDocument:
        return tomlkit.parse(self.text(name))

    def data(self, name: str) -> dict[str, Any]:
        return tomllib.loads(self.text(name))

    def digest(self) -> str:
        h = hashlib.sha256()
        for name in PRODUCT_FILES:
            h.update(name.encode() + b"\0" + (self.path / name).read_bytes() + b"\0")
        return h.hexdigest()

    @property
    def target_version(self) -> int:
        return int(self.data("product.toml")["product"]["version"])


def _check_name(value: str, what: str) -> str:
    if not SAFE_NAME.match(value):
        raise WorkspaceError(f"Invalid {what}: {value!r}")
    return value


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


class Workspace:
    def __init__(self, settings: Settings) -> None:
        self.s = settings

    # ------------------------------------------------------------- versions

    def product_dirs(self) -> list[str]:
        if not self.s.products_dir.is_dir():
            return []
        return sorted(
            p.name
            for p in self.s.products_dir.iterdir()
            if p.is_dir() and SAFE_NAME.match(p.name) and not p.name.startswith(".")
        )

    def versions(self, product_dir: str) -> list[VersionInfo]:
        folder = self.s.products_dir / _check_name(product_dir, "product")
        found = [
            self._info(product_dir, int(p.name), p)
            for p in folder.iterdir()
            if p.is_dir() and p.name.isdigit()
        ]
        return sorted(found, key=lambda v: v.version)

    def version(self, product_dir: str, version: int) -> VersionInfo:
        path = self.s.products_dir / _check_name(product_dir, "product") / str(int(version))
        if not path.is_dir():
            raise WorkspaceError(f"No version {version} of {product_dir}")
        return self._info(product_dir, int(version), path)

    def _info(self, product_dir: str, version: int, path: Path) -> VersionInfo:
        release_path = path / "release.toml"
        release = tomllib.loads(release_path.read_text()) if release_path.exists() else None
        try:
            data = tomllib.loads((path / "product.toml").read_text())["product"]
            load_product(path)
            error = None
        except (OSError, KeyError, ValueError, LookupError, tomllib.TOMLDecodeError) as exc:
            data = {}
            error = str(exc)
        return VersionInfo(
            product_dir=product_dir,
            version=version,
            path=path,
            name=str(data.get("name", "?")),
            code=str(data.get("code", product_dir.upper())),
            made_up=bool(data.get("made_up", False)),
            release=release.get("release") if release else None,
            error=error,
        )

    def load_version(self, product_dir: str, version: int) -> ProductVersion:
        return load_product(self.version(product_dir, version).path)

    def next_version(self, product_dir: str) -> int:
        return max((v.version for v in self.versions(product_dir)), default=0) + 1

    # ---------------------------------------------------------- market data

    def market(self) -> MarketData:
        return default_market(self.s.market_root)

    def index_names(self) -> list[str]:
        return sorted(self.market().indexes)

    # ------------------------------------------------------ reference cases

    def reference_cases(self, code: str, version: int) -> list[Path]:
        """Case files whose contract is pinned to this product version."""
        found = []
        for path in sorted(self.s.cases_dir.glob("*.toml")):
            contract = tomllib.loads(path.read_text()).get("contract", {})
            if contract.get("product") == code and int(contract.get("product_version", -1)) == (
                version
            ):
                found.append(path)
        return found

    # --------------------------------------------------------------- drafts

    def drafts(self) -> list[Draft]:
        if not self.s.drafts_dir.is_dir():
            return []
        found = []
        for p in sorted(self.s.drafts_dir.iterdir()):
            if (p / "draft.toml").exists():
                found.append(self.draft(p.name))
        return sorted(found, key=lambda d: str(d.meta.get("created_at", "")), reverse=True)

    def draft(self, draft_id: str) -> Draft:
        path = self.s.drafts_dir / _check_name(draft_id, "draft id")
        meta_path = path / "draft.toml"
        if not meta_path.exists():
            raise WorkspaceError(f"No draft {draft_id}")
        return Draft(draft_id, path, tomllib.loads(meta_path.read_text())["draft"])

    def create_draft(self, product_dir: str, version: int, title: str = "") -> Draft:
        base = self.version(product_dir, version)
        if base.error:
            raise WorkspaceError(f"Version {version} does not load: {base.error}")
        target = self.next_version(product_dir)
        created = _now()
        draft_id = f"{product_dir}-v{target}-{created:%Y%m%d-%H%M%S}"
        n = 1
        while (self.s.drafts_dir / draft_id).exists():
            n += 1
            draft_id = f"{product_dir}-v{target}-{created:%Y%m%d-%H%M%S}-{n}"
        path = self.s.drafts_dir / draft_id
        path.mkdir(parents=True)
        for name in PRODUCT_FILES:
            shutil.copyfile(base.path / name, path / name)
        doc = tomlkit.parse((path / "product.toml").read_text())
        doc["product"]["version"] = target
        (path / "product.toml").write_text(tomlkit.dumps(doc))
        meta = tomlkit.document()
        table = tomlkit.table()
        table["id"] = draft_id
        table["product_dir"] = product_dir
        table["base_version"] = version
        table["created_at"] = created
        table["title"] = title.strip() or f"Changes to version {version}"
        meta["draft"] = table
        (path / "draft.toml").write_text(tomlkit.dumps(meta))
        return self.draft(draft_id)

    def delete_draft(self, draft_id: str) -> None:
        shutil.rmtree(self.draft(draft_id).path)

    def write_draft_file(self, draft: Draft, name: str, text: str) -> None:
        if name not in PRODUCT_FILES:
            raise WorkspaceError(f"Unknown draft file {name}")
        tomlkit.parse(text)  # refuse text that is not TOML
        tmp = draft.path / f".{name}.tmp"
        tmp.write_text(text)
        os.replace(tmp, draft.path / name)
        (draft.path / "validation.json").unlink(missing_ok=True)

    def ensure_target_version(self, draft: Draft) -> int:
        """Point the draft at the next free version number (another draft may
        have been published since this one started)."""
        target = self.next_version(draft.product_dir)
        if draft.target_version != target:
            doc = draft.document("product.toml")
            doc["product"]["version"] = target
            self.write_draft_file(draft, "product.toml", tomlkit.dumps(doc))
        return target

    def load_draft(self, draft: Draft) -> ProductVersion:
        return load_product(draft.path)

    def base_path(self, draft: Draft) -> Path:
        return self.version(draft.product_dir, draft.base_version).path


def try_load(path: Path) -> tuple[ProductVersion | None, str | None]:
    try:
        return load_product(path), None
    except ProductFileError as exc:
        return None, str(exc)
    except (KeyError, TypeError, ValueError, LookupError, tomllib.TOMLDecodeError) as exc:
        text = f"missing {exc}" if isinstance(exc, KeyError) else str(exc)
        return None, f"{type(exc).__name__}: {text}"
