# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Aggregate user statistics tests
"""Counting against real SQLite stores, the daily append-only snapshot and its public subset."""

from __future__ import annotations

import io
import json
import sqlite3
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import ClauseElement, create_engine, create_mock_engine, delete, text, update
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import Session
from sqlalchemy.sql.base import Executable

from fluctara.db.models import Base, UserStatisticsSnapshotRecord
from fluctara.ops.user_statistics import (
    INTERNAL_GRANT_REASON_PREFIX,
    PUBLIC_STATISTICS_SCHEMA,
    UserStatisticsCounts,
    UserStatisticsUnavailable,
    count_user_statistics,
    public_statistics,
    record_daily_snapshot,
    run_snapshot_command,
)
from tests.alembic_support import alembic_config

_AUTH_USERS = (
    "CREATE TABLE users (id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, "
    "display_name TEXT NOT NULL, password_hash TEXT NOT NULL, created_at TEXT NOT NULL, "
    "email_verified_at TEXT)"
)
_AUTH_PASSKEYS = (
    "CREATE TABLE passkey_credentials (credential_id BLOB PRIMARY KEY, user_id TEXT NOT NULL, "
    "public_key BLOB NOT NULL, sign_count INTEGER NOT NULL, created_at INTEGER NOT NULL)"
)
_BILLING_GRANTS = (
    "CREATE TABLE grants (email TEXT PRIMARY KEY, tier TEXT NOT NULL, reason TEXT NOT NULL, "
    "expires_at TEXT, created_at TEXT NOT NULL)"
)
_BILLING_SUBSCRIPTIONS = (
    "CREATE TABLE subscriptions (subscription_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, "
    "tier TEXT NOT NULL, status TEXT NOT NULL)"
)


def _write(path: Path, statements: list[tuple[str, tuple[object, ...]]]) -> Path:
    conn = sqlite3.connect(path)
    with conn:
        for statement, parameters in statements:
            conn.execute(statement, parameters)
    conn.close()
    return path


def _user(uid: str, email: str, verified: bool) -> tuple[str, tuple[object, ...]]:
    return (
        "INSERT INTO users VALUES (?, ?, 'name', 'hash', '2026-12-01', ?)",
        (uid, email, "2026-12-01" if verified else None),
    )


def _grant(email: str, reason: str) -> tuple[str, tuple[object, ...]]:
    return ("INSERT INTO grants VALUES (?, 'PRO', ?, NULL, '2026-12-01')", (email, reason))


@pytest.fixture
def stores(tmp_path: Path) -> tuple[Path, Path]:
    """An auth store and a billing store with internal, external and orphan rows."""
    auth = _write(
        tmp_path / "auth.db",
        [
            (_AUTH_USERS, ()),
            (_AUTH_PASSKEYS, ()),
            _user("u-owner", "owner@example.test", True),
            _user("u-author", "author@example.test", False),
            _user("u-ext-1", "first@example.test", True),
            _user("u-ext-2", "second@example.test", False),
            # Two passkeys of one external account count once; the owner's counts too;
            # a passkey whose account is gone counts never.
            ("INSERT INTO passkey_credentials VALUES (x'01', 'u-ext-1', x'aa', 0, 1)", ()),
            ("INSERT INTO passkey_credentials VALUES (x'02', 'u-ext-1', x'bb', 0, 2)", ()),
            ("INSERT INTO passkey_credentials VALUES (x'03', 'u-owner', x'cc', 0, 3)", ()),
            ("INSERT INTO passkey_credentials VALUES (x'04', 'u-gone', x'dd', 0, 4)", ()),
        ],
    )
    billing = _write(
        tmp_path / "billing.db",
        [
            (_BILLING_GRANTS, ()),
            (_BILLING_SUBSCRIPTIONS, ()),
            # Case differs from the account address: the match ignores case.
            _grant("OWNER@example.test", "permanent_owner_admin_grant"),
            _grant("author@example.test", "permanent_author_grant"),
            # A grant that is not a permanent team grant leaves its account external.
            _grant("second@example.test", "launch_promotion"),
            # A permanent grant without an account changes nothing.
            _grant("nobody@example.test", "permanent_author_grant"),
            ("INSERT INTO subscriptions VALUES ('s1', 'u-ext-1', 'PRO', 'active')", ()),
            ("INSERT INTO subscriptions VALUES ('s2', 'u-ext-2', 'PRO', 'trialing')", ()),
            ("INSERT INTO subscriptions VALUES ('s3', 'u-ext-2', 'PRO', 'canceled')", ()),
        ],
    )
    return auth, billing


def test_counts_split_team_accounts_from_external_ones(stores: tuple[Path, Path]) -> None:
    """Team grants make an account internal; everything else is counted as it is stored."""
    counts = count_user_statistics(*stores)

    assert counts == UserStatisticsCounts(
        accounts_total=4,
        accounts_internal=2,
        external_email_verified=1,
        passkey_accounts=2,
        active_subscriptions=2,
    )
    assert counts.accounts_external == 2


