# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — User-store provider tests
"""Tests for the process-wide user-store provider."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from fluctara.platform import user_store_provider as provider


@pytest.fixture(autouse=True)
def _clean_provider() -> Iterator[None]:
    provider.reset_user_store()
    yield
    provider.reset_user_store()


def test_returns_a_singleton(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_DB_PATH", raising=False)
    first = provider.get_user_store()
    second = provider.get_user_store()
    assert first is second


def test_reset_rebuilds_the_store(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_DB_PATH", raising=False)
    first = provider.get_user_store()
    provider.reset_user_store()
    assert provider.get_user_store() is not first


def test_reset_closes_the_in_memory_store_it_drops(monkeypatch: pytest.MonkeyPatch) -> None:
    """The shared connection of a dropped in-memory store is closed, not left to the collector."""
    monkeypatch.delenv("FLUCTARA_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_AUTH_DB_PATH", raising=False)
    store = provider.get_user_store()
    keeper = store._keeper_conn
    keeper.execute("SELECT 1")
    provider.reset_user_store()
    with pytest.raises(sqlite3.ProgrammingError):
        keeper.execute("SELECT 1")


def test_reset_closes_the_guards_and_the_audit_log(monkeypatch: pytest.MonkeyPatch) -> None:
    """The attempt guards and the audit log are closed with the other account stores."""
    monkeypatch.delenv("FLUCTARA_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_AUTH_DB_PATH", raising=False)
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", "s" * 48)
    shared = [
        provider.get_login_guard()._shared,
        provider.get_mfa_attempt_guard()._shared,
        provider.get_auth_audit_store()._shared,
    ]
    provider.reset_user_store()
    for connection in shared:
        assert connection is not None
        with pytest.raises(sqlite3.ProgrammingError):
            connection.execute("SELECT 1")


def test_reset_closes_this_threads_connection_to_a_file_store(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A dropped file-backed store releases the connection the resetting thread opened."""
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    store = provider.get_user_store()
    connection = store._get_conn()
    refresh = provider.get_refresh_store()
    assert refresh.is_active("no-such-token") is False
    provider.reset_user_store()
    with pytest.raises(sqlite3.ProgrammingError):
        connection.execute("SELECT 1")
    assert provider.get_user_store() is not store


def test_security_stores_are_singletons_on_the_auth_database(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "security" / "auth.db"))

    refresh = provider.get_refresh_store()
    login_guard = provider.get_login_guard()
    mfa = provider.get_mfa_store()
    email_verification = provider.get_email_verification_store()
    auth_audit = provider.get_auth_audit_store()
    passkeys = provider.get_passkey_store()

    assert provider.get_refresh_store() is refresh
    assert provider.get_login_guard() is login_guard
    assert provider.get_mfa_store() is mfa
    assert provider.get_email_verification_store() is email_verification
    assert provider.get_auth_audit_store() is auth_audit
    assert provider.get_passkey_store() is passkeys
    assert (tmp_path / "security" / "auth.db").exists()


def test_reset_rebuilds_the_auth_audit_store(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    first = provider.get_auth_audit_store()

    provider.reset_user_store()

    assert provider.get_auth_audit_store() is not first


def test_reset_rebuilds_the_passkey_store(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    first = provider.get_passkey_store()

    provider.reset_user_store()

    assert provider.get_passkey_store() is not first


def test_email_verification_store_uses_the_auth_database(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "security" / "auth.db"))

    store = provider.get_email_verification_store()
    issued = store.issue(
        user_id="user-1",
        email="User@Example.Test",
        purpose="registration",
    )

    assert issued.email == "user@example.test"
    assert provider.get_email_verification_store() is store
    assert (tmp_path / "security" / "auth.db").exists()


def test_in_memory_path_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_AUTH_DB_PATH", raising=False)
    assert provider._resolve_db_path() == ":memory:"


def test_in_memory_path_when_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUCTARA_DB_PATH", ":memory:")
    monkeypatch.delenv("FLUCTARA_AUTH_DB_PATH", raising=False)
    assert provider._resolve_db_path() == ":memory:"


def test_auth_db_sits_beside_the_orm_db(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_AUTH_DB_PATH", raising=False)
    monkeypatch.setenv("FLUCTARA_DB_PATH", "/var/data/fluctara.db")
    assert provider._resolve_db_path() == str(Path("/var/data/auth.db"))


def test_explicit_auth_db_path_wins_over_app_db(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUCTARA_DB_PATH", "/var/lib/fluctara/app.db")
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", "/var/lib/fluctara/auth.db")

    assert provider._resolve_db_path() == str(Path("/var/lib/fluctara/auth.db"))
