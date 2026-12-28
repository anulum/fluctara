# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wearable readings need the biometric choice and leave with it
"""Heart rates and RR intervals from a watch or a provider webhook are biometric.

Pushing HealthKit samples and starting a watch session need ``PUR-BIOMETRIC``. A signed
Terra webhook is retained only when the owning account has made that choice, and a deauth
removes what was retained for the connection. Withdrawing the choice drops the account's
pushed samples, watch sessions and retained Terra events; registered watches, provider
connections and other accounts' readings stay.
"""

from __future__ import annotations

import hmac
import json
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import biometric_choice_given, get_rights_store, reset_rights_store
from fluctara.devices import wearables_compat
from fluctara.devices.wearables_compat import (
    WearablesCompatibilityService,
    forget_wearable_readings,
)
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app
from tests.overtaking_support import held_after_check, withdraw_beside

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

_WATCH = "/api/v2/apple-watch"
_WEBHOOK = "/api/v2/terra/webhook"
_SECRET = "terra-biometric-test-secret"


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A fresh wearables service, a fresh rights store and a private database per test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setenv("FLUCTARA_TERRA_SIGNING_SECRET", _SECRET)
    reset_rights_store()
    monkeypatch.setattr(wearables_compat, "_service", None)
    yield
    reset_rights_store()


def _as(user_id: str) -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _grant(user_id: str) -> None:
    get_rights_store().record_grant(
        user_id,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )


def _terra_signature(payload: str) -> str:
    """Terra signs ``t=<unix>,v1=<hex>`` over ``t`` + ``.`` + the raw body.

    https://docs.tryterra.co/destinations/webhooks.md (Manual verification).
    A raw HMAC of the body is not a signature Terra sends.
    """
    timestamp = str(int(time.time()))
    digest = hmac.new(_SECRET.encode(), f"{timestamp}.{payload}".encode(), "sha256").hexdigest()
    return f"t={timestamp},v1={digest}"


def _webhook(client: TestClient, event: dict[str, Any]) -> dict[str, Any]:
    payload = json.dumps(event)
    signature = _terra_signature(payload)
    response = client.post(_WEBHOOK, json={"payload": payload, "signature": signature})
    assert response.status_code == 200
    return cast("dict[str, Any]", response.json())


def _retained(terra_user_id: str) -> int:
    service = wearables_compat._service
    assert service is not None
    return len(service.terra._webhooks.get(terra_user_id, []))


def test_watch_readings_are_refused_without_the_choice() -> None:
    """Pushing samples and starting a session answer 403; registering a watch stays open."""
    alice = _as("wear-consent")
    assert alice.post(f"{_WATCH}/register", json={"device_id": "aw1"}).status_code == 200
    refused = [
        alice.post(
            f"{_WATCH}/healthkit/push",
            json={"data_type": "heart_rate", "samples": [{"heart_rate": 64.0}]},
        ),
        alice.post(f"{_WATCH}/session/start", json={"device_id": "aw1"}),
    ]
    for response in refused:
        assert response.status_code == 403
        detail = response.json()["detail"]
        assert (detail["purpose"], detail["reason"]) == ("PUR-BIOMETRIC", "missing_grant")
    assert alice.get(f"{_WATCH}/daily-summary").json() == {
        "valid": False,
        "message": "No data available",
    }


def test_a_webhook_is_retained_only_with_the_owners_choice() -> None:
    """Without the owner's choice nothing is kept; with it the events are; deauth drops them."""
    client = _as("wear-webhook-caller")
    user = {"user_id": "terra-1", "provider": "GARMIN", "reference_id": "wear-hook-owner"}
    first = _webhook(client, {"type": "auth", "user": user})
    assert (first["event_type"], first["retained"]) == ("auth", False)
    assert _retained("terra-1") == 0
    stranger = {"user_id": "terra-orphan", "provider": "GARMIN"}
    assert _webhook(client, {"type": "daily", "user": stranger})["retained"] is False
    assert _retained("terra-orphan") == 0

    _grant("wear-hook-owner")
    daily = {"type": "daily", "user": user, "data": [{"heart_rate_data": {"avg_hr_bpm": 61}}]}
    assert _webhook(client, daily)["retained"] is True
    assert _retained("terra-1") == 1

    deauth = _webhook(client, {"type": "deauth", "user": user})
    assert deauth["retained"] is False
    assert _retained("terra-1") == 0


