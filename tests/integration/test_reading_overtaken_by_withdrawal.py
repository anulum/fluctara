# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Readings of requests that a withdrawal overtakes
"""Leave no reading behind when a withdrawal overtakes the request that carries it.

A real request is held right after its check of the choice. The withdrawal of the same
account erases meanwhile, and it has to wait for the request and erase once more. One store
keeps its readings in memory under a lock, one in memory without a lock, one in the database.
"""

from __future__ import annotations

import math
import sys
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Event
from types import CodeType
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import biometric_choice_refusal_reason, require_biometric_choice
from fluctara.api.v1.xrcompat import forget_eye_tracking
from fluctara.db.engine import get_session
from fluctara.intelligence.continuous_monitor_compat import get_continuous_monitor_compat_service
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.privacy.admissions import choice_admissions
from fluctara.voiceai.suite import VoiceAI
from tests.overtaking_support import withdraw_beside

_CONSENT = "/api/v1/privacy/consent"
_WITHDRAW = f"{_CONSENT}/withdraw/PUR-BIOMETRIC"
_BASELINE = "/api/v2/monitor/baseline"
_OUTCOMES = "/api/v1/data/outcomes"
_VOICE = "/api/v1/voiceai/voice"
_XR = "/api/v3/xr"
_WAIT_SECONDS = 60.0

type _Reading = tuple[str, dict[str, Any], Callable[[], int]]


def _gaze(client: TestClient, _owner: str) -> _Reading:
    """Gaze of an XR session, kept in memory under a lock."""
    session = client.post(f"{_XR}/session/start", json={}).json()["session_id"]
    body = {"session_id": session, "fixations": [{"x": 0.4, "y": 0.6, "duration_ms": 240.0}]}
    analysis = f"{_XR}/eye-tracking/{session}/analysis"
    return (
        f"{_XR}/eye-tracking/record",
        body,
        lambda: int(client.get(analysis).json()["fixation_count"]),
    )


def _baseline(client: TestClient, owner: str) -> _Reading:
    """Resting baseline of the monitor, kept in memory without a lock."""
    return (
        _BASELINE,
        {"avg_heart_rate": 61.0},
        lambda: int(client.get(f"{_BASELINE}/{owner}").json().get("avg_heart_rate") == 61.0),
    )


def _voice(client: TestClient, _owner: str) -> _Reading:
    """Measures of a recorded voice, kept in the database."""
    samples = [math.sin(2 * math.pi * 150 * n / 8000) for n in range(800)]
    return (
        f"{_VOICE}/analyze",
        {"audio_samples": samples},
        lambda: len(client.get(f"{_VOICE}/history").json()["history"]),
    )


def _outcome(client: TestClient, _owner: str) -> _Reading:
    """Readings of a study outcome, whose route reserves the database first."""

    def stored() -> int:
        """Count the outcomes that still hold readings."""
        outcomes = client.get(_OUTCOMES).json()["outcomes"]
        return sum(bool(outcome["biometrics"]) for outcome in outcomes)

    body = {"session_id": "s1", "protocol_id": "p1", "biometrics": {"hrv": 50}}
    return _OUTCOMES, body, stored


@pytest.fixture
def owner(client: TestClient, grant_biometrics: Callable[[str], None]) -> str:
    """Sign a new account in on the shared client and record its choice."""
    user = uuid4().hex[:16]
    grant_biometrics(user)
    client.headers["Authorization"] = "Bearer " + create_token(user, get_auth_secret())
    return user


@contextmanager
def _held_after_the_check() -> Iterator[tuple[Event, Event]]:
    """Hold the next request that has passed the check until the second event is set."""
    checked, resume = Event(), Event()

    def hold(_code: CodeType, _offset: int, _value: object) -> None:
        """Observe the real check without replacing it."""
        if not checked.is_set():
            checked.set()
            assert resume.wait(_WAIT_SECONDS)

    monitor = sys.monitoring
    tool = next(number for number in (3, 4) if monitor.get_tool(number) is None)
    monitor.use_tool_id(tool, "request held after its check")
    try:
        monitor.register_callback(tool, monitor.events.PY_RETURN, hold)
        monitor.set_local_events(tool, require_biometric_choice.__code__, monitor.events.PY_RETURN)
        yield checked, resume
    finally:
        resume.set()
        monitor.clear_tool_id(tool)
        monitor.free_tool_id(tool)


