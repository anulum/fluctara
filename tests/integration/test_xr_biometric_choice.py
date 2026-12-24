# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — XR gaze and heart readings need the biometric choice
"""Gaze fixations and heart readings in XR sessions are biometric.

Recording XR fixations and sending WebXR gaze or heart samples need ``PUR-BIOMETRIC``; pose
and hand samples are motion and stay open. Withdrawing the choice drops the fixations kept
for the caller's XR sessions, while the sessions and other accounts' fixations stay.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.webxrcompat as webxr
import fluctara.api.v1.xrcompat as xr
from fluctara.api.v1.privacy import get_rights_store, require_biometric_choice, reset_rights_store
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.privacy.adapters import CompatMemoryRightsAdapter
from fluctara.privacy.registry import notice_version_for
from fluctara.privacy.rights import ComponentStatus, RightsOperation
from fluctara.server import _AUTH_SECRET, create_app
from tests.overtaking_support import held_after_check

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

_XR = "/api/v3/xr"
_WEBXR = "/api/v3/webxr"
_FIXATION = {"x": 0.4, "y": 0.6, "duration_ms": 240.0}
_GAZE = {"gaze_origin": [0.0, 1.6, 0.0], "gaze_direction": [0.0, 0.0, -1.0]}


def _clear() -> None:
    for store in (xr._sessions, xr._eye_records, webxr._sessions):
        store.clear()


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Empty session stores, a fresh rights store and a private database per test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    _clear()
    yield
    _clear()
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


def _xr_session(client: TestClient) -> str:
    started = client.post(f"{_XR}/session/start", json={})
    assert started.status_code == 200
    return str(started.json()["session_id"])


def test_gaze_and_heart_samples_are_refused_and_motion_stays_open() -> None:
    """Fixations, gaze and heart samples answer 403; pose samples are still counted."""
    alice = _as("xr-consent")
    xr_id = _xr_session(alice)
    webxr_id = alice.post(f"{_WEBXR}/session/create", json={}).json()["session_id"]
    for response in (
        alice.post(
            f"{_XR}/eye-tracking/record", json={"session_id": xr_id, "fixations": [_FIXATION]}
        ),
        alice.post(f"{_WEBXR}/session/{webxr_id}/eye", json=_GAZE),
        alice.post(f"{_WEBXR}/session/{webxr_id}/biometrics", json={"heart_rate": 64.0}),
    ):
        assert response.status_code == 403
        detail = response.json()["detail"]
        assert (detail["purpose"], detail["reason"]) == ("PUR-BIOMETRIC", "missing_grant")
    pose = alice.post(
        f"{_WEBXR}/session/{webxr_id}/pose",
        json={"position": [0.0, 1.6, 0.0], "orientation": [0.0, 0.0, 0.0, 1.0]},
    )
    assert pose.status_code == 200
    assert xr._eye_records == {}


def test_withdrawal_drops_the_callers_fixations_only() -> None:
    """The caller's fixations go; the session and another account's fixations stay."""
    for user_id in ("xr-withdraw", "xr-other"):
        _grant(user_id)
    alice = _as("xr-withdraw")
    bob = _as("xr-other")
    mine = _xr_session(alice)
    theirs = _xr_session(bob)
    for client, sid in ((alice, mine), (bob, theirs)):
        recorded = client.post(
            f"{_XR}/eye-tracking/record", json={"session_id": sid, "fixations": [_FIXATION]}
        )
        assert recorded.json() == {"recorded": 1, "total": 1}

    assert alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }

    assert alice.get(f"{_XR}/eye-tracking/{mine}/analysis").json()["fixation_count"] == 0
    assert bob.get(f"{_XR}/eye-tracking/{theirs}/analysis").json()["fixation_count"] == 1
    assert alice.post(f"{_XR}/session/{mine}/end").status_code == 200


def test_forgetting_counts_fixations() -> None:
    """The forgetter reports how many fixations it dropped."""
    client = _as("xr-mine")
    _grant("xr-mine")
    batch = {"session_id": _xr_session(client), "fixations": [_FIXATION, _FIXATION]}
    assert client.post(f"{_XR}/eye-tracking/record", json=batch).is_success
    nobody = cast("Session", None)
    assert xr.forget_eye_tracking("xr-mine", nobody) == 2
    assert xr.forget_eye_tracking("xr-mine", nobody) == 0


@pytest.fixture
def xr_operator() -> Iterator[TestClient]:
    """Use the service's operator configuration and restore it after this case."""
    previous = os.environ.get(OPERATOR_ENV)
    os.environ[OPERATOR_ENV] = "xr-operator"
    try:
        yield _as("xr-operator")
    finally:
        if previous is None:
            os.environ.pop(OPERATOR_ENV, None)
        else:
            os.environ[OPERATOR_ENV] = previous


