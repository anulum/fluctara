# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cli
"""Fluctara CLI entry point.

:func:`main` builds the ``fluctara`` parser from the command modules beside it and runs the
handler the chosen command bound with ``set_defaults``: ``serve`` and ``device-bench`` here,
``ops`` in :mod:`fluctara.cli.ops` (one module per area), ``generate`` and ``calibrate`` in
:mod:`fluctara.cli.session`, and ``conformance`` and ``edge-sync`` in
:mod:`fluctara.cli.replay`. Every handler imports its dependencies when it runs, so the
command line starts without loading them.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from functools import partial

from fluctara.cli import ops, replay, session
from fluctara.devices.bench.cli_parser import BENCH_ACQUISITIONS

#: Unit acquisition kinds re-exported for CLI contract tests.
_BENCH_ACQUISITIONS = BENCH_ACQUISITIONS

#: A command handler takes the parsed arguments and returns the exit status.
Handler = Callable[[argparse.Namespace], int]


def main(argv: list[str] | None = None) -> int:
    """Parse the ``fluctara`` command line and run the chosen command.

    Parameters
    ----------
    argv : list[str] | None
        The arguments after the program name; ``sys.argv[1:]`` when ``None``.

    Returns
    -------
    int
        The command's exit status, or ``0`` after printing the help when no command
        was given.
    """
    parser = argparse.ArgumentParser(
        prog="fluctara",
        description="Fluctara — Rust-first SCPN audio engine",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {_version()}")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("serve", help="Start the API server").set_defaults(handler=_serve)
    ops.register(sub)
    session.register(sub)
    replay.register_conformance(sub)
    device_bench = _add_device_bench_parser(sub)
    device_bench.set_defaults(handler=partial(_device_bench, device_bench))
    replay.register_edge_sync(sub)

    args = parser.parse_args(argv)
    handler: Handler | None = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return 0
    return handler(args)


def _add_device_bench_parser(
    sub: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """Register ``device-bench`` and its subcommands; their handlers load on use."""
    from fluctara.devices.bench.cli_parser import add_device_bench_parser

    return add_device_bench_parser(sub)


def _device_bench(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    """Run a ``device-bench`` subcommand, or print the command's help when none was given.

    Parameters
    ----------
    parser : argparse.ArgumentParser
        The ``device-bench`` parser, whose help is printed without a subcommand.
    args : argparse.Namespace
        The parsed ``device-bench`` arguments.

    Returns
    -------
    int
        The subcommand's exit status, or ``0`` after printing the help.
    """
    if args.bench_command is None:
        parser.print_help()
        return 0
    from fluctara.devices.bench.commands import run_device_bench

    return run_device_bench(args)


def _serve(_args: argparse.Namespace) -> int:
    """Start the API server on the configured host and port.

    Parameters
    ----------
    _args : argparse.Namespace
        The parsed ``serve`` arguments; the command takes none.

    Returns
    -------
    int
        ``0`` once the server stops.
    """
    import uvicorn

    from fluctara.config import load_config
    from fluctara.server import create_app

    cfg = load_config()
    app = create_app(cors_origins=cfg.cors_origins)
    uvicorn.run(app, host=cfg.server_host, port=cfg.server_port)
    return 0


def _version() -> str:
    """Return the installed package version shown by ``fluctara --version``."""
    from fluctara import __version__

    return __version__
