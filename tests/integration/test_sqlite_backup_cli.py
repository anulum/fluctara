# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SQLite backup CLI integration tests

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from fluctara.cli import main


def _make_user_db(path: Path) -> None:
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE users (id TEXT PRIMARY KEY, email TEXT NOT NULL)")
        conn.execute("INSERT INTO users (id, email) VALUES ('u1', 'user@example.test')")
        conn.commit()


def _email_from(path: Path) -> str:
    with sqlite3.connect(path) as conn:
        row = conn.execute("SELECT email FROM users WHERE id = 'u1'").fetchone()
    assert row is not None
    return str(row[0])


def test_sqlite_backup_verify_and_restore_cli_roundtrip(tmp_path: Path) -> None:
    """The operator CLI creates, verifies, and restores a real SQLite backup."""
    source = tmp_path / "auth.db"
    backup_root = tmp_path / "backups"
    restored = tmp_path / "restore" / "auth.db"
    _make_user_db(source)

    assert (
        main(
            [
                "ops",
                "sqlite-backup",
                "--reason",
                "predeploy",
                "--backup-root",
                str(backup_root),
                "--database",
                f"auth={source}",
            ]
        )
        == 0
    )

    manifest = backup_root / "manifest.json"
    assert manifest.exists()
    manifest_body = json.loads(manifest.read_text())
    assert manifest_body["reason"] == "predeploy"
    assert manifest_body["schema_version"] == 1
    assert manifest_body["entries"][0]["role"] == "auth"
    assert manifest_body["entries"][0]["integrity_check"] == "ok"

    assert main(["ops", "sqlite-verify-backup", "--manifest", str(manifest)]) == 0
    assert (
        main(
            [
                "ops",
                "sqlite-restore",
                "--manifest",
                str(manifest),
                "--target",
                f"auth={restored}",
            ]
        )
        == 0
    )
    assert _email_from(restored) == "user@example.test"


def test_sqlite_verify_cli_rejects_tampered_backup(tmp_path: Path) -> None:
    """The verifier fails closed when a backed-up database file changes."""
    source = tmp_path / "auth.db"
    backup_root = tmp_path / "backups"
    _make_user_db(source)
    assert (
        main(
            [
                "ops",
                "sqlite-backup",
                "--backup-root",
                str(backup_root),
                "--database",
                f"auth={source}",
            ]
        )
        == 0
    )
    manifest = backup_root / "manifest.json"
    backup_path = Path(json.loads(manifest.read_text())["entries"][0]["backup_path"])
    with backup_path.open("ab") as handle:
        handle.write(b"tamper")

    assert main(["ops", "sqlite-verify-backup", "--manifest", str(manifest)]) == 1


def test_sqlite_restore_cli_refuses_to_overwrite_without_replace(tmp_path: Path) -> None:
    """Restore requires an explicit replace flag before overwriting a database."""
    source = tmp_path / "auth.db"
    backup_root = tmp_path / "backups"
    target = tmp_path / "target.db"
    _make_user_db(source)
    _make_user_db(target)
    assert (
        main(
            [
                "ops",
                "sqlite-backup",
                "--backup-root",
                str(backup_root),
                "--database",
                f"auth={source}",
            ]
        )
        == 0
    )

    assert (
        main(
            [
                "ops",
                "sqlite-restore",
                "--manifest",
                str(backup_root / "manifest.json"),
                "--target",
                f"auth={target}",
            ]
        )
        == 1
    )
