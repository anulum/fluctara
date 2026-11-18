# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Entrainment Routes

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.entrainment.runner import _HAS_RUST, list_protocols
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")

_test_token = create_token("test", _AUTH_SECRET)

_app = None


def _fresh_client() -> TestClient:
    global _app
    if _app is None:
        _app = create_app()
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {_test_token}"
    return c


def test_list_protocols() -> None:
    client = _fresh_client()
    r = client.get("/api/v1/entrainment/protocols")
    assert r.status_code == 200
    protos = r.json()["protocols"]
    assert len(protos) == 6


def test_brainwave_bands() -> None:
    client = _fresh_client()
    r = client.get("/api/v1/entrainment/bands")
    assert r.status_code == 200
    bands = r.json()["bands"]
    assert len(bands) == 6


def test_classify_frequency() -> None:
    client = _fresh_client()
    r = client.post("/api/v1/entrainment/classify", json={"hz": 10.0})
    assert r.status_code == 200
    assert r.json()["band"] == "alpha"


def test_classify_frequency_does_not_require_session_authentication() -> None:
    with TestClient(create_app()) as client:
        response = client.post("/api/v1/entrainment/classify", json={"hz": 10.0})

    assert response.status_code == 200
    assert response.json() == {"hz": 10.0, "band": "alpha"}


def test_classify_out_of_range() -> None:
    client = _fresh_client()
    r = client.post("/api/v1/entrainment/classify", json={"hz": 150.0})
    assert r.status_code == 200
    assert r.json()["band"] is None


def test_start_session() -> None:
    client = _fresh_client()
    r = client.post("/api/v1/entrainment/start", json={"protocol_id": "deep_focus"})
    assert r.status_code == 200
    data = r.json()
    assert data["state"] == "running"
    assert data["protocol_id"] == "deep_focus"
    assert data["category"] == "focus"


def test_tick_and_snapshot() -> None:
    client = _fresh_client()
    body = {"protocol_id": "instant_calm", "session_id": "test-snap"}
    client.post("/api/v1/entrainment/start", json=body)
    r = client.post(
        "/api/v1/entrainment/tick",
        json={"session_id": "test-snap", "dt_s": 30.0},
    )
    assert r.status_code == 200
    assert r.json()["state"] == "running"
    assert r.json()["progress"] > 0

    r = client.get("/api/v1/entrainment/snapshot/test-snap")
    assert r.status_code == 200
    snap = r.json()["snapshot"]
    assert snap is not None
    assert snap["beat_hz"] > 0


def test_pause_resume_stop() -> None:
    client = _fresh_client()
    body = {"protocol_id": "instant_calm", "session_id": "test-prs"}
    client.post("/api/v1/entrainment/start", json=body)
    r = client.post("/api/v1/entrainment/pause/test-prs")
    assert r.json()["state"] == "paused"
    r = client.post("/api/v1/entrainment/resume/test-prs")
    assert r.json()["state"] == "running"
    r = client.post("/api/v1/entrainment/stop/test-prs")
    assert r.json()["state"] == "stopped"


def test_current_target() -> None:
    client = _fresh_client()
    body = {"protocol_id": "instant_calm", "session_id": "test-tgt"}
    client.post("/api/v1/entrainment/start", json=body)
    r = client.get("/api/v1/entrainment/target/test-tgt")
    assert r.status_code == 200
    target = r.json()["target"]
    assert target["band"] == "alpha"


def test_invalid_protocol() -> None:
    client = _fresh_client()
    r = client.post(
        "/api/v1/entrainment/start",
        json={"protocol_id": "nonexistent"},
    )
    known = ", ".join(protocol["id"] for protocol in list_protocols())
    assert (r.status_code, r.json()) == (
        400,
        {"detail": f"Unknown protocol: nonexistent. Available: {known}"},
    )


