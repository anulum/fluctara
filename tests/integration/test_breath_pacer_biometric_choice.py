# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Heart beats sent to a pacer session or socket need the biometric choice
"""RR intervals sent to a pacer session over REST or to the native socket need ``PUR-BIOMETRIC``.

Withdrawing the choice clears the heart-beat windows and coherence of the caller's sessions
and tests, and keeps the sessions with their pattern and timing.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.platform.auth import create_token
from fluctara.privacy.compat_memory_erasure import erase_compat_memory_data
from fluctara.privacy.registry import notice_version_for
from fluctara.protocols import breath_pacer_compat
from fluctara.protocols.breath_pacer import BreathPacer
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.ws import breath_pacer as pacer_socket
from tests.unit._rr_series import rhythm

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

_RHYTHM = rhythm(60)


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Fresh pacer engines, a fresh rights store and a private database per test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    monkeypatch.setattr(breath_pacer_compat, "_service", None)
    monkeypatch.setattr(pacer_socket, "_engine", None)
    yield
    reset_rights_store()


def _grant(user_id: str) -> None:
    get_rights_store().record_grant(
        user_id,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )


def _as(user_id: str) -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _socket(
    user_id: str, session_id: str, action: str, *, client: TestClient | None = None, **extra: object
) -> dict[str, Any]:
    """Send a single command, reconnecting to the same live application when supplied."""
    if client is None:
        client = TestClient(create_app())
    token = create_token(user_id, _AUTH_SECRET)
    with client.websocket_connect(f"/ws/breath-pacer/{session_id}?token={token}") as ws:
        ws.send_json({"action": action, **extra})
        return cast("dict[str, Any]", ws.receive_json())


def _compat_session(
    service: breath_pacer_compat.BreathPacerCompatibilityService, owner: str
) -> str:
    created = service.create_session(
        pattern_id="coherence",
        duration_minutes=5.0,
        custom_inhale=None,
        custom_hold_in=None,
        custom_exhale=None,
        custom_hold_out=None,
        user_id=None,
        owner=owner,
    )
    return str(created["session_id"])


def test_beats_are_refused_without_the_choice() -> None:
    """The REST session and both socket actions refuse beats; starting stays open."""
    alice = _as("pacer-consent")
    session_id = alice.post("/api/v2/breath-pacer/session/start", json={}).json()["session_id"]
    refused = alice.post(
        f"/api/v2/breath-pacer/session/{session_id}/hrv", json={"rr_intervals": _RHYTHM}
    )
    assert refused.status_code == 403
    detail = refused.json()["detail"]
    assert (detail["purpose"], detail["reason"]) == ("PUR-BIOMETRIC", "missing_grant")
    started = _socket("pacer-consent", "seed", "start", pattern_id="coherence")
    assert started["type"] == "started"
    for action, extra in (
        ("hrv", {"rr_intervals_ms": _RHYTHM}),
        ("resonance_hrv", {"test_id": "any", "rr_intervals_ms": _RHYTHM}),
    ):
        answer = _socket("pacer-consent", started["session_id"], action, **extra)
        assert answer == pacer_socket.BIOMETRIC_CHOICE_REQUIRED


def test_withdrawal_clears_session_beats_and_coherence() -> None:
    """After a withdrawal the REST session reports no heart data; the session stays."""
    user = "pacer-withdraw"
    _grant(user)
    alice = _as(user)
    session_id = alice.post("/api/v2/breath-pacer/session/start", json={}).json()["session_id"]
    scored = alice.post(
        f"/api/v2/breath-pacer/session/{session_id}/hrv", json={"rr_intervals": _RHYTHM}
    )
    assert scored.json()["coherence"] > 0
    socket_session = _socket(user, "seed", "start", pattern_id="coherence")["session_id"]
    assert _socket(user, socket_session, "hrv", rr_intervals_ms=_RHYTHM)["type"] == "coherence"
    resonance = _socket(user, socket_session, "resonance_start")
    assert resonance["type"] == "resonance_started"
    assert (
        _socket(
            user,
            socket_session,
            "resonance_hrv",
            test_id=resonance["test_id"],
            rr_intervals_ms=_RHYTHM,
        )["type"]
        == "resonance_hrv"
    )

    assert alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }

    service = breath_pacer_compat.get_breath_pacer_compat_service()
    session = service._sessions[session_id]
    assert (list(session.rr_window), session.coherence_scores, session.hrv_sample_count) == (
        [],
        [],
        0,
    )
    engine = pacer_socket._engine
    assert engine is not None
    assert engine._sessions[socket_session].coherence_scores == []
    assert socket_session not in engine._session_rr

    from fluctara.ws.auth import biometric_choice_required_frame

    for action, extra in (
        ("hrv", {"rr_intervals_ms": _RHYTHM}),
        ("resonance_hrv", {"test_id": "any", "rr_intervals_ms": _RHYTHM}),
    ):
        answer = _socket(user, socket_session, action, **extra)
        assert answer == biometric_choice_required_frame("withdrawn")
        assert answer["reason"] == "withdrawn"


def test_forgetters_count_and_create_nothing() -> None:
    """Without engines nothing is created; the engines count what they cleared."""
    nobody = cast("Session", None)
    assert breath_pacer_compat.forget_session_hrv("pacer-nobody", nobody) == 0
    assert pacer_socket.forget_socket_readings("pacer-nobody", nobody) == 0
    assert breath_pacer_compat._service is None and pacer_socket._engine is None

    service = breath_pacer_compat.get_breath_pacer_compat_service()
    created = _compat_session(service, "pm")
    other = _compat_session(service, "pm")
    _compat_session(service, "someone")
    service.update_hrv(created, _RHYTHM, "pm")
    service.stop_session(created, "pm")
    assert service.forget_session_readings("pm") == 1
    summary = service._sessions[created].summary
    assert summary is not None and summary["hrv_samples_collected"] == 0
    assert service._sessions[other].hrv_sample_count == 0

    engine = BreathPacer()
    mine = engine.create_session("coherence", 10, "pm", owner="pm")
    engine.create_session("coherence", 10, "else", owner="else")
    engine.add_hrv(mine.session_id, _RHYTHM, owner="pm")
    test = engine.start_resonance_test(owner="pm")
    engine.add_resonance_hrv(test.test_id, _RHYTHM, owner="pm")
    engine.start_resonance_test(owner="else")
    engine.set_user_resonance("pm", 0.1)
    assert engine.forget_readings("pm") == 3
    assert engine.forget_readings("pm") == 0


def test_account_erasure_removes_only_that_accounts_socket_state() -> None:
    """Account erasure leaves a cold socket engine uncreated and removes one account's sessions."""
    entry = "fluctara.ws.breath_pacer:erase_user_data"
    assert erase_compat_memory_data("pacer-erased")[entry] == 0
    assert pacer_socket._engine is None
    for user in ("pacer-erased", "pacer-kept"):
        _grant(user)
    erased = _socket("pacer-erased", "seed", "start", pattern_id="coherence")["session_id"]
    kept = _socket("pacer-kept", "seed", "start", pattern_id="coherence")["session_id"]
    assert _socket("pacer-erased", erased, "hrv", rr_intervals_ms=_RHYTHM)["type"] == "coherence"
    engine = pacer_socket._engine
    assert engine is not None
    assert erase_compat_memory_data("pacer-erased")[entry] == 1
    assert erased not in engine._sessions and erased not in engine._session_rr
    assert kept in engine._sessions
    assert erase_compat_memory_data("pacer-erased")[entry] == 0