def test_pending_watch_erasure_withholds_only_the_owners_readings() -> None:
    """Protect retained session results between a durable denial and its cleanup retry."""
    owner = "pending-watch"
    purpose = "PUR-BIOMETRIC"
    _grant(owner)
    client = _as(owner)
    assert client.post(f"{_WATCH}/register", json={"device_id": "first"}).is_success
    start = client.post(f"{_WATCH}/session/start", json={"device_id": "first"})
    session = start.json()["session_id"]
    sample = {"data_type": "heart_rate", "samples": [{"heart_rate": 68.0}]}
    assert client.post(f"{_WATCH}/healthkit/push", json=sample).is_success
    sync = f"{_WATCH}/healthkit/sync"
    status = f"{_WATCH}/status"
    stop = f"{_WATCH}/session/{session}/stop"
    assert client.post(sync, json={}).json()["heart_rate_samples"] == 1
    assert client.get(status).json()["active_sessions"] == 1

    store = get_rights_store()
    store.record_grant(
        owner,
        purpose,
        notice_version_for(purpose),
        granted=False,
        erase_on_denial=True,
        decision_code="user.withdrawal",
    )
    assert purpose in store.pending_purposes(owner)
    replies = [client.get(status), client.post(sync, json={}), client.post(stop)]
    assert [reply.status_code for reply in replies] == [503, 503, 503]
    for reply in replies:
        assert reply.json()["detail"]["code"] == "consent_cleanup_pending"
        assert reply.headers["Retry-After"] == "15"

    assert client.post(f"{_WATCH}/register", json={"device_id": "second"}).is_success
    assert len(client.get(f"{_WATCH}/devices").json()) == 2
    other = _as("other-watch")
    assert other.get(status).is_success
    assert other.post(sync, json={}).is_success
    assert other.post(stop).status_code == 404

    retry = client.post(f"/api/v1/privacy/consent/withdraw/{purpose}")
    assert retry.json() == {"withdrawn": False}
    assert purpose not in store.pending_purposes(owner)
    assert client.get(status).json()["active_sessions"] == 0
    assert client.post(sync, json={}).json()["heart_rate_samples"] == 0
    assert client.post(stop).status_code == 404


def test_withdrawal_drops_samples_sessions_and_webhook_events() -> None:
    """After a withdrawal the account's readings are gone; devices and other accounts stay."""
    for user_id in ("wear-withdraw", "wear-other"):
        _grant(user_id)
    alice = _as("wear-withdraw")
    bob = _as("wear-other")
    alice.post(f"{_WATCH}/register", json={"device_id": "aw1"})
    session_id = alice.post(f"{_WATCH}/session/start", json={"device_id": "aw1"}).json()[
        "session_id"
    ]
    instant = datetime.now(UTC)
    summary = f"{_WATCH}/daily-summary?date={instant.date()}"
    stamp = instant.isoformat()
    pushed = alice.post(
        f"{_WATCH}/healthkit/push",
        json={
            "data_type": "heart_rate",
            "samples": [
                {"heart_rate": 64.0, "timestamp": stamp},
                {"hr_bpm": 66.0, "timestamp": stamp},
            ],
        },
    )
    assert pushed.json() == {"status": "received", "count": 2}
    owned = {"user_id": "terra-alice", "provider": "OURA", "reference_id": "wear-withdraw"}
    _webhook(alice, {"type": "auth", "user": owned})
    bob.post(f"{_WATCH}/register", json={"device_id": "aw2"})
    bob.post(
        f"{_WATCH}/healthkit/push",
        json={"data_type": "heart_rate", "samples": [{"heart_rate": 58.0, "timestamp": stamp}]},
    )
    # Check the same sample day on both sides of the withdrawal, even at UTC midnight.
    assert alice.get(summary).json()["heart_rate_samples"] == 2
    assert bob.get(summary).json()["heart_rate_samples"] == 1

    assert alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }

    assert alice.get(summary).json() == {"valid": False, "message": "No data available"}
    assert alice.get(f"{_WATCH}/session/{session_id}/state").status_code == 404
    assert _retained("terra-alice") == 0
    assert [item["device_id"] for item in alice.get(f"{_WATCH}/devices").json()] == ["aw1"]
    assert alice.get("/api/v2/terra/users").json()["count"] == 1
    assert bob.get(summary).json()["heart_rate_samples"] == 1


