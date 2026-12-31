# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wearables Compatibility Tests
"""Focused coverage for standalone-compatible wearable bridge routes."""

from __future__ import annotations

import hmac
import json
import os
import sqlite3
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import biometric_choice_given
from fluctara.api.v1.wearablescompat.terra import terra_router
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app
from tests.account_clock import server_zone_on_another_day
from tests.overtaking_support import held_after_check

TERRA_WEBHOOK_SECRET = "terra-webhook-test-secret"


def _terra_signature(
    payload: str,
    secret: str = TERRA_WEBHOOK_SECRET,
    *,
    now: int | None = None,
) -> str:
    """Build a Terra ``t=<seconds>,v1=<hex>`` header for ``payload``.

    The signed string is the timestamp, a dot, and the raw body, matching
    ``https://docs.tryterra.co/destinations/webhooks.md``.
    """
    timestamp = int(time.time()) if now is None else now
    digest = hmac.new(
        secret.encode("utf-8"),
        f"{timestamp}.{payload}".encode(),
        "sha256",
    ).hexdigest()
    return f"t={timestamp},v1={digest}"


def _retained_terra_events(terra_user_id: str) -> int:
    """Return how many Terra webhook events this process holds for ``terra_user_id``."""
    from fluctara.devices import wearables_compat

    service = wearables_compat._service
    assert service is not None
    return len(service.terra._webhooks.get(terra_user_id, []))


@pytest.fixture(scope="module")
def healthkit_client() -> TestClient:
    """A client with its own token subject so the singleton wearables service's
    per-user state does not collide with the shared ``client`` fixture."""
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('r92_healthkit_user', get_auth_secret())}"
    return c


