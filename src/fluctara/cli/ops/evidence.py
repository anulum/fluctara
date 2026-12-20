# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence store operations
"""``fluctara ops`` evidence store: migration to PostgreSQL or Timescale, its rollback, and export.

Database URLs are read from named environment variables and never printed.
"""

from __future__ import annotations

import argparse
import os
from datetime import UTC, datetime
from pathlib import Path

from fluctara.cli.artefacts import new_artefact_path, write_json_atomic


def register(ops_sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register the evidence migration, rollback and export subcommands of ``fluctara ops``.

    Parameters
    ----------
    ops_sub : argparse._SubParsersAction[argparse.ArgumentParser]
        The ``ops`` command's subparsers.
    """
    evidence_migrate = ops_sub.add_parser(
        "evidence-migrate",
        help="Copy a frozen SQLite frame store to PostgreSQL/Timescale",
    )
    evidence_migrate.add_argument("--migration-id", required=True)
    evidence_migrate.add_argument(
        "--source-url-env",
        default="FLUCTARA_EVIDENCE_SOURCE_DB_URL",
        help="Environment variable containing the source SQLAlchemy URL",
    )
    evidence_migrate.add_argument(
        "--target-url-env",
        default="FLUCTARA_EVIDENCE_TARGET_DB_URL",
        help="Environment variable containing the target SQLAlchemy URL",
    )
    evidence_migrate.add_argument(
        "--backup-root",
        help="Append-only backup directory; required for file-backed SQLite",
    )
    evidence_migrate.add_argument("--receipt", required=True, help="JSON receipt output path")
    evidence_migrate.add_argument(
        "--require-timescale",
        action="store_true",
        help="Fail unless the PostgreSQL target has TimescaleDB installed",
    )
    evidence_migrate.set_defaults(ops_handler=handle_evidence_migrate)

    evidence_rollback = ops_sub.add_parser(
        "evidence-rollback",
        help="Remove rows introduced solely by one evidence migration",
    )
    evidence_rollback.add_argument("--migration-id", required=True)
    evidence_rollback.add_argument(
        "--target-url-env",
        default="FLUCTARA_EVIDENCE_TARGET_DB_URL",
        help="Environment variable containing the target SQLAlchemy URL",
    )
    evidence_rollback.add_argument("--receipt", required=True, help="JSON receipt output path")
    evidence_rollback.set_defaults(ops_handler=handle_evidence_rollback)

    evidence_export = ops_sub.add_parser(
        "evidence-export",
        help="Export one bounded owner frame-evidence page",
    )
    evidence_export.add_argument("--owner-id", required=True)
    evidence_export.add_argument("--tenant-id")
    evidence_export.add_argument(
        "--database-url-env",
        default="FLUCTARA_EVIDENCE_DB_URL",
        help="Environment variable containing the SQLAlchemy URL",
    )
    evidence_export.add_argument("--limit", type=int, default=1000)
    evidence_export.add_argument("--start", help="Inclusive ISO-8601 UTC receipt time")
    evidence_export.add_argument("--end", help="Exclusive ISO-8601 UTC receipt time")
    evidence_export.add_argument("--output", required=True, help="JSON export output path")
    evidence_export.set_defaults(ops_handler=handle_evidence_export)


def handle_evidence_migrate(args: argparse.Namespace) -> int:
    """Copy a frozen SQLite frame store to PostgreSQL or Timescale and write the receipt.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``ops evidence-migrate`` arguments.

    Returns
    -------
    int
        ``0`` once the migration and its receipt are complete.
    """
    from fluctara.ops.evidence_store_migration import migrate_evidence_store

    migration_receipt = new_artefact_path(args.receipt)
    migration = migrate_evidence_store(
        _database_url_from_env(args.source_url_env),
        _database_url_from_env(args.target_url_env),
        args.migration_id,
        backup_root=Path(args.backup_root) if args.backup_root is not None else None,
        require_timescale=args.require_timescale,
    )
    write_json_atomic(migration_receipt, migration.to_json())
    print(
        f"Evidence migration complete: rows={migration.source_rows} "
        f"sha256={migration.target_sha256}"
    )
    return 0


def handle_evidence_rollback(args: argparse.Namespace) -> int:
    """Remove the rows introduced solely by one evidence migration and write the receipt.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``ops evidence-rollback`` arguments.

    Returns
    -------
    int
        ``0`` once the rollback and its receipt are complete.
    """
    from fluctara.ops.evidence_store_migration import rollback_evidence_migration

    rollback_receipt = new_artefact_path(args.receipt)
    rollback = rollback_evidence_migration(
        _database_url_from_env(args.target_url_env),
        args.migration_id,
    )
    write_json_atomic(rollback_receipt, rollback.to_json())
    print(f"Evidence migration rolled back: rows={rollback.removed_rows}")
    return 0


def handle_evidence_export(args: argparse.Namespace) -> int:
    """Export one bounded page of an owner's frame evidence.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``ops evidence-export`` arguments.

    Returns
    -------
    int
        ``0`` once the export is written.
    """
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from fluctara.evidence.store import EvidenceFrameStore

    export_path = new_artefact_path(args.output)
    engine = create_engine(_database_url_from_env(args.database_url_env), pool_pre_ping=True)
    try:
        with Session(engine) as session:
            exported = EvidenceFrameStore(session).export(
                args.owner_id,
                tenant_id=args.tenant_id,
                start=_parse_utc_datetime(args.start),
                end=_parse_utc_datetime(args.end),
                limit=args.limit,
            )
        write_json_atomic(export_path, exported.to_json())
    finally:
        engine.dispose()
    print(f"Evidence export written: frames={len(exported.frames)} sha256={exported.sha256}")
    return 0


def _database_url_from_env(name: str) -> str:
    """Read a database URL from a named environment variable without printing it."""
    value = os.environ.get(name)
    if not value:
        raise ValueError(f"database URL environment variable is unset: {name}")
    return value


def _parse_utc_datetime(value: str | None) -> datetime | None:
    """Parse an optional timezone-aware ISO-8601 boundary."""
    if value is None:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("evidence export time boundaries require an explicit timezone")
    return parsed.astimezone(UTC)
