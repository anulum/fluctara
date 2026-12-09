# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Notification Mail Channel Guard
"""Real API tests for blocking legacy notification email delivery claims."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import notifications
from fluctara.db import engine as engine_mod
from fluctara.db.engine import sqlite_url_for_path
from fluctara.platform import user_store_provider as provider
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Authenticated client on an isolated ORM database.

    These guards assert delivery defaults for an *unconfigured* subject (a
    template's ``["in_app", "push"]`` defaults survive because the user has no
    stored preference filtering them). The shared session client in ``conftest``
    runs against a persistent repo-root ``fluctara.db`` that sibling suites
    mutate — e.g. a durable-preferences test creates a preference row for the
    same ``test_user``, whose default ``enabled_channels`` is ``["in_app"]``,
    which then silently strips ``push`` here. Every other durable-notification
    route suite already isolates its database for exactly this reason; this
    fixture does the same so the assertions are deterministic regardless of
    collection order or a stale on-disk database.
    """
    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    app_db = tmp_path / "app.db"
    auth_db = tmp_path / "auth.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(app_db))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    provider.reset_user_store()
    notifications._inmem = None
    engine_mod.init_db(sqlite_url_for_path(app_db))
    authed = TestClient(create_app())
    authed.headers["Authorization"] = f"Bearer {create_token('guard_user', _AUTH_SECRET)}"
    try:
        yield authed
    finally:
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_factory
        provider.reset_user_store()
        notifications._inmem = None


_EMAIL_DISABLED = {
    "detail": {
        "code": "legacy_notification_email_disabled",
        "message": "legacy notification email channel is disabled; use the compliant mail outbox",
    }
}


def test_templates_do_not_expose_legacy_email_default_channel(client: TestClient) -> None:
    """The template catalogue must not advertise fake notification email delivery."""
    response = client.get("/api/v1/notifications/templates")

    assert response.status_code == 200
    templates = response.json()["templates"]
    evs_template = next(item for item in templates if item["template_id"] == "evs_milestone")
    assert "email" not in evs_template["default_channels"]


def test_send_uses_non_email_defaults_and_does_not_queue_mail_outbox(
    client: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Legacy notifications cannot claim email delivery or touch the mail outbox."""
    mail_db = tmp_path / "mail.db"
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))

    response = client.post(
        "/api/v1/notifications/send",
        json={
            "template_id": "evs_milestone",
            "context": {"score": 91},
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["channels"] == ["in_app", "push"]
    assert payload["status"] == "delivered"
    assert not mail_db.exists()


def test_send_honours_configured_in_app_only_preference(client: TestClient) -> None:
    """A stored in-app-only preference filters push — the mirror of the default case.

    This pins the invariant whose leakage caused a cross-suite flake: the push
    channel appears in ``evs_milestone`` delivery **iff** the subject has no
    stored preference narrowing it. Once the subject configures
    ``enabled_channels=["in_app"]`` (the store default the moment any preference
    row exists), the compliant filter drops push. Asserting both halves against
    an isolated database documents that dropping push is correct-when-configured,
    not a delivery bug, and that the default case must be tested in isolation.
    """
    configured = client.put(
        "/api/v1/notifications/preferences",
        json={"enabled_channels": ["in_app"]},
    )
    assert configured.status_code == 200

    response = client.post(
        "/api/v1/notifications/send",
        json={"template_id": "evs_milestone", "context": {"score": 91}},
    )

    assert response.status_code == 200
    assert response.json()["channels"] == ["in_app"]


@pytest.mark.parametrize(
    ("path", "body"),
    [
        (
            "/api/v1/notifications/send",
            {
                "template_id": "system_alert",
                "context": {"alert_title": "A", "alert_body": "B"},
                "channels": ["in_app", "email"],
            },
        ),
        (
            "/api/v1/notifications/rules",
            {
                "name": "Alert",
                "conditions": [{"metric": "score", "operator": "gt", "threshold": 10}],
                "template_id": "system_alert",
                "channels": ["email"],
            },
        ),
    ],
)
def test_email_channel_requests_are_rejected(
    client: TestClient,
    path: str,
    body: dict[str, object],
) -> None:
    """Routes reject explicit email channels instead of silently pretending to send."""
    response = client.post(path, json=body)

    assert (response.status_code, response.json()) == (400, _EMAIL_DISABLED)


def test_email_notification_preference_is_rejected(client: TestClient) -> None:
    """The legacy preference surface cannot enable the fake email channel."""
    response = client.put(
        "/api/v1/notifications/preferences",
        json={"enabled_channels": ["in_app", "email"]},
    )

    assert (response.status_code, response.json()) == (400, _EMAIL_DISABLED)
