"""Start the product configuration GUI: ``openpas-gui --root PATH``."""

from __future__ import annotations

import argparse
from pathlib import Path

from openpas.cli import REPO_ROOT


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="openpas-gui", description="OpenPAS product configuration GUI"
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=REPO_ROOT,
        help="folder with products/, market-data/ and tests/reference/ (default: this repository)",
    )
    parser.add_argument("--drafts", type=Path, default=None, help="where drafts are kept")
    parser.add_argument("--host", default="127.0.0.1", help="default: this machine only")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    try:
        import uvicorn

        from openpas.gui.app import create_app
        from openpas.gui.workspace import Settings
    except ImportError as exc:
        parser.error(f'{exc}. Install the GUI extra: pip install "openpas[gui]"')

    app = create_app(Settings.from_root(args.root, args.drafts))
    print(f"OpenPAS product configuration: http://{args.host}:{args.port}/")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