def test_apple_watch_routes_support_registration_sessions_and_healthkit(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Apple Watch registration, sessions and HealthKit pushes work end to end."""
    status = client.get("/api/v2/apple-watch/status")
    assert status.status_code == 200
    assert status.json()["service"] == "apple_watch_hrv"

    registered = client.post(
        "/api/v2/apple-watch/register",
        json={
            "user_id": "watch_user",
            "device_id": "watch_device_1",
            "name": "Miroslav Watch",
            "model": "Watch Ultra 2",
            "os_version": "watchOS 11",
        },
    )
    assert registered.status_code == 200
    assert registered.json()["device_id"] == "watch_device_1"

    connected = client.post(
        "/api/v2/apple-watch/connect-simulated",
        params={"user_id": "watch_user"},
    )
    assert connected.status_code == 200
    assert connected.json()["connected"] is True

    devices = client.get("/api/v2/apple-watch/devices", params={"user_id": "watch_user"})
    assert devices.status_code == 200
    assert len(devices.json()) >= 1

    start = "/api/v2/apple-watch/session/start"
    payload = {"user_id": "watch_user", "device_id": "watch_device_1", "workout_type": "meditation"}
    grant_biometrics("watch_user")
    denied = client.post(start, json=payload)
    assert denied.status_code == 403
    assert denied.json()["detail"]["reason"] == "missing_grant"

    grant_biometrics("test_user")
    session = client.post(start, json=payload)
    assert session.status_code == 200
    assert session.json()["user_id"] == "test_user"
    session_id = session.json()["session_id"]

    pushed = client.post(
        "/api/v2/apple-watch/healthkit/push",
        json={
            "user_id": "watch_user",
            "data_type": "heart_rate",
            "samples": [{"heart_rate": 64.0, "timestamp": "2026-04-08T06:00:00+00:00"}],
        },
    )
    assert pushed.status_code == 200
    assert pushed.json()["count"] == 1

    pushed_hrv = client.post(
        "/api/v2/apple-watch/healthkit/push",
        json={
            "user_id": "watch_user",
            "data_type": "hrv",
            "samples": [{"hr_rr_ms": 842.0, "timestamp": "2026-04-08T06:05:00+00:00"}],
        },
    )
    assert pushed_hrv.status_code == 200

    state = client.get(f"/api/v2/apple-watch/session/{session_id}/state")
    assert state.status_code == 200
    assert state.json()["realtime_metrics"]["sample_count"] == 2

    summary = client.get(
        "/api/v2/apple-watch/daily-summary",
        params={"user_id": "watch_user", "date": "2026-04-08"},
    )
    assert summary.status_code == 200
    assert summary.json()["valid"] is True
    assert summary.json()["heart_rate_samples"] == 1
    assert summary.json()["hrv_samples"] == 1
    assert summary.json()["heart_rate_avg"] == 64.0
    assert summary.json()["hrv_rr_ms_avg"] == 842.0

    stopped = client.post(f"/api/v2/apple-watch/session/{session_id}/stop")
    assert stopped.status_code == 200
    assert stopped.json()["state"] == "stopped"


def test_generic_wearable_routes_support_auth_metrics_and_readiness(client: TestClient) -> None:
    """Garmin and WHOOP sign-in is refused while simulated connections serve labelled data."""
    status = client.get("/api/v2/wearables/status")
    assert status.status_code == 200
    assert status.json()["service"] == "garmin_whoop"

    # No provider OAuth exchange exists: sign-in is refused, never simulated as real.
    for provider in ("garmin", "whoop"):
        auth_url = client.get(
            "/api/v2/wearables/auth-url",
            params={"provider": provider, "redirect_uri": "https://example.com/callback"},
        )
        assert auth_url.status_code == 501
        assert auth_url.json()["integration"] == "not_integrated"
        refused = client.post(
            "/api/v2/wearables/auth/callback",
            json={
                "provider": provider,
                "code": "abc12345",
                "redirect_uri": "https://example.com/callback",
                "state": f"{provider}:state",
            },
        )
        assert refused.status_code == 501
        assert "access_token" not in refused.text
    assert (
        "Garmin Health API partner approval"
        in client.get(
            "/api/v2/wearables/auth-url",
            params={"provider": "garmin", "redirect_uri": "https://example.com/callback"},
        ).json()["requirement"]
    )

    garmin_connected = client.post(
        "/api/v2/wearables/connect-simulated",
        json={"provider": "garmin"},
    )
    assert garmin_connected.json() == {
        "status": "connected",
        "provider": "garmin",
        "simulated": True,
    }
    again = client.post("/api/v2/wearables/connect-simulated", json={"provider": "garmin"})
    assert again.json()["simulated"] is True

    whoop_connected = client.post(
        "/api/v2/wearables/connect-simulated",
        json={"user_id": "wearable_user", "provider": "whoop"},
    )
    assert whoop_connected.status_code == 200
    assert whoop_connected.json()["provider"] == "whoop"

    connection = client.get(
        "/api/v2/wearables/connection-status",
        params={"user_id": "wearable_user"},
    )
    assert connection.status_code == 200
    assert connection.json()["garmin"]["connected"] is True
    assert connection.json()["whoop"]["connected"] is True

    stress = client.get(
        "/api/v2/wearables/stress",
        params={"user_id": "wearable_user", "days_back": 2},
    )
    assert stress.status_code == 200
    assert stress.json()["count"] > 0

    recovery = client.get(
        "/api/v2/wearables/recovery",
        params={"user_id": "wearable_user", "days_back": 2},
    )
    assert recovery.status_code == 200
    assert recovery.json()["count"] > 0

    sleep = client.get(
        "/api/v2/wearables/sleep",
        params={"user_id": "wearable_user", "days_back": 2},
    )
    assert sleep.status_code == 200
    assert sleep.json()["count"] > 0

    activity = client.get(
        "/api/v2/wearables/activity",
        params={"user_id": "wearable_user", "days_back": 2},
    )
    assert activity.status_code == 200
    assert activity.json()["count"] > 0

    strain = client.get(
        "/api/v2/wearables/strain",
        params={"user_id": "wearable_user", "days_back": 2},
    )
    assert strain.status_code == 200
    assert strain.json()["count"] > 0

    readiness = client.get(
        "/api/v2/wearables/readiness",
        params={"user_id": "wearable_user"},
    )
    assert readiness.status_code == 200
    assert readiness.json()["valid"] is True
    assert readiness.json()["simulated"] is True
    assert "body_battery" in readiness.json()["components"]
    assert "whoop_recovery" in readiness.json()["components"]
    for series, key in (
        (stress, "stress_data"),
        (recovery, "recovery_data"),
        (sleep, "sleep_data"),
        (activity, "activity_data"),
        (strain, "strain_data"),
    ):
        assert all(entry["simulated"] is True for entry in series.json()[key])


def test_terra_routes_support_widget_connections_data_and_webhooks(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Terra refuses widgets, serves simulated users and verifies webhooks."""
    monkeypatch.setenv("FLUCTARA_TERRA_SIGNING_SECRET", TERRA_WEBHOOK_SECRET)
    status = client.get("/api/v2/terra/status")
    assert status.status_code == 200
    assert status.json()["service"] == "TerraUnifiedAPI"

    providers = client.get("/api/v2/terra/providers")
    assert providers.status_code == 200
    assert "GARMIN" in providers.json()["providers"]
    assert "OURA" in providers.json()["providers"]

    assert status.json()["status"] == "simulated_only"
    widget = client.post(
        "/api/v2/terra/connect/widget",
        json={
            "providers": ["GARMIN", "OURA"],
            "success_url": "https://example.com/success",
            "failure_url": "https://example.com/failure",
        },
    )
    assert widget.status_code == 501
    assert "paid Terra plan" in widget.json()["requirement"]

    connected = client.post(
        "/api/v2/terra/connect/simulated",
        json={"user_id": "terra_ref_user", "provider": "OURA"},
    )
    assert connected.status_code == 200
    assert connected.json()["status"] == "connected"
    assert "OURA" in connected.json()["message"]
    # The Terra reference_id is the bearer-token identity, not the body user_id.
    assert connected.json()["user"]["reference_id"] == "test_user"
    assert connected.json()["user"]["simulated"] is True
    terra_user_id = connected.json()["user"]["user_id"]

    users = client.get("/api/v2/terra/users")
    assert users.status_code == 200
    assert users.json()["count"] >= 1
    assert any(item["user_id"] == terra_user_id for item in users.json()["users"])

    sleep = client.get(
        "/api/v2/terra/data/sleep",
        params={"user_id": terra_user_id, "start_date": "2026-04-09"},
    )
    assert sleep.status_code == 200
    assert sleep.json()["data_type"] == "sleep"
    assert sleep.json()["count"] >= 1

    daily = client.get(
        "/api/v2/terra/data/daily",
        params={"user_id": terra_user_id, "start_date": "2026-04-09"},
    )
    assert daily.status_code == 200
    assert daily.json()["data_type"] == "daily"
    assert daily.json()["count"] >= 1

    activity = client.get(
        "/api/v2/terra/data/activity",
        params={"user_id": terra_user_id, "start_date": "2026-04-09"},
    )
    assert activity.status_code == 200
    assert activity.json()["data_type"] == "activity"
    assert activity.json()["count"] >= 1

    nutrition = client.get(
        "/api/v2/terra/data/nutrition",
        params={"user_id": terra_user_id, "start_date": "2026-04-09"},
    )
    assert nutrition.status_code == 200
    assert nutrition.json()["data_type"] == "nutrition"
    assert nutrition.json()["count"] >= 1

    comprehensive = client.get(
        "/api/v2/terra/data/comprehensive",
        params={
            "user_id": terra_user_id,
            "start_date": "2026-04-09",
            "end_date": "2026-04-10",
        },
    )
    assert comprehensive.status_code == 200
    assert comprehensive.json()["date_range"]["start"] == "2026-04-09"
    assert comprehensive.json()["date_range"]["end"] == "2026-04-10"
    assert comprehensive.json()["sleep"]["count"] >= 1
    assert comprehensive.json()["daily"]["count"] >= 1
    assert comprehensive.json()["activity"]["count"] >= 1
    assert comprehensive.json()["body"]["count"] >= 1
    for part in ("sleep", "daily", "activity", "body"):
        assert all(entry["simulated"] is True for entry in comprehensive.json()[part]["data"])
    assert all(entry["simulated"] is True for entry in nutrition.json()["data"])

    webhook_payload = json.dumps(
        {
            "type": "auth",
            "user": {
                "user_id": "terra_webhook_user",
                "provider": "GARMIN",
                # reference_id is the owning Fluctara account (the caller
                # here); a Terra connection is disconnected only by its
                # owner, so this must match the bearer-token subject.
                "reference_id": "test_user",
                "scopes": ["daily", "sleep"],
            },
        }
    )
    webhook = client.post(
        "/api/v2/terra/webhook",
        json={
            "payload": webhook_payload,
            "signature": _terra_signature(webhook_payload),
        },
    )
    assert webhook.status_code == 200
    assert webhook.json()["event_type"] == "auth"
    assert webhook.json()["user_id"] == "terra_webhook_user"
    # A webhook-authorised user is real, and no Terra API retrieval exists, so no data is invented.
    real_sleep = client.get(
        "/api/v2/terra/data/sleep",
        params={"user_id": "terra_webhook_user", "start_date": "2026-04-09"},
    )
    assert real_sleep.status_code == 501
    assert real_sleep.json()["provider"] == "terra"

    disconnected = client.delete("/api/v2/terra/users/terra_webhook_user")
    assert disconnected.status_code == 200
    assert disconnected.json()["status"] == "disconnected"


def test_terra_data_routes_limit_date_range_to_ninety_days(client: TestClient) -> None:
    """Every Terra data route accepts 90 inclusive days and refuses 91 days with 400."""
    connected = client.post("/api/v2/terra/connect/simulated", json={"provider": "GARMIN"})
    assert connected.status_code == 200
    terra_user_id = connected.json()["user"]["user_id"]

    ninety = client.get(
        "/api/v2/terra/data/sleep",
        params={
            "user_id": terra_user_id,
            "start_date": "2026-01-01",
            "end_date": "2026-03-31",
        },
    )
    assert ninety.status_code == 200
    assert ninety.json()["count"] == 90

    routes = [route.path for route in terra_router.routes if isinstance(route, APIRoute)]
    data_routes = [path for path in routes if "/data/" in path]
    assert len(data_routes) == 6
    for path in data_routes:
        over = client.get(
            path,
            params={
                "user_id": terra_user_id,
                "start_date": "2026-01-01",
                "end_date": "2026-04-01",
            },
        )
        assert (over.status_code, over.json()) == (
            400,
            {"detail": "Terra date range may span at most 90 days"},
        )


def test_huawei_routes_support_simulated_connection_and_data_queries(client: TestClient) -> None:
    """Huawei sign-in is refused while a simulated connection serves labelled data."""
    status = client.get("/api/v2/huawei/status")
    assert status.status_code == 200
    assert status.json()["service"] == "huawei_health"

    auth_url = client.get(
        "/api/v2/huawei/auth-url",
        params={"redirect_uri": "https://example.com/callback"},
    )
    assert auth_url.status_code == 501
    assert "Huawei Health Kit partner approval" in auth_url.json()["requirement"]

    connected = client.post(
        "/api/v2/huawei/connect-simulated",
        json={"user_id": "hw_user", "device_type": "watch_gt4"},
    )
    assert connected.status_code == 200
    assert connected.json()["status"] == "connected"

    connection = client.get("/api/v2/huawei/connection-status", params={"user_id": "hw_user"})
    assert connection.status_code == 200
    assert connection.json()["connected"] is True

    heart_rate = client.get(
        "/api/v2/huawei/heart-rate",
        params={"user_id": "hw_user", "days_back": 2},
    )
    assert heart_rate.status_code == 200
    assert heart_rate.json()["count"] > 0
    assert all(entry["simulated"] is True for entry in heart_rate.json()["heart_rate_data"])

    summary = client.get("/api/v2/huawei/daily-summary", params={"user_id": "hw_user"})
    assert summary.status_code == 200
    assert "steps" in summary.json()
    assert summary.json()["simulated"] is True

    disconnected = client.post("/api/v2/huawei/disconnect", params={"user_id": "hw_user"})
    assert disconnected.status_code == 200
    assert disconnected.json()["status"] == "disconnected"


def test_wearable_identity_comes_from_token_not_body(client: TestClient) -> None:
    """A device is stored under the token's account, not a user id in the body."""
    # A body/query user_id naming another account is ignored; the connection is
    # owned by the bearer-token user, so reads for that user see the device.
    registered = client.post(
        "/api/v2/apple-watch/register",
        json={"user_id": "victim", "device_id": "attacker_device", "name": "Spoof"},
    )
    assert registered.status_code == 200

    # Reads with the token user surface the device registered above — proving it
    # was stored under "test_user", not the body's "victim".
    devices = client.get("/api/v2/apple-watch/devices", params={"user_id": "victim"})
    assert devices.status_code == 200
    assert any(item["device_id"] == "attacker_device" for item in devices.json())


def test_emotibit_and_dexcom_routes_expose_live_and_historical_views(client: TestClient) -> None:
    """EmotiBit serves simulated views while Dexcom refuses every data route."""
    emotibit_connected = client.post("/api/v2/emotibit/connect/simulated")
    assert emotibit_connected.status_code == 200

    discovered = client.get("/api/v2/emotibit/discover")
    assert discovered.status_code == 200
    assert discovered.json()["count"] >= 1
    assert all(device["simulated"] is True for device in discovered.json()["devices"])
    assert all(device["ip_address"] is None for device in discovered.json()["devices"])

    streaming = client.post("/api/v2/emotibit/stream/start")
    assert streaming.status_code == 200
    assert streaming.json()["status"] == "streaming"

    snapshot = client.get("/api/v2/emotibit/snapshot")
    assert snapshot.status_code == 200
    assert "heart_rate" in snapshot.json()
    assert snapshot.json()["simulated"] is True

    heart_rate = client.get("/api/v2/emotibit/heart-rate")
    assert heart_rate.status_code == 200
    assert heart_rate.json()["count"] >= 1
    assert all(entry["simulated"] is True for entry in heart_rate.json()["heart_rate_data"])

    stopped = client.post("/api/v2/emotibit/stream/stop")
    assert stopped.status_code == 200
    assert stopped.json()["status"] == "stopped"

    dexcom_status = client.get("/api/v2/dexcom/status")
    assert dexcom_status.status_code == 200
    assert dexcom_status.json()["connected"] is False
    assert dexcom_status.json()["integration"] == "not_integrated"

    # A Dexcom password is refused before anything reads it, and no glucose value is invented.
    connected = client.post(
        "/api/v2/dexcom/connect",
        json={"username": "user@example.com", "password": "secret", "region": "us"},
    )
    assert connected.status_code == 501
    assert "passwords are never accepted" in connected.json()["requirement"]
    assert "secret" not in connected.text
    for method, path in (
        ("get", "/api/v2/dexcom/current"),
        ("get", "/api/v2/dexcom/readings"),
        ("post", "/api/v2/dexcom/polling/start"),
        ("post", "/api/v2/dexcom/polling/stop"),
    ):
        refused = getattr(client, method)(path)
        assert refused.status_code == 501, path
    disconnected = client.post("/api/v2/dexcom/disconnect")
    assert disconnected.status_code == 200
    assert disconnected.json()["status"] == "disconnected"


class TestHealthKitPushBadValues:
    """``healthkit/push`` accepts a free-form client ``list[dict[str, Any]]``;
    Pydantic does not coerce the dict values, so a caller can send a non-numeric
    heart-rate / HRV reading. ``apple_push_data`` floats it (WRITE) and
    ``apple_daily_summary`` floats the stored value (READ) — both must answer
    400, not 500. The ``float()`` lived in a service helper the route calls, so
    an own-body route scan missed it (same shape as the R91 CGM readings bug)."""

    PUSH = "/api/v2/apple-watch/healthkit/push"
    SUMMARY = "/api/v2/apple-watch/daily-summary"

    @pytest.fixture(autouse=True)
    def _sample_consent(self, grant_biometrics: Callable[[str], None]) -> None:
        """Allow this account to submit samples for value validation."""
        grant_biometrics("r92_healthkit_user")

    @pytest.mark.parametrize("bad_value", ["abc", "12x", [1, 2], {"nested": 1}])
    def test_non_numeric_heart_rate_is_400(
        self, healthkit_client: TestClient, bad_value: object
    ) -> None:
        """A non-numeric heart-rate sample is rejected."""
        r = healthkit_client.post(
            self.PUSH,
            json={
                "data_type": "heart_rate",
                "samples": [{"heart_rate": bad_value, "timestamp": "2099-01-01T10:00:00"}],
            },
        )
        assert (r.status_code, r.json()) == (
            400,
            {"detail": "sample field 'hr_bpm' must be numeric"},
        )

    @pytest.mark.parametrize("bad_value", ["abc", [1], {"x": 1}])
    def test_non_numeric_hrv_is_400(self, healthkit_client: TestClient, bad_value: object) -> None:
        """A non-numeric RR sample is rejected."""
        r = healthkit_client.post(
            self.PUSH,
            json={
                "data_type": "hrv",
                "samples": [{"hr_rr_ms": bad_value, "timestamp": "2099-01-01T10:05:00"}],
            },
        )
        assert (r.status_code, r.json()) == (
            400,
            {"detail": "sample field 'hr_rr_ms' must be numeric"},
        )

    def test_numeric_string_value_is_accepted(self, healthkit_client: TestClient) -> None:
        """A numeric string sample is accepted."""
        # A numeric string still coerces cleanly — only genuinely bad input 400s.
        r = healthkit_client.post(
            self.PUSH,
            json={
                "data_type": "heart_rate",
                "samples": [{"heart_rate": "72", "timestamp": "2099-02-02T10:00:00"}],
            },
        )
        assert r.status_code == 200
        assert r.json()["count"] == 1
        summary = healthkit_client.get(self.SUMMARY, params={"date": "2099-02-02"})
        assert summary.status_code == 200
        assert summary.json()["heart_rate_avg"] == 72.0

    def test_falsy_empty_string_surfaces_on_read_as_400(self, healthkit_client: TestClient) -> None:
        """Reject empty values on push and still guard a legacy stored sample on read."""
        from fluctara.devices.wearables_compat import get_wearables_compat_service

        sample = {"heart_rate": "", "timestamp": "2099-03-03T10:00:00"}
        push = healthkit_client.post(
            self.PUSH, json={"data_type": "heart_rate", "samples": [sample]}
        )
        assert push.status_code == 400
        watch = get_wearables_compat_service().apple_watch
        bucket = watch._samples.setdefault("r92_healthkit_user", {}).setdefault("heart_rate", [])
        assert sample not in bucket
        bucket.append(sample)
        try:
            summary = healthkit_client.get(self.SUMMARY, params={"date": "2099-03-03"})
        finally:
            bucket.remove(sample)
        assert (summary.status_code, summary.json()) == (
            400,
            {"detail": "sample field 'heart_rate' must be numeric"},
        )

    def test_non_hr_data_type_tolerates_any_value(self, healthkit_client: TestClient) -> None:
        """Sample values of other data types are not validated."""
        # A non-heart-rate/HRV data_type is never floated at write or read, so a
        # non-numeric value is simply stored — the push still succeeds.
        r = healthkit_client.post(
            self.PUSH,
            json={
                "data_type": "steps",
                "samples": [{"value": "not-a-number", "timestamp": "2099-04-04T10:00:00"}],
            },
        )
        assert r.status_code == 200


class TestDailySummaryBadDate:
    """``daily-summary``'s optional ``date`` query is parsed with
    ``date.fromisoformat`` — a malformed value must be 400, not 500."""

    SUMMARY = "/api/v2/apple-watch/daily-summary"

    @pytest.mark.parametrize("bad_date", ["not-a-date", "2026-13-99", "2026/01/01", "01-01-2026"])
    def test_malformed_date_is_400(self, healthkit_client: TestClient, bad_date: str) -> None:
        """A malformed summary date is rejected."""
        r = healthkit_client.get(self.SUMMARY, params={"date": bad_date})
        assert (r.status_code, r.json()) == (
            400,
            {"detail": "date must be an ISO date (YYYY-MM-DD)"},
        )

    def test_empty_date_defaults_to_today(self, healthkit_client: TestClient) -> None:
        """An empty summary date means today."""
        # An empty string is falsy → falls back to the current UTC day → 200.
        r = healthkit_client.get(self.SUMMARY, params={"date": ""})
        assert r.status_code == 200

    def test_no_date_defaults_to_the_utc_day(
        self, make_client: Callable[[str], TestClient], grant_biometrics: Callable[[str], None]
    ) -> None:
        """The API stamps a sample and selects the summary day at separate UTC instants."""
        grant_biometrics("watch_summary_day")
        client = make_client("watch_summary_day")
        before = datetime.now(UTC)
        with server_zone_on_another_day(before):
            assert date.today() != before.date()
            pushed = client.post(
                "/api/v2/apple-watch/healthkit/push",
                json={"data_type": "heart_rate", "samples": [{"heart_rate": 61.0}]},
            )
            written = datetime.now(UTC).date().isoformat()
            summary = client.get(self.SUMMARY).json()
            read = datetime.now(UTC).date().isoformat()
        assert pushed.status_code == 200
        assert summary["date"] in {written, read}
        # Midnight between requests moves the default day, never the sample.
        possible_days = {before.date().isoformat(), written}
        explicit = {
            day: client.get(self.SUMMARY, params={"date": day}).json()
            for day in possible_days | {read}
        }
        assert summary == explicit[summary["date"]]
        assert sum(row["heart_rate_samples"] for row in explicit.values()) == 1
        assert any(explicit[day]["heart_rate_avg"] == 61.0 for day in possible_days)


class TestNumericSampleValue:
    """Direct branch coverage of the ``_numeric_sample_value`` coercer."""

    def test_valid_numeric_string(self) -> None:
        """A numeric string converts to float."""
        from fluctara.devices.wearables_compat_bridges.apple_watch import _numeric_sample_value

        assert _numeric_sample_value("88", "hr_bpm") == 88.0

    def test_valid_number(self) -> None:
        """A number converts to float."""
        from fluctara.devices.wearables_compat_bridges.apple_watch import _numeric_sample_value

        assert _numeric_sample_value(72, "hr_bpm") == 72.0

    @pytest.mark.parametrize("bad", ["abc", None, [1], {"x": 1}])
    def test_bad_value_raises_valueerror(self, bad: object) -> None:
        """A non-numeric value raises ValueError."""
        from fluctara.devices.wearables_compat_bridges.apple_watch import _numeric_sample_value

        with pytest.raises(ValueError, match="must be numeric"):
            _numeric_sample_value(bad, "hr_bpm")


@pytest.fixture(scope="module")
def unconnected_client() -> TestClient:
    """A client whose token subject never connects any provider, so every
    data route surfaces its ``not connected`` / unsupported-provider
    ``ValueError`` — exercising each route's ``except ValueError`` translation
    and the service's guard raises."""
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('r92_unconnected_user', get_auth_secret())}"
    return c


