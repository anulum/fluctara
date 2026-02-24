"""Fluctara CLI entry point."""

from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="fluctara",
        description="Fluctara audio entrainment engine",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {_version()}")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("serve", help="Start the API server")
    sub.add_parser("generate", help="Generate an audio session")
    sub.add_parser("calibrate", help="Run calibration protocol")

    args = parser.parse_args(argv)

    if args.command == "serve":
        _serve()
    elif args.command == "generate":
        print("Generate: not yet implemented")
    elif args.command == "calibrate":
        print("Calibrate: not yet implemented")
    else:
        parser.print_help()

    return 0


def _serve() -> None:
    import uvicorn

    from fluctara.server import create_app

    app = create_app()
    uvicorn.run(app, host="0.0.0.0", port=8000)


def _version() -> str:
    from fluctara import __version__

    return __version__


if __name__ == "__main__":
    sys.exit(main())
