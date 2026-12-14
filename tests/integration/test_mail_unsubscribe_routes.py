# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Mail Unsubscribe Routes
"""Integration tests for authenticated optional-mail unsubscribe API routes."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

from fluctara.mail.provider import get_mail_store, reset_mail_provider
from fluctara.mail.unsubscribe import MailUnsubscribeLinkService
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
        "mail-unsubscribe@test.io",
        "Mail Unsubscribe",
        "supersecret1",
    )
    client = TestClient(create_app(), base_url="https://testserver")
    client.headers["Authorization"] = f"Bearer {create_token(user.id, _AUTH_SECRET)}"
    yield client, mail_db
    reset_user_store()
    reset_mail_provider(close_store=True)


def _json(response: Response) -> dict[str, Any]:
    return cast(dict[str, Any], response.json())


def test_unsubscribe_route_withdraws_optional_mail_and_suppresses_scope(
    client_with_mail_db: tuple[TestClient, Path],
) -> None:
    """Unsubscribe route uses real auth, API, mail DB, consent, and suppression paths."""
    client, mail_db = client_with_mail_db
    enabled = _json(
        client.patch(
            "/api/v1/mail/preferences",
            json={"marketing_enabled": True},
        )
    )
    assert enabled["marketing_enabled"] is True
    assert enabled["consents"]["marketing"] is True

    response = client.post(
        "/api/v1/mail/unsubscribe",
        json={"purpose": "marketing"},
    )

    assert response.status_code == 200
    unsubscribed = _json(response)
    assert unsubscribed["unsubscribed"] is True
    assert unsubscribed["purpose"] == "marketing"
    assert unsubscribed["preferences"]["marketing_enabled"] is False
    assert unsubscribed["preferences"]["consents"]["marketing"] is False

    with closing(sqlite3.connect(mail_db)) as conn, conn:
        consent_rows = conn.execute(
            """
            SELECT purpose, granted, source, withdrawn_at
            FROM mail_consents
            WHERE email = ?
            ORDER BY created_at, id
            """,
            ("mail-unsubscribe@test.io",),
        ).fetchall()
        suppression_rows = conn.execute(
            """
            SELECT email, scope, reason, source
            FROM mail_suppressions
            WHERE email = ?
            """,
            ("mail-unsubscribe@test.io",),
        ).fetchall()

    assert [(row[0], bool(row[1]), row[2], row[3] is not None) for row in consent_rows] == [
        ("marketing", True, "authenticated_preferences", False),
        ("marketing", False, "authenticated_unsubscribe", True),
    ]
    assert suppression_rows == [
        (
            "mail-unsubscribe@test.io",
            "marketing",
            "unsubscribe",
            "authenticated_unsubscribe",
        )
    ]


def test_unsubscribe_route_rejects_required_mail_purpose(
    client_with_mail_db: tuple[TestClient, Path],
) -> None:
    """Users cannot unsubscribe from mandatory account, security, or billing mail."""
    client, _mail_db = client_with_mail_db

    response = client.post(
        "/api/v1/mail/unsubscribe",
        json={"purpose": "security"},
    )

    assert response.status_code == 422


def test_public_unsubscribe_link_requires_no_auth_and_suppresses_optional_mail(
    client_with_mail_db: tuple[TestClient, Path],
) -> None:
    """Public unsubscribe confirmation consumes a token through the real API path."""
    client, mail_db = client_with_mail_db
    enabled = _json(
        client.patch(
            "/api/v1/mail/preferences",
            json={"digest_enabled": True},
        )
    )
    assert enabled["digest_enabled"] is True
    assert enabled["consents"]["digest"] is True

    issued = MailUnsubscribeLinkService(get_mail_store()).issue_token(
        user_id=enabled["user_id"],
        email="mail-unsubscribe@test.io",
        purpose="digest",
    )
    client.headers.pop("Authorization", None)

    response = client.get(
        "/api/v1/mail/unsubscribe/confirm",
        params={"token": issued.raw_token},
    )

    assert response.status_code == 200
    payload = _json(response)
    assert payload == {"unsubscribed": True, "purpose": "digest"}
    with closing(sqlite3.connect(mail_db)) as conn, conn:
        consent_rows = conn.execute(
            """
            SELECT purpose, granted, source, withdrawn_at
            FROM mail_consents
            WHERE email = ?
            ORDER BY created_at, id
            """,
            ("mail-unsubscribe@test.io",),
        ).fetchall()
        token_row = conn.execute(
            """
            SELECT token_hash, lookup_hash, consumed_at
            FROM mail_unsubscribe_tokens
            WHERE id = ?
            """,
            (issued.id,),
        ).fetchone()
    assert [(row[0], bool(row[1]), row[2], row[3] is not None) for row in consent_rows] == [
        ("digest", True, "authenticated_preferences", False),
        ("digest", False, "public_unsubscribe_link", True),
    ]
    assert token_row is not None
    assert issued.raw_token not in str(token_row)
    assert token_row[2] is not None


def test_public_unsubscribe_link_rejects_invalid_token_without_auth(
    client_with_mail_db: tuple[TestClient, Path],
) -> None:
    """Invalid public unsubscribe links fail closed without requiring login."""
    client, _mail_db = client_with_mail_db
    client.headers.pop("Authorization", None)

    response = client.post(
        "/api/v1/mail/unsubscribe/confirm",
        json={"token": "invalid-token-that-is-long-enough-for-validation"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid or expired unsubscribe link"