def _remote_choice(owner: str, renew: bool) -> None:
    """Commit in a second connection without notifying either local engine."""
    from fluctara.privacy.rights import RightsJobStore

    writer = RightsJobStore(get_rights_store().path)
    try:
        for granted in (False, True) if renew else (False,):
            writer.record_grant(
                owner,
                "PUR-BIOMETRIC",
                notice_version_for("PUR-BIOMETRIC"),
                granted=granted,
                decision_code="test.changed",
            )
    finally:
        writer.close()


@pytest.mark.parametrize("first", ["get", "stop", "completed", "stream", "beats"])
def test_remote_session_choice(first: str) -> None:
    """Every session surface discards earlier samples before its first response."""
    user = "session-reader"
    _grant(user)
    client = _as(user)
    base = "/api/v2/breath-pacer"
    sid = client.post(f"{base}/session/start", json={}).json()["session_id"]
    url = f"{base}/session/{sid}"
    assert client.post(f"{url}/hrv", json={"rr_intervals": _RHYTHM}).json()["coherence"] > 0
    if first == "completed":
        assert client.post(f"{url}/stop").json()["coherence_average"] > 0
    _remote_choice(user, renew=first in {"completed", "beats", "stream"})
    if first == "stream":
        token = create_token(user, _AUTH_SECRET)
        with client.websocket_connect(f"{base}/ws/{sid}?token={token}") as ws:
            frame = ws.receive_json()
            assert frame["type"] == "phase_update"
            assert frame["coherence"] == 0
    elif first == "beats":
        fresh = client.post(f"{url}/hrv", json={"rr_intervals": [900, 910]}).json()
        assert fresh["coherence"] == fresh["coherence_avg"] == 0
        assert fresh["sample_count"] == 1
        return
    elif first == "get":
        assert client.get(url).json()["coherence"] == 0
    summary = (
        client.get(url).json()["summary"]
        if first == "completed"
        else client.post(f"{url}/stop").json()
    )
    assert summary["coherence_average"] == summary["coherence_max"] == 0
    assert summary["hrv_samples_collected"] == 0


