# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wearables Compatibility Tests
"""Focused coverage for standalone-compatible wearable bridge routes."""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlparse


def test_apple_watch_routes_support_registration_sessions_and_healthkit(client):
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

    session = client.post(
        "/api/v2/apple-watch/session/start",
        json={"user_id": "watch_user", "device_id": "watch_device_1", "workout_type": "meditation"},
    )
    assert session.status_code == 200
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


def test_generic_wearable_routes_support_auth_metrics_and_readiness(client):
    status = client.get("/api/v2/wearables/status")
    assert status.status_code == 200
    assert status.json()["service"] == "garmin_whoop"

    auth_url = client.get(
        "/api/v2/wearables/auth-url",
        params={
            "user_id": "wearable_user",
            "provider": "garmin",
            "redirect_uri": "https://example.com/callback",
        },
    )
    assert auth_url.status_code == 200
    state = parse_qs(urlparse(auth_url.json()["auth_url"]).query)["state"][0]

    authenticated = client.post(
        "/api/v2/wearables/auth/callback",
        json={
            "user_id": "wearable_user",
            "provider": "garmin",
            "code": "abc12345",
            "redirect_uri": "https://example.com/callback",
            "state": state,
        },
    )
    assert authenticated.status_code == 200
    assert authenticated.json()["status"] == "authenticated"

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
    assert "body_battery" in readiness.json()["components"]
    assert "whoop_recovery" in readiness.json()["components"]


def test_terra_routes_support_widget_connections_data_and_webhooks(client):
    status = client.get("/api/v2/terra/status")
    assert status.status_code == 200
    assert status.json()["service"] == "TerraUnifiedAPI"

    providers = client.get("/api/v2/terra/providers")
    assert providers.status_code == 200
    assert "GARMIN" in providers.json()["providers"]
    assert "OURA" in providers.json()["providers"]

    widget = client.post(
        "/api/v2/terra/connect/widget",
        json={
            "user_id": "terra_ref_user",
            "providers": ["GARMIN", "OURA"],
            "success_url": "https://example.com/success",
            "failure_url": "https://example.com/failure",
        },
    )
    assert widget.status_code == 200
    assert widget.json()["widget_url"].startswith("https://widget.tryterra.co/connect?")

    connected = client.post(
        "/api/v2/terra/connect/simulated",
        json={"user_id": "terra_ref_user", "provider": "OURA"},
    )
    assert connected.status_code == 200
    assert connected.json()["status"] == "connected"
    assert "OURA" in connected.json()["message"]
    # The Terra reference_id is the bearer-token identity, not the body user_id.
    assert connected.json()["user"]["reference_id"] == "test_user"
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

    webhook = client.post(
        "/api/v2/terra/webhook",
        json={
            "payload": json.dumps(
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
            ),
            "signature": "simulated",
        },
    )
    assert webhook.status_code == 200
    assert webhook.json()["event_type"] == "auth"
    assert webhook.json()["user_id"] == "terra_webhook_user"

    disconnected = client.delete("/api/v2/terra/users/terra_webhook_user")
    assert disconnected.status_code == 200
    assert disconnected.json()["status"] == "disconnected"


def test_huawei_routes_support_simulated_connection_and_data_queries(client):
    status = client.get("/api/v2/huawei/status")
    assert status.status_code == 200
    assert status.json()["service"] == "huawei_health"

    auth_url = client.get(
        "/api/v2/huawei/auth-url",
        params={"user_id": "hw_user", "redirect_uri": "https://example.com/callback"},
    )
    assert auth_url.status_code == 200
    assert "auth_url" in auth_url.json()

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

    summary = client.get("/api/v2/huawei/daily-summary", params={"user_id": "hw_user"})
    assert summary.status_code == 200
    assert "steps" in summary.json()

    disconnected = client.post("/api/v2/huawei/disconnect", params={"user_id": "hw_user"})
    assert disconnected.status_code == 200
    assert disconnected.json()["status"] == "disconnected"


def test_wearable_identity_comes_from_token_not_body(client):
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


def test_emotibit_and_dexcom_routes_expose_live_and_historical_views(client):
    emotibit_connected = client.post("/api/v2/emotibit/connect/simulated")
    assert emotibit_connected.status_code == 200

    discovered = client.get("/api/v2/emotibit/discover")
    assert discovered.status_code == 200
    assert discovered.json()["count"] >= 1

    streaming = client.post("/api/v2/emotibit/stream/start")
    assert streaming.status_code == 200
    assert streaming.json()["status"] == "streaming"

    snapshot = client.get("/api/v2/emotibit/snapshot")
    assert snapshot.status_code == 200
    assert "heart_rate" in snapshot.json()

    heart_rate = client.get("/api/v2/emotibit/heart-rate")
    assert heart_rate.status_code == 200
    assert heart_rate.json()["count"] >= 1

    stopped = client.post("/api/v2/emotibit/stream/stop")
    assert stopped.status_code == 200
    assert stopped.json()["status"] == "stopped"

    dexcom_status = client.get("/api/v2/dexcom/status")
    assert dexcom_status.status_code == 200
    assert dexcom_status.json()["service"] == "dexcom_share"

    connected = client.post(
        "/api/v2/dexcom/connect",
        json={"username": "user@example.com", "password": "secret", "region": "us"},
    )
    assert connected.status_code == 200
    assert connected.json()["status"] == "connected"

    current = client.get("/api/v2/dexcom/current")
    assert current.status_code == 200
    assert "value_mg_dl" in current.json()

    readings = client.get("/api/v2/dexcom/readings", params={"hours": 6})
    assert readings.status_code == 200
    assert readings.json()["count"] > 0
    assert readings.json()["summary"]["readings_count"] == readings.json()["count"]

    polling = client.post("/api/v2/dexcom/polling/start", params={"interval": 300})
    assert polling.status_code == 200
    assert polling.json()["status"] == "polling"

    polling_stop = client.post("/api/v2/dexcom/polling/stop")
    assert polling_stop.status_code == 200
    assert polling_stop.json()["status"] == "stopped"

    disconnected = client.post("/api/v2/dexcom/disconnect")
    assert disconnected.status_code == 200
    assert disconnected.json()["status"] == "disconnected"
