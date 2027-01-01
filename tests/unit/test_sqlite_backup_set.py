# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Online backup consistency across SQLite databases
"""Check committed states of the whole backup through the operator API."""

from __future__ import annotations

import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest

from fluctara.ops.sqlite_backup import (
    BackupError,
    DatabaseSpec,
    create_sqlite_backups,
    restore_sqlite_backups,
    verify_backup_manifest,
)


def test_backup_takes_one_committed_view_of_both_files(tmp_path: Path) -> None:
    """The app commits first, so a pair of app 1 and rights 2 never existed."""
    app = tmp_path / "main.db"
    rights = tmp_path / "rights.db"
    backup = tmp_path / "backup"
    roles = [DatabaseSpec("app", app), DatabaseSpec("rights", rights)]
    with closing(sqlite3.connect(app)) as writer, closing(sqlite3.connect(rights)) as gate:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        assert gate.execute("PRAGMA journal_mode=DELETE").fetchone() == ("delete",)
        for db in (writer, gate):
            with db:
                db.execute("CREATE TABLE revisions (id INTEGER PRIMARY KEY)")
                db.execute("INSERT INTO revisions VALUES (1)")
        with ThreadPoolExecutor(max_workers=1) as pool:
            with gate:
                gate.execute("BEGIN EXCLUSIVE")
                gate.execute("INSERT INTO revisions VALUES (2)")
                task = pool.submit(create_sqlite_backups, roles, backup)
                # A sequential copy exposes the first file while the second is locked.
                # Release the lock even when neither file has appeared.
                until = time.monotonic() + 0.65
                while not (backup / "app.sqlite3").exists() and time.monotonic() < until:
                    time.sleep(0.005)
                with writer:
                    writer.execute("INSERT INTO revisions VALUES (2)")
            manifest = task.result(timeout=15)
    verify_backup_manifest(manifest)
    restored = [DatabaseSpec(item.role, tmp_path / "restored" / item.path.name) for item in roles]
    restore_sqlite_backups(manifest, restored)
    for item in restored:
        with closing(sqlite3.connect(item.path)) as database:
            assert database.execute("SELECT id FROM revisions ORDER BY id").fetchall() == [
                (1,),
                (2,),
            ]


def test_unavailable_later_source_leaves_no_partial_set(tmp_path: Path) -> None:
    """An operator can retry in the same empty directory after a missing source returns."""
    app = tmp_path / "app.db"
    rights = tmp_path / "rights.db"
    backup = tmp_path / "backup"
    with closing(sqlite3.connect(app)) as db:
        db.execute("CREATE TABLE items (id INTEGER PRIMARY KEY)")
    specs = [DatabaseSpec("app", app), DatabaseSpec("rights", rights)]
    with pytest.raises(BackupError, match="source database does not exist"):
        create_sqlite_backups(specs, backup)
    assert not (backup / "app.sqlite3").exists()
    assert not (backup / "manifest.json").exists()
    with closing(sqlite3.connect(rights)) as db:
        db.execute("CREATE TABLE grants (id INTEGER PRIMARY KEY)")
    verify_backup_manifest(create_sqlite_backups(specs, backup))


def test_busy_file_exhausts_the_snapshot_budget_without_publication(tmp_path: Path) -> None:
    """Busy sources must leave no manifest, no orphan copies and no lingering read locks."""
    first = tmp_path / "first.db"
    second = tmp_path / "second.db"
    backup = tmp_path / "backup"
    specs = [DatabaseSpec("app", first), DatabaseSpec("rights", second)]
    with (
        closing(sqlite3.connect(first, timeout=0)) as app,
        closing(sqlite3.connect(second)) as rights,
    ):
        for db in (app, rights):
            db.execute("CREATE TABLE grants (id INTEGER PRIMARY KEY)")
        with rights:
            rights.execute("BEGIN EXCLUSIVE")
            with pytest.raises(BackupError, match="common snapshot"):
                create_sqlite_backups(specs, backup)
            assert not list(backup.iterdir())
            with app:
                app.execute("BEGIN EXCLUSIVE")
                app.execute("INSERT INTO grants VALUES (1)")
    verify_backup_manifest(create_sqlite_backups(specs, backup))


def test_backup_waits_for_a_pause_of_a_writer_that_commits_without_rest(tmp_path: Path) -> None:
    """A busy service costs the backup some attempts, not the release that asked for it."""
    stores = [tmp_path / f"store{number}.db" for number in range(9)]
    for store in stores:
        with closing(sqlite3.connect(store)) as database, database:
            database.execute("PRAGMA journal_mode=WAL")
            database.execute("CREATE TABLE marker (value INTEGER)")
            database.execute("INSERT INTO marker VALUES (0)")
    writing = threading.Event()

    def write() -> int:
        """Commit to the last store for half a second without a pause."""
        value = 0
        with closing(sqlite3.connect(stores[-1], autocommit=True)) as database:
            database.execute("PRAGMA synchronous=OFF")
            until = time.monotonic() + 0.5
            while time.monotonic() < until:
                value += 1
                database.execute("UPDATE marker SET value = ?", (value,))
                writing.set()
        return value

    specs = [DatabaseSpec(store.stem, store) for store in stores]
    with ThreadPoolExecutor(max_workers=1) as pool:
        written = pool.submit(write)
        assert writing.wait(timeout=120)
        manifest = create_sqlite_backups(specs, tmp_path / "backup")
        assert written.result(timeout=120) > 0
    verify_backup_manifest(manifest)
