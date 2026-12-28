# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tracker observation consent
"""Test selective retention through the tracker, schedule and portability surfaces."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.db.engine import get_session
from fluctara.db.models import GenericStore
from fluctara.health_data.observations import Provenance
from fluctara.health_data.store import HealthDataStore
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.privacy.adapters import GenericStoreRightsAdapter
from fluctara.privacy.rights import RightsOperation
from fluctara.server import create_app
from tests.account_clock import zone_at_noon
from tests.report_order_support import withdraw_during_insert

_BASE = "/api/v1/health-data"
_OBS = _BASE + "/observations"
_CONSENT = "/api/v1/privacy/consent"
_WITHDRAW = _CONSENT + "/withdraw/PUR-BIOMETRIC"
_SCHEDULE = "/api/v1/schedule"


def _as(user: str) -> dict[str, str]:
    """Authenticate a synthetic account through the normal verifier."""
    return {"Authorization": f"Bearer {create_token(user, get_auth_secret())}"}


def _report() -> dict[str, Any]:
    """Build a tracker record that also changes a weekly activity signal."""
    return {
        "type": "steps",
        "value": 16000,
        "started_at": datetime.now(UTC).isoformat(),
        "note": "private-walk",
    }


def _export(user: str) -> list[dict[str, Any]]:
    """Read the actual portable payload through a fresh database session."""
    with get_session() as db:
        export = GenericStoreRightsAdapter(db).process(
            RightsOperation.PORTABILITY, user, "tracker-check"
        )
        assert isinstance(export.artifact, list)
        return [
            row["data"]
            for row in export.artifact
            if row["engine"] == "health_data" and row["entity_type"] == "observation"
        ]


def _visible(client: TestClient, user: str, expected: int, zone: str) -> None:
    """Check the day, trend, list and activity signal for one subject."""
    headers = _as(user)
    listed = client.get(_OBS, headers=headers).json()
    assert listed["count"] == 2 * expected
    today = client.get(_BASE + "/today", params={"time_zone": zone}, headers=headers).json()
    assert today["count"] == 2 * expected
    trend = client.get(_BASE + "/trends/hrv_rmssd", headers=headers).json()
    assert trend["sample_size"] == expected
    week = client.get(_SCHEDULE + "/week", headers=headers).json()
    assert week["signals"]["high_activity"] is (True if expected else None)


def test_no_choice_prevents_a_measure_interval_and_event(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Another account's choice never admits even a note-only event."""
    grant_biometrics("tracker-other")
    user = "tracker-missing"
    now = datetime.now(UTC)
    for body in [
        _report(),
        {"type": "meal", "started_at": now.isoformat(), "note": "private-walk"},
        {
            "type": "sleep_session",
            "value": 3600,
            "started_at": (now - timedelta(hours=1)).isoformat(),
            "ended_at": now.isoformat(),
        },
    ]:
        result = client.post(_OBS, headers=_as(user), json=body)
        assert result.status_code == 403
        assert result.json()["detail"]["reason"] == "missing_grant"
        assert "private-walk" not in result.text
    assert _export(user) == []


@pytest.mark.parametrize("withdraw", [False, True])
def test_choice_covers_reports_and_schedule(
    client: TestClient,
    grant_biometrics: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
    withdraw: bool,
) -> None:
    """A restriction hides records, withdrawal or denial removes them across restart."""
    user, other = f"tr-main-{withdraw}", f"tr-peer-{withdraw}"
    if withdraw:
        monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "tracker-test-only-key")
    headers = _as(user)
    zone = zone_at_noon(datetime.now(UTC).hour)
    prefs = {
        "time_zone": zone,
        "wake_time": "07:00",
        "sleep_time": "23:00",
        "quiet_start": "22:00",
        "quiet_end": "07:00",
    }
    assert client.put(_SCHEDULE + "/preferences", headers=headers, json=prefs).status_code == 200
    for account in [other, user]:
        grant_biometrics(account)
        variability = dict(_report(), type="hrv_rmssd", value=36)
        assert client.post(_OBS, headers=_as(account), json=variability).status_code == 201
        created = client.post(_OBS, headers=_as(account), json=_report())
        assert created.status_code == 201
    path = _OBS + "/" + created.json()["id"]
    _visible(client, user, 1, zone)
    assert _export(user)[0]["note"] == "private-walk"
    for restricted in [True, False]:
        result = client.post(
            "/api/v1/privacy/restrictions",
            headers=headers,
            json={"purpose": "PUR-BIOMETRIC", "kind": "restriction", "active": restricted},
        )
        assert result.status_code == 200
        _visible(client, user, 0 if restricted else 1, zone)
        assert client.get(path, headers=headers).status_code == (404 if restricted else 200)
        if restricted:
            assert client.post(_OBS, headers=headers, json=_report()).status_code == 403
    if withdraw:
        assert client.post(_WITHDRAW, headers=headers).json() == {"withdrawn": True}
    else:
        assert (
            client.post(
                _CONSENT, headers=headers, json={"purpose": "PUR-BIOMETRIC", "granted": False}
            ).status_code
            == 200
        )
    fresh = TestClient(create_app())
    _visible(fresh, user, 0, zone)
    assert fresh.get(path, headers=headers).status_code == 404
    assert _export(user) == []
    assert _export(other)[0]["note"] == "private-walk"
    grant_biometrics(user)
    _visible(fresh, user, 0, zone)
    assert fresh.post(_WITHDRAW, headers=_as(other)).json() == {"withdrawn": True}


