# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Production operations command
"""The ``fluctara ops`` command: production operations safeguards, one module per area.

Each area module registers its own subcommands and binds each one to its handler. The
areas are SQLite safeguards, disaster recovery, audio routing, the evidence store, mail
and stored-data maintenance. :func:`run` calls the bound handler and turns the
operational errors every handler may raise into one stderr line and exit status ``1``.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from collections.abc import Callable

from fluctara.cli.ops import audio_routing, data_maintenance, evidence, mail, recovery, sqlite

#: A handler takes the parsed arguments of its subcommand and returns the exit status.
OpsHandler = Callable[[argparse.Namespace], int]

#: The area modules, in the order their subcommands appear in ``fluctara ops --help``.
AREAS = (sqlite, recovery, audio_routing, evidence, mail, data_maintenance)


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``fluctara ops`` and the subcommands of every area.

    Parameters
    ----------
    sub : argparse._SubParsersAction[argparse.ArgumentParser]
        The top-level command's subparsers.
    """
    ops = sub.add_parser("ops", help="Production operations safeguards")
    ops_sub = ops.add_subparsers(dest="ops_command")
    for area in AREAS:
        area.register(ops_sub)
    ops.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    """Run the handler bound to the chosen ``ops`` subcommand.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``ops`` arguments.

    Returns
    -------
    int
        The handler's exit status, or ``1`` when no subcommand was given or the handler
        raised an operational error, which is reported on standard error.
    """
    from sqlalchemy.exc import SQLAlchemyError

    from fluctara.db.field_seal import PHISealError
    from fluctara.evidence.store import EvidenceStoreError
    from fluctara.ops.evidence_store_migration import EvidenceMigrationError
    from fluctara.ops.sqlite_backup import BackupError
    from fluctara.ops.sqlite_safety_gate import SafetyGateError

    handler: OpsHandler | None = getattr(args, "ops_handler", None)
    if handler is None:
        print("Error: missing ops subcommand", file=sys.stderr)
        return 1
    try:
        return handler(args)
    except (
        BackupError,
        EvidenceMigrationError,
        EvidenceStoreError,
        RuntimeError,
        SafetyGateError,
    ) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except PHISealError, SQLAlchemyError, sqlite3.Error, ValueError:
        print("Error: evidence-store operation failed", file=sys.stderr)
        return 1