class TestWearableUnconnectedErrorPaths:
    """For a fresh (unconnected) caller, each data/connect route raises a
    ``ValueError`` in the service that the route must translate to a clean 4xx
    (400 for not-connected / unsupported, 404 for an unknown Terra id) rather
    than a 500."""

    @pytest.mark.parametrize(
        ("url", "detail"),
        [
            ("/api/v2/wearables/stress", "Garmin not connected for user"),
            ("/api/v2/wearables/strain", "Whoop not connected for user"),
            ("/api/v2/huawei/heart-rate", "Huawei not connected for user"),
            ("/api/v2/huawei/hrv", "Huawei not connected for user"),
            ("/api/v2/huawei/stress", "Huawei not connected for user"),
            ("/api/v2/huawei/spo2", "Huawei not connected for user"),
            ("/api/v2/huawei/sleep", "Huawei not connected for user"),
            ("/api/v2/huawei/activity", "Huawei not connected for user"),
            ("/api/v2/huawei/workouts", "Huawei not connected for user"),
            ("/api/v2/huawei/daily-summary", "Huawei not connected for user"),
            ("/api/v2/emotibit/snapshot", "EmotiBit not connected"),
            ("/api/v2/emotibit/snapshots", "EmotiBit not connected"),
            ("/api/v2/emotibit/ppg", "EmotiBit not connected"),
            ("/api/v2/emotibit/eda", "EmotiBit not connected"),
            ("/api/v2/emotibit/heart-rate", "EmotiBit not connected"),
            ("/api/v2/emotibit/stress", "EmotiBit not connected"),
        ],
    )
    def test_unconnected_get_is_400(
        self, unconnected_client: TestClient, url: str, detail: str
    ) -> None:
        """A data read without a connection is rejected with the provider named."""
        r = unconnected_client.get(url)
        assert (r.status_code, r.json()) == (400, {"detail": detail})

    def test_unsupported_wearable_provider_auth_url_is_400(
        self, unconnected_client: TestClient
    ) -> None:
        """Sign-in for an unknown provider is rejected before the 501 refusal."""
        r = unconnected_client.get(
            "/api/v2/wearables/auth-url",
            params={"provider": "bogus", "redirect_uri": "https://example.com/cb"},
        )
        assert (r.status_code, r.json()) == (
            400,
            {"detail": "Unsupported wearable provider: bogus"},
        )

    @pytest.mark.parametrize(
        ("url", "body", "detail"),
        [
            (
                "/api/v2/wearables/connect-simulated",
                {"provider": "bogus"},
                "Unsupported wearable provider: bogus",
            ),
            (
                "/api/v2/wearables/auth/callback",
                {"provider": "bogus", "code": "x", "redirect_uri": "y", "state": "bad-state"},
                "Unsupported wearable provider: bogus",
            ),
            (
                "/api/v2/terra/connect/widget",
                {"providers": ["BOGUS_PROVIDER"]},
                "Unsupported Terra provider: BOGUS_PROVIDER",
            ),
            (
                "/api/v2/terra/connect/simulated",
                {"provider": "BOGUS_PROVIDER"},
                "Unsupported Terra provider: BOGUS_PROVIDER",
            ),
        ],
    )
    def test_unconnected_post_is_400(
        self, unconnected_client: TestClient, url: str, body: dict[str, object], detail: str
    ) -> None:
        """A control request without a connection is rejected with the reason."""
        r = unconnected_client.post(url, json=body)
        assert (r.status_code, r.json()) == (400, {"detail": detail})

    @pytest.mark.parametrize(
        "url",
        [
            "/api/v2/emotibit/stream/start",
            "/api/v2/emotibit/stream/stop",
        ],
    )
    def test_unconnected_post_no_body_is_400(
        self, unconnected_client: TestClient, url: str
    ) -> None:
        """A bodiless control request without a connection is rejected."""
        r = unconnected_client.post(url)
        assert (r.status_code, r.json()) == (400, {"detail": "EmotiBit not connected"})

    def test_unknown_terra_user_disconnect_is_404(self, unconnected_client: TestClient) -> None:
        """Disconnecting an unknown Terra user is 404."""
        r = unconnected_client.delete("/api/v2/terra/users/nonexistent_terra_id")
        assert (r.status_code, r.json()) == (
            404,
            {"detail": "Unknown Terra user: nonexistent_terra_id"},
        )

    @pytest.mark.parametrize(
        ("params", "detail"),
        [
            (
                {"user_id": "any", "start_date": "2026/04/09"},
                "start_date must be an ISO date (YYYY-MM-DD)",
            ),
            (
                {"user_id": "any", "start_date": "2026-04-09", "end_date": "tomorrow"},
                "end_date must be an ISO date (YYYY-MM-DD)",
            ),
        ],
    )
    @pytest.mark.parametrize(
        "kind", ["sleep", "daily", "activity", "body", "nutrition", "comprehensive"]
    )
    def test_malformed_terra_dates_name_the_field(
        self, unconnected_client: TestClient, kind: str, params: dict[str, str], detail: str
    ) -> None:
        """A malformed Terra date range names the query field, not the parser."""
        r = unconnected_client.get(f"/api/v2/terra/data/{kind}", params=params)
        assert (r.status_code, r.json()) == (400, {"detail": detail})


