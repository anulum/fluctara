# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Auth database path isolation tests
"""Auth API tests proving auth state follows the configured auth database path."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.mail.provider import reset_mail_provider
from fluctara.platform.user_store_provider import reset_user_store
from fluctara.server import create_app


@pytest.fixture(autouse=True)
def _clean_provider() -> Iterator[None]:
    reset_user_store()
    reset_mail_provider(close_store=True)
    yield
    reset_user_store()
    reset_mail_provider(close_store=True)


def _sqlite_tables(path: Path) -> set[str]:
    if not path.exists():
        return set()
    with closing(sqlite3.connect(path)) as conn, conn:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    return {str(row[0]) for row in rows}


def test_auth_api_uses_explicit_auth_database_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Registration stores users and refresh tokens in the auth DB, not app DB."""
    app_db = tmp_path / "app.db"
    auth_db = tmp_path / "security" / "auth.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(app_db))
    mail_db = tmp_path / "mail" / "mail.db"
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))

    client = TestClient(create_app(), base_url="https://testserver")
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "isolated-auth@example.test",
            "password": "supersecret1",
            "display_name": "Isolated Auth",
        },
    )

    assert response.status_code == 201
    assert auth_db.exists()
    assert {"users", "email_verification_tokens"} <= _sqlite_tables(auth_db)
    assert "refresh_tokens" not in _sqlite_tables(auth_db)
    assert {"mail_outbox", "mail_events"} <= _sqlite_tables(mail_db)
    assert "users" not in _sqlite_tables(app_db)