def test_forgetting_counts_what_went_and_never_creates_the_service() -> None:
    """A withdrawal before any use creates nothing; the count names samples, sessions, events."""
    assert forget_wearable_readings("wear-nobody", cast("Session", None)) == 0
    assert wearables_compat._service is None
    service = WearablesCompatibilityService()
    service.apple_watch.register_device("wear-mine", {"device_id": "aw1"})
    service.apple_watch.start_session("wear-mine", "aw1", "meditation")
    service.apple_watch.push_data("wear-mine", "hrv", [{"rr_ms": 820.0}, {"rr_ms": 840.0}])
    simulated = service.terra.connect_simulated("wear-mine", "GARMIN")["user"]["user_id"]
    service.terra._webhooks[simulated] = [{"event_type": "daily"}]
    service.terra.connect_simulated("wear-else", "GARMIN")
    assert service.forget_biometric("wear-mine") == 4
    assert service.forget_biometric("wear-mine") == 0
    assert service.apple_watch.get_devices("wear-mine")[0]["device_id"] == "aw1"
    # Called without a retention decision, the service keeps nothing even for a known owner.
    payload = json.dumps({"type": "daily", "user": {"user_id": simulated}})
    signature = _terra_signature(payload)
    assert service.terra.process_webhook(payload, signature)["retained"] is False
    assert service.terra._webhooks.get(simulated, []) == []


def test_withdrawal_waits_for_an_admitted_terra_delivery() -> None:
    """A signed delivery admitted before withdrawal must disappear before renewal."""
    owner = _as("wear-race")
    sender = _as("wear-provider")
    _grant("wear-race")
    user = {"user_id": "terra-race", "provider": "OURA", "reference_id": "wear-race"}
    assert _webhook(sender, {"type": "auth", "user": user})["retained"] is True
    assert _retained("terra-race") == 1
    daily = {"type": "daily", "user": {"user_id": "terra-race"}, "data": [{"steps": 41}]}
    consent = "/api/v1/privacy/consent"
    with ThreadPoolExecutor(2) as pool:
        with held_after_check(biometric_choice_given.__code__) as (checked, resume):
            delivery = pool.submit(_webhook, sender, daily)
            assert checked.wait(60)
            withdrawal = withdraw_beside(
                pool, lambda: owner.post(f"{consent}/withdraw/PUR-BIOMETRIC")
            )
            assert not withdrawal.done()
            assert _retained("terra-race") == 0
            resume.set()
            assert delivery.result(60)["retained"] is True
        assert withdrawal.result(60).json() == {"withdrawn": True}
    assert _retained("terra-race") == 0
    grant = {"purpose": "PUR-BIOMETRIC", "granted": True}
    assert owner.post(consent, json=grant).status_code == 200
    assert _retained("terra-race") == 0
    assert _webhook(sender, {**daily, "data": [{"steps": 42}]})["retained"] is True
    assert _retained("terra-race") == 1


