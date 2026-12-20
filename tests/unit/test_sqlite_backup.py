# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SQLite backup safety tests

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from fluctara.ops.sqlite_backup import (
    BackupError,
    DatabaseSpec,
    create_sqlite_backups,
    parse_database_spec,
    restore_sqlite_backups,
    sha256_file,
    sqlite_integrity_check,
    verify_backup_manifest,
)


def _make_db(path: Path, *, label: str = "original") -> None:
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("CREATE TABLE records (id TEXT PRIMARY KEY, label TEXT NOT NULL)")
        conn.execute("INSERT INTO records (id, label) VALUES ('r1', ?)", (label,))
        conn.commit()


def _label(path: Path) -> str:
    with closing(sqlite3.connect(path)) as conn:
        row = conn.execute("SELECT label FROM records WHERE id = 'r1'").fetchone()
    assert row is not None
    return str(row[0])


@pytest.mark.parametrize("value", ["", "auth", "=auth.db", "auth=", "9auth=/tmp/a.db"])
def test_parse_database_spec_rejects_unsafe_cli_values(value: str) -> None:
    """Database role/path parsing fails closed for malformed operator input."""
    with pytest.raises(BackupError):
        parse_database_spec(value)


def test_create_sqlite_backups_requires_at_least_one_database(tmp_path: Path) -> None:
    """A backup run without databases is rejected instead of writing an empty manifest."""
    with pytest.raises(BackupError, match="at least one"):
        create_sqlite_backups([], tmp_path)


def test_create_sqlite_backups_rejects_duplicate_roles(tmp_path: Path) -> None:
    """Duplicate roles would make restore ambiguous, so they are rejected."""
    db = tmp_path / "auth.db"
    _make_db(db)
    spec = DatabaseSpec("auth", db)
    with pytest.raises(BackupError, match="duplicate"):
        create_sqlite_backups([spec, spec], tmp_path / "backup")


def test_create_sqlite_backups_rejects_missing_or_invalid_sources(tmp_path: Path) -> None:
    """Missing and non-SQLite source files never produce a manifest."""
    with pytest.raises(BackupError, match="does not exist"):
        create_sqlite_backups([DatabaseSpec("auth", tmp_path / "missing.db")], tmp_path / "b1")

    text_file = tmp_path / "not-sqlite.db"
    text_file.write_text("not a sqlite database")
    with pytest.raises(BackupError, match="integrity check"):
        create_sqlite_backups([DatabaseSpec("auth", text_file)], tmp_path / "b2")


def test_create_sqlite_backups_refuses_source_as_backup_target(tmp_path: Path) -> None:
    """The backup file cannot resolve to the source database path."""
    source = tmp_path / "auth.sqlite3"
    _make_db(source)
    with pytest.raises(BackupError, match="cannot be the source"):
        create_sqlite_backups([DatabaseSpec("auth", source)], tmp_path)


def test_create_sqlite_backups_removes_stale_temporary_file(tmp_path: Path) -> None:
    """A stale temp file from an interrupted run is removed before backup."""
    source = tmp_path / "auth.db"
    backup_root = tmp_path / "backup"
    backup_root.mkdir()
    stale = backup_root / ".auth.sqlite3.tmp"
    stale.write_text("stale")
    _make_db(source)

    manifest = create_sqlite_backups([DatabaseSpec("auth", source)], backup_root)

    assert manifest.exists()
    assert not stale.exists()


def test_create_sqlite_backups_refuses_to_overwrite_existing_backup_root(
    tmp_path: Path,
) -> None:
    """A backup run is append-only; operators must use a fresh timestamped root."""
    source = tmp_path / "auth.db"
    backup_root = tmp_path / "backup"
    _make_db(source)
    create_sqlite_backups([DatabaseSpec("auth", source)], backup_root)

    with pytest.raises(BackupError, match="already exists"):
        create_sqlite_backups([DatabaseSpec("auth", source)], backup_root)


def test_create_sqlite_backups_refuses_orphaned_existing_backup_file(
    tmp_path: Path,
) -> None:
    """A leftover role backup file without a manifest is not overwritten."""
    source = tmp_path / "auth.db"
    backup_root = tmp_path / "backup"
    backup_root.mkdir()
    _make_db(source)
    (backup_root / "auth.sqlite3").write_text("orphaned previous backup")

    with pytest.raises(BackupError, match="backup file already exists"):
        create_sqlite_backups([DatabaseSpec("auth", source)], backup_root)


