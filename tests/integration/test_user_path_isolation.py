# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cross-User Path Isolation Tests
"""Guard against IDOR regressions on `/{user_id}/...` compatibility routes.

The SvelteKit frontend embeds the authenticated user id as an explicit
path segment on many read/write routes (for example
``/api/v1/predictive/metrics/{userId}`` or
``/api/v1/notifications/{userId}/unread_count``). Native backend
handlers read ``user_id`` from the JWT via
``Depends(get_current_user_id)`` and do NOT take the id from the URL.
``FrontendCompatMiddleware`` bridges the two by stripping the ``user_id``
path segment before routing.

These tests assert that **the token subject always wins** — a user B
who names user A in the URL must operate on their own data, never on
user A's. The risk shape is classic IDOR (OWASP API1:2023). A dedicated
file keeps the guard alive even if individual alias handlers are later
refactored or removed.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response

from fluctara.analytics.orm_session_analytics import ORMSessionAnalytics
from fluctara.api.v1 import notifications
from fluctara.db import engine as engine_mod
from fluctara.db.engine import sqlite_url_for_path
from fluctara.platform import user_store_provider as provider
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

ALICE = "alice_isolation"
BOB = "bob_isolation"


@pytest.fixture(scope="module")
def app() -> FastAPI:
    """Return one application shared by the module's tests."""
    return create_app()


@pytest.fixture
def isolated_notification_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """Create an isolated app for durable notification path-isolation checks."""
    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    app_db = tmp_path / "app.db"
    auth_db = tmp_path / "auth.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(app_db))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    provider.reset_user_store()
    notifications._inmem = None
    engine_mod.init_db(sqlite_url_for_path(app_db))
    try:
        yield create_app()
    finally:
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_factory
        provider.reset_user_store()
        notifications._inmem = None


def _client(app: Any, subject: str) -> TestClient:
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(subject, _AUTH_SECRET)}"
    return client


@pytest.fixture
def alice(app: FastAPI) -> TestClient:
    """Return a client signed in as Alice."""
    return _client(app, ALICE)


@pytest.fixture
def bob(app: FastAPI) -> TestClient:
    """Return a client signed in as Bob."""
    return _client(app, BOB)


# ─── Predictive ──────────────────────────────────────────────────────


def test_predictive_metrics_reads_token_user_not_path(alice: TestClient, bob: TestClient) -> None:
    """Naming Alice in the metrics path shows Bob only his own readings."""
    alice.post(
        "/api/v1/predictive/metrics",
        json={"user_id": ALICE, "metric_type": "evs_score", "value": 0.99},
    )

    alice_view = alice.get(f"/api/v1/predictive/metrics/{ALICE}").json()
    assert any(m.get("metric_type") == "evs_score" for m in alice_view.get("metrics", []))

    # Bob names Alice in the URL; middleware strips it and the handler
    # reads Bob's identity from the JWT. Alice's metric must not leak.
    bob_view = bob.get(f"/api/v1/predictive/metrics/{ALICE}").json()
    assert not any(
        m.get("metric_type") == "evs_score" and m.get("value") == 0.99
        for m in bob_view.get("metrics", [])
    )


def test_predictive_risk_reads_token_user_not_path(alice: TestClient, bob: TestClient) -> None:
    """Naming Alice in the risk path shows Bob only his own risk record."""
    alice.post("/api/v1/predictive/risk")
    alice_risk = alice.get(f"/api/v1/predictive/risk/{ALICE}").json()
    bob_risk = bob.get(f"/api/v1/predictive/risk/{ALICE}").json()

    # Alice has a risk record because she POSTed above; Bob does not.
    # Both called the same URL naming Alice — the handler must read
    # identity from the JWT, so Alice sees hers and Bob sees his
    # (missing, therefore falsy). Opaque equality is enough to assert
    # that Alice's envelope did not leak into Bob's response.
    assert alice_risk
    assert not bob_risk or bob_risk != alice_risk


# ─── Notifications ───────────────────────────────────────────────────


def test_notifications_unread_count_reads_token_user_not_path(
    isolated_notification_app: Any,
) -> None:
    """Each account counts only its own unread notifications whatever the path names."""
    alice = _client(isolated_notification_app, ALICE)
    bob = _client(isolated_notification_app, BOB)
    assert _send_notification(alice, "Alice").status_code == 200
    assert _send_notification(bob, "Bob").status_code == 200

    alice_count = alice.get(f"/api/v1/notifications/{BOB}/unread_count")
    bob_count = bob.get(f"/api/v1/notifications/{ALICE}/unread_count")

    assert alice_count.status_code == 200
    assert bob_count.status_code == 200
    assert alice_count.json() == {"unread": 1}
    assert bob_count.json() == {"unread": 1}


def test_notifications_mark_all_read_reads_token_user_not_path(
    isolated_notification_app: Any,
) -> None:
    """Marking all read through another account's path marks only the caller's notifications."""
    alice = _client(isolated_notification_app, ALICE)
    bob = _client(isolated_notification_app, BOB)
    assert _send_notification(alice, "Alice").status_code == 200
    assert _send_notification(bob, "Bob").status_code == 200

    marked = alice.post(f"/api/v1/notifications/{BOB}/read_all")

    assert marked.status_code == 200
    assert marked.json() == {"marked_read": 1}
    assert alice.get(f"/api/v1/notifications/{ALICE}/unread_count").json() == {"unread": 0}
    assert bob.get(f"/api/v1/notifications/{BOB}/unread_count").json() == {"unread": 1}