def test_terra_readings_need_an_established_connection() -> None:
    """An early daily event must never escape the account's erasure inventory."""
    client = _as("wear-early")
    _grant("wear-early")
    user = {"user_id": "terra-early", "provider": "OURA", "reference_id": "wear-early"}
    daily = {"type": "daily", "user": user, "data": [{"steps": 71}]}
    assert _webhook(client, daily)["retained"] is False
    assert client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }
    assert _retained("terra-early") == 0
    assert _webhook(client, {"type": "auth", "user": user})["retained"] is False
    assert _retained("terra-early") == 0


def test_terra_reconnection_uses_only_the_incoming_owners_choice() -> None:
    """A new owner receives neither the old grant nor any of the old events."""
    sender = _as("wear-sender")
    _grant("wear-first")
    first = {"user_id": "terra-switch", "reference_id": "wear-first", "provider": "OURA"}
    second = {**first, "reference_id": "wear-second"}
    assert _webhook(sender, {"type": "auth", "user": first})["retained"] is True
    assert _webhook(sender, {"type": "daily", "user": first, "data": [{"steps": 82}]})["retained"]
    assert _webhook(sender, {"type": "auth", "user": second})["retained"] is False
    service = wearables_compat._service
    assert service is not None
    old = service.rights_process("access", "wear-first", "old-link")["artifact"]
    new = service.rights_process("portability", "wear-second", "new-link")["artifact"]
    assert old["terra_webhooks"] == {}
    assert new["terra_webhooks"] == {"terra-switch": []}
    assert new["counts"]["terra_webhook_events"] == 0
    _grant("wear-second")
    assert _webhook(sender, {"type": "daily", "user": first})["retained"] is False
    assert _webhook(sender, {"type": "daily", "user": second})["retained"] is True
    assert _webhook(sender, {"type": "auth", "user": second, "id": 2})["retained"] is True
    assert service.rights_process("erasure", "wear-first", "erase-old")["record_count"] == 0
    assert _retained("terra-switch") == 2
    erased = service.rights_process("erasure", "wear-second", "erase-new")
    assert erased["record_count"] == 3
    assert erased["status"] == "delayed"
    assert _retained("terra-switch") == 0
    assert service.rights_process("access", "wear-second", "after")["record_count"] == 0


def test_terra_reconnection_overtakes_an_admitted_delivery() -> None:
    """A delivery checked against the previous connection cannot append after replacement."""
    sender = _as("wear-agent")
    _grant("wear-old")
    _grant("wear-new")
    user = {"user_id": "terra-changing", "reference_id": "wear-old"}
    assert _webhook(sender, {"type": "auth", "user": user})["retained"]
    daily = {"type": "daily", "user": user, "data": [{"steps": 83}]}
    with (
        ThreadPoolExecutor(2) as pool,
        held_after_check(biometric_choice_given.__code__) as (checked, resume),
    ):
        delivery = pool.submit(_webhook, sender, daily)
        assert checked.wait(60)
        auth = {"type": "auth", "user": {**user, "reference_id": "wear-new"}}
        assert pool.submit(_webhook, sender, auth).result(60)["retained"]
        resume.set()
        assert delivery.result(60)["retained"] is False
    assert _retained("terra-changing") == 1


