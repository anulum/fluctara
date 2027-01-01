# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Processing choices during intelligence monitoring
"""Run a real monitoring session through a pause, a renewal and concurrent changes."""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import get_rights_store, require_biometric_choice
from fluctara.intelligence import continuous_monitor_compat
from fluctara.intelligence.monitor import Alert, BiometricSample, ContinuousMonitor
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.privacy.registry import notice_version_for
from tests.overtaking_support import held_after_check, renew_elsewhere

ROOT = "/api/v1/intelligence/monitor"
WITHDRAW = "/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC"


@contextmanager
def monitoring(app: FastAPI, grant: Callable[[str], None]) -> Iterator[tuple[TestClient, str, str]]:
    """Keep each signed-in account independent and clear the retained samples afterwards."""
    owner = uuid4().hex[:16]
    grant(owner)
    with closing(TestClient(app)) as caller:
        caller.headers["Authorization"] = "Bearer " + create_token(owner, get_auth_secret())
        try:
            session = caller.post(ROOT + "/start")
            assert session.is_success
            key = session.json()["session_id"]
            assert isinstance(key, str) and key
            for n in range(6):
                sample = {"session_id": key, "heart_rate": 70 + n, "hrv_sdnn": 30 + n}
                assert caller.post(ROOT + "/sample", json=sample).is_success
            assert caller.get(ROOT + "/state/" + key).json()["sample_count"] == 6
            assert caller.get(ROOT + "/trends/" + key).json()["trends"]
            yield caller, owner, key
        finally:
            assert caller.post(WITHDRAW).is_success


def pause(caller: TestClient, active: bool, *, scope: str = "PUR-BIOMETRIC") -> None:
    """Change the processing restriction for one account."""
    response = caller.post(
        "/api/v1/privacy/restrictions",
        json={"purpose": scope, "kind": "restriction", "active": active},
    )
    assert response.is_success and response.json()["active"] is active


@pytest.mark.parametrize("reason", ["restricted", "expired"])
def test_retained_monitor_data_respects_the_current_decision(
    app: FastAPI, grant_biometrics: Callable[[str], None], reason: str
) -> None:
    """A temporary refusal must keep the data and the session available on renewal."""
    with monitoring(app, grant_biometrics) as (caller, owner, key):
        if reason == "restricted":
            pause(caller, True)
        else:
            get_rights_store().record_grant(
                owner,
                "PUR-BIOMETRIC",
                notice_version_for("PUR-BIOMETRIC"),
                granted=True,
                decision_code="test.expired",
                expires_at="2001-01-01T00:00:00Z",
            )
        results = (
            caller.get(ROOT + "/state/" + key),
            caller.get(ROOT + "/trends/" + key),
            caller.post(ROOT + "/stop/" + key),
            caller.post(ROOT + "/sample", json={"session_id": key, "heart_rate": 101}),
            caller.post(ROOT + "/start"),
        )
        assert [response.status_code for response in results] == [403] * len(results)
        for response in results:
            assert response.json()["detail"]["reason"] == reason
            assert "trends" not in response.text and "heart_rate" not in response.text
        if reason == "restricted":
            pause(caller, False)
        else:
            grant_biometrics(owner)
        assert caller.post(ROOT + "/sample", json={"session_id": key, "heart_rate": 75}).is_success
        assert caller.get(ROOT + "/state/" + key).json()["sample_count"] == 7
        assert caller.post(ROOT + "/stop/" + key).json()["total_samples"] == 7


@pytest.mark.parametrize("event", ["pause", "renew", "repeat"])
def test_new_consent_cannot_approve_a_previous_result(
    app: FastAPI, grant_biometrics: Callable[[str], None], event: str
) -> None:
    """The original grant must still be valid after the service reads the last sample."""
    with monitoring(app, grant_biometrics) as (caller, owner, key):
        path = ROOT + "/state/" + key
        with (
            ThreadPoolExecutor(1) as pool,
            held_after_check(ContinuousMonitor.get_state.__code__) as (ready, resume),
        ):
            future = pool.submit(caller.get, path)
            assert ready.wait(30)
            if event == "pause":
                pause(caller, True, scope="*")
            elif event == "renew":
                renew_elsewhere(owner, "PUR-BIOMETRIC")
            else:
                grant_biometrics(owner)
            resume.set()
            result = future.result(timeout=30)
        if event == "repeat":
            assert result.status_code == 200
            assert result.json()["sample_count"] == 6
            return
        assert result.status_code == 403
        reason = "restricted" if event == "pause" else "choice_changed"
        assert result.json()["detail"]["reason"] == reason
        assert "latest" not in result.text and "heart_rate" not in result.text
        if event == "pause":
            pause(caller, False, scope="*")
            assert caller.get(path).json()["sample_count"] == 6
        else:
            assert caller.get(path).json() == {"error": "not found"}


