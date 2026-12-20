# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SQLite operations safeguards
"""``fluctara ops`` SQLite safeguards: verified backups, restores and the pre-deploy safety gate.

The safety gate backs the databases up, restores them into staging copies and rehearses the
migration and smoke commands there before a deploy continues.
"""

from __future__ import annotations

import argparse
from pathlib import Path


def register(ops_sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register the SQLite backup, restore and safety-gate subcommands of ``fluctara ops``.

    Parameters
    ----------
    ops_sub : argparse._SubParsersAction[argparse.ArgumentParser]
        The ``ops`` command's subparsers.
    """
    backup = ops_sub.add_parser("sqlite-backup", help="Create verified SQLite backups")
    backup.add_argument(
        "--database",
        action="append",
        default=[],
        metavar="ROLE=PATH",
        help="SQLite database to back up; repeat for auth, billing, mail, app",
    )
    backup.add_argument("--backup-root", required=True, help="Backup directory")
    backup.add_argument("--reason", default="manual", help="Operational backup reason")
    backup.set_defaults(ops_handler=handle_sqlite_backup)

    verify = ops_sub.add_parser("sqlite-verify-backup", help="Verify a backup manifest")
    verify.add_argument("--manifest", required=True, help="Path to manifest.json")
    verify.set_defaults(ops_handler=handle_sqlite_verify_backup)

    restore = ops_sub.add_parser("sqlite-restore", help="Restore SQLite backups")
    restore.add_argument("--manifest", required=True, help="Path to manifest.json")
    restore.add_argument(
        "--target",
        action="append",
        default=[],
        metavar="ROLE=PATH",
        help="Restore target; repeat once for every manifest role",
    )
    restore.add_argument(
        "--replace",
        action="store_true",
        help="Atomically replace existing restore targets",
    )
    restore.set_defaults(ops_handler=handle_sqlite_restore)

    gate = ops_sub.add_parser(
        "sqlite-safety-gate",
        help="Back up SQLite DBs and rehearse migrations on staging copies",
    )
    gate.add_argument(
        "--database",
        action="append",
        default=[],
        metavar="ROLE=PATH",
        help="SQLite database to protect; repeat for auth, billing, mail, app",
    )
    gate.add_argument("--backup-root", required=True, help="Append-only backup directory")
    gate.add_argument("--staging-root", required=True, help="Restore-drill staging directory")
    gate.add_argument("--reason", default="predeploy", help="Operational backup reason")
    gate.add_argument(
        "--migration-command",
        help="Command to run against restored staging DBs before deploy continues",
    )
    gate.add_argument(
        "--smoke-command",
        action="append",
        default=[],
        help="Command to run after migration rehearsal; may be repeated",
    )
    gate.set_defaults(ops_handler=handle_sqlite_safety_gate)


def handle_sqlite_backup(args: argparse.Namespace) -> int:
    """Create verified SQLite backups and print the manifest path.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``ops sqlite-backup`` arguments.

    Returns
    -------
    int
        ``0`` once the manifest is written.
    """
    from fluctara.ops.sqlite_backup import create_sqlite_backups, parse_database_spec

    manifest = create_sqlite_backups(
        [parse_database_spec(value) for value in args.database],
        Path(args.backup_root),
        reason=args.reason,
    )
    print(f"Backup manifest: {manifest}")
    return 0


def handle_sqlite_verify_backup(args: argparse.Namespace) -> int:
    """Verify a backup manifest and its files.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``ops sqlite-verify-backup`` arguments.

    Returns
    -------
    int
        ``0`` when the manifest verifies.
    """
    from fluctara.ops.sqlite_backup import verify_backup_manifest

    verify_backup_manifest(Path(args.manifest))
    print(f"Backup verified: {args.manifest}")
    return 0


def handle_sqlite_restore(args: argparse.Namespace) -> int:
    """Restore every role of a verified backup to its target.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``ops sqlite-restore`` arguments.

    Returns
    -------
    int
        ``0`` once every role is restored.
    """
    from fluctara.ops.sqlite_backup import parse_database_spec, restore_sqlite_backups

    restore_sqlite_backups(
        Path(args.manifest),
        [parse_database_spec(value) for value in args.target],
        replace=args.replace,
    )
    print("Backup restored")
    return 0


def handle_sqlite_safety_gate(args: argparse.Namespace) -> int:
    """Back up the databases and rehearse the migration and smoke commands on staging copies.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``ops sqlite-safety-gate`` arguments.

    Returns
    -------
    int
        ``0`` when the gate passes.
    """
    from fluctara.ops.sqlite_backup import parse_database_spec
    from fluctara.ops.sqlite_safety_gate import parse_command_spec, run_sqlite_safety_gate

    report = run_sqlite_safety_gate(
        [parse_database_spec(value) for value in args.database],
        Path(args.backup_root),
        Path(args.staging_root),
        reason=args.reason,
        migration_command=(
            parse_command_spec(args.migration_command)
            if args.migration_command is not None
            else None
        ),
        smoke_commands=[parse_command_spec(value) for value in args.smoke_command],
    )
    print(f"Safety gate passed: {report.manifest_path}")
    return 0