@pytest.mark.parametrize(
    ("kind", "key", "count", "metric"),
    [
        ("hr", "hr_bpm", "heart_rate_samples", "heart_rate_current"),
        ("rr", "rr_ms", "hrv_samples", "hrv_rr_ms_current"),
    ],
)
def test_rejected_watch_batch_leaves_no_readings(
    kind: str, key: str, count: str, metric: str
) -> None:
    """A rejected batch changes neither stored samples nor live sessions, even on retry."""
    _grant("watch-batch")
    client = _as("watch-batch")
    client.post(f"{_WATCH}/register", json={"device_id": "batch"})
    session = client.post(f"{_WATCH}/session/start", json={"device_id": "batch"}).json()
    state = f"{_WATCH}/session/{session['session_id']}/state"
    push = f"{_WATCH}/healthkit/push"
    instant = datetime.now(UTC) - timedelta(hours=1)
    valid = {key: 71, "timestamp": instant.isoformat()}
    summary = f"{_WATCH}/daily-summary?date={instant.date()}"
    assert client.post(push, json={"data_type": kind, "samples": [valid]}).status_code == 200
    before = client.get(summary).json()
    next_sample = {**valid, key: 72}
    invalid: tuple[object, ...] = ("invalid", "", "nan", "inf", [], False, 10**400)
    for bad in invalid:
        batch = {"data_type": kind, "samples": [next_sample, {key: bad}]}
        assert client.post(push, json=batch).status_code == 400
        live = client.get(state).json()["realtime_metrics"]
        assert (live["sample_count"], live[metric]) == (1, 71)
        assert client.post(f"{_WATCH}/healthkit/sync", json={}).json()[count] == 1
        assert client.get(summary).json() == before

    retry = {"data_type": kind, "samples": [next_sample, {**valid, key: 73}]}
    assert client.post(push, json=retry).json() == {"status": "received", "count": 2}
    assert client.get(state).json()["sample_count"] == 3
    assert client.get(summary).json()[count] == 3


@pytest.mark.parametrize(
    ("kind", "sample", "average"),
    [
        ("heart_rate", {"heart_rate": 0, "hr_bpm": 72}, "heart_rate_avg"),
        ("hrv_rr", {"hr_rr_ms": 0, "rr_ms": 801}, "hrv_rr_ms_avg"),
    ],
)
def test_watch_alias_priority_matches_daily_summary(
    kind: str, sample: dict[str, int], average: str
) -> None:
    """A zero in the first field must take precedence in both views."""
    _grant("watch-alias")
    client = _as("watch-alias")
    client.post(f"{_WATCH}/register", json={"device_id": "alias"})
    session = client.post(f"{_WATCH}/session/start", json={"device_id": "alias"}).json()
    body = {"data_type": kind, "samples": [{**sample, "timestamp": "2026-12-24T01:00:00Z"}]}
    assert client.post(f"{_WATCH}/healthkit/push", json=body).status_code == 200
    state = client.get(f"{_WATCH}/session/{session['session_id']}/state").json()
    summary = client.get(f"{_WATCH}/daily-summary?date=2026-12-24").json()
    assert state["metrics"][average] == summary[average] == 0


def test_watch_window_counts_only_samples_in_the_returned_range() -> None:
    """A wider window includes older readings, never future or other accounts' data."""
    _grant("watch-window")
    client = _as("watch-window")
    now = datetime.now(UTC)
    offsets = (-48, -12, 12)
    for kind in ("hr", "rr"):
        samples = [
            {
                "timestamp": (now + timedelta(hours=h))
                .astimezone(timezone(timedelta(hours=14)))
                .isoformat(),
                "value": 71,
            }
            for h in offsets
        ]
        reply = client.post(
            f"{_WATCH}/healthkit/push", json={"data_type": kind, "samples": samples}
        )
        assert reply.json() == {"status": "received", "count": 3}
    _grant("watch-separate")
    other = _as("watch-separate")
    assert (
        other.post(
            f"{_WATCH}/healthkit/push", json={"data_type": "hr", "samples": [{"value": 90}]}
        ).status_code
        == 200
    )
    for days, count in ((1, 1), (3, 2)):
        synced = client.post(f"{_WATCH}/healthkit/sync", json={"days_back": days}).json()
        interval = synced["date_range"]
        assert datetime.fromisoformat(interval["end"]) - datetime.fromisoformat(
            interval["start"]
        ) == timedelta(days=days)
        assert (synced["heart_rate_samples"], synced["hrv_samples"]) == (count, count)