def test_xr_end_preserves_the_first_result_and_excludes_finished_sessions(
    xr_operator: TestClient,
) -> None:
    """Operator counts follow open sessions and retrying end preserves the first duration."""
    client = _as("xr-active")
    sid = _xr_session(client)
    other = _xr_session(xr_operator)
    status = f"{_XR}/status"
    assert xr_operator.get(status).json()["active_sessions"] == 2
    end = f"{_XR}/session/{sid}/end"
    first = client.post(end).json()
    assert first["duration_seconds"] == first["ended_at"] - first["started_at"]
    assert client.post(end).json() == first
    assert xr_operator.get(status).json()["active_sessions"] == 1
    assert xr_operator.post(f"{_XR}/session/{other}/end").is_success
    assert xr_operator.get(status).json()["active_sessions"] == 0


def test_xr_end_freezes_gaze_and_audio_without_preventing_erasure() -> None:
    """Closed sessions keep authorised reads, normal access refusals and deletion."""
    user = "xr-ended"
    _grant(user)
    client = _as(user)
    sid = _xr_session(client)
    path = f"{_XR}/session/{sid}"
    record = f"{_XR}/eye-tracking/record"
    analysis = f"{_XR}/eye-tracking/{sid}/analysis"
    body = {"session_id": sid, "fixations": [_FIXATION]}
    writes = [
        (record, body),
        (f"{path}/spatial-audio", {"azimuth": 40}),
        (f"{path}/audio-source", {"frequency_hz": 125}),
    ]
    for url, payload in writes:
        assert client.post(url, json=payload).is_success
    ended = client.post(f"{path}/end").json()
    replies = [client.post(url, json=payload) for url, payload in writes]
    assert [r.status_code for r in replies] == [409, 409, 409]
    for reply in replies:
        assert reply.json() == {
            "detail": "This XR session has ended. Start a new session to continue."
        }
    assert client.post(f"{path}/end").json() == ended
    assert client.get(analysis).json()["fixation_count"] == 1

    other = _as("xr-foreign")
    assert other.post(record, json=body).status_code == 403
    _grant("xr-foreign")
    for url, payload in writes:
        assert other.post(url, json=payload).status_code == 404
    assert client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }
    assert client.post(record, json=body).status_code == 403
    assert client.get(analysis).json()["fixation_count"] == 0
    assert client.post(f"{path}/end").json() == ended
    result = CompatMemoryRightsAdapter().process(RightsOperation.ERASURE, user, "xr-ended")
    assert result.status == ComponentStatus.COMPLETED
    assert client.get(analysis).status_code == 404
    assert client.post(f"{path}/end").status_code == 404


def test_webxr_retries_preserve_the_first_start_and_stop() -> None:
    """A retry cannot rewrite the session's timestamps or measured duration."""
    client = _as("webxr-retry")
    sid = client.post(f"{_WEBXR}/session/create", json={}).json()["session_id"]
    path = f"{_WEBXR}/session/{sid}"
    started = client.post(f"{path}/start").json()
    assert started["started_at"] is not None
    assert client.post(f"{path}/start").json() == started
    stopped = client.post(f"{path}/stop").json()
    assert stopped["started_at"] == started["started_at"]
    assert stopped["duration_seconds"] == stopped["stopped_at"] - started["started_at"]
    assert client.post(f"{path}/stop").json() == stopped
    assert client.get(path).json() == stopped