@pytest.mark.parametrize("renew", [False, True])
def test_remote_native_windows(renew: bool) -> None:
    """A socket cannot report old scores, reuse old beats or derive a stale optimum."""
    user = "socket-reader"
    _grant(user)
    client = _as(user)

    def send(session: str, action: str, **extra: object) -> dict[str, Any]:
        """Reconnect with the same token for every operation."""
        return _socket(user, session, action, client=client, **extra)

    sid = send("seed", "start")["session_id"]
    assert send(sid, "hrv", rr_intervals_ms=_RHYTHM)["value"] > 0
    test = send(sid, "resonance_start")
    tid = test["test_id"]
    assert send(sid, "resonance_hrv", test_id=tid, rr_intervals_ms=_RHYTHM)["samples"] == 1
    _remote_choice(user, renew)
    if renew:
        assert send(sid, "hrv", rr_intervals_ms=[900, 910])["value"] == 0
        fresh = send(sid, "resonance_hrv", test_id=tid, rr_intervals_ms=[900, 910])
        assert fresh["coherence"] == fresh["samples"] == 0
    summary = send(sid, "stop")
    assert summary["coherence_avg"] == summary["coherence_peak"] == 0
    for _ in test["frequencies"]:
        result = send(sid, "resonance_advance", test_id=tid)
    assert result["complete"] and result["optimal_frequency"] is None
    assert len(result["averages"]) == len(test["frequencies"])
    assert not any(result["averages"].values())


@pytest.mark.parametrize("renew", [False, True])
def test_remote_decision_during_session_scoring(
    monkeypatch: pytest.MonkeyPatch, renew: bool
) -> None:
    """A decision committed during scoring invalidates even a just-computed result."""
    user = "late-choice"
    _grant(user)
    client = _as(user)
    base = "/api/v2/breath-pacer/session"
    sid = client.post(f"{base}/start", json={}).json()["session_id"]
    service = breath_pacer_compat.get_breath_pacer_compat_service()
    score = service.update_hrv

    def interleave(*args: Any, **kwargs: Any) -> dict[str, Any]:
        """Complete real scoring, then let a second writer commit before returning."""
        result = score(*args, **kwargs)
        assert result["coherence"] > 0
        _remote_choice(user, renew)
        return result

    monkeypatch.setattr(service, "update_hrv", interleave)
    response = client.post(f"{base}/{sid}/hrv", json={"rr_intervals": _RHYTHM})
    assert response.status_code == 403
    assert response.json()["detail"]["reason"] == ("choice_changed" if renew else "withdrawn")
    assert client.get(f"{base}/{sid}").json()["coherence"] == 0


def test_remote_socket_change_during_scoring(monkeypatch: pytest.MonkeyPatch) -> None:
    """Withdrawal and renewal during native scoring must refuse the score and clear the window."""
    from fluctara.ws.auth import biometric_choice_required_frame

    user = "late-native"
    _grant(user)
    client = _as(user)
    sid = _socket(user, "seed", "start", client=client)["session_id"]
    engine = pacer_socket._engine
    assert engine is not None
    score = engine.add_hrv

    def interleave(*args: Any, **kwargs: Any) -> float:
        """Commit a new grant only after real coherence is available."""
        value = score(*args, **kwargs)
        assert value > 0
        _remote_choice(user, renew=True)
        return value

    monkeypatch.setattr(engine, "add_hrv", interleave)
    response = _socket(user, sid, "hrv", client=client, rr_intervals_ms=_RHYTHM)
    assert response == biometric_choice_required_frame("choice_changed")
    assert _socket(user, sid, "stop", client=client)["coherence_peak"] == 0


def test_remote_choice_updates_open_pacer_stream() -> None:
    """An already connected browser stops seeing a prior score without reconnecting."""
    user = "stream-reader"
    _grant(user)
    client = _as(user)
    base = "/api/v2/breath-pacer"
    sid = client.post(f"{base}/session/start", json={}).json()["session_id"]
    url = f"{base}/session/{sid}"
    assert client.post(f"{url}/hrv", json={"rr_intervals": _RHYTHM}).json()["coherence"] > 0
    token = create_token(user, _AUTH_SECRET)
    with client.websocket_connect(f"{base}/ws/{sid}?token={token}") as ws:
        assert ws.receive_json()["coherence"] > 0
        _remote_choice(user, renew=True)
        # Drain frames already queued before the journal transaction committed.
        for _ in range(20):
            ws.send_text("next")
            if ws.receive_json()["coherence"] == 0:
                break
        else:
            pytest.fail("the open stream kept returning an earlier decision's score")
        assert ws.receive_json()["coherence"] == 0