def test_private_monitor_replies_do_not_linger_in_caches(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """Keep readings and computed changes outside the ordinary response cache."""
    with monitoring(app, grant_biometrics) as (caller, _, key):
        for reply in (
            caller.get(ROOT + "/state/" + key),
            caller.get(ROOT + "/trends/" + key),
            caller.post(ROOT + "/stop/" + key),
        ):
            assert reply.status_code == 200
            assert "no-store" in reply.headers.get("cache-control", "")
            assert "etag" not in reply.headers


@pytest.mark.parametrize("operation", ["start", "sample", "trends", "stop"])
def test_pause_before_the_monitor_finishes_discards_the_pending_change(
    app: FastAPI, grant_biometrics: Callable[[str], None], operation: str
) -> None:
    """A late pause leaves the original session active with its six accepted samples."""
    with (
        monitoring(app, grant_biometrics) as (caller, _, key),
        closing(TestClient(app)) as other,
    ):
        other.headers["Authorization"] = caller.headers["Authorization"]
        method, route, payload, check = {
            "start": ("POST", "/start", None, ContinuousMonitor.start_session.__code__),
            "sample": (
                "POST",
                "/sample",
                {"session_id": key, "heart_rate": 130},
                ContinuousMonitor.add_sample.__code__,
            ),
            "trends": ("GET", "/trends/" + key, None, ContinuousMonitor.get_trends.__code__),
            "stop": ("POST", "/stop/" + key, None, ContinuousMonitor.stop_session.__code__),
        }[operation]
        with ThreadPoolExecutor(1) as pool, held_after_check(check) as (ready, resume):
            pending = pool.submit(caller.request, method, ROOT + route, json=payload)
            assert ready.wait(30)
            pause(other, True)
            resume.set()
            reply = pending.result(timeout=30)
        assert reply.status_code == 403
        assert reply.json()["detail"]["reason"] == "restricted"
        assert "session_id" not in reply.text and "heart_rate" not in reply.text
        pause(other, False)
        before = caller.get(ROOT + "/state/" + key).json()
        assert before["sample_count"] == 6 and before["active_alerts"] == 0
        accepted = caller.post(ROOT + "/sample", json={"session_id": key, "heart_rate": 74})
        assert accepted.json() == {"alerts": []}
        summary = caller.post(ROOT + "/stop/" + key).json()
        assert summary["total_samples"] == 7 and summary["total_alerts"] == 0


def test_delayed_sample_cannot_change_or_remove_a_new_session(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """After a new grant the next session only holds its own readings."""
    with (
        monitoring(app, grant_biometrics) as (caller, owner, key),
        closing(TestClient(app)) as other,
    ):
        other.headers["Authorization"] = caller.headers["Authorization"]
        with (
            ThreadPoolExecutor(1) as pool,
            held_after_check(require_biometric_choice.__code__) as (ready, resume),
        ):
            pending = pool.submit(
                caller.post, ROOT + "/sample", json={"session_id": key, "heart_rate": 126}
            )
            assert ready.wait(30)
            renew_elsewhere(owner, "PUR-BIOMETRIC")
            fresh = other.post(ROOT + "/start").json()["session_id"]
            accepted = other.post(ROOT + "/sample", json={"session_id": fresh, "heart_rate": 78})
            assert accepted.is_success
            resume.set()
            reply = pending.result(timeout=30)
        assert reply.status_code == 403
        assert reply.json()["detail"]["reason"] == "choice_changed"
        assert caller.get(ROOT + "/state/" + key).json() == {"error": "not found"}
        current = caller.get(ROOT + "/state/" + fresh).json()
        assert current["sample_count"] == 1 and current["latest"]["heart_rate"] == 78


def test_one_account_can_resume_without_reviving_a_withdrawn_session(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """Empty lookups keep their shape, and the second account keeps its own readings."""
    with (
        monitoring(app, grant_biometrics) as (first, owner, key),
        monitoring(app, grant_biometrics) as (second, _, independent),
    ):
        assert first.post(WITHDRAW).is_success
        assert first.get(ROOT + "/state/" + key).json() == {"error": "not found"}
        assert first.get(ROOT + "/trends/" + key).json() == {"trends": []}
        assert first.post(ROOT + "/stop/" + key).json() == {"error": "not found"}
        assert first.post(ROOT + "/start").status_code == 403
        grant_biometrics(owner)
        assert first.get(ROOT + "/state/" + key).json() == {"error": "not found"}
        assert first.post(ROOT + "/start").json()["session_id"] != key
        assert second.get(ROOT + "/state/" + independent).json()["sample_count"] == 6


def test_callback_only_sees_samples_committed_by_the_monitor() -> None:
    """A callback sees the committed reading once, both inside and outside a request."""
    service = ContinuousMonitor()
    key = service.start_session("reader").session_id
    notifications: list[tuple[str, float, int, int]] = []

    def record(session_id: str, sample: BiometricSample, alerts: list[Alert]) -> None:
        """Count accepted readings from inside the sample callback."""
        count = service.get_state(session_id)["sample_count"]
        notifications.append((session_id, sample.heart_rate, len(alerts), count))

    service.on_sample(record)
    sample = BiometricSample(timestamp=1.0, source="manual", heart_rate=125)
    with service.account("reader", None):
        alerts = service.add_sample(key, sample, "reader")
        assert not notifications
    assert notifications == [(key, 125, 1, 1)]
    with service.account("reader", None):
        assert service.acknowledge_alert(key, alerts[0].alert_id, "reader")
        assert service.get_state(key)["active_alerts"] == 1
    assert service.get_state(key)["active_alerts"] == 0
    assert service.add_sample(key, BiometricSample(timestamp=2.0, source="manual")) == []
    assert notifications == [(key, 125, 1, 1), (key, 0, 0, 2)]
    assert service.forget("reader") == 1
    assert not service.has_readings("reader")


def test_an_unknown_alert_leaves_the_other_alerts_active() -> None:
    """Only the selected alert may be acknowledged, even when two arrived together."""
    service = ContinuousMonitor()
    key = service.start_session("reader").session_id
    sample = BiometricSample(timestamp=1.0, source="manual", heart_rate=125, stress_level=90)
    first, second = service.add_sample(key, sample, "reader")
    assert service.get_state(key)["active_alerts"] == 2
    with service.account("reader", None):
        assert not service.acknowledge_alert(key, "missing", "reader")
        assert service.acknowledge_alert(key, second.alert_id, "reader")
        assert not first.acknowledged and not second.acknowledged
    assert not first.acknowledged and second.acknowledged
    assert service.get_state(key)["active_alerts"] == 1


def test_monitor_session_runs_without_the_application_dependencies() -> None:
    """The standalone monitor can collect, summarise and forget without the web app."""
    program = """
import json
import runpy
import sys

monitor = runpy.run_path(sys.argv[1])
service = monitor["get_continuous_monitor_compat_service"]()
baseline = service.calculate_baseline_from_history(
    "reader", [{"hrv_sdnn": 52, "heart_rate": 68}, {"hrv_sdnn": 62, "heart_rate": 72}]
)
session_id = service.start_session("reader", ["manual"])["session_id"]
sample = service.add_sample(session_id, {"heart_rate": 69}, owner="reader")
service.stop_session(session_id, owner="reader")
print(json.dumps([
    baseline["avg_hrv_sdnn"], baseline["avg_heart_rate"], sample["sample_count"],
    service.status()["active_sessions"],
    service.forget("reader"),
    service.status()["total_sessions"],
]))
"""
    result = subprocess.run(
        [sys.executable, "-B", "-I", "-S", "-c", program, continuous_monitor_compat.__file__],
        text=True,
        capture_output=True,
        check=True,
        timeout=300,
    )
    assert json.loads(result.stdout) == [57, 70, 1, 0, 2, 0]