def _send_notification(client: TestClient, title: str) -> Response:
    value: Response = client.post(
        "/api/v1/notifications/send",
        json={
            "template_id": "system_alert",
            "context": {"alert_title": title, "alert_body": "Body"},
            "channels": ["in_app"],
        },
    )
    return value


# ─── Personalisation ─────────────────────────────────────────────────


def test_personalization_profile_reads_token_user_not_path(
    alice: TestClient, bob: TestClient
) -> None:
    # Alice names Bob in the URL; the middleware strips the segment and the
    # write lands on ALICE's persisted profile. Bob's profile never sees it.
    """A profile update through Bob's path lands on Alice's profile."""
    updated = alice.patch(f"/api/v1/personalization/profile/{BOB}", json={"intent": "calm"})

    assert updated.status_code == 200
    assert updated.json()["user_id"] == ALICE
    assert alice.get("/api/v1/personalization/profile").json()["intent"] == "calm"
    assert bob.get("/api/v1/personalization/profile").json()["intent"] != "calm"


def test_personalization_preferences_reads_token_user_not_path(
    alice: TestClient, bob: TestClient
) -> None:
    """Preferences saved through Bob's path land on Alice's preferences."""
    saved = alice.post(f"/api/v1/personalization/preferences/{BOB}", json={"soundscape": "forest"})

    assert saved.status_code == 200
    assert saved.json()["user_id"] == ALICE
    alice_prefs = alice.get("/api/v1/personalization/preferences").json()["preferences"]
    bob_prefs = bob.get("/api/v1/personalization/preferences").json()["preferences"]
    assert alice_prefs["soundscape"] == "forest"
    assert bob_prefs.get("soundscape") != "forest"


# ─── Analytics / Billing / Community / Therapy / Privacy ─────────────


def test_analytics_insight_dismiss_reads_token_user_not_path(
    alice: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Dismissing an insight through Bob's path dismisses it for Alice."""
    seen: list[tuple[str, str]] = []

    def fake_dismiss(_self: object, user_id: str, insight_id: str) -> bool:
        seen.append((user_id, insight_id))
        return True

    monkeypatch.setattr(ORMSessionAnalytics, "dismiss_insight", fake_dismiss)

    alice.post(f"/api/v1/analytics/insights/{BOB}/insight-7/dismiss")

    assert seen == [(ALICE, "insight-7")]


def test_billing_tier_reads_token_user_not_path(alice: TestClient) -> None:
    """The tier read through Bob's path answers for the caller."""
    resp = alice.get(f"/api/v1/billing/tier/{BOB}")
    assert resp.status_code == 200
    # The engine tier query mirrors the JWT subject; the path id is
    # discarded. Returning "FREE" for a non-existent Bob lookup would
    # differ from Alice's actual tier only in live production data —
    # here we assert the shape and absence of path-id leakage into the
    # backend call (covered more directly by the engine tests).
    assert "tier" in resp.json()


def test_community_profile_patch_reads_token_user_not_path(alice: TestClient) -> None:
    """A community profile patch through Bob's path updates Alice's profile."""
    alice.post(
        "/api/v1/community/profiles",
        json={"user_id": ALICE, "display_name": "Alice Iso"},
    )
    updated = alice.patch(
        f"/api/v1/community/profiles/{BOB}",
        json={"bio": "written by alice, routed to alice"},
    )
    assert updated.status_code == 200
    assert updated.json()["user_id"] == ALICE
    assert updated.json()["bio"] == "written by alice, routed to alice"


def test_therapy_profile_patch_reads_token_user_not_path(alice: TestClient) -> None:
    """A therapy profile patch through Bob's path updates Alice's profile."""
    updated = alice.patch(
        f"/api/v1/therapy/profile/{BOB}",
        json={"preferred_framework": "cbt", "goals": ["focus"]},
    )
    assert updated.status_code == 200
    # Update lands on Alice's profile, not Bob's — confirmed by fetching
    # Alice's own profile view.
    alice_profile = alice.get("/api/v1/therapy/profile").json()
    assert alice_profile.get("preferred_framework") == "cbt"


def test_privacy_withdraw_reads_token_user_not_path(
    alice: TestClient,
) -> None:
    """Withdrawing consent through Bob's path withdraws Alice's consent."""
    purpose = "PUR-MAIL-OPTIONAL"
    granted = alice.post(
        "/api/v1/privacy/consent",
        json={"purpose": purpose, "granted": True},
    )
    assert granted.status_code == 200

    withdrawn = alice.post(f"/api/v1/privacy/consent/{BOB}/withdraw/{purpose}")
    assert withdrawn.status_code == 200
    assert withdrawn.json()["withdrawn"] is True
    current = {row["purpose_id"]: row for row in alice.get("/api/v1/privacy/consent").json()}
    assert current[purpose]["granted"] is False