@pytest.mark.parametrize("prepare", [_gaze, _baseline, _voice])
def test_reading_of_an_overtaken_request_is_erased(
    client: TestClient, owner: str, prepare: Callable[[TestClient, str], _Reading]
) -> None:
    """The request ends as admitted, and its reading does not survive the withdrawal."""
    path, body, stored = prepare(client, owner)
    assert client.post(path, json=body).status_code == 200
    assert stored() == 1
    with ThreadPoolExecutor(2) as pool:
        with _held_after_the_check() as (checked, resume):
            request = pool.submit(client.post, path, json=body)
            assert checked.wait(_WAIT_SECONDS)
            withdrawal = withdraw_beside(pool, lambda: client.post(_WITHDRAW))
            assert not withdrawal.done(), "the withdrawal left an admitted request behind"
            # HTTP reads are now unavailable until the second pass. Verify the
            # first pass independently against the live stores while the writer waits.
            with get_session() as db:
                if path.startswith(_XR):
                    assert forget_eye_tracking(owner, db) == 0
                    read = f"{_XR}/eye-tracking/{body['session_id']}/analysis"
                elif path.startswith(_VOICE):
                    assert VoiceAI(db=db).get_biomarker_history(owner, 1) == []
                    read = f"{_VOICE}/history"
                else:
                    service = get_continuous_monitor_compat_service()
                    assert service.get_baseline(owner).get("avg_heart_rate") != 61.0
                    read = f"{_BASELINE}/{owner}"
            assert client.get(read).status_code == 503
            assert biometric_choice_refusal_reason(owner) == "withdrawn"
            resume.set()
            assert request.result(_WAIT_SECONDS).status_code == 200
        reply = withdrawal.result(_WAIT_SECONDS)
    assert (reply.status_code, reply.json()) == (200, {"withdrawn": True})
    assert stored() == 0


def test_a_new_choice_waits_for_the_erasure(client: TestClient, owner: str) -> None:
    """The grant is stored after the overtaken reading is erased, and later readings stay."""
    path, body, stored = _baseline(client, owner)
    grant = {"purpose": "PUR-BIOMETRIC", "granted": True}
    with ThreadPoolExecutor(3) as pool:
        with _held_after_the_check() as (checked, resume):
            request = pool.submit(client.post, path, json=body)
            assert checked.wait(_WAIT_SECONDS)
            withdrawal = withdraw_beside(pool, lambda: client.post(_WITHDRAW))
            renewal = pool.submit(client.post, _CONSENT, json=grant)
            with pytest.raises(TimeoutError):
                renewal.result(0.5)
            assert biometric_choice_refusal_reason(owner) == "withdrawn"
            resume.set()
            assert request.result(_WAIT_SECONDS).status_code == 200
        assert withdrawal.result(_WAIT_SECONDS).status_code == 200
        assert renewal.result(_WAIT_SECONDS).status_code == 200
    assert stored() == 0
    assert client.post(path, json=body).status_code == 200
    assert stored() == 1


@pytest.mark.parametrize("prepare", [_baseline, _outcome])
def test_no_reading_is_admitted_while_an_erasure_runs(
    client: TestClient, owner: str, prepare: Callable[[TestClient, str], _Reading]
) -> None:
    """A choice given again does not let a reading into a store that is being erased."""
    path, body, stored = prepare(client, owner)
    answers: list[Any] = []

    def clean() -> dict[str, int]:
        """Try to store a reading during the erasure."""
        answers.append(client.post(path, json=body))
        with choice_admissions.operation():
            answers.append(biometric_choice_refusal_reason(owner))
        return {}

    choice_admissions.erase(owner, "PUR-BIOMETRIC", clean)
    refused, reason = answers
    assert (refused.status_code, refused.json()["detail"]["reason"]) == (403, "choice_changed")
    assert reason == "choice_changed"
    assert stored() == 0
    assert client.post(path, json=body).status_code == 200
    assert stored() == 1
