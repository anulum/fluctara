# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SQLite Safety Gate Tests
"""Unit tests for production SQLite safety gate orchestration."""

from __future__ import annotations

import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest

from fluctara.ops.sqlite_backup import DatabaseSpec
from fluctara.ops.sqlite_safety_gate import (
    CommandSpec,
    SafetyGateError,
    _verify_staging_targets,
    parse_command_spec,
    run_sqlite_safety_gate,
)


def _create_db(path: Path) -> None:
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE source (id INTEGER PRIMARY KEY)")
        conn.execute("INSERT INTO source DEFAULT VALUES")


def test_run_sqlite_safety_gate_sets_staging_environment(tmp_path: Path) -> None:
    """Migration and smoke commands receive only restored staging DB paths."""
    live = tmp_path / "live.db"
    marker = tmp_path / "marker.txt"
    _create_db(live)

    report = run_sqlite_safety_gate(
        databases=[DatabaseSpec("app", live)],
        backup_root=tmp_path / "backup",
        staging_root=tmp_path / "staging",
        migration_command=parse_command_spec(
            f'{sys.executable} -c "import os, pathlib, sqlite3; '
            "db=os.environ['FLUCTARA_DB_PATH']; "
            "assert pathlib.Path(db).name == 'app.sqlite3'; "
            "conn=sqlite3.connect(db); "
            "conn.execute('CREATE TABLE gate_seen (id INTEGER PRIMARY KEY)'); "
            'conn.commit(); conn.close()"'
        ),
        smoke_commands=[
            parse_command_spec(
                f'{sys.executable} -c "import os, pathlib; '
                f"pathlib.Path({str(marker)!r}).write_text(os.environ['FLUCTARA_GATE_DB_APP'])\""
            )
        ],
    )

    assert report.manifest_path == tmp_path / "backup" / "manifest.json"
    assert report.staging_targets == {"app": tmp_path / "staging" / "app.sqlite3"}
    assert marker.read_text() == str(tmp_path / "staging" / "app.sqlite3")
    with closing(sqlite3.connect(live)) as conn, conn:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    assert "gate_seen" not in tables


def test_staging_url_reaches_the_restored_app_database_despite_url_delimiters(
    tmp_path: Path,
) -> None:
    """The migration command's ``FLUCTARA_DB_URL`` opens the staged copy, not a truncated path.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Parent of a gate root whose name carries URL delimiters (no ``?`` on Windows).
    """
    root = tmp_path / ("gate %3F#" + ("?" if os.name != "nt" else ""))
    root.mkdir()
    live = root / "live.db"
    _create_db(live)

    report = run_sqlite_safety_gate(
        databases=[DatabaseSpec("app", live)],
        backup_root=root / "backup",
        staging_root=root / "staging",
        migration_command=parse_command_spec(
            f'{sys.executable} -c "import os; from sqlalchemy import create_engine; '
            "engine=create_engine(os.environ['FLUCTARA_DB_URL']); "
            "connection=engine.connect(); "
            "connection.exec_driver_sql('CREATE TABLE url_seen (id INTEGER PRIMARY KEY)'); "
            'connection.commit(); connection.close(); engine.dispose()"'
        ),
    )

    staged = report.staging_targets["app"]
    with closing(sqlite3.connect(staged)) as conn, conn:
        staged_tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    assert "url_seen" in staged_tables
    assert sorted(path.name for path in tmp_path.iterdir()) == [root.name]