def test_only_the_permanent_prefix_marks_an_account_internal(
    stores: tuple[Path, Path],
) -> None:
    """A reason that merely contains the word is not a team grant."""
    auth, billing = stores
    conn = sqlite3.connect(billing)
    with conn:
        conn.execute(
            "UPDATE grants SET reason = 'not_permanent_author' WHERE reason LIKE '%author%'"
        )
    conn.close()

    counts = count_user_statistics(auth, billing)

    assert INTERNAL_GRANT_REASON_PREFIX == "permanent_"
    assert counts.accounts_internal == 1
    assert counts.accounts_external == 3


def test_counting_never_writes_to_the_stores(stores: tuple[Path, Path]) -> None:
    """Both stores are opened read-only: their bytes and their directory stay as they were."""
    auth, billing = stores
    before = {path.name: path.read_bytes() for path in (auth, billing)}
    listing = sorted(path.name for path in auth.parent.iterdir())

    count_user_statistics(auth, billing)

    assert {path.name: path.read_bytes() for path in (auth, billing)} == before
    assert sorted(path.name for path in auth.parent.iterdir()) == listing


def test_missing_optional_tables_count_as_zero(tmp_path: Path) -> None:
    """Stores without passkeys or subscriptions yet still give account counts."""
    auth = _write(tmp_path / "auth.db", [(_AUTH_USERS, ()), _user("u1", "a@example.test", True)])
    billing = _write(tmp_path / "billing.db", [(_BILLING_GRANTS, ())])

    counts = count_user_statistics(auth, billing)

    assert counts.accounts_total == 1
    assert counts.passkey_accounts == 0
    assert counts.active_subscriptions == 0


@pytest.mark.parametrize("missing", ["auth", "billing"])
def test_a_missing_store_refuses_and_is_not_created(tmp_path: Path, missing: str) -> None:
    """No snapshot is taken from half the data, and the absent file is not created."""
    auth = tmp_path / "auth.db"
    billing = tmp_path / "billing.db"
    if missing != "auth":
        _write(auth, [(_AUTH_USERS, ())])
    if missing != "billing":
        _write(billing, [(_BILLING_GRANTS, ())])

    with pytest.raises(UserStatisticsUnavailable, match="store not found"):
        count_user_statistics(auth, billing)

    assert not (tmp_path / f"{missing}.db").exists()


def test_a_store_without_its_required_table_refuses(tmp_path: Path) -> None:
    """An auth store without users, or a billing store without grants, is not counted."""
    empty_auth = _write(tmp_path / "auth.db", [("CREATE TABLE other (x INTEGER)", ())])
    billing = _write(tmp_path / "billing.db", [(_BILLING_GRANTS, ())])
    with pytest.raises(UserStatisticsUnavailable, match="no users table"):
        count_user_statistics(empty_auth, billing)

    auth = _write(tmp_path / "auth2.db", [(_AUTH_USERS, ())])
    empty_billing = _write(tmp_path / "billing2.db", [("CREATE TABLE other (x INTEGER)", ())])
    with pytest.raises(UserStatisticsUnavailable, match="no grants table"):
        count_user_statistics(auth, empty_billing)


def test_a_file_that_is_not_a_database_refuses(tmp_path: Path) -> None:
    """A corrupt store is reported as unavailable, not as zero accounts."""
    auth = tmp_path / "auth.db"
    auth.write_bytes(b"this is not a SQLite database" * 64)
    billing = _write(tmp_path / "billing.db", [(_BILLING_GRANTS, ())])

    with pytest.raises(UserStatisticsUnavailable, match="store query failed"):
        count_user_statistics(auth, billing)


