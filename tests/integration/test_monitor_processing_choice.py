# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The processing choice on retained monitor readings
"""Exercise session and baseline requests across real processing decisions."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import get_rights_store, require_biometric_choice
from fluctara.intelligence.continuous_monitor_compat import ContinuousMonitorCompatibilityService
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.privacy.registry import notice_version_for
from tests.overtaking_support import held_after_check, renew_elsewhere

ROOT = "/api/v2/monitor"
STATUS = ROOT + "/status"
WITHDRAW = "/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC"


@contextmanager
def signed_in(app: FastAPI) -> Iterator[tuple[TestClient, str]]:
    """Keep a new identity on its own client."""
    owner = uuid4().hex[:16]
    with closing(TestClient(app)) as caller:
        caller.headers["Authorization"] = "Bearer " + create_token(owner, get_auth_secret())
        yield caller, owner


def start(caller: TestClient) -> str:
    """Start a real manual monitoring session, returning its path."""
    response = caller.post(ROOT + "/session/start", json={"sources": ["manual"]})
    assert response.status_code == 200
    session_id = response.json()["session_id"]
    assert isinstance(session_id, str) and session_id
    return ROOT + "/session/" + session_id


def test_withdrawal_before_the_first_monitor_session(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """Withdrawal works before the service has any data and leaves empty lookups intact."""
    with signed_in(app) as (reader, owner):
        grant_biometrics(owner)
        withdrawn = reader.post(WITHDRAW)
        assert withdrawn.status_code == 200 and withdrawn.json()["withdrawn"] is True
        plain = reader.get(STATUS)
        assert plain.status_code == 200
        assert plain.json()["total_sessions"] == plain.json()["baselines_stored"] == 0
        assert reader.get(ROOT + "/session/missing/state").status_code == 404
        assert reader.get(ROOT + "/baseline/" + owner).json()["valid"] is False


@pytest.mark.parametrize("reason", ["restricted", "expired"])
def test_monitor_details_respect_the_current_processing_choice(
    app: FastAPI, grant_biometrics: Callable[[str], None], reason: str
) -> None:
    """Do not reveal a reading or complete a session while processing is paused."""
    with signed_in(app) as (reader, owner):
        grant_biometrics(owner)
        try:
            baseline = ROOT + "/baseline"
            assert reader.post(baseline, json={"avg_heart_rate": 69}).is_success
            current = start(reader)
            assert reader.post(current + "/sample", json={"heart_rate": 71}).is_success
            restriction = "/api/v1/privacy/restrictions"
            pause = {"purpose": "PUR-BIOMETRIC", "kind": "restriction"}
            if reason == "restricted":
                assert reader.post(restriction, json={**pause, "active": True}).is_success
            else:
                get_rights_store().record_grant(
                    owner,
                    "PUR-BIOMETRIC",
                    notice_version_for("PUR-BIOMETRIC"),
                    granted=True,
                    decision_code="test.expired",
                    expires_at="2001-01-01T00:00:00Z",
                )
            replies = [
                reader.get(current + "/state"),
                reader.get(baseline + "/" + owner),
                reader.post(current + "/alert/unknown/acknowledge"),
                reader.post(current + "/stop"),
            ]
            assert [reply.status_code for reply in replies] == [403] * len(replies)
            for reply in replies:
                assert reply.json()["detail"]["reason"] == reason
                assert "heart_rate" not in reply.text
            if reason == "restricted":
                assert reader.post(restriction, json={**pause, "active": False}).is_success
            else:
                grant_biometrics(owner)
            assert reader.get(STATUS).json()["active_sessions"] == 1
            assert reader.get(baseline + "/" + owner).json()["avg_heart_rate"] == 69
            assert reader.post(current + "/sample", json={"heart_rate": 73}).is_success
            assert reader.get(current + "/state").json()["session"]["sample_count"] == 2
        finally:
            assert reader.post(WITHDRAW).is_success


def test_monitor_details_cannot_be_cached(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """Personal readings must not be served again by the browser or an intermediary."""
    with signed_in(app) as (reader, owner):
        grant_biometrics(owner)
        try:
            current = start(reader)
            baseline = ROOT + "/baseline"
            for reply in (
                reader.post(baseline, json={"avg_heart_rate": 69}),
                reader.get(baseline + "/" + owner),
                reader.post(current + "/sample", json={"heart_rate": 76}),
                reader.get(current + "/state"),
                reader.post(current + "/stop"),
            ):
                assert reply.status_code == 200
                assert {"private", "no-store"} <= {
                    part.strip() for part in reply.headers.get("cache-control", "").split(",")
                }
        finally:
            assert reader.post(WITHDRAW).is_success


def test_monitor_details_recheck_a_restriction_after_reading(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """The choice can be paused even when the grant and last withdrawal are unchanged."""
    with signed_in(app) as (reader, owner), closing(TestClient(app)) as other:
        grant_biometrics(owner)
        try:
            current = start(reader)
            assert reader.post(current + "/sample", json={"heart_rate": 71}).is_success
            restriction = "/api/v1/privacy/restrictions"
            pause = {"purpose": "PUR-BIOMETRIC", "kind": "restriction"}
            other.headers["Authorization"] = reader.headers["Authorization"]
            operation = ContinuousMonitorCompatibilityService.get_session_state.__code__
            with (
                ThreadPoolExecutor(1) as pool,
                held_after_check(operation) as (ready, resume),
            ):
                pending = pool.submit(reader.get, current + "/state")
                assert ready.wait(30)
                assert other.post(restriction, json={**pause, "active": True}).is_success
                resume.set()
                reply = pending.result(timeout=30)
            assert reply.status_code == 403
            assert reply.json()["detail"]["reason"] == "restricted"
            assert "heart_rate" not in reply.text
            assert other.post(restriction, json={**pause, "active": False}).is_success
            assert reader.get(current + "/state").status_code == 200
        finally:
            assert reader.post(WITHDRAW).is_success


@pytest.mark.parametrize("resource", ["state", "baseline", "stop"])
def test_consent_change_during_a_monitor_detail_read(
    app: FastAPI, grant_biometrics: Callable[[str], None], resource: str
) -> None:
    """A detail or stop response cannot return the old values after a renewed choice."""
    with signed_in(app) as (reader, owner):
        grant_biometrics(owner)
        try:
            baseline = ROOT + "/baseline"
            assert reader.post(baseline, json={"avg_heart_rate": 69}).is_success
            current = start(reader)
            assert reader.post(current + "/sample", json={"heart_rate": 71}).is_success
            method, url, operation = {
                "state": (
                    "GET",
                    current + "/state",
                    ContinuousMonitorCompatibilityService.get_session_state.__code__,
                ),
                "baseline": (
                    "GET",
                    baseline + "/" + owner,
                    ContinuousMonitorCompatibilityService.get_baseline.__code__,
                ),
                "stop": (
                    "POST",
                    current + "/stop",
                    ContinuousMonitorCompatibilityService.stop_session.__code__,
                ),
            }[resource]
            with (
                ThreadPoolExecutor(1) as pool,
                held_after_check(operation) as (ready, resume),
            ):
                pending = pool.submit(reader.request, method, url)
                assert ready.wait(30)
                renew_elsewhere(owner, "PUR-BIOMETRIC")
                resume.set()
                reply = pending.result(timeout=30)
            assert reply.status_code == 403
            assert reply.json()["detail"]["reason"] == "choice_changed"
            assert "heart_rate" not in reply.text
            assert reader.get(current + "/state").status_code == 404
            assert reader.get(baseline + "/" + owner).json()["valid"] is False
        finally:
            assert reader.post(WITHDRAW).is_success


def test_fresh_read_after_a_renewal_uses_only_the_new_sessions(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """Another writer can record a withdrawal and renewal while this server is idle."""
    with signed_in(app) as (reader, owner):
        grant_biometrics(owner)
        try:
            old = start(reader)
            assert reader.post(old + "/sample", json={"heart_rate": 133}).is_success
            assert reader.post(old + "/stop").is_success
            assert reader.get(STATUS).json()["total_sessions"] == 1
            renew_elsewhere(owner, "PUR-BIOMETRIC")
            new = start(reader)
            assert reader.post(new + "/sample", json={"heart_rate": 73}).is_success
            assert reader.get(STATUS).json()["total_sessions"] == 1
            assert reader.get(old + "/state").status_code == 404
            assert reader.get(new + "/state").json()["session"]["sample_count"] == 1
        finally:
            assert reader.post(WITHDRAW).is_success


def test_confirming_the_same_consent_preserves_existing_readings(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """Renew a valid grant in place without first withdrawing it."""
    with signed_in(app) as (reader, owner):
        grant_biometrics(owner)
        try:
            session = start(reader)
            assert reader.post(session + "/sample", json={"heart_rate": 78}).is_success
            grant_biometrics(owner)
            assert reader.get(STATUS).json()["active_sessions"] == 1
            assert reader.get(session + "/state").json()["session"]["sample_count"] == 1
        finally:
            assert reader.post(WITHDRAW).is_success


def test_delayed_writer_leaves_new_consent_and_new_baseline_intact(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """An older request must neither replace a newer baseline nor erase the new session."""
    baseline = ROOT + "/baseline"
    with signed_in(app) as (reader, owner):
        grant_biometrics(owner)
        try:
            assert reader.post(baseline, json={"avg_heart_rate": 69}).is_success
            old = start(reader)
            with (
                ThreadPoolExecutor(1) as pool,
                held_after_check(require_biometric_choice.__code__) as (reached, resume),
            ):
                future = pool.submit(reader.post, baseline, json={"avg_heart_rate": 76})
                assert reached.wait(30)
                renew_elsewhere(owner, "PUR-BIOMETRIC")
                assert reader.get(old + "/state").status_code == 404
                assert reader.get(baseline + "/" + owner).json()["valid"] is False
                new = start(reader)
                assert reader.post(new + "/sample", json={"heart_rate": 77}).is_success
                assert reader.post(baseline, json={"avg_heart_rate": 64}).is_success
                resume.set()
                assert future.result(timeout=30).status_code == 403
            assert reader.get(new + "/state").status_code == 200
            assert reader.get(baseline + "/" + owner).json()["avg_heart_rate"] == 64
            assert reader.get(new + "/state").json()["session"]["sample_count"] == 1
        finally:
            assert reader.post(WITHDRAW).is_success


def test_pausing_an_empty_account_keeps_the_missing_detail_responses(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """There is nothing to process when the caller has no readings."""
    with signed_in(app) as (reader, owner):
        grant_biometrics(owner)
        restriction = "/api/v1/privacy/restrictions"
        pause = {"purpose": "PUR-BIOMETRIC", "kind": "restriction"}
        try:
            assert reader.post(restriction, json={**pause, "active": True}).is_success
            state = reader.get(ROOT + "/session/missing/state")
            baseline = reader.get(ROOT + "/baseline/" + owner)
            assert (state.status_code, baseline.status_code) == (404, 200)
            assert baseline.json() == {"valid": False, "message": "No baseline set"}
        finally:
            assert reader.post(restriction, json={**pause, "active": False}).is_success
            assert reader.post(WITHDRAW).is_success


@pytest.mark.parametrize("event", ["pause", "renew", "repeat"])
@pytest.mark.parametrize("stage", ["admission", "result"])
def test_a_delayed_sample_needs_an_uninterrupted_choice(
    app: FastAPI, grant_biometrics: Callable[[str], None], stage: str, event: str
) -> None:
    """Wait on a real write without an intervening request to the monitor."""
    with signed_in(app) as (reader, owner), closing(TestClient(app)) as other:
        grant_biometrics(owner)
        other.headers["Authorization"] = reader.headers["Authorization"]
        restriction = "/api/v1/privacy/restrictions"
        pause = {"purpose": "PUR-BIOMETRIC", "kind": "restriction"}
        try:
            current = start(reader)
            assert reader.post(current + "/sample", json={"heart_rate": 70}).is_success
            check = (
                require_biometric_choice
                if stage == "admission"
                else ContinuousMonitorCompatibilityService.add_sample
            )
            with (
                ThreadPoolExecutor(1) as pool,
                held_after_check(check.__code__) as (ready, resume),
            ):
                pending = pool.submit(reader.post, current + "/sample", json={"heart_rate": 133})
                assert ready.wait(30)
                if event == "pause":
                    assert other.post(restriction, json={**pause, "active": True}).is_success
                elif event == "renew":
                    renew_elsewhere(owner, "PUR-BIOMETRIC")
                else:
                    grant_biometrics(owner)
                resume.set()
                reply = pending.result(timeout=30)
            if event == "pause":
                assert other.post(restriction, json={**pause, "active": False}).is_success
            state = reader.get(current + "/state")
            if event == "repeat":
                assert reply.status_code == 200 and reply.json()["sample_count"] == 2
                assert state.json()["session"]["sample_count"] == 2
                return
            if event == "pause":
                assert state.status_code == 200
                assert state.json()["session"]["sample_count"] == 1
                assert state.json()["recent_alerts"] == []
            else:
                assert state.status_code == 404
            assert reply.status_code == 403
            assert reply.json()["detail"]["reason"] == (
                "restricted" if event == "pause" else "choice_changed"
            )
            assert "sample_count" not in reply.text and "alerts" not in reply.text
        finally:
            assert reader.post(WITHDRAW).is_success


@pytest.mark.parametrize("event", ["pause", "renew", "repeat"])
def test_an_interrupted_baseline_does_not_replace_previous_values(
    app: FastAPI, grant_biometrics: Callable[[str], None], event: str
) -> None:
    """Do not return or store a prepared baseline when permission has lapsed."""
    with signed_in(app) as (reader, owner), closing(TestClient(app)) as other:
        grant_biometrics(owner)
        other.headers["Authorization"] = reader.headers["Authorization"]
        baseline = ROOT + "/baseline"
        restriction = "/api/v1/privacy/restrictions"
        pause = {"purpose": "PUR-BIOMETRIC", "kind": "restriction"}
        try:
            assert reader.post(baseline, json={"avg_heart_rate": 69}).is_success
            operation = ContinuousMonitorCompatibilityService.set_baseline.__code__
            with (
                ThreadPoolExecutor(1) as pool,
                held_after_check(operation) as (ready, resume),
            ):
                pending = pool.submit(reader.post, baseline, json={"avg_heart_rate": 80})
                assert ready.wait(30)
                if event == "pause":
                    assert other.post(restriction, json={**pause, "active": True}).is_success
                elif event == "renew":
                    renew_elsewhere(owner, "PUR-BIOMETRIC")
                else:
                    grant_biometrics(owner)
                resume.set()
                reply = pending.result(timeout=30)
            if event == "pause":
                assert other.post(restriction, json={**pause, "active": False}).is_success
            stored = reader.get(baseline + "/" + owner).json()
            if event == "repeat":
                assert reply.status_code == 200 and stored["avg_heart_rate"] == 80
                return
            if event == "pause":
                assert stored["avg_heart_rate"] == 69
            else:
                assert stored["valid"] is False
            assert reply.status_code == 403 and "avg_heart_rate" not in reply.text
        finally:
            assert reader.post(WITHDRAW).is_success


@pytest.mark.parametrize("change", ["start", "stop", "acknowledge", "calculate"])
def test_a_late_pause_leaves_the_active_session_unchanged(
    app: FastAPI, grant_biometrics: Callable[[str], None], change: str
) -> None:
    """A finished calculation still needs permission before changing retained state."""
    with signed_in(app) as (reader, owner), closing(TestClient(app)) as other:
        grant_biometrics(owner)
        other.headers["Authorization"] = reader.headers["Authorization"]
        restriction = "/api/v1/privacy/restrictions"
        pause = {"purpose": "PUR-BIOMETRIC", "kind": "restriction"}
        baseline = ROOT + "/baseline"
        try:
            assert reader.post(baseline, json={"avg_heart_rate": 69}).is_success
            current = start(reader)
            sample = reader.post(current + "/sample", json={"heart_rate": 133})
            assert sample.is_success
            alert = sample.json()["alerts"][0]["alert_id"]
            before = reader.get(current + "/state").json()
            assert before["recent_alerts"][0]["acknowledged"] is False
            service = ContinuousMonitorCompatibilityService
            operation, url, data = {
                "start": (
                    service.start_session.__code__,
                    ROOT + "/session/start",
                    {"sources": ["manual"]},
                ),
                "stop": (service.stop_session.__code__, current + "/stop", None),
                "acknowledge": (
                    service.acknowledge_alert.__code__,
                    current + "/alert/" + alert + "/acknowledge",
                    None,
                ),
                "calculate": (
                    service.calculate_baseline_from_history.__code__,
                    baseline + "/calculate",
                    {"samples": [{"heart_rate": 75}, {"heart_rate": 80}]},
                ),
            }[change]
            with (
                ThreadPoolExecutor(1) as pool,
                held_after_check(operation) as (ready, resume),
            ):
                pending = pool.submit(reader.post, url, json=data)
                assert ready.wait(30)
                assert other.post(restriction, json={**pause, "active": True}).is_success
                resume.set()
                reply = pending.result(timeout=30)
            assert reply.status_code == 403
            assert reply.json()["detail"]["reason"] == "restricted"
            assert other.post(restriction, json={**pause, "active": False}).is_success
            assert reader.get(STATUS).json()["active_sessions"] == 1
            after = reader.get(current + "/state").json()
            assert after["session"] == before["session"]
            assert after["recent_alerts"] == before["recent_alerts"]
            assert reader.get(baseline + "/" + owner).json()["avg_heart_rate"] == 69
        finally:
            assert reader.post(WITHDRAW).is_success