@pytest.fixture(scope="module")
def make_client(app: FastAPI) -> Callable[[str], TestClient]:
    """Factory for clients with distinct token subjects. The wearables service
    is a process singleton keyed by the token subject, so a fresh subject gives
    a scenario its own isolated per-user state."""

    def _make(subject: str) -> TestClient:
        c = TestClient(app)
        c.headers["Authorization"] = f"Bearer {create_token(subject, get_auth_secret())}"
        return c

    return _make


class TestAppleWatchConnectedPaths:
    """Apple Watch paths that need a registered or simulated watch."""

    def test_connect_simulated_without_prior_device_registers_one(
        self, make_client: Callable[[str], TestClient]
    ) -> None:
        """A simulated connect registers a labelled simulated watch."""
        c = make_client("r92_apple_cs")
        r = c.post("/api/v2/apple-watch/connect-simulated")
        assert r.status_code == 200
        assert r.json()["connected"] is True
        assert r.json()["simulated"] is True

    def test_start_session_unknown_device_is_404(
        self, make_client: Callable[[str], TestClient], grant_biometrics: Callable[[str], None]
    ) -> None:
        """A session on an unregistered watch is 404."""
        grant_biometrics("r92_apple_nodev")
        c = make_client("r92_apple_nodev")
        r = c.post(
            "/api/v2/apple-watch/session/start",
            json={"device_id": "ghost_device", "workout_type": "meditation"},
        )
        assert (r.status_code, r.json()) == (
            404,
            {"detail": "Unknown Apple Watch device: ghost_device"},
        )

    def test_healthkit_sync_reports_sample_counts(
        self, make_client: Callable[[str], TestClient], grant_biometrics: Callable[[str], None]
    ) -> None:
        """HealthKit sync reports the counts of pushed samples."""
        grant_biometrics("r92_apple_sync")
        c = make_client("r92_apple_sync")
        pushed = c.post(
            "/api/v2/apple-watch/healthkit/push",
            json={
                "data_type": "heart_rate",
                "samples": [
                    {
                        "heart_rate": 61,
                        "timestamp": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
                    },
                    {"heart_rate": 63},
                ],
            },
        )
        assert pushed.status_code == 200
        assert pushed.json()["count"] == 2
        r = c.post("/api/v2/apple-watch/healthkit/sync", json={"days_back": 7})
        assert r.status_code == 200
        assert r.json()["status"] == "sync_requested"
        assert r.json()["heart_rate_samples"] == 1

    def test_push_sample_without_timestamp_is_stamped(
        self, make_client: Callable[[str], TestClient], grant_biometrics: Callable[[str], None]
    ) -> None:
        """A sample without a timestamp is stored with one."""
        grant_biometrics("r92_apple_nots")
        c = make_client("r92_apple_nots")
        r = c.post(
            "/api/v2/apple-watch/healthkit/push",
            json={"data_type": "heart_rate", "samples": [{"heart_rate": 66}]},
        )
        assert r.status_code == 200
        assert r.json()["count"] == 1

    def test_daily_summary_without_samples_is_invalid(
        self, make_client: Callable[[str], TestClient]
    ) -> None:
        """A day without samples gives an invalid summary."""
        c = make_client("r92_apple_nosamples")
        r = c.get("/api/v2/apple-watch/daily-summary", params={"date": "2099-09-09"})
        assert r.status_code == 200
        assert r.json()["valid"] is False