@pytest.fixture
def session() -> Iterator[Session]:
    """A real SQLite session with the full metadata, triggers included."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        yield db
    engine.dispose()


_COUNTS = UserStatisticsCounts(
    accounts_total=5,
    accounts_internal=2,
    external_email_verified=2,
    passkey_accounts=1,
    active_subscriptions=1,
)


def test_one_snapshot_per_utc_day_and_the_first_one_stays(session: Session) -> None:
    """A second run on the same day keeps the first figures; the next day gets its own row."""
    first = record_daily_snapshot(session, _COUNTS, datetime(2026, 12, 4, 0, 15, tzinfo=UTC))
    later = UserStatisticsCounts(9, 2, 7, 7, 7)
    again = record_daily_snapshot(session, later, datetime(2026, 12, 4, 23, 59, tzinfo=UTC))
    next_day = record_daily_snapshot(session, later, datetime(2026, 12, 5, 0, 15, tzinfo=UTC))

    assert first.created is True
    assert again.created is False
    assert again.record.accounts_external == 3
    assert again.record.taken_at == first.record.taken_at
    assert next_day.created is True
    assert next_day.record.taken_on == date(2026, 12, 5)
    assert next_day.record.accounts_external == 7


def test_the_day_is_the_utc_day(session: Session) -> None:
    """A local time just after midnight east of UTC still belongs to the previous UTC day."""
    plus_two = timezone(timedelta(hours=2))
    outcome = record_daily_snapshot(session, _COUNTS, datetime(2026, 12, 5, 0, 30, tzinfo=plus_two))

    assert outcome.record.taken_on == date(2026, 12, 4)


def test_a_naive_time_is_refused(session: Session) -> None:
    """Without a timezone the UTC day is unknown, so nothing is written."""
    with pytest.raises(ValueError, match="timezone-aware"):
        record_daily_snapshot(session, _COUNTS, datetime(2026, 12, 4, 12, 0))

    assert session.query(UserStatisticsSnapshotRecord).count() == 0


@pytest.mark.parametrize(
    "statement",
    [
        update(UserStatisticsSnapshotRecord).values(accounts_total=100, accounts_external=98),
        delete(UserStatisticsSnapshotRecord),
    ],
)
def test_recorded_snapshots_cannot_be_rewritten(session: Session, statement: Executable) -> None:
    """The database refuses UPDATE and DELETE on recorded figures."""
    record_daily_snapshot(session, _COUNTS, datetime(2026, 12, 4, 0, 15, tzinfo=UTC))

    with pytest.raises(DatabaseError, match="append-only"):
        session.execute(statement)
    session.rollback()

    assert session.query(UserStatisticsSnapshotRecord).one().accounts_total == 5


def test_the_partition_of_accounts_is_enforced(session: Session) -> None:
    """Internal and external counts must add up to the total."""
    with pytest.raises(DatabaseError):
        session.execute(
            text(
                "INSERT INTO user_statistics_snapshots VALUES "
                "('2026-12-04', '2026-12-04 00:15:00', 5, 2, 4, 0, 0, 0, 1)"
            )
        )


def test_public_statistics_publish_only_the_external_count(session: Session) -> None:
    """Before any snapshot both values are null; afterwards the newest day is published."""
    assert public_statistics(session) == {
        "as_of": None,
        "registered_users": None,
        "schema": PUBLIC_STATISTICS_SCHEMA,
    }

    record_daily_snapshot(session, _COUNTS, datetime(2026, 12, 3, 0, 15, tzinfo=UTC))
    newer = UserStatisticsCounts(8, 2, 4, 3, 2)
    record_daily_snapshot(session, newer, datetime(2026, 12, 4, 0, 15, tzinfo=UTC))

    assert public_statistics(session) == {
        "as_of": "2026-12-04",
        "registered_users": 6,
        "schema": PUBLIC_STATISTICS_SCHEMA,
    }


def test_the_command_records_once_and_prints_counts_only(
    stores: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    session: Session,
) -> None:
    """The ops command counts the configured stores, writes the day once and prints no address."""
    auth, billing = stores
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(billing))
    monkeypatch.setattr("fluctara.db.engine.get_session", lambda: _Unclosed(session))
    now = datetime(2026, 12, 4, 0, 15, tzinfo=UTC)

    assert run_snapshot_command(now) == 0
    first = json.loads(capsys.readouterr().out)
    assert run_snapshot_command(now) == 0
    second = json.loads(capsys.readouterr().out)

    assert first["created"] is True
    assert second["created"] is False
    assert first["accounts_external"] == 2
    assert first["taken_on"] == "2026-12-04"
    printed = json.dumps(first) + json.dumps(second)
    assert "@" not in printed
    assert "u-ext" not in printed


def test_the_command_reports_an_unavailable_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A missing store ends the command with status 2 and writes nothing."""
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "absent-auth.db"))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "absent-billing.db"))

    assert run_snapshot_command(datetime(2026, 12, 4, tzinfo=UTC)) == 2

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "User statistics unavailable: store not found" in captured.err


class _Unclosed:
    """Session proxy whose close() leaves the shared test session open."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def __getattr__(self, name: str) -> object:
        return getattr(self._session, name)

    def close(self) -> None:
        """Keep the fixture's session usable for the next call."""


def test_postgresql_schema_gets_the_table_but_no_sqlite_triggers() -> None:
    """The real PostgreSQL DDL holds the table and its checks, and none of the SQLite triggers."""
    statements: list[str] = []

    def _capture(sql: ClauseElement, *_args: object, **_kwargs: object) -> None:
        statements.append(str(sql.compile(dialect=engine.dialect)))

    engine = create_mock_engine("postgresql://", _capture)
    Base.metadata.tables["user_statistics_snapshots"].create(engine, checkfirst=False)

    ddl = "\n".join(statements)
    assert "CREATE TABLE user_statistics_snapshots" in ddl
    assert "ck_user_statistics_partition" in ddl
    assert "TRIGGER" not in ddl


def test_the_migration_writes_postgresql_sql_without_the_sqlite_triggers() -> None:
    """Alembic's offline SQL for PostgreSQL creates the table and its checks, and no trigger.

    This is the ``alembic upgrade --sql`` output an operator reviews before a
    PostgreSQL migration; the append-only triggers are SQLite's alone.
    """
    buffer = io.StringIO()
    config = alembic_config("postgresql://")
    config.output_buffer = buffer
    command.upgrade(config, "e2f3a4b5c6d7:c3d4e5f6a7b9", sql=True)

    sql = buffer.getvalue()
    assert "CREATE TABLE user_statistics_snapshots" in sql
    assert "ck_user_statistics_partition" in sql
    assert "TRIGGER" not in sql