def test_run_sqlite_safety_gate_maps_auxiliary_roles_to_staging_env(
    tmp_path: Path,
) -> None:
    """Every auxiliary store receives its restored path, never its live path."""
    live_root = tmp_path / "live"
    live_root.mkdir()
    live = {
        "app": live_root / "app.db",
        "auth": live_root / "auth.db",
        "billing": live_root / "billing.db",
        "mail": live_root / "mail.db",
        "rights": live_root / "rights.db",
        "delivery": live_root / "delivery.db",
        "evidence-graph": live_root / "evidence-graph.db",
        "claim-lifecycle": live_root / "claim-lifecycle.db",
    }
    for path in live.values():
        _create_db(path)
    marker = tmp_path / "marker.txt"

    run_sqlite_safety_gate(
        databases=[DatabaseSpec(role, path) for role, path in live.items()],
        backup_root=tmp_path / "backup",
        staging_root=tmp_path / "staging",
        smoke_commands=[
            parse_command_spec(
                f'{sys.executable} -c "import os, pathlib; '
                "paths = ["
                "os.environ['FLUCTARA_DB_PATH'], "
                "os.environ['FLUCTARA_AUTH_DB_PATH'], "
                "os.environ['FLUCTARA_BILLING_DB_PATH'], "
                "os.environ['FLUCTARA_MAIL_DB_PATH'], "
                "os.environ['FLUCTARA_RIGHTS_DB_PATH']"
                ", os.environ['FLUCTARA_DELIVERY_DB_PATH']"
                ", os.environ['FLUCTARA_EVIDENCE_GRAPH_DB_PATH']"
                ", os.environ['FLUCTARA_CLAIM_LIFECYCLE_DB_PATH']"
                "]; "
                "assert all(pathlib.Path(p).parent.name == 'staging' for p in paths); "
                "assert [pathlib.Path(p).name for p in paths] == "
                "['app.sqlite3', 'auth.sqlite3', 'billing.sqlite3', 'mail.sqlite3', "
                "'rights.sqlite3', 'delivery.sqlite3', 'evidence-graph.sqlite3', "
                "'claim-lifecycle.sqlite3']; "
                f"pathlib.Path({str(marker)!r}).write_text('\\n'.join(paths))\""
            )
        ],
    )

    assert marker.read_text().splitlines() == [
        str(tmp_path / "staging" / "app.sqlite3"),
        str(tmp_path / "staging" / "auth.sqlite3"),
        str(tmp_path / "staging" / "billing.sqlite3"),
        str(tmp_path / "staging" / "mail.sqlite3"),
        str(tmp_path / "staging" / "rights.sqlite3"),
        str(tmp_path / "staging" / "delivery.sqlite3"),
        str(tmp_path / "staging" / "evidence-graph.sqlite3"),
        str(tmp_path / "staging" / "claim-lifecycle.sqlite3"),
    ]


def test_run_sqlite_safety_gate_rejects_staging_inside_backup_root(tmp_path: Path) -> None:
    """Backup and staging directories must be separate fail-closed surfaces."""
    live = tmp_path / "live.db"
    _create_db(live)

    with pytest.raises(SafetyGateError, match="staging root cannot be inside backup root"):
        run_sqlite_safety_gate(
            databases=[DatabaseSpec("app", live)],
            backup_root=tmp_path / "backup",
            staging_root=tmp_path / "backup" / "staging",
        )


def test_run_sqlite_safety_gate_rejects_overlapping_roots(tmp_path: Path) -> None:
    """Backup and staging roots cannot be identical or nested either way."""
    live = tmp_path / "live.db"
    _create_db(live)

    with pytest.raises(SafetyGateError, match="staging root cannot be the backup root"):
        run_sqlite_safety_gate(
            databases=[DatabaseSpec("app", live)],
            backup_root=tmp_path / "same",
            staging_root=tmp_path / "same",
        )

    with pytest.raises(SafetyGateError, match="backup root cannot be inside staging root"):
        run_sqlite_safety_gate(
            databases=[DatabaseSpec("app", live)],
            backup_root=tmp_path / "staging" / "backup",
            staging_root=tmp_path / "staging",
        )


def test_run_sqlite_safety_gate_rejects_invalid_database_sets(tmp_path: Path) -> None:
    """Database role lists must be non-empty and unique."""
    live = tmp_path / "live.db"
    _create_db(live)

    with pytest.raises(SafetyGateError, match="at least one database"):
        run_sqlite_safety_gate([], tmp_path / "backup-empty", tmp_path / "staging-empty")

    with pytest.raises(SafetyGateError, match="duplicate database role"):
        run_sqlite_safety_gate(
            [DatabaseSpec("app", live), DatabaseSpec("app", live)],
            tmp_path / "backup-dupe",
            tmp_path / "staging-dupe",
        )