def test_unexpected_engine_value_error_is_a_server_fault(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the catalogue refusal is a 400; another ValueError does not leak its text."""

    def broken(protocol_id: str) -> None:
        raise ValueError("native-lookup-marker")

    monkeypatch.setattr("fluctara.entrainment.runner.ProtocolRunner", broken)
    client = TestClient(_fresh_client().app, raise_server_exceptions=False)
    client.headers["Authorization"] = f"Bearer {_test_token}"
    r = client.post("/api/v1/entrainment/start", json={"protocol_id": "instant_calm"})
    assert r.status_code == 500
    assert "native-lookup-marker" not in r.text


def test_restarting_the_same_protocol_preserves_the_real_session() -> None:
    client = _fresh_client()
    session_id = "same-protocol-restart"
    body = {"protocol_id": "instant_calm", "session_id": session_id}
    assert client.post("/api/v1/entrainment/start", json=body).status_code == 200
    assert (
        client.post(
            "/api/v1/entrainment/tick",
            json={"session_id": session_id, "dt_s": 5.0},
        ).status_code
        == 200
    )
    restarted = client.post("/api/v1/entrainment/start", json=body)
    snapshot = client.get(f"/api/v1/entrainment/snapshot/{session_id}")

    assert restarted.status_code == 200
    assert snapshot.json()["snapshot"]["session_elapsed_s"] == pytest.approx(5.0)


def test_restarting_with_a_different_protocol_replaces_the_real_session() -> None:
    client = _fresh_client()
    session_id = "different-protocol-restart"
    assert (
        client.post(
            "/api/v1/entrainment/start",
            json={"protocol_id": "instant_calm", "session_id": session_id},
        ).status_code
        == 200
    )
    restarted = client.post(
        "/api/v1/entrainment/start",
        json={"protocol_id": "deep_focus", "session_id": session_id},
    )

    assert restarted.status_code == 200
    assert restarted.json()["protocol_id"] == "deep_focus"


def test_tick_returns_not_found_for_a_missing_session() -> None:
    client = _fresh_client()
    response = client.post(
        "/api/v1/entrainment/tick",
        json={"session_id": "missing-tick", "dt_s": 1.0},
    )
    assert response.status_code == 404


def test_snapshot_returns_not_found_for_a_missing_session() -> None:
    client = _fresh_client()
    response = client.get("/api/v1/entrainment/snapshot/missing-snapshot")
    assert response.status_code == 404


def test_target_returns_not_found_for_a_missing_session() -> None:
    client = _fresh_client()
    response = client.get("/api/v1/entrainment/target/missing-target")
    assert response.status_code == 404


def test_pause_returns_not_found_for_a_missing_session() -> None:
    client = _fresh_client()
    response = client.post("/api/v1/entrainment/pause/missing-pause")
    assert response.status_code == 404


def test_resume_returns_not_found_for_a_missing_session() -> None:
    client = _fresh_client()
    response = client.post("/api/v1/entrainment/resume/missing-resume")
    assert response.status_code == 404


def test_stop_returns_not_found_for_a_missing_session() -> None:
    client = _fresh_client()
    response = client.post("/api/v1/entrainment/stop/missing-stop")
    assert response.status_code == 404


def test_snapshot_none_for_idle_engine() -> None:
    """A real, unstarted engine yields a real ``None`` snapshot (line-133 guard).

    The Rust runner only returns ``None`` from ``snapshot()`` while idle (before
    ``start()``); every state reachable through the public API — running, paused,
    completed — returns a populated snapshot, and ``/stop`` deletes the session. To
    exercise the defensive ``snapshot is None`` branch we place a genuine
    :class:`~fluctara.entrainment.runner.ProtocolRunner` (a real Rust-backed
    object, never started) in the caller's own owner-namespaced session store and
    read it back. There is no mock: both the engine and its ``None`` snapshot are
    real; only the idle-in-store precondition is arranged.
    """
    from fluctara.api.v1 import entrainment as ent
    from fluctara.entrainment.runner import ProtocolRunner

    client = _fresh_client()
    ent._sessions.setdefault("test", {})["idle-snap"] = ProtocolRunner("instant_calm")
    try:
        r = client.get("/api/v1/entrainment/snapshot/idle-snap")
        assert r.status_code == 200
        body = r.json()
        assert body["state"] == "idle"
        assert body["snapshot"] is None
    finally:
        ent._sessions.get("test", {}).pop("idle-snap", None)