def test_watch_utc_day_uses_the_instant_instead_of_the_date_prefix() -> None:
    """Offset timestamps cross midnight in either direction. Naive timestamps mean UTC."""
    _grant("watch-midnight")
    client = _as("watch-midnight")
    samples = [
        {"timestamp": "2026-03-01T00:15:00+01:00", "value": 60},
        {"timestamp": "2026-02-28T23:45:00-01:00", "value": 80},
        {"timestamp": "2026-03-01T00:00:00", "value": 70},
        {"timestamp": "2026-03-02T00:00:00Z", "value": 90},
    ]
    for kind, average in (("heart_rate", "heart_rate_avg"), ("hrv", "hrv_rr_ms_avg")):
        assert (
            client.post(
                f"{_WATCH}/healthkit/push", json={"data_type": kind, "samples": samples}
            ).status_code
            == 200
        )
        for day, expected in (("2026-02-28", 60), ("2026-03-01", 75), ("2026-03-02", 90)):
            assert client.get(f"{_WATCH}/daily-summary?date={day}").json()[average] == expected


def test_watch_invalid_timestamp_rejects_the_batch_before_any_write() -> None:
    """A malformed or unrepresentable timestamp leaves no partial data."""
    _grant("watch-bad-date")
    client = _as("watch-bad-date")
    for timestamp in ("2026-02-30T10:00:00Z", "0001-01-01T00:00:00+01:00", 42):
        body = {
            "data_type": "hr",
            "samples": [{"value": 71}, {"value": 72, "timestamp": timestamp}],
        }
        refused = client.post(f"{_WATCH}/healthkit/push", json=body)
        assert refused.status_code == 400
        assert client.get(f"{_WATCH}/daily-summary").json() == {
            "valid": False,
            "message": "No data available",
        }


def test_watch_legacy_bad_dates_do_not_hide_valid_samples() -> None:
    """A malformed historical timestamp with today's prefix cannot enter either count."""
    _grant("watch-legacy")
    client = _as("watch-legacy")
    instant = datetime.now(UTC) - timedelta(hours=1)
    body = {"data_type": "hr", "samples": [{"timestamp": instant.isoformat(), "value": 71}]}
    assert client.post(f"{_WATCH}/healthkit/push", json=body).status_code == 200
    service = wearables_compat._service
    assert service is not None
    historical = service.apple_watch._samples["watch-legacy"]["heart_rate"]
    historical.extend([{"timestamp": f"{instant.date()}-invalid", "value": 80}, {"value": 92}])
    summary = client.get(f"{_WATCH}/daily-summary?date={instant.date()}").json()
    assert (summary["heart_rate_samples"], summary["heart_rate_avg"]) == (1, 71)
    assert client.post(f"{_WATCH}/healthkit/sync", json={}).json()["heart_rate_samples"] == 1


def test_watch_simulation_keeps_registered_devices_and_session_ownership() -> None:
    """A simulation must never relabel a companion device in the list or rights export."""
    _grant("watch-mixed")
    owner = _as("watch-mixed")
    register = f"{_WATCH}/register"
    original = owner.post(register, json={"device_id": "physical", "name": "My watch"}).json()
    session = owner.post(f"{_WATCH}/session/start", json={"device_id": "physical"}).json()
    assert original["simulated"] is False
    simulated = owner.post(f"{_WATCH}/connect-simulated").json()
    listed = owner.get(f"{_WATCH}/devices").json()
    assert listed[0] == original
    assert listed == [original, simulated]
    assert simulated["device_id"] != original["device_id"]
    assert simulated["connected"] and simulated["simulated"]
    assert owner.post(f"{_WATCH}/connect-simulated").json() == simulated
    assert _as("watch-separate").get(f"{_WATCH}/devices").json() == []

    service = wearables_compat._service
    assert service is not None
    export = service.rights_process("access", "watch-mixed", "mixed")["artifact"]
    assert export["apple_devices"] == listed
    assert export["apple_sessions"][0]["device_id"] == session["device_id"] == "physical"
    assert owner.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }
    after = service.rights_process("portability", "watch-mixed", "after")["artifact"]
    assert after["apple_sessions"] == []
    assert after["apple_devices"] == listed