def test_run_sqlite_safety_gate_rejects_unsafe_staging_targets(tmp_path: Path) -> None:
    """Staging targets cannot collide with live files or existing files."""
    staging_root = tmp_path / "staging"
    live_at_target = staging_root / "app.sqlite3"
    staging_root.mkdir()
    _create_db(live_at_target)

    with pytest.raises(SafetyGateError, match="staging target cannot be live database"):
        run_sqlite_safety_gate(
            [DatabaseSpec("app", live_at_target)],
            tmp_path / "backup-collision",
            staging_root,
        )

    live = tmp_path / "live.db"
    _create_db(live)
    existing_staging_root = tmp_path / "existing-staging"
    existing_staging_root.mkdir()
    _create_db(existing_staging_root / "app.sqlite3")

    with pytest.raises(SafetyGateError, match="staging target already exists"):
        run_sqlite_safety_gate(
            [DatabaseSpec("app", live)],
            tmp_path / "backup-existing",
            existing_staging_root,
        )


def test_run_sqlite_safety_gate_wraps_backup_failures(tmp_path: Path) -> None:
    """Missing live databases fail closed through the safety gate error type."""
    with pytest.raises(SafetyGateError, match="source database does not exist"):
        run_sqlite_safety_gate(
            [DatabaseSpec("app", tmp_path / "missing.db")],
            tmp_path / "backup",
            tmp_path / "staging",
        )


def test_verify_staging_targets_wraps_sqlite_integrity_errors(tmp_path: Path) -> None:
    """Staging verification reports a safety-gate failure for non-SQLite files."""
    plain = tmp_path / "plain.db"
    plain.write_text("not sqlite")

    with pytest.raises(SafetyGateError, match="staging database integrity check failed"):
        _verify_staging_targets({"app": plain})


def test_run_sqlite_safety_gate_supports_smoke_only_non_app_roles(tmp_path: Path) -> None:
    """Smoke-only gates still expose role-specific staging paths for non-app DBs."""
    live = tmp_path / "auth.db"
    marker = tmp_path / "marker.txt"
    _create_db(live)

    report = run_sqlite_safety_gate(
        [DatabaseSpec("auth", live)],
        tmp_path / "backup",
        tmp_path / "staging",
        smoke_commands=[
            parse_command_spec(
                f'{sys.executable} -c "import os, pathlib; '
                f"pathlib.Path({str(marker)!r}).write_text(os.environ['FLUCTARA_GATE_DB_AUTH'])\""
            )
        ],
    )

    assert report.command_results[0].returncode == 0
    assert marker.read_text() == str(tmp_path / "staging" / "auth.sqlite3")


def test_parse_command_spec_rejects_empty_command() -> None:
    """A command specification must contain an executable token."""
    with pytest.raises(SafetyGateError, match="command cannot be empty"):
        parse_command_spec("   ")


def test_migration_with_inconsistent_rows_stops_before_smoke(tmp_path: Path) -> None:
    """A successful command exit cannot authorise an invalid staging database."""
    live = tmp_path / "live.db"
    marker = tmp_path / "smoke"
    _create_db(live)
    migration = tmp_path / "migration.py"
    migration.write_text(
        "import os, sqlite3\n"
        "with sqlite3.connect(os.environ['FLUCTARA_GATE_DB_APP']) as db:\n"
        "    db.execute('CREATE TABLE amounts (qty INTEGER CHECK (qty > 0))')\n"
        "    db.execute('PRAGMA ignore_check_constraints=ON')\n"
        "    db.execute('INSERT INTO amounts VALUES (-1)')\n"
    )
    with pytest.raises(SafetyGateError, match="integrity check failed for app: CHECK"):
        run_sqlite_safety_gate(
            [DatabaseSpec("app", live)],
            tmp_path / "backup",
            tmp_path / "staging",
            migration_command=CommandSpec(argv=(sys.executable, str(migration))),
            smoke_commands=[
                CommandSpec(
                    argv=(
                        sys.executable,
                        "-c",
                        f"import pathlib; pathlib.Path({str(marker)!r}).touch()",
                    )
                )
            ],
        )
    assert not marker.exists()
    with closing(sqlite3.connect(live)) as db:
        assert db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == [
            ("source",)
        ]