def test_imports_survive_and_legacy_reports_do_not_fill_the_page(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Filter before paging and keep imports, their permissions and individual deletion."""
    user = "tracker-legacy"
    headers = _as(user)
    started = datetime.now(UTC) - timedelta(hours=1)
    with get_session() as db:
        store = HealthDataStore(db)
        consent = store.grant_consent(user, source="oura", scope=["hrv_rmssd"])
        imported = store.import_observation(
            user,
            source="oura",
            source_record_id="yesterday",
            type_id="hrv_rmssd",
            value=20,
            started_at=started.isoformat(),
        )
        device = store.import_observation(
            user,
            source="oura",
            source_record_id="device",
            type_id="hrv_rmssd",
            value=30,
            started_at=(started + timedelta(minutes=1)).isoformat(),
            provenance=Provenance.DEVICE,
        )
        hidden = store.record_self_report(
            user, type_id="hrv_rmssd", started_at=datetime.now(UTC).isoformat(), value=50
        )
        removable = store.record_self_report(
            user, type_id="meal", started_at=datetime.now(UTC).isoformat(), note="dinner"
        )
    page = client.get(_OBS + "?limit=1", headers=headers).json()
    assert page["observations"] == [device]
    assert client.get(_OBS + "/" + imported["id"], headers=headers).json() == imported
    assert client.get(_OBS + "/" + hidden["id"], headers=headers).status_code == 404
    assert client.delete(_OBS + "/" + removable["id"], headers=headers).status_code == 200
    assert client.get(_BASE + "/trends/hrv_rmssd", headers=headers).json()["sample_size"] == 2
    assert (
        client.post(
            _CONSENT, headers=headers, json={"purpose": "PUR-BIOMETRIC", "granted": False}
        ).status_code
        == 200
    )
    assert {item["id"] for item in _export(user)} == {device["id"], imported["id"]}
    assert client.get(_BASE + "/consents", headers=headers).json()["consents"] == [consent]
    grant_biometrics(user)
    assert client.post(_WITHDRAW, headers=headers).json() == {"withdrawn": True}
    assert client.get(_OBS, headers=headers).json()["count"] == 2
    assert (
        client.delete(_BASE + "/consents/" + consent["id"], headers=headers).json()[
            "existing_observations_kept"
        ]
        == 2
    )


def test_first_insert_cannot_outlive_withdrawal(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Block a genuine SQL insert after admission while the caller withdraws."""
    user = "tracker-race"
    grant_biometrics(user)
    withdraw_during_insert(client, user, _as(user), _OBS, _report(), 201)
    grant_biometrics(user)
    assert _export(user) == []
    assert client.get(_OBS, headers=_as(user)).json()["count"] == 0


def test_legacy_batches_do_not_skip_rows_on_removal(client: TestClient) -> None:
    """Clear a backlog larger than one page, including events and interval notes."""
    user = "tracker-bulk"
    with get_session() as db:
        store = HealthDataStore(db)
        now = datetime.now(UTC)
        event = store.record_self_report(
            user, type_id="meal", started_at=now.isoformat(), note="lunch"
        )
        interval = store.record_self_report(
            user,
            type_id="sleep_session",
            value=3600,
            started_at=(now - timedelta(hours=1)).isoformat(),
            ended_at=now.isoformat(),
        )
        for index in range(501):
            key = f"old-tracker-{index}"
            payload = dict(event if index % 2 else interval, id=key)
            db.add(
                GenericStore(
                    engine="health_data",
                    entity_type="observation",
                    user_id=user,
                    entity_id=key,
                    data_json=json.dumps(payload),
                )
            )
        db.commit()
        assert store.count_observations(user) == 503
    result = client.post(
        _CONSENT, headers=_as(user), json={"purpose": "PUR-BIOMETRIC", "granted": False}
    )
    assert result.status_code == 200
    assert _export(user) == []