def test_watch_simulation_cannot_be_replaced_by_companion_registration() -> None:
    """Reject reuse of a simulated identifier but allow normal companion updates."""
    owner = _as("watch-first-sim")
    connect = f"{_WATCH}/connect-simulated"
    with ThreadPoolExecutor(2) as pool:
        calls = [pool.submit(owner.post, connect) for _ in range(2)]
        first, second = [call.result(60).json() for call in calls]
    assert first == second
    register = f"{_WATCH}/register"
    conflict = owner.post(register, json={"device_id": first["device_id"]})
    assert conflict.status_code == 409
    assert owner.post(register, json={"device_id": "real"}).status_code == 200
    updated = owner.post(register, json={"device_id": "real", "name": "Updated"}).json()
    assert updated["name"] == "Updated"
    assert owner.get(f"{_WATCH}/devices").json() == [first, updated]
    assert owner.post(connect).json() == first


def test_watch_status_counts_only_the_callers_devices_and_running_sessions() -> None:
    """A registration or live session must never change another account's status."""
    _grant("watch-active")
    owner = _as("watch-active")
    other = _as("watch-silent")
    path = f"{_WATCH}/status"
    before = other.get(path).json()
    assert owner.post(f"{_WATCH}/register", json={"device_id": "watch1"}).status_code == 200
    assert owner.post(f"{_WATCH}/connect-simulated").status_code == 200
    session = owner.post(f"{_WATCH}/session/start", json={"device_id": "watch1"}).json()
    active = owner.get(path).json()
    assert (active["registered_devices"], active["active_sessions"]) == (2, 1)
    assert other.get(path, params={"user_id": "watch-active"}).json() == before
    assert other.post(f"{_WATCH}/register", json={"device_id": "watch1"}).status_code == 200
    assert owner.get(path).json() == active
    assert owner.post(f"{_WATCH}/session/{session['session_id']}/stop").status_code == 200
    assert owner.get(path).json()["active_sessions"] == 0
    assert other.get(path).json()["registered_devices"] == 1


def test_wearable_status_counts_only_the_callers_connected_providers() -> None:
    """Each account sees its own Garmin and WHOOP counts as integers."""
    alice, bob = _as("status-alice"), _as("status-bob")
    path = "/api/v2/wearables"
    for client, provider in ((alice, "garmin"), (bob, "whoop")):
        reply = client.post(f"{path}/connect-simulated", json={"provider": provider})
        assert reply.json()["status"] == "connected"
    for client, expected in ((alice, (1, 0)), (bob, (0, 1))):
        status = client.get(f"{path}/status").json()
        counts = status["garmin_connections"], status["whoop_connections"]
        assert counts == expected
        assert all(type(value) is int for value in counts)


def test_terra_status_counts_only_connections_listed_for_the_caller() -> None:
    """The count follows the account's own list through connection and removal."""
    alice, bob = _as("terra-active"), _as("terra-silent")
    path = "/api/v2/terra"
    for client in (alice, bob, alice):
        assert (
            client.post(f"{path}/connect/simulated", json={"provider": "OURA"}).status_code == 200
        )
    assert alice.get(f"{path}/status").json()["connected_users"] == 2
    assert bob.get(f"{path}/status").json()["connected_users"] == 1
    user = alice.get(f"{path}/users").json()["users"][0]
    assert alice.delete(f"{path}/users/{user['user_id']}").status_code == 200
    assert alice.get(f"{path}/status").json()["connected_users"] == 1
    assert bob.get(f"{path}/status").json()["connected_users"] == 1
