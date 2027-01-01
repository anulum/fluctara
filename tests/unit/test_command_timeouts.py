# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Time limits for channel films and SQLite rehearsals
"""Exercise command deadlines with blocked media input and a locked staging database."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from threading import Timer

import pytest

from fluctara.audiovisual.film_render import (
    FilmRenderError,
    encode_platform_derivative,
    probe_media,
)
from fluctara.ops.sqlite_backup import DatabaseSpec, verify_backup_manifest
from fluctara.ops.sqlite_safety_gate import CommandSpec, SafetyGateError, run_sqlite_safety_gate


@pytest.mark.parametrize("tool", ["ffmpeg", "ffprobe"])
def test_stalled_film_input_stops_the_program(tmp_path: Path, tool: str) -> None:
    """Hold a real input pipe open without handing the reader a frame."""
    source = tmp_path / "waiting.mkv"
    destination = tmp_path / "upload.mp4"
    os.mkfifo(source)
    with source.open("r+b", buffering=0) as stream:
        # Release the reader even if a regression removes its deadline.
        release = Timer(5.0, stream.close)
        release.start()
        try:
            with pytest.raises(FilmRenderError, match=rf"{tool} timed out") as error:
                if tool == "ffmpeg":
                    encode_platform_derivative(source, destination, timeout_seconds=0.25)
                else:
                    probe_media(source, timeout_seconds=0.25)
        finally:
            release.cancel()
            release.join()
    assert isinstance(error.value.__cause__, subprocess.TimeoutExpired)
    assert error.value.__cause__.timeout == 0.25
    assert not destination.exists()


@pytest.mark.parametrize("migration", [True, False], ids=["migration", "smoke"])
def test_locked_staging_database_stops_the_rehearsal(tmp_path: Path, migration: bool) -> None:
    """A second writer times out before the next check can run or live data can change."""
    live = tmp_path / "live.db"
    with closing(sqlite3.connect(live)) as db, db:
        db.execute("CREATE TABLE items (id INTEGER PRIMARY KEY)")
        db.execute("INSERT INTO items VALUES (1)")
    original = live.read_bytes()
    backup = tmp_path / "backup"
    staging = tmp_path / "staging"
    later = tmp_path / "next-check"
    lock = (
        "import os, sqlite3\n"
        "path = os.environ['FLUCTARA_GATE_DB_APP']\n"
        "first = sqlite3.connect(path)\n"
        "first.execute('BEGIN IMMEDIATE')\n"
        "with sqlite3.connect(path, timeout=5) as second:\n"
        "    second.execute('INSERT INTO items VALUES (2)')\n"
    )
    blocked = CommandSpec(argv=(sys.executable, "-c", lock), timeout_seconds=1.0)
    following = CommandSpec(
        argv=(
            sys.executable,
            "-c",
            "import pathlib, sys; pathlib.Path(sys.argv[1]).touch()",
            str(later),
        )
    )
    with pytest.raises(SafetyGateError, match="safety gate command timed out") as error:
        run_sqlite_safety_gate(
            [DatabaseSpec("app", live)],
            backup,
            staging,
            migration_command=blocked if migration else None,
            smoke_commands=[following] if migration else [blocked, following],
        )
    assert isinstance(error.value.__cause__, subprocess.TimeoutExpired)
    assert error.value.__cause__.timeout == 1.0
    assert "INSERT INTO" not in str(error.value)
    assert not later.exists()
    assert live.read_bytes() == original
    verify_backup_manifest(backup / "manifest.json")
    with closing(sqlite3.connect(staging / "app.sqlite3", timeout=0)) as restored, restored:
        restored.execute("BEGIN IMMEDIATE")
        assert restored.execute("SELECT id FROM items").fetchall() == [(1,)]


@pytest.mark.parametrize("seconds", [True, 0.0, -1.0, float("nan"), float("inf"), 3601.0])
def test_invalid_or_excessive_deadlines_are_refused(tmp_path: Path, seconds: float) -> None:
    """Reject unusable deadlines before attempting any command."""
    missing = tmp_path / "missing.mkv"
    with pytest.raises(FilmRenderError, match="timeout"):
        probe_media(missing, timeout_seconds=seconds)
    with pytest.raises(FilmRenderError, match="timeout"):
        encode_platform_derivative(missing, tmp_path / "out.mp4", timeout_seconds=seconds)
    with pytest.raises(SafetyGateError, match="timeout"):
        CommandSpec(argv=(sys.executable, "-V"), timeout_seconds=seconds)


def test_a_probe_failure_is_distinct_from_a_timeout(tmp_path: Path) -> None:
    """Keep the original refusal when FFprobe finishes but rejects its input."""
    damaged = tmp_path / "incomplete.mkv"
    damaged.touch()
    with pytest.raises(FilmRenderError, match="ffprobe failed for") as error:
        probe_media(damaged, timeout_seconds=900)
    assert isinstance(error.value.__cause__, subprocess.CalledProcessError)
    assert str(damaged) in str(error.value)


def test_finished_migration_still_requires_a_readable_database(tmp_path: Path) -> None:
    """A migration within budget can still leave the staging database unreadable."""
    live = tmp_path / "live.db"
    with closing(sqlite3.connect(live)) as db, db:
        db.execute("CREATE TABLE items (id INTEGER PRIMARY KEY)")
    original = live.read_bytes()
    staging = tmp_path / "staging"
    backup = tmp_path / "backup"
    migration = CommandSpec(
        argv=(
            sys.executable,
            "-c",
            "import os, pathlib\n"
            "pathlib.Path(os.environ['FLUCTARA_GATE_DB_APP']).write_bytes(b'incomplete')",
        ),
        timeout_seconds=10,
    )
    with pytest.raises(SafetyGateError, match="staging database integrity check failed for app"):
        run_sqlite_safety_gate(
            [DatabaseSpec("app", live)], backup, staging, migration_command=migration
        )
    assert (staging / "app.sqlite3").read_bytes() == b"incomplete"
    assert live.read_bytes() == original
    verify_backup_manifest(backup / "manifest.json")
