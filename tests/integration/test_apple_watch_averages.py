# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Apple Watch HTTP averages
"""Verify that finite HealthKit inputs produce serialisable session and daily reports."""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from fluctara.devices.wearables_compat import get_wearables_compat_service
from fluctara.platform.auth import create_token, get_auth_secret


def test_watch_averages_survive_overflow_and_cancellation(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Exercise the JSON response for a live session, its daily summary and its final state."""
    user = "watch_average_report"
    headers = {"Authorization": f"Bearer {create_token(user, get_auth_secret())}"}
    base = "/api/v2/apple-watch"
    device = {"device_id": "watch_avg"}
    grant_biometrics(user)
    try:
        registered = client.post(f"{base}/register", headers=headers, json=device)
        assert registered.status_code == 200
        started = client.post(f"{base}/session/start", headers=headers, json=device)
        assert started.status_code == 200
        session = f"{base}/session/{started.json()['session_id']}"

        for kind, field, values in (
            ("heart_rate", "heart_rate", [1e308, 1e308]),
            ("hrv", "hr_rr_ms", [1e308, 1.0, -1e308]),
        ):
            samples = [{field: v, "timestamp": "2026-12-27T12:00:00Z"} for v in values]
            pushed = client.post(
                f"{base}/healthkit/push",
                headers=headers,
                json={"data_type": kind, "samples": samples},
            )
            assert pushed.status_code == 200
            assert pushed.json()["count"] == len(values)

        live = client.get(f"{session}/state", headers=headers)
        assert live.status_code == 200
        assert live.json()["realtime_metrics"]["sample_count"] == 5
        day = client.get(f"{base}/daily-summary", params={"date": "2026-12-27"}, headers=headers)
        assert day.status_code == 200
        assert day.json()["heart_rate_samples"] == 2
        assert day.json()["hrv_samples"] == 3
        stopped = client.post(f"{session}/stop", headers=headers)
        assert stopped.status_code == 200
        assert stopped.json()["state"] == "stopped"
        for report in (live.json()["metrics"], day.json(), stopped.json()["metrics"]):
            assert report["heart_rate_avg"] == 1e308
            assert report["hrv_rr_ms_avg"] == 0.333
    finally:
        get_wearables_compat_service().apple_watch.purge_subject(user)