@pytest.mark.parametrize("start", [True, False])
def test_webxr_stop_closes_all_streams_to_late_samples(start: bool) -> None:
    """A stopped session stays readable and unchanged, even if it never started."""
    owner = "webxr-owner"
    _grant(owner)
    client = _as(owner)
    sid = client.post(f"{_WEBXR}/session/create", json={}).json()["session_id"]
    path = f"{_WEBXR}/session/{sid}"
    if start:
        assert client.post(f"{path}/start").status_code == 200
    samples = {
        "pose": {"position": [0, 1, 0], "orientation": [0, 0, 0, 1]},
        "hand": {"hand": "left", "joints": [[0, 1, 0]]},
        "eye": _GAZE,
        "biometrics": {"heart_rate": 64.0},
    }
    for stream, sample in samples.items():
        assert client.post(f"{path}/{stream}", json=sample).status_code == 200
    stopped = client.post(f"{path}/stop").json()
    assert ("duration_seconds" in stopped) is start
    view = client.get(f"{path}/visualization").json()
    replies = [client.post(f"{path}/{key}", json=value) for key, value in samples.items()]
    replies.append(client.post(f"{path}/start"))
    for response in replies:
        assert response.status_code == 409
        assert response.json() == {
            "detail": "This WebXR session has stopped. Create a new session to continue."
        }
    assert client.post(f"{path}/stop").json() == stopped
    assert client.get(path).json() == stopped
    assert client.get(f"{path}/visualization").json() == view
    other = _as("webxr-other")
    assert other.post(f"{path}/eye", json=_GAZE).status_code == 403
    _grant("webxr-other")
    assert other.post(f"{path}/eye", json=_GAZE).status_code == 404
    assert other.post(f"{path}/start").status_code == 404
    assert client.delete(path).status_code == 200


def test_webxr_stop_overtakes_an_admitted_sample_and_preserves_erasure() -> None:
    """A delayed heart sample cannot change a stopped session or impede later erasure."""
    owner = "webxr-delayed"
    _grant(owner)
    client = _as(owner)
    sid = client.post(f"{_WEBXR}/session/create", json={}).json()["session_id"]
    path = f"{_WEBXR}/session/{sid}"
    assert client.post(f"{path}/start").is_success
    stream = f"{path}/biometrics"
    sample = {"heart_rate": 64.0}
    assert client.post(stream, json=sample).is_success
    with (
        ThreadPoolExecutor(2) as pool,
        held_after_check(require_biometric_choice.__code__) as (checked, resume),
    ):
        late = pool.submit(client.post, stream, json=sample)
        assert checked.wait(60)
        stopped = pool.submit(client.post, f"{path}/stop").result(60).json()
        assert stopped["biometric_samples"] == 1
        resume.set()
        assert late.result(60).status_code == 409
    assert client.get(path).json() == stopped
    withdrawal = client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC")
    assert withdrawal.json() == {"withdrawn": True}
    assert client.post(stream, json=sample).status_code == 403
    assert client.get(path).json() == stopped
    result = CompatMemoryRightsAdapter().process(RightsOperation.ERASURE, owner, "webxr-stopped")
    assert result.status == ComponentStatus.COMPLETED
    assert client.get(path).status_code == 404


def test_webxr_stop_includes_a_sample_already_inside_the_write_lock() -> None:
    """Once a sample passes the open check, stop must wait and include it."""
    owner = "webxr-writing"
    _grant(owner)
    client = _as(owner)
    sid = client.post(f"{_WEBXR}/session/create", json={}).json()["session_id"]
    path = f"{_WEBXR}/session/{sid}"
    assert client.post(f"{path}/start").is_success
    with (
        ThreadPoolExecutor(2) as pool,
        held_after_check(webxr._open_session.__code__) as (checked, resume),
    ):
        sample = pool.submit(client.post, f"{path}/eye", json=_GAZE)
        assert checked.wait(60)
        stop = pool.submit(client.post, f"{path}/stop")
        with pytest.raises(TimeoutError):
            stop.result(0.5)
        resume.set()
        assert sample.result(60).json()["total_eye_samples"] == 1
        stopped = stop.result(60).json()
    assert stopped["eye_samples"] == 1
    assert client.get(path).json() == stopped