class TestWearableGracefulEmpty:
    """Garmin and WHOOP reads without a connection return nothing."""

    def test_activity_without_garmin_is_empty(
        self, make_client: Callable[[str], TestClient]
    ) -> None:
        """Activity without a Garmin connection is empty."""
        c = make_client("r92_activity_empty")
        r = c.get("/api/v2/wearables/activity", params={"days_back": 2})
        assert r.status_code == 200
        assert r.json()["count"] == 0

    def test_readiness_without_any_wearable_is_invalid(
        self, make_client: Callable[[str], TestClient]
    ) -> None:
        """Readiness without a connection is invalid."""
        c = make_client("r92_readiness_empty")
        r = c.get("/api/v2/wearables/readiness")
        assert r.status_code == 200
        assert r.json()["valid"] is False


class TestHuaweiConnectedPaths:
    """Huawei paths with and without a simulated connection."""

    def test_oauth_callback_is_refused_without_inventing_tokens(
        self, make_client: Callable[[str], TestClient]
    ) -> None:
        """A Huawei callback is refused and leaves the account unconnected."""
        c = make_client("r92_huawei_oauth")
        r = c.post(
            "/api/v2/huawei/auth/callback",
            json={"code": "hwcode12", "redirect_uri": "https://example.com/cb", "state": "s1"},
        )
        assert r.status_code == 501
        assert c.get("/api/v2/huawei/connection-status").json()["connected"] is False

    def test_workouts_after_connection(self, make_client: Callable[[str], TestClient]) -> None:
        """A simulated connection serves workouts."""
        c = make_client("r92_huawei_workouts")
        c.post("/api/v2/huawei/connect-simulated", json={"device_type": "watch_gt4"})
        r = c.get("/api/v2/huawei/workouts", params={"days_back": 90})
        assert r.status_code == 200
        assert "workout_data" in r.json()

    def test_daily_summary_after_connection(self, make_client: Callable[[str], TestClient]) -> None:
        """A simulated connection serves a daily summary."""
        c = make_client("r92_huawei_daily")
        c.post("/api/v2/huawei/connect-simulated", json={"device_type": "watch_gt4"})
        r = c.get("/api/v2/huawei/daily-summary")
        assert r.status_code == 200


