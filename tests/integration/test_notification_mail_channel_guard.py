# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Notification Mail Channel Guard
"""Real API tests for blocking legacy notification email delivery claims."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import notifications


@pytest.fixture(autouse=True)
def _reset_notification_engine() -> None:
    """Reset the route-level notification engine between API contract tests."""
    notifications._inmem = None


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

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "legacy_notification_email_disabled"


def test_email_notification_preference_is_rejected(client: TestClient) -> None:
    """The legacy preference surface cannot enable the fake email channel."""
    response = client.put(
        "/api/v1/notifications/preferences",
        json={"enabled_channels": ["in_app", "email"]},
    )

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "legacy_notification_email_disabled"