@pytest.mark.parametrize("admitted_only", [True, False])
def test_xr_gaze_and_end_are_serialised(admitted_only: bool) -> None:
    """End can overtake a consent check but cannot split the open check from its write."""
    owner = "xr-race"
    _grant(owner)
    client = _as(owner)
    sid = _xr_session(client)
    body = {"session_id": sid, "fixations": [_FIXATION]}
    check = require_biometric_choice if admitted_only else xr._open_session
    with (
        ThreadPoolExecutor(2) as pool,
        held_after_check(check.__code__) as (checked, resume),
    ):
        gaze = pool.submit(client.post, f"{_XR}/eye-tracking/record", json=body)
        assert checked.wait(60)
        end = pool.submit(client.post, f"{_XR}/session/{sid}/end")
        if admitted_only:
            assert end.result(60).is_success
        else:
            with pytest.raises(TimeoutError):
                end.result(0.5)
        resume.set()
        assert gaze.result(60).status_code == (409 if admitted_only else 200)
        assert end.result(60).is_success
    summary = client.get(f"{_XR}/eye-tracking/{sid}/analysis").json()
    assert summary["fixation_count"] == (0 if admitted_only else 1)


def test_fixation_duration_rejects_whole_batch_and_keeps_analysis_readable() -> None:
    """A bad duration cannot change the count or break later valid measurements."""
    client = _as("xr-duration")
    _grant("xr-duration")
    sid = _xr_session(client)
    record = f"{_XR}/eye-tracking/record"
    analysis = f"{_XR}/eye-tracking/{sid}/analysis"
    first = {"session_id": sid, "fixations": [{"duration_ms": "125"}, {"x": 0.1}]}
    assert client.post(record, json=first).json() == {"recorded": 2, "total": 2}
    other = _as("xr-duration-other")
    malformed = {"session_id": sid, "fixations": [{"duration_ms": "oops"}]}
    assert other.post(record, json=malformed).status_code == 403
    _grant("xr-duration-other")
    assert other.post(record, json=malformed).status_code == 404
    invalid: tuple[object, ...] = (
        "oops",
        "NaN",
        "Infinity",
        "1e400",
        -1,
        True,
        None,
        [],
        {},
        10**400,
    )
    for bad in invalid:
        batch = {"session_id": sid, "fixations": [_FIXATION, {"duration_ms": bad}]}
        assert client.post(record, json=batch).status_code == 400
        assert client.get(analysis).json()["total_duration_ms"] == 325
    last = {"session_id": sid, "fixations": [{"duration_ms": 0}, {"duration_ms": 250}]}
    assert client.post(record, json=last).json() == {"recorded": 2, "total": 4}
    assert client.get(analysis).json() == {
        "session_id": sid,
        "fixation_count": 4,
        "average_duration_ms": 143.75,
        "total_duration_ms": 575,
    }
    assert client.post(f"{_XR}/session/{sid}/end").is_success
    assert client.post(record, json=malformed).status_code == 409


def test_fixation_duration_total_must_fit_within_and_across_batches() -> None:
    """The session total must stay finite and be cleared with the readings."""
    client = _as("xr-sum")
    _grant("xr-sum")
    sid = _xr_session(client)
    record = f"{_XR}/eye-tracking/record"
    analysis = f"{_XR}/eye-tracking/{sid}/analysis"
    large = {"duration_ms": 1e308}
    single = {"session_id": sid, "fixations": [large]}
    assert (
        client.post(record, json={"session_id": sid, "fixations": [large, large]}).status_code
        == 400
    )
    assert client.get(analysis).json()["fixation_count"] == 0
    assert client.post(record, json=single).is_success
    assert client.post(record, json=single).status_code == 400
    assert client.get(analysis).json()["total_duration_ms"] == 1e308
    assert client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").is_success
    _grant("xr-sum")
    assert client.post(record, json=single).json() == {"recorded": 1, "total": 1}
    assert client.get(analysis).json()["total_duration_ms"] == 1e308