@pytest.fixture
def terra_replay_db(tmp_path: Path) -> Iterator[Path]:
    """Give both webhook receivers the same private replay database."""
    key = "FLUCTARA_SHARED_COUNTERS_DB_PATH"
    previous = os.environ.get(key)
    path = tmp_path / "counters.sqlite"
    os.environ[key] = str(path)
    try:
        yield path
    finally:
        if previous is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = previous


def _terra_delivery_state(path: Path) -> str:
    """Read the sole Terra claim without creating a database or changing its lease."""
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
        [(state,)] = db.execute("SELECT state FROM webhook_replay WHERE namespace = 'terra'")
    return str(state)


class TestTerraWebhook:
    """Terra webhook verification and event handling."""

    URL = "/api/v2/terra/webhook"

    @pytest.fixture(autouse=True)
    def _signing_secret(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # The webhook fails closed without a configured signing secret, so every
        # verified-path case in this class needs one present.
        from fluctara.devices.wearables_compat_bridges.terra import reset_terra_replay_cache

        reset_terra_replay_cache()
        monkeypatch.setenv("FLUCTARA_TERRA_SIGNING_SECRET", TERRA_WEBHOOK_SECRET)

    def test_unauthenticated_delivery_reaches_the_secret_check(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """No account bearer is required, and a missing secret is still 503."""
        monkeypatch.delenv("FLUCTARA_TERRA_SIGNING_SECRET", raising=False)
        payload = json.dumps({"type": "ping"})
        with TestClient(create_app()) as bare:
            response = bare.post(
                self.URL,
                json={"payload": payload, "signature": _terra_signature(payload)},
            )
        assert response.status_code == 503
        assert "signing secret is not configured" in response.json()["detail"]

    def test_signed_delivery_needs_no_account_bearer(self) -> None:
        """A correct HMAC is accepted without an account bearer."""
        payload = json.dumps({"type": "ping"})
        with TestClient(create_app()) as bare:
            response = bare.post(
                self.URL,
                json={"payload": payload, "signature": _terra_signature(payload)},
            )
        assert response.status_code == 200
        assert response.json()["signature_verified"] is True

    @pytest.mark.usefixtures("terra_replay_db")
    def test_signed_delivery_is_exempt_from_the_anonymous_quota(self) -> None:
        """An exhausted free budget does not refuse or count a signed Terra delivery."""
        from fluctara.middleware.quota_manager import TIER_QUOTAS
        from fluctara.middleware.shared_counters import SqliteSharedCounterStore

        metered = "/api/v1/membership/tiers/zzz-nonexistent-for-quota-test"
        app = create_app()
        address = "203.0.113.50"
        with TestClient(app, client=(address, 50000)) as client:
            store = app.state.shared_counters
            assert isinstance(store, SqliteSharedCounterStore)
            limit = TIER_QUOTAS["free"]

            def count_request() -> int:
                """Charge one request to the anonymous client's daily budget."""
                return store.increment_quota(
                    subject_key=f"anonymous:{address}", bucket="_total", window_seconds=86400
                )

            for expected in range(1, limit):
                assert count_request() == expected
            assert client.get(metered).status_code == 404
            refused = client.get(metered)
            assert refused.status_code == 429
            assert refused.json() == {
                "detail": "Daily request quota exceeded",
                "tier": "free",
                "limit": limit,
            }
            issued_at = int(time.time())
            statuses = [
                client.post(
                    self.URL,
                    json={
                        "payload": (
                            payload := json.dumps({"type": "ping", "case": f"quota-{offset}"})
                        ),
                        "signature": _terra_signature(payload, now=issued_at + offset),
                    },
                ).status_code
                for offset in range(5)
            ]
            # The refused request counted once. The five signed deliveries did not.
            assert count_request() == limit + 2
        assert statuses == [200, 200, 200, 200, 200]

    def test_replay_is_already_processed_and_a_stale_copy_stays_invalid(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        """A second copy of one signed delivery is already processed and is not stored again.

        A timestamp outside five minutes stays HTTP 400.
        """
        grant_biometrics("replay-owner")
        payload = json.dumps(
            {
                "type": "auth",
                "user": {
                    "user_id": "terra-replay-one",
                    "provider": "GARMIN",
                    "reference_id": "replay-owner",
                },
            }
        )
        issued_at = int(time.time())
        signature = _terra_signature(payload, now=issued_at)
        stale = _terra_signature(payload, now=issued_at - 301)
        with TestClient(create_app()) as client:
            fresh = client.post(self.URL, json={"payload": payload, "signature": signature})
            replay = client.post(self.URL, json={"payload": payload, "signature": signature})
            old = client.post(self.URL, json={"payload": payload, "signature": stale})
        assert fresh.status_code == 200
        assert fresh.json()["retained"] is True
        assert replay.status_code == 200
        assert replay.json()["detail"] == "already processed"
        assert _retained_terra_events("terra-replay-one") == 1
        assert old.status_code == 400
        assert old.json()["detail"] == "Invalid webhook signature"

    def test_two_apps_share_one_processed_terra_delivery(
        self,
        terra_replay_db: Path,
        grant_biometrics: Callable[[str], None],
    ) -> None:
        """The same delivery is already processed on a second app, and the stored list stays put."""
        grant_biometrics("replay-workers")
        payload = json.dumps(
            {
                "type": "auth",
                "user": {
                    "user_id": "terra-replay-workers",
                    "provider": "GARMIN",
                    "reference_id": "replay-workers",
                },
            }
        )
        signature = _terra_signature(payload)
        first = TestClient(create_app())
        second = TestClient(create_app())
        accepted = first.post(self.URL, json={"payload": payload, "signature": signature})
        assert accepted.status_code == 200
        assert accepted.json()["retained"] is True
        again = second.post(self.URL, json={"payload": payload, "signature": signature})
        assert again.status_code == 200
        assert again.json()["detail"] == "already processed"
        assert _retained_terra_events("terra-replay-workers") == 1
        assert _terra_delivery_state(terra_replay_db) == "processed"

    def test_a_delivery_still_in_progress_is_503_with_retry_after(
        self,
        terra_replay_db: Path,
        grant_biometrics: Callable[[str], None],
    ) -> None:
        """The same signed delivery, arriving while the first is processed, is asked to retry.

        Pause after the owner check while the first delivery holds its claim.
        A second app shares the replay store. Only the first event is retained.
        """
        grant_biometrics("in-progress")
        payload = json.dumps(
            {
                "type": "auth",
                "user": {
                    "user_id": "terra-in-progress",
                    "provider": "GARMIN",
                    "reference_id": "in-progress",
                },
            }
        )
        signature = _terra_signature(payload)
        body = {"payload": payload, "signature": signature}
        sender = TestClient(create_app())
        second = TestClient(create_app())
        with (
            ThreadPoolExecutor(2) as pool,
            held_after_check(biometric_choice_given.__code__) as (checked, resume),
        ):
            delivery = pool.submit(sender.post, self.URL, json=body)
            assert checked.wait(60)
            assert _terra_delivery_state(terra_replay_db) == "inflight"
            response = pool.submit(second.post, self.URL, json=body).result(60)
            resume.set()
            first = delivery.result(60)

        concurrent = [
            (response.status_code, response.headers.get("Retry-After"), response.json()["detail"])
        ]
        assert first.status_code == 200
        assert first.json()["retained"] is True
        assert concurrent == [(503, "2", "webhook is already being processed")]
        assert _retained_terra_events("terra-in-progress") == 1
        assert _terra_delivery_state(terra_replay_db) == "processed"

    def test_a_non_ascii_v1_is_400(self) -> None:
        """A non-ASCII ``v1`` of the digest length is a client error, not a crash."""
        payload = json.dumps({"type": "ping", "case": "non-ascii"})
        signature = f"t={int(time.time())},v1=" + ("é" * 64)
        with TestClient(create_app()) as client:
            response = client.post(self.URL, json={"payload": payload, "signature": signature})
        assert response.status_code == 400
        assert response.json()["detail"] == "Invalid webhook signature"

    def test_missing_secret_is_503(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A webhook without a configured secret is 503."""
        # Fail-closed: an unconfigured signing secret is a server misconfiguration,
        # not a client error, so an otherwise well-formed webhook is refused with 503
        # rather than silently accepted.
        monkeypatch.delenv("FLUCTARA_TERRA_SIGNING_SECRET", raising=False)
        payload = json.dumps({"type": "ping"})
        # The provider reads the diagnostic, as for the commerce webhooks.
        r = client.post(self.URL, json={"payload": payload, "signature": _terra_signature(payload)})
        assert (r.status_code, r.json()) == (
            503,
            {
                "detail": "Terra webhook signing secret is not configured; refusing to process "
                "an unverifiable webhook"
            },
        )

    def test_empty_payload_is_400(self, client: TestClient) -> None:
        """An empty webhook payload is rejected."""
        r = client.post(self.URL, json={"payload": "   ", "signature": "x"})
        assert (r.status_code, r.json()) == (400, {"detail": "Invalid Terra webhook payload"})

    def test_invalid_json_payload_is_400(self, client: TestClient) -> None:
        """A signed payload that is not JSON is rejected."""
        payload = "not-json{"
        r = client.post(self.URL, json={"payload": payload, "signature": _terra_signature(payload)})
        assert (r.status_code, r.json()) == (400, {"detail": "Invalid Terra webhook payload"})

    def test_auth_event_registers_user(self, make_client: Callable[[str], TestClient]) -> None:
        """A signed auth event registers a Terra user for its reference account."""
        c = make_client("r92_terra_wh")
        payload = json.dumps(
            {
                "type": "auth",
                "user": {
                    "user_id": "terra_wh_1",
                    "provider": "GARMIN",
                    "reference_id": "r92_terra_wh",
                    "scopes": ["activity", "sleep"],
                },
            }
        )
        r = c.post(self.URL, json={"payload": payload, "signature": _terra_signature(payload)})
        assert r.status_code == 200
        assert r.json()["event_type"] == "auth"

    def test_update_then_deauth_event(self, make_client: Callable[[str], TestClient]) -> None:
        """Update and deauth events change and then remove the Terra user."""
        c = make_client("r92_terra_wh2")
        base_user = {
            "user_id": "terra_wh_2",
            "provider": "OURA",
            "reference_id": "r92_terra_wh2",
        }
        auth = json.dumps({"type": "auth", "user": base_user})
        c.post(self.URL, json={"payload": auth, "signature": _terra_signature(auth)})
        # A non-auth/non-deauth event for the known user updates its timestamp.
        update = json.dumps({"type": "data_update", "user": base_user})
        r_update = c.post(self.URL, json={"payload": update, "signature": _terra_signature(update)})
        assert r_update.status_code == 200
        deauth = json.dumps({"type": "deauth", "user": base_user})
        r_deauth = c.post(self.URL, json={"payload": deauth, "signature": _terra_signature(deauth)})
        assert r_deauth.status_code == 200
        assert r_deauth.json()["event_type"] == "deauth"


class TestWearablesBranchMopUp:
    """Cover the remaining single-provider / optional-field / cached-read
    branches that the connected happy paths do not reach."""

    def test_recovery_without_providers_is_empty(
        self, make_client: Callable[[str], TestClient]
    ) -> None:
        """Recovery without a connection is empty."""
        c = make_client("r92_recovery_empty")
        r = c.get("/api/v2/wearables/recovery", params={"days_back": 2})
        assert r.status_code == 200
        assert r.json()["count"] == 0

    def test_sleep_without_providers_is_empty(
        self, make_client: Callable[[str], TestClient]
    ) -> None:
        """Sleep without a connection is empty."""
        c = make_client("r92_sleep_empty")
        r = c.get("/api/v2/wearables/sleep", params={"days_back": 2})
        assert r.status_code == 200
        assert r.json()["count"] == 0

    def test_terra_widget_without_optional_urls(
        self, make_client: Callable[[str], TestClient]
    ) -> None:
        """A widget request is refused with 501 and returns no widget URL."""
        c = make_client("r92_terra_widget")
        r = c.post("/api/v2/terra/connect/widget", json={"providers": ["GARMIN"]})
        assert r.status_code == 501
        assert "widget_url" not in r.json()

    def test_huawei_auth_url_after_connection(
        self, make_client: Callable[[str], TestClient]
    ) -> None:
        """Huawei sign-in stays refused after a simulated connection."""
        c = make_client("r92_huawei_authurl")
        c.post("/api/v2/huawei/connect-simulated", json={"device_type": "watch_gt4"})
        r = c.get("/api/v2/huawei/auth-url", params={"redirect_uri": "https://example.com/cb"})
        assert r.status_code == 501

    def test_push_hrv_without_value_is_stored(
        self, make_client: Callable[[str], TestClient], grant_biometrics: Callable[[str], None]
    ) -> None:
        """An RR sample without a value is stored."""
        grant_biometrics("r92_hrv_noval")
        c = make_client("r92_hrv_noval")
        r = c.post(
            "/api/v2/apple-watch/healthkit/push",
            json={"data_type": "hrv", "samples": [{"timestamp": "2099-06-06T10:00:00"}]},
        )
        assert r.status_code == 200
        assert r.json()["count"] == 1

    def test_daily_summary_with_valueless_sample(
        self, make_client: Callable[[str], TestClient], grant_biometrics: Callable[[str], None]
    ) -> None:
        """A summary ignores samples without a numeric field."""
        grant_biometrics("r92_apple_novalue")
        c = make_client("r92_apple_novalue")
        pushed = c.post(
            "/api/v2/apple-watch/healthkit/push",
            json={
                "data_type": "heart_rate",
                "samples": [{"timestamp": "2099-07-07T10:00:00", "note": "no numeric field"}],
            },
        )
        assert pushed.status_code == 200
        assert pushed.json()["count"] == 1
        r = c.get("/api/v2/apple-watch/daily-summary", params={"date": "2099-07-07"})
        assert r.status_code == 200
        assert r.json()["valid"] is False

    def test_webhook_bad_signature_is_400(
        self, make_client: Callable[[str], TestClient], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A webhook with a wrong signature is rejected."""
        monkeypatch.setenv("FLUCTARA_TERRA_SIGNING_SECRET", "topsecret")
        c = make_client("r92_terra_sig")
        payload = json.dumps({"type": "auth", "user": {"user_id": "sig_user"}})
        r = c.post("/api/v2/terra/webhook", json={"payload": payload, "signature": "wrong-sig"})
        assert (r.status_code, r.json()) == (400, {"detail": "Invalid webhook signature"})

    def test_webhook_without_user_id(
        self, make_client: Callable[[str], TestClient], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A signed event without a user is accepted."""
        monkeypatch.setenv("FLUCTARA_TERRA_SIGNING_SECRET", TERRA_WEBHOOK_SECRET)
        c = make_client("r92_terra_nouser")
        payload = json.dumps({"type": "ping"})
        r = c.post(
            "/api/v2/terra/webhook",
            json={"payload": payload, "signature": _terra_signature(payload)},
        )
        assert r.status_code == 200

    def test_emotibit_snapshot_returns_cached_when_not_streaming(
        self, make_client: Callable[[str], TestClient]
    ) -> None:
        """A second snapshot read returns the cached snapshot when not streaming."""
        c = make_client("r92_emotibit_cache")
        c.post("/api/v2/emotibit/connect/simulated")
        first = c.get("/api/v2/emotibit/snapshot")
        assert first.status_code == 200
        # Not streaming + a snapshot already present → the read returns the cached
        # snapshot rather than regenerating one.
        second = c.get("/api/v2/emotibit/snapshot")
        assert second.status_code == 200
        assert second.json() == first.json()
