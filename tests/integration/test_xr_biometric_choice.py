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
    xr._sessions["xrs_a"] = {"session_id": "xrs_a", "user_id": "xr-mine"}
    xr._eye_records["xrs_a"] = [dict(_FIXATION), dict(_FIXATION)]
    nobody = cast("Session", None)
    assert xr.forget_eye_tracking("xr-mine", nobody) == 2
    assert xr.forget_eye_tracking("xr-mine", nobody) == 0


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
