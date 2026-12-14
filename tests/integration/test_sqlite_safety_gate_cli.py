# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SQLite Safety Gate CLI Tests
"""Integration tests for the production SQLite safety gate CLI."""

from __future__ import annotations

import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from fluctara.cli import main


def _create_db(path: Path) -> None:
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
        conn.execute("INSERT INTO items (name) VALUES ('live')")


def _count_rows(path: Path, table: str) -> int:
    with closing(sqlite3.connect(path)) as conn, conn:
        return int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


def test_sqlite_safety_gate_cli_rehearses_migration_on_staging_copy(tmp_path: Path) -> None:
    """The CLI backs up live DBs and runs migration rehearsal only on staging DBs."""
    live = tmp_path / "live-app.db"
    backup_root = tmp_path / "backup"
    staging_root = tmp_path / "staging"
    _create_db(live)

    ret = main(
        [
            "ops",
            "sqlite-safety-gate",
            "--database",
            f"app={live}",
            "--backup-root",
            str(backup_root),
            "--staging-root",
            str(staging_root),
            "--reason",
            "predeploy-test",
            "--migration-command",
            f'{sys.executable} -c "import os, sqlite3; '
            "db=os.environ['FLUCTARA_DB_PATH']; "
            "conn=sqlite3.connect(db); "
            "conn.execute('CREATE TABLE migrated (id INTEGER PRIMARY KEY)'); "
            'conn.commit(); conn.close()"',
            "--smoke-command",
            f'{sys.executable} -c "import os, sqlite3; '
            "db=os.environ['FLUCTARA_GATE_DB_APP']; "
            "conn=sqlite3.connect(db); "
            "assert conn.execute('SELECT COUNT(*) FROM migrated').fetchone()[0] == 0; "
            'conn.close()"',
        ]
    )

    assert ret == 0
    assert (backup_root / "manifest.json").exists()
    staged = staging_root / "app.sqlite3"
    assert _count_rows(staged, "migrated") == 0
    with closing(sqlite3.connect(live)) as conn, conn:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    assert "migrated" not in tables


def test_sqlite_safety_gate_cli_fails_closed_when_rehearsal_fails(tmp_path: Path) -> None:
    """A failing rehearsal returns nonzero and does not mutate the live database."""
    live = tmp_path / "live-app.db"
    _create_db(live)

    ret = main(
        [
            "ops",
            "sqlite-safety-gate",
            "--database",
            f"app={live}",
            "--backup-root",
            str(tmp_path / "backup"),
            "--staging-root",
            str(tmp_path / "staging"),
            "--migration-command",
            f'{sys.executable} -c "raise SystemExit(23)"',
        ]
    )

    assert ret == 1
    assert _count_rows(live, "items") == 1
