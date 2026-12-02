# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Alembic test configuration tests
"""Migration tests migrate the database they name, whatever the session's database is."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from tests.alembic_support import REPOSITORY, alembic_config
from tests.conftest import _sqlite_database_url


def _tables(database: Path) -> set[str]:
    """Return the table names of a SQLite database file."""
    with closing(sqlite3.connect(database)) as connection:
        rows = connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        return {str(row[0]) for row in rows}


def test_upgrade_reaches_the_named_database_while_the_session_url_points_elsewhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run every revision on the named file and leave the session database untouched.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable directory for both databases.
    monkeypatch : pytest.MonkeyPatch
        Fixture that points ``FLUCTARA_DB_URL`` at a different database.
    """
    session_database = tmp_path / "session.db"
    monkeypatch.setenv("FLUCTARA_DB_URL", f"sqlite:///{session_database}")
    target = tmp_path / "target.db"

    command.upgrade(alembic_config(f"sqlite:///{target}"), "head")

    assert {"users", "alembic_version"} <= _tables(target)
    assert not session_database.exists()


def test_sqlalchemy_url_alone_loses_to_the_session_url(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Show the precedence the helper exists for: ``env.py`` prefers ``FLUCTARA_DB_URL``.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable directory for both databases.
    monkeypatch : pytest.MonkeyPatch
        Fixture that points ``FLUCTARA_DB_URL`` at a different database.
    """
    session_database = tmp_path / "session.db"
    monkeypatch.setenv("FLUCTARA_DB_URL", f"sqlite:///{session_database}")
    target = tmp_path / "target.db"
    config = Config(str(REPOSITORY / "alembic.ini"))
    config.set_main_option("script_location", str(REPOSITORY / "src/fluctara/db/migrations"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{target}")

    command.upgrade(config, "head")

    assert "users" in _tables(session_database)
    assert not target.exists()


def test_a_url_with_a_percent_sign_reaches_its_database(tmp_path: Path) -> None:
    """Migrate a database whose URL carries ``%``, which ``sqlalchemy.url`` would refuse.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable parent of a directory whose name needs escaping.
    """
    directory = tmp_path / "escaped %3F path"
    directory.mkdir()
    database = directory / "fluctara.db"
    url = _sqlite_database_url(database)
    assert "%" in url
    with pytest.raises(ValueError, match="interpolation"):
        Config(str(REPOSITORY / "alembic.ini")).set_main_option("sqlalchemy.url", url)

    command.upgrade(alembic_config(url), "head")

    assert "users" in _tables(database)
