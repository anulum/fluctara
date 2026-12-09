# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — User statistics ops command tests
"""``fluctara ops user-statistics-snapshot`` through the real command-line entry point."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.cli import main
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, UserStatisticsSnapshotRecord


def _stores(tmp_path: Path) -> tuple[Path, Path]:
    auth = tmp_path / "auth.db"
    conn = sqlite3.connect(auth)
    with conn:
        conn.execute("CREATE TABLE users (id TEXT PRIMARY KEY, email TEXT, email_verified_at TEXT)")
        conn.execute("INSERT INTO users VALUES ('u1', 'team@example.test', '2026-12-01')")
        conn.execute("INSERT INTO users VALUES ('u2', 'guest@example.test', NULL)")
    conn.close()
    billing = tmp_path / "billing.db"
    conn = sqlite3.connect(billing)
    with conn:
        conn.execute("CREATE TABLE grants (email TEXT PRIMARY KEY, reason TEXT)")
        conn.execute("INSERT INTO grants VALUES ('team@example.test', 'permanent_author_grant')")
    conn.close()
    return auth, billing


def test_the_command_writes_the_day_into_the_application_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The real entry point counts the configured stores and stores one snapshot row."""
    auth, billing = _stores(tmp_path)
    engine = create_engine(sqlite_url_for_path(tmp_path / "app.db"))
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(billing))
    monkeypatch.setattr("fluctara.db.engine.get_session", sessions)

    assert main(["ops", "user-statistics-snapshot"]) == 0

    printed = json.loads(capsys.readouterr().out)
    assert printed["created"] is True
    assert printed["accounts_external"] == 1
    with Session(engine) as db:
        rows = db.query(UserStatisticsSnapshotRecord).all()
    engine.dispose()
    assert [(row.accounts_total, row.accounts_internal) for row in rows] == [(2, 1)]


def test_the_command_fails_closed_without_its_stores(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Missing stores end the command with status 2 before any database is touched."""
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "absent-auth.db"))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "absent-billing.db"))

    def _no_session() -> Session:
        raise AssertionError("no database session may be opened without both stores")

    monkeypatch.setattr("fluctara.db.engine.get_session", _no_session)

    assert main(["ops", "user-statistics-snapshot"]) == 2
    assert "store not found" in capsys.readouterr().err


def test_stores_in_a_directory_with_url_delimiters_are_read_where_they_are(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A ``?`` or ``#`` in the store paths neither truncates them nor creates a stray file.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Parent of a directory whose name carries URL delimiters (no ``?`` on Windows).
    monkeypatch : pytest.MonkeyPatch
        Fixture that points the command at the stores.
    capsys : pytest.CaptureFixture[str]
        Captures the printed counts.
    """
    stores = tmp_path / ("stores %3F#" + ("?" if os.name != "nt" else ""))
    stores.mkdir()
    auth, billing = _stores(stores)
    engine = create_engine(sqlite_url_for_path(tmp_path / "app.db"))
    Base.metadata.create_all(engine)
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(billing))
    monkeypatch.setattr("fluctara.db.engine.get_session", sessionmaker(bind=engine))

    assert main(["ops", "user-statistics-snapshot"]) == 0

    assert json.loads(capsys.readouterr().out)["accounts_external"] == 1
    engine.dispose()
    assert sorted(path.name for path in tmp_path.iterdir()) == ["app.db", stores.name]
    assert sorted(path.name for path in stores.iterdir()) == ["auth.db", "billing.db"]