def test_verify_backup_manifest_rejects_schema_empty_missing_size_and_integrity(
    tmp_path: Path,
) -> None:
    """Manifest verification fails closed for schema, file, size, and SQLite errors."""
    db = tmp_path / "auth.db"
    backup_root = tmp_path / "backup"
    _make_db(db)
    manifest = create_sqlite_backups([DatabaseSpec("auth", db)], backup_root)
    body = json.loads(manifest.read_text())
    entry = body["entries"][0]

    bad_schema = tmp_path / "bad_schema.json"
    bad_schema.write_text(json.dumps({**body, "schema_version": 999}))
    with pytest.raises(BackupError, match="unsupported"):
        verify_backup_manifest(bad_schema)

    empty = tmp_path / "empty.json"
    empty.write_text(json.dumps({**body, "entries": []}))
    with pytest.raises(BackupError, match="no entries"):
        verify_backup_manifest(empty)

    missing = tmp_path / "missing.json"
    missing_entry = {**entry, "backup_path": str(tmp_path / "gone.db")}
    missing.write_text(json.dumps({**body, "entries": [missing_entry]}))
    with pytest.raises(BackupError, match="missing"):
        verify_backup_manifest(missing)

    wrong_size = tmp_path / "wrong_size.json"
    wrong_size.write_text(json.dumps({**body, "entries": [{**entry, "size_bytes": 1}]}))
    with pytest.raises(BackupError, match="size mismatch"):
        verify_backup_manifest(wrong_size)

    bad_sqlite = tmp_path / "bad_sqlite.db"
    bad_sqlite.write_text("not sqlite")
    bad_sqlite_entry = {
        **entry,
        "backup_path": str(bad_sqlite),
        "size_bytes": bad_sqlite.stat().st_size,
        "sha256": entry["sha256"],
    }
    bad_integrity = tmp_path / "bad_integrity.json"
    bad_integrity.write_text(json.dumps({**body, "entries": [bad_sqlite_entry]}))
    with pytest.raises(BackupError, match="checksum mismatch"):
        verify_backup_manifest(bad_integrity)


@pytest.mark.parametrize(
    "body, message",
    [
        ([], "JSON object"),
        ({}, "schema_version"),
        ({"schema_version": 1, "created_at": 1}, "created_at"),
        ({"schema_version": 1, "created_at": "now", "host": 1}, "host"),
        ({"schema_version": 1, "created_at": "now", "host": "h", "reason": 1}, "reason"),
        (
            {"schema_version": 1, "created_at": "now", "host": "h", "reason": "r"},
            "entries",
        ),
        (
            {"schema_version": 1, "created_at": "now", "host": "h", "reason": "r", "entries": [1]},
            "entry",
        ),
        (
            {
                "schema_version": 1,
                "created_at": "now",
                "host": "h",
                "reason": "r",
                "entries": [{"role": 1}],
            },
            "role",
        ),
        (
            {
                "schema_version": 1,
                "created_at": "now",
                "host": "h",
                "reason": "r",
                "entries": [
                    {
                        "role": "auth",
                        "source_path": "s",
                        "backup_path": "b",
                        "sha256": "x",
                        "integrity_check": "ok",
                    }
                ],
            },
            "size_bytes",
        ),
    ],
)
def test_verify_backup_manifest_rejects_malformed_manifest_shapes(
    tmp_path: Path,
    body: object,
    message: str,
) -> None:
    """Malformed manifests never pass verification."""
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(body))
    with pytest.raises(BackupError, match=message):
        verify_backup_manifest(manifest)


def test_verify_backup_manifest_rejects_unreadable_json(tmp_path: Path) -> None:
    """The manifest must be readable JSON."""
    manifest = tmp_path / "manifest.json"
    manifest.write_text("{")
    with pytest.raises(BackupError, match="readable JSON"):
        verify_backup_manifest(manifest)


def test_restore_requires_all_roles_and_rejects_duplicate_targets(tmp_path: Path) -> None:
    """Restore drills must map every role exactly once."""
    auth = tmp_path / "auth.db"
    app = tmp_path / "app.db"
    _make_db(auth)
    _make_db(app)
    manifest = create_sqlite_backups(
        [DatabaseSpec("auth", auth), DatabaseSpec("app", app)],
        tmp_path / "backup",
    )

    with pytest.raises(BackupError, match="missing"):
        restore_sqlite_backups(manifest, [DatabaseSpec("auth", tmp_path / "restored-auth.db")])

    with pytest.raises(BackupError, match="duplicate"):
        restore_sqlite_backups(
            manifest,
            [
                DatabaseSpec("auth", tmp_path / "one.db"),
                DatabaseSpec("auth", tmp_path / "two.db"),
            ],
        )


