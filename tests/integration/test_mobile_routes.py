# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mobile Platform Route Contract Tests
"""Route-level contract for the native mobile platform at ``/api/v1/mobile``.

The cross-user device boundary (push-token / sync-status / sync-queue on a
foreign device -> 404/400, no existence oracle) is pinned in
``tests/integration/test_byid_owner_authz.py``. This file pins the residual
functional surface those leave uncovered — no mocks; the routes run the real
ORM-backed :class:`MobileSuite` (``GenericStore``, engine ``"mobile"``):
device registration (success + bad-platform 400) and the user's device
listing, push-token update, offline sync (queue success + invalid-action 400,
batch, status), push notifications, the HealthKit authorise (success +
unknown-type 400) / sync flow, the Google Fit connect, and the anonymous auth
contract. Restart survival lives in ``test_mobile_persistence.py``.

Combined with the owner-scoping file, ``api/v1/mobile.py`` reaches full branch
coverage.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.mobile.suite import MobileSuite
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/mobile"

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token('mobile-user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    # A fresh schema per test so devices/queues do not leak across tests.
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _register(client: TestClient, platform: str = "ios") -> str:
    r = client.post(f"{_BASE}/device/register", json={"platform": platform})
    assert r.status_code == 200, r.text
    return str(r.json()["device_id"])


class TestDeviceRegistration:
    def test_register_returns_device(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/device/register", json={"platform": "android"})
        assert r.status_code == 200
        body = r.json()
        assert body["platform"] == "android"
        assert body["user_id"] == "mobile-user"
        assert "device_id" in body

    def test_unknown_platform_is_400(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/device/register", json={"platform": "blackberry"})
        assert (r.status_code, r.json()) == (
            400,
            {"detail": "platform must be one of: ios, android, web"},
        )
        bad_info = client.post(
            f"{_BASE}/device/register",
            json={"platform": "ios", "device_info": {"push_token": 123}},
        )
        assert (bad_info.status_code, bad_info.json()) == (
            400,
            {"detail": "Device info fields must be strings"},
        )

    def test_user_device_listing(self, client: TestClient) -> None:
        _register(client, "ios")
        _register(client, "web")
        devices = client.get(f"{_BASE}/device/user").json()["devices"]
        assert len(devices) == 2
        assert {d["platform"] for d in devices} == {"ios", "web"}

    def test_push_token_update(self, client: TestClient) -> None:
        device_id = _register(client)
        r = client.patch(f"{_BASE}/device/{device_id}/push-token", json={"push_token": "tok-123"})
        assert r.status_code == 200
        assert r.json() == {"device_id": device_id, "updated": True}

    def test_push_token_vanishing_mid_update_is_404(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The ownership gate passes, then the device vanishes before the
        # atomic write lands — the route folds the race into the same 404 a
        # missing id yields.
        device_id = _register(client)
        monkeypatch.setattr(MobileSuite, "_mutate", lambda self, *a, **k: None)
        r = client.patch(f"{_BASE}/device/{device_id}/push-token", json={"push_token": "x"})
        assert (r.status_code, r.json()) == (404, {"detail": "Device not found"})


class TestOfflineSync:
    def test_queue_action_success(self, client: TestClient) -> None:
        device_id = _register(client)
        r = client.post(
            f"{_BASE}/sync/queue",
            json={
                "device_id": device_id,
                "action": "create",
                "resource_type": "session",
                "resource_id": "s1",
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["action"] == "create"
        assert body["resource_type"] == "session"
        assert "item_id" in body

    def test_queue_invalid_action_is_400(self, client: TestClient) -> None:
        device_id = _register(client)
        r = client.post(
            f"{_BASE}/sync/queue",
            json={
                "device_id": device_id,
                "action": "obliterate",
                "resource_type": "session",
                "resource_id": "s1",
            },
        )
        # Named in a fixed order: the refusal used to print a set, whose order
        # changed from one server process to the next.
        assert (r.status_code, r.json()) == (
            400,
            {"detail": "action must be one of: create, update, delete"},
        )

    def test_process_batch(self, client: TestClient) -> None:
        device_id = _register(client)
        r = client.post(
            f"{_BASE}/sync/batch",
            json={
                "device_id": device_id,
                "items": [{"resource_id": "s1", "action": "create"}],
            },
        )
        assert r.status_code == 200
        results = r.json()["results"]
        assert len(results) == 1
        assert results[0]["sync_status"] == "synced"

    def test_sync_status(self, client: TestClient) -> None:
        device_id = _register(client)
        client.post(
            f"{_BASE}/sync/queue",
            json={
                "device_id": device_id,
                "action": "create",
                "resource_type": "session",
                "resource_id": "s1",
            },
        )
        r = client.get(f"{_BASE}/sync/status/{device_id}")
        assert r.status_code == 200
        body = r.json()
        assert body["device_id"] == device_id
        assert body["total_queued"] == 1


class TestNotifications:
    def test_send_notification_reports_delivery(self, client: TestClient) -> None:
        # A registered device with a push token counts as a delivery.
        device_id = _register(client)
        client.patch(f"{_BASE}/device/{device_id}/push-token", json={"push_token": "tok"})
        r = client.post(f"{_BASE}/notifications/send", json={"title": "Hi", "body": "There"})
        assert r.status_code == 200
        body = r.json()
        assert body["title"] == "Hi"
        assert body["total_sent"] == 1

        # An explicit empty platform filter targets zero devices rather than all devices.
        empty = client.post(
            f"{_BASE}/notifications/send",
            json={"title": "Hi", "body": "There", "platforms": []},
        )
        assert empty.status_code == 200
        assert empty.json()["total_sent"] == 0
        assert empty.json()["delivery_results"] == []

        # Unknown platforms in the filter are refused cleanly with 400.
        bad = client.post(
            f"{_BASE}/notifications/send",
            json={"title": "Hi", "body": "There", "platforms": ["blackberry"]},
        )
        assert (bad.status_code, bad.json()) == (
            400,
            {"detail": "platform must be one of: ios, android, web"},
        )


class TestHealthIntegrations:
    def test_healthkit_authorize_success(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/healthkit/authorize", json={"types": ["heart_rate", "hrv"]})
        assert r.status_code == 200
        assert set(r.json()["authorized_types"]) == {"heart_rate", "hrv"}

    def test_healthkit_authorize_unknown_type_is_400(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/healthkit/authorize", json={"types": ["telepathy"]})
        assert r.status_code == 400
        assert r.json()["detail"] == (
            "Unknown HealthKit types: telepathy. Supported: active_energy, blood_oxygen, "
            "heart_rate, hrv, mindful_minutes, respiratory_rate, sleep_analysis, steps"
        )

    def test_healthkit_sync_filters_to_authorised_fields(self, client: TestClient) -> None:
        client.post(f"{_BASE}/healthkit/authorize", json={"types": ["heart_rate"]})
        r = client.post(
            f"{_BASE}/healthkit/sync",
            json={"session_data": {"heart_rate": 72, "steps": 4000}},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["synced_fields"] == {"heart_rate": 72}
        assert body["skipped_fields"] == ["steps"]

    def test_googlefit_connect_masks_token(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/googlefit/connect", json={"oauth_token": "secrettoken"})
        assert r.status_code == 200
        body = r.json()
        assert body["connected"] is True
        assert body["oauth_token_masked"] == "secr****"

        # Short tokens are fully masked rather than echoed in full, and blank tokens are refused.
        short = client.post(f"{_BASE}/googlefit/connect", json={"oauth_token": "abc"})
        assert short.status_code == 200
        assert short.json()["oauth_token_masked"] == "****"

        blank = client.post(f"{_BASE}/googlefit/connect", json={"oauth_token": "   "})
        assert (blank.status_code, blank.json()) == (
            400,
            {"detail": "OAuth token must not be empty"},
        )


class TestUnauthenticated:
    def test_routes_require_a_token(self) -> None:
        anon = TestClient(create_app())
        assert anon.get(f"{_BASE}/device/user").status_code == 401
        assert anon.post(f"{_BASE}/device/register", json={"platform": "ios"}).status_code == 401
