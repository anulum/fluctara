# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Mail Preference Routes
"""Integration tests for authenticated mail preference API routes."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

from fluctara.mail.provider import reset_mail_provider
from fluctara.platform.auth import create_token
from fluctara.platform.user_store_provider import get_user_store, reset_user_store
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture()
def client_with_mail_db(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[tuple[TestClient, Path]]:
    """Return an authenticated client backed by isolated auth and mail DBs."""
    auth_db = tmp_path / "auth" / "auth.db"
    mail_db = tmp_path / "mail" / "mail.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")
    monkeypatch.delenv("FLUCTARA_MAIL_ALLOW_REAL_SEND", raising=False)
    reset_user_store()
    reset_mail_provider(close_store=True)

    user = get_user_store().create_user(
        "mail-prefs@test.io",
        "Mail Prefs",
        "supersecret1",
    )
    client = TestClient(create_app(), base_url="https://testserver")
    client.headers["Authorization"] = f"Bearer {create_token(user.id, _AUTH_SECRET)}"
    yield client, mail_db
    reset_user_store()
    reset_mail_provider(close_store=True)


def _json(response: Response) -> dict[str, Any]:
    return cast(dict[str, Any], response.json())


def test_mail_preferences_routes_persist_optional_consent(
    client_with_mail_db: tuple[TestClient, Path],
) -> None:
    """Mail preference routes persist consent through real auth/API/mail stores."""
    client, mail_db = client_with_mail_db

    defaults = _json(client.get("/api/v1/mail/preferences"))

    assert defaults["security_enabled"] is True
    assert defaults["account_enabled"] is True
    assert defaults["billing_enabled"] is True
    assert defaults["product_notice_enabled"] is True
    assert defaults["digest_enabled"] is False
    assert defaults["research_enabled"] is False
    assert defaults["marketing_enabled"] is False
    assert defaults["preferred_locale"] == "en"
    assert defaults["consents"] == {
        "digest": False,
        "research": False,
        "marketing": False,
    }

    updated = _json(
        client.patch(
            "/api/v1/mail/preferences",
            json={
                "digest_enabled": True,
                "marketing_enabled": True,
                "preferred_locale": "sk",
            },
        )
    )

    assert updated["digest_enabled"] is True
    assert updated["marketing_enabled"] is True
    assert updated["research_enabled"] is False
    assert updated["preferred_locale"] == "sk"
    assert updated["consents"] == {
        "digest": True,
        "research": False,
        "marketing": True,
    }

    revoked = _json(
        client.patch(
            "/api/v1/mail/preferences",
            json={"marketing_enabled": False},
        )
    )

    assert revoked["security_enabled"] is True
    assert revoked["marketing_enabled"] is False
    assert revoked["digest_enabled"] is True
    assert revoked["consents"] == {
        "digest": True,
        "research": False,
        "marketing": False,
    }
    with closing(sqlite3.connect(mail_db)) as conn, conn:
        rows = conn.execute(
            """
            SELECT purpose, granted, source, withdrawn_at
            FROM mail_consents
            WHERE email = ?
            ORDER BY created_at, id
            """,
            ("mail-prefs@test.io",),
        ).fetchall()
    assert [(row[0], bool(row[1]), row[2], row[3] is not None) for row in rows] == [
        ("digest", True, "authenticated_preferences", False),
        ("marketing", True, "authenticated_preferences", False),
        ("marketing", False, "authenticated_preferences", True),
    ]


def test_mail_preferences_reject_required_mail_opt_out(
    client_with_mail_db: tuple[TestClient, Path],
) -> None:
    """Users cannot disable mandatory account, security, billing, or notice mail."""
    client, _mail_db = client_with_mail_db

    response = client.patch(
        "/api/v1/mail/preferences",
        json={"security_enabled": False},
    )

    assert response.status_code == 422


def test_mail_preferences_return_404_for_missing_account(
    client_with_mail_db: tuple[TestClient, Path],
) -> None:
    """Mail preferences require an authenticated token that maps to a user row."""
    client, _mail_db = client_with_mail_db
    client.headers["Authorization"] = f"Bearer {create_token('missing-user', _AUTH_SECRET)}"

    response = client.get("/api/v1/mail/preferences")

    assert response.status_code == 404
    assert response.json()["detail"] == "User not found"