def test_restore_replace_atomically_overwrites_existing_target(tmp_path: Path) -> None:
    """The explicit replace flag allows a verified backup to replace a target."""
    source = tmp_path / "source.db"
    target = tmp_path / "target.db"
    _make_db(source, label="source")
    _make_db(target, label="target")
    manifest = create_sqlite_backups([DatabaseSpec("auth", source)], tmp_path / "backup")

    restore_sqlite_backups(manifest, [DatabaseSpec("auth", target)], replace=True)

    assert _label(target) == "source"


def test_restore_replace_removes_uncheckpointed_wal_and_shm_sidecars(tmp_path: Path) -> None:
    """Restoring over a WAL database removes post-backup -wal/-shm/-journal sidecars."""
    target = tmp_path / "target.db"
    conn = sqlite3.connect(target)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA wal_autocheckpoint=0")
        conn.execute("CREATE TABLE records (id TEXT PRIMARY KEY, label TEXT NOT NULL)")
        conn.execute("INSERT INTO records (id, label) VALUES ('r1', 'before_backup')")
        conn.commit()

        manifest = create_sqlite_backups([DatabaseSpec("auth", target)], tmp_path / "backup")

        conn.execute("UPDATE records SET label = 'post_backup_wal' WHERE id = 'r1'")
        conn.execute("INSERT INTO records (id, label) VALUES ('r2', 'uncheckpointed')")
        conn.commit()
        wal_path = Path(f"{target}-wal")
        shm_path = Path(f"{target}-shm")
        assert wal_path.exists() and wal_path.stat().st_size > 0
        db_snapshot = target.read_bytes()
        wal_snapshot = wal_path.read_bytes()
    finally:
        conn.close()

    # Restore pre-close DB + uncheckpointed WAL so SQLite replays post_backup_wal on open.
    target.write_bytes(db_snapshot)
    wal_path.write_bytes(wal_snapshot)
    assert _label(target) == "post_backup_wal"

    # Also plant stale -shm and -journal sidecars from an interrupted writer before restore.
    wal_path.write_bytes(wal_snapshot)
    shm_path.write_bytes(b"stale-shm")
    journal_path = Path(f"{target}-journal")
    journal_path.write_bytes(b"stale-journal")

    restore_sqlite_backups(manifest, [DatabaseSpec("auth", target)], replace=True)

    assert not wal_path.exists()
    assert not shm_path.exists()
    assert not journal_path.exists()
    assert sqlite_integrity_check(target) == "ok"
    assert _label(target) == "before_backup"
    with closing(sqlite3.connect(target)) as restored:
        count = restored.execute("SELECT COUNT(*) FROM records").fetchone()
    assert count == (1,)


def test_sqlite_integrity_check_rejects_non_sqlite_file(tmp_path: Path) -> None:
    """SQLite integrity checks fail closed for non-database files."""
    not_sqlite = tmp_path / "plain.txt"
    not_sqlite.write_text("plain text")
    with pytest.raises(BackupError, match="could not open"):
        sqlite_integrity_check(not_sqlite)


def _journal_mode(path: Path) -> str:
    with closing(sqlite3.connect(path)) as conn:
        return str(conn.execute("PRAGMA journal_mode").fetchone()[0])


def test_restore_gives_a_wal_source_its_wal_mode_back(tmp_path: Path) -> None:
    """End to end for one role: a WAL database backs up as a rollback file and restores as WAL."""
    source = tmp_path / "rights.db"
    _make_db(source, label="wal-source")
    with closing(sqlite3.connect(source)) as conn:
        assert conn.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    plain = tmp_path / "auth.db"
    _make_db(plain, label="rollback-source")

    manifest_path = create_sqlite_backups(
        [DatabaseSpec("rights", source), DatabaseSpec("auth", plain)], tmp_path / "backup"
    )
    entries = {e["role"]: e for e in json.loads(manifest_path.read_text())["entries"]}
    assert entries["rights"]["journal_mode"] == "wal"
    assert entries["auth"]["journal_mode"] == "delete"
    assert _journal_mode(Path(entries["rights"]["backup_path"])) == "delete"

    targets = tmp_path / "restored"
    restore_sqlite_backups(
        manifest_path,
        [
            DatabaseSpec("rights", targets / "rights.db"),
            DatabaseSpec("auth", targets / "auth.db"),
        ],
    )
    assert _journal_mode(targets / "rights.db") == "wal"
    assert _label(targets / "rights.db") == "wal-source"
    assert _journal_mode(targets / "auth.db") == "delete"


def test_a_manifest_without_a_journal_mode_restores_as_written(tmp_path: Path) -> None:
    """Backups written before the field existed keep the earlier behaviour."""
    source = tmp_path / "app.db"
    _make_db(source)
    with closing(sqlite3.connect(source)) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
    manifest_path = create_sqlite_backups([DatabaseSpec("app", source)], tmp_path / "backup")
    body = json.loads(manifest_path.read_text())
    del body["entries"][0]["journal_mode"]
    manifest_path.write_text(json.dumps(body))

    restore_sqlite_backups(manifest_path, [DatabaseSpec("app", tmp_path / "restored.db")])
    assert _journal_mode(tmp_path / "restored.db") == "delete"


@pytest.mark.parametrize("mode", ["fast", 5, ["wal"]])
def test_verify_backup_manifest_rejects_an_unknown_journal_mode(
    tmp_path: Path, mode: object
) -> None:
    source = tmp_path / "app.db"
    _make_db(source)
    manifest_path = create_sqlite_backups([DatabaseSpec("app", source)], tmp_path / "backup")
    body = json.loads(manifest_path.read_text())
    body["entries"][0]["journal_mode"] = mode
    manifest_path.write_text(json.dumps(body))
    with pytest.raises(BackupError, match="journal_mode must be a SQLite journal mode"):
        verify_backup_manifest(manifest_path)


def _damage_index(path: Path) -> None:
    """Change one table value while retaining the original value in the unique index."""
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE amounts (label TEXT UNIQUE)")
        conn.execute("INSERT INTO amounts VALUES ('original index key')")
    data = path.read_bytes()
    assert data.count(b"original index key") == 2
    path.write_bytes(data.replace(b"original index key", b"modified index key", 1))
    assert "missing from index" in sqlite_integrity_check(path)


def test_bad_source_cannot_be_backed_up(tmp_path: Path) -> None:
    """An integrity report with errors prevents publication of a backup."""
    source = tmp_path / "db"
    _damage_index(source)
    root = tmp_path / "backup"
    with pytest.raises(BackupError, match="source database failed integrity check"):
        create_sqlite_backups([DatabaseSpec("app", source)], root)
    assert not (root / "app.sqlite3").exists()
    assert not (root / "manifest.json").exists()


def test_matching_digest_cannot_authorise_a_corrupt_restore(tmp_path: Path) -> None:
    """A matching size and digest do not establish SQLite consistency."""
    source = tmp_path / "source.db"
    _make_db(source)
    manifest = create_sqlite_backups([DatabaseSpec("app", source)], tmp_path / "backup")
    body = json.loads(manifest.read_text())
    entry = body["entries"][0]
    backup = Path(entry["backup_path"])
    _damage_index(backup)
    entry.update(size_bytes=backup.stat().st_size, sha256=sha256_file(backup))
    manifest.write_text(json.dumps(body))
    target = tmp_path / "target.db"
    _make_db(target, label="preserved")
    with pytest.raises(
        BackupError, match="sqlite integrity check failed for app: .*missing from index"
    ):
        restore_sqlite_backups(manifest, [DatabaseSpec("app", target)], replace=True)
    assert _label(target) == "preserved"


def test_bad_snapshot_cannot_replace_target(tmp_path: Path) -> None:
    """CHECK constraints can be skipped on read-only connections. Validate the writable copy."""
    source = tmp_path / "source.db"
    _make_db(source)
    manifest = create_sqlite_backups([DatabaseSpec("app", source)], tmp_path / "backup")
    body = json.loads(manifest.read_text())
    entry = body["entries"][0]
    backup = Path(entry["backup_path"])
    with closing(sqlite3.connect(backup)) as db, db:
        db.execute("CREATE TABLE amounts (qty INTEGER CHECK (qty > 0))")
        db.execute("PRAGMA ignore_check_constraints=ON")
        db.execute("INSERT INTO amounts VALUES (-1)")
    entry.update(size_bytes=backup.stat().st_size, sha256=sha256_file(backup))
    manifest.write_text(json.dumps(body))
    target = tmp_path / "target.db"
    _make_db(target, label="preserved")
    with pytest.raises(BackupError, match="integrity check failed|failed integrity check"):
        restore_sqlite_backups(manifest, [DatabaseSpec("app", target)], replace=True)
    assert _label(target) == "preserved"
    assert not (tmp_path / ".target.db.tmp").exists()
