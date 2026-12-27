# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SCPN calibration consent across HTTP and open sockets
"""Exercise personal calibration collection and withdrawal through the running application."""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

from fluctara.api.v1.privacy import reset_rights_store
from fluctara.api.v1.scpn import clear_scpn_bridges
from fluctara.platform.auth import create_token
from fluctara.scpn.kuramoto_compiler import register_calibration_passport_loader
from fluctara.server import _AUTH_SECRET, create_app
from tests.overtaking_support import renew_elsewhere, withdraw_beside

pytestmark = pytest.mark.usefixtures("pro_members")

_COMPILE = "/api/v1/scpn/compile"
_CONSENT = "/api/v1/privacy/consent"
_WITHDRAW = _CONSENT + "/withdraw/PUR-BIOMETRIC"
_GRANT = {"purpose": "PUR-BIOMETRIC", "granted": True}
_DENIED = {"code": "privacy_choice_required", "purpose": "PUR-BIOMETRIC"}


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Use a private grant history and a real authenticated HTTP and WebSocket client."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "scpn-ephemeral-consent-test")
    reset_rights_store()
    clear_scpn_bridges()
    try:
        with TestClient(create_app()) as connected:
            connected.headers["Authorization"] = f"Bearer {create_token('solver', _AUTH_SECRET)}"
            yield connected
    finally:
        clear_scpn_bridges()
        reset_rights_store()


def _url(user: str = "solver") -> str:
    return f"/ws/scpn?token={create_token(user, _AUTH_SECRET)}"


def test_calibration_requires_the_callers_explicit_choice(client: TestClient) -> None:
    """Defaults remain usable, but no individual anchor or empirical matrix bypasses consent."""
    anchors = {
        "iaf_hz": 10.4,
        "smr_hz": 13.0,
        "gamma_hz": 40.0,
        "respiratory_resonance_hz": 0.1,
        "resting_heart_rate_hz": 1.1,
        "left_ear_sl_gain": 0.9,
        "right_ear_sl_gain": 1.1,
        "cluster_focus_hz": 12.0,
    }
    other = {"Authorization": f"Bearer {create_token('other', _AUTH_SECRET)}"}
    assert client.post(_CONSENT, json=_GRANT, headers=other).status_code == 200
    empty = dict.fromkeys(anchors)
    assert client.post(_COMPILE, json=empty).status_code == 200
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "compile", **empty})
        assert ws.receive_json()["type"] == "compiled"
        ws.send_json({"action": "observe", "observations": []})
        assert ws.receive_json() == {"type": "observations_updated", "active_observations": 0}
        for key, value in anchors.items():
            reply = client.post(_COMPILE, json={key: value})
            assert reply.status_code == 403, key
            assert reply.json()["detail"].items() >= {**_DENIED, "reason": "missing_grant"}.items()
            ws.send_json({"action": "compile", key: value})
            assert ws.receive_json() == {"type": "error", **_DENIED, "reason": "missing_grant"}
        ws.send_json(
            {
                "action": "observe",
                "observations": [
                    {
                        "obs_idx": 1,
                        "phase_rad": 0.5,
                        "omega_rad_s": 1.0,
                        "quality": 0.8,
                        "latency_s": 0.1,
                    }
                ],
            }
        )
        assert ws.receive_json() == {"type": "error", **_DENIED, "reason": "missing_grant"}
        ws.send_json({"action": "step"})
        assert ws.receive_json()["type"] == "compiled_snapshot"
        assert ws.receive_json()["type"] == "audio_mapping"
    matrix = [[0.0 if i == j else 0.25 for j in range(16)] for i in range(16)]
    response = client.post(
        _COMPILE, json={"empirical_weights": matrix, "empirical_estimator": "wpli"}
    )
    assert response.status_code == 403


def test_withdrawal_discards_open_socket_state_before_regrant(client: TestClient) -> None:
    """Re-granting cannot bring back a programme on any socket of the withdrawing account."""
    assert client.post(_CONSENT, json=_GRANT).status_code == 200
    other = {"Authorization": f"Bearer {create_token('other', _AUTH_SECRET)}"}
    assert client.post(_CONSENT, json=_GRANT, headers=other).status_code == 200
    with (
        client.websocket_connect(_url()) as first,
        client.websocket_connect(_url()) as second,
        client.websocket_connect(_url("other")) as peer,
    ):
        for socket in (first, second, peer):
            socket.send_json({"action": "compile", "iaf_hz": 9.5})
            assert socket.receive_json()["type"] == "compiled"
        assert client.post(_WITHDRAW).json() == {"withdrawn": True}
        first.send_json({"action": "compile", "respiratory_resonance_hz": 0.1})
        assert first.receive_json() == {"type": "error", **_DENIED, "reason": "withdrawn"}
        assert client.post(_CONSENT, json=_GRANT).status_code == 200
        for socket in (first, second):
            socket.send_json({"action": "audio"})
            assert socket.receive_json() == {"type": "error", "msg": "not initialized"}
        peer.send_json({"action": "audio"})
        assert peer.receive_json()["type"] == "audio_mapping"
        first.send_json({"action": "compile", "iaf_hz": 9.5})
        assert first.receive_json()["type"] == "compiled"


def test_negative_choice_also_forgets_the_program(client: TestClient) -> None:
    """A change to false through the general consent form cannot leave the old model active."""
    assert client.post(_CONSENT, json=_GRANT).status_code == 200
    assert client.post(_COMPILE, json={"iaf_hz": 9.5}).status_code == 200
    assert client.post(_CONSENT, json={**_GRANT, "granted": False}).status_code == 200
    layers = client.get("/api/v1/scpn/layers/frequency-band", params={"mode": "compiled"})
    assert layers.json()["layers"][0]["name"] != "auditory_a1_left"
    blocked = client.post(_COMPILE, json={"iaf_hz": 9.5})
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["reason"] == "withdrawn"


def test_withdrawal_during_compile_cancels_pending_installations(client: TestClient) -> None:
    """Hold passport lookup until a withdrawal has erased and another server has the new grant."""
    assert client.post(_CONSENT, json=_GRANT).status_code == 200
    assert (
        client.post(_CONSENT, json={"purpose": "PUR-PERSONALISE", "granted": True}).status_code
        == 200
    )
    started = Event()
    resume = Event()

    def wait_for_withdrawal(user_id: str) -> None:
        """Pause a compile after authorisation, without providing a calibration passport."""
        assert user_id == "solver"
        started.set()
        assert resume.wait(timeout=120)

    register_calibration_passport_loader(wait_for_withdrawal)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = pool.submit(client.post, _COMPILE, json={"iaf_hz": 10.2})
            try:
                assert started.wait(timeout=120)
                withdrawal = withdraw_beside(pool, lambda: client.post(_WITHDRAW))
                renew_elsewhere("solver", "PUR-BIOMETRIC")
            finally:
                resume.set()
            assert pending.result(timeout=120).status_code == 409
            assert withdrawal.result(timeout=120).json() == {"withdrawn": True}
        layers = client.get("/api/v1/scpn/layers/frequency-band", params={"mode": "compiled"})
        assert layers.json()["layers"][0]["name"] != "auditory_a1_left"
    finally:
        register_calibration_passport_loader(None)


def test_withdrawal_interrupts_a_running_stream(client: TestClient) -> None:
    """A running socket stops emitting from the discarded solver and remains usable."""
    assert client.post(_CONSENT, json=_GRANT).status_code == 200
    with client.websocket_connect(_url()) as socket:
        socket.send_json({"action": "compile", "iaf_hz": 9.5})
        assert socket.receive_json()["type"] == "compiled"
        socket.send_json({"action": "run", "n_steps": 100000, "emit_every": 1})
        assert socket.receive_json()["type"] == "compiled_snapshot"
        assert client.post(_WITHDRAW).json() == {"withdrawn": True}
        frame = socket.receive_json()
        while frame["type"] == "compiled_snapshot":
            frame = socket.receive_json()
        assert frame == {"type": "error", **_DENIED, "reason": "withdrawn"}
        socket.send_json({"action": "step"})
        assert socket.receive_json() == {"type": "error", "msg": "not initialized"}
        socket.send_json({"action": "compile"})
        assert socket.receive_json()["type"] == "compiled"


@pytest.mark.parametrize("purpose", ["PUR-BIOMETRIC", "PUR-PERSONALISE"])
def test_remote_regrant_between_compile_and_install(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, purpose: str
) -> None:
    """A real replacement grant cannot retroactively authorise a finished solver."""
    from typing import Any

    from fluctara.api.v1.privacy import get_rights_store
    from fluctara.privacy.registry import notice_version_for
    from fluctara.privacy.rights import RightsJobStore
    from fluctara.scpn.kuramoto_compiler import KuramotoProtocolCompiler

    for choice in ("PUR-BIOMETRIC", "PUR-PERSONALISE"):
        assert client.post(_CONSENT, json={"purpose": choice, "granted": True}).status_code == 200
    body = {
        "expected_revision": 0,
        "idempotency_key": "solver-anchor",
        "components": {
            "iaf": {
                "iaf_hz": 8.5,
                "provenance": "user_entered",
                "measured_at": "2026-01-01T00:00:00Z",
            }
        },
    }
    assert client.post("/api/v1/calibration/passport", json=body).status_code == 200
    compile_programme = KuramotoProtocolCompiler.compile
    writer = RightsJobStore(get_rights_store().path)

    def replace_choice(*args: Any, **kwargs: Any) -> Any:
        """Return a real programme after another connection replaces a decision."""
        assert kwargs["calibration"].iaf_hz == 8.5
        result = compile_programme(*args, **kwargs)
        for granted in (False, True):
            writer.record_grant(
                "solver",
                purpose,
                notice_version_for(purpose),
                granted=granted,
                decision_code="test.regrant",
            )
        return result

    try:
        with client.websocket_connect(_url()) as ws:
            with monkeypatch.context() as local:
                local.setattr(KuramotoProtocolCompiler, "compile", staticmethod(replace_choice))
                assert client.post(_COMPILE, json={}).status_code == 409
                ws.send_json({"action": "compile"})
                assert ws.receive_json() == {
                    "type": "error",
                    "code": "privacy_choice_required",
                    "purpose": purpose,
                    "reason": "choice_changed",
                }
            ws.send_json({"action": "compile"})
            assert ws.receive_json()["type"] == "compiled"
    finally:
        writer.close()


def test_withdrawal_cancels_a_pending_default_programme(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Even a compile with no passport cannot replace the bridge after local invalidation."""
    from typing import Any

    from fluctara.scpn.kuramoto_compiler import KuramotoProtocolCompiler

    assert client.post(_CONSENT, json=_GRANT).status_code == 200
    compile_programme = KuramotoProtocolCompiler.compile
    withdrawals: list[Future[Response]] = []

    def withdraw(*args: Any, **kwargs: Any) -> Any:
        """Trigger real withdrawal between constructing a default programme and installing it."""
        result = compile_programme(*args, **kwargs)
        withdrawals.append(withdraw_beside(pool, lambda: client.post(_WITHDRAW)))
        return result

    monkeypatch.setattr(KuramotoProtocolCompiler, "compile", staticmethod(withdraw))
    with ThreadPoolExecutor(max_workers=1) as pool:
        assert client.post(_COMPILE, json={}).status_code == 409
    assert [reply.result().json() for reply in withdrawals] == [{"withdrawn": True}]


def _replace_decision(path: str, purpose: str = "PUR-BIOMETRIC", renew: bool = True) -> None:
    """Commit through a separate journal connection without calling this worker's cleanup."""
    from fluctara.privacy.registry import notice_version_for
    from fluctara.privacy.rights import RightsJobStore

    writer = RightsJobStore(path)
    try:
        for granted in (False, True) if renew else (False,):
            writer.record_grant(
                "solver",
                purpose,
                notice_version_for(purpose),
                granted=granted,
                decision_code="test.remote",
            )
    finally:
        writer.close()


def test_another_process_replaces_the_grant_of_running_programmes(client: TestClient) -> None:
    """The next socket and HTTP reads must not expose the previous grant's solver."""
    from concurrent.futures import ProcessPoolExecutor
    from multiprocessing import get_context

    from fluctara.api.v1.privacy import get_rights_store

    assert client.post(_CONSENT, json=_GRANT).status_code == 200
    layers = "/api/v1/scpn/layers/frequency-band?mode=compiled"
    assert client.post(_COMPILE, json={"iaf_hz": 8.25}).status_code == 200
    assert client.get(layers).json()["layers"][0]["name"] == "auditory_a1_left"
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "compile", "iaf_hz": 8.25})
        assert ws.receive_json()["type"] == "compiled"
        with ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn")) as pool:
            pool.submit(_replace_decision, str(get_rights_store().path)).result(timeout=120)
        ws.send_json({"action": "audio"})
        frame = ws.receive_json()
        assert client.get(layers).json()["layers"][0]["name"] != "auditory_a1_left"
        assert frame == {"type": "error", **_DENIED, "reason": "choice_changed"}
        ws.send_json({"action": "step"})
        assert ws.receive_json() == {"type": "error", "msg": "not initialized"}
        ws.send_json({"action": "compile", "iaf_hz": 8.25})
        assert ws.receive_json()["type"] == "compiled"


def test_late_sensor_grant_is_bound_until_the_programme_is_replaced(client: TestClient) -> None:
    """Removing the sensor cannot erase its contribution to the running solver."""
    from fluctara.api.v1.privacy import get_rights_store

    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "compile"})
        assert ws.receive_json()["type"] == "compiled"
        assert client.post(_CONSENT, json=_GRANT).status_code == 200
        observation = {
            "obs_idx": 0,
            "phase_rad": 0.5,
            "omega_rad_s": 62.831853,
            "quality": 0.9,
            "latency_s": 0.010,
        }
        ws.send_json({"action": "observe", "observations": [observation]})
        assert ws.receive_json()["active_observations"] == 1
        ws.send_json({"action": "step"})
        assert ws.receive_json()["type"] == "compiled_snapshot"
        assert ws.receive_json()["type"] == "audio_mapping"
        ws.send_json({"action": "observe", "observations": [{**observation, "quality": 0.0}]})
        assert ws.receive_json()["active_observations"] == 0
        _replace_decision(str(get_rights_store().path), renew=False)
        ws.send_json({"action": "step"})
        assert ws.receive_json() == {"type": "error", **_DENIED, "reason": "withdrawn"}


@pytest.mark.parametrize("transport", ["http", "socket", "socket-local"])
def test_withdrawal_during_a_solver_step_suppresses_output(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, transport: str
) -> None:
    """A completed numerical step cannot escape after a competing withdrawal."""
    from typing import Any

    from fluctara.api.v1.privacy import get_rights_store
    from fluctara.scpn.bridge import CompiledKuramotoBridge

    assert client.post(_CONSENT, json=_GRANT).status_code == 200
    step = CompiledKuramotoBridge.step
    path = str(get_rights_store().path)
    withdrawals: list[Future[Response]] = []

    def interleave(bridge: CompiledKuramotoBridge, count: int) -> dict[str, Any]:
        """Run the real solver and change the grant immediately before returning."""
        result = step(bridge, count)
        if transport == "socket-local":
            withdrawals.append(withdraw_beside(pool, lambda: client.post(_WITHDRAW)))
        else:
            _replace_decision(path, renew=False)
        return result

    monkeypatch.setattr(CompiledKuramotoBridge, "step", interleave)
    if transport != "http":
        with ThreadPoolExecutor(1) as pool, client.websocket_connect(_url()) as ws:
            ws.send_json({"action": "compile", "iaf_hz": 9.5})
            assert ws.receive_json()["type"] == "compiled"
            ws.send_json({"action": "run", "n_steps": 4, "emit_every": 2})
            assert ws.receive_json() == {"type": "error", **_DENIED, "reason": "withdrawn"}
            ws.send_json({"action": "audio"})
            assert ws.receive_json()["msg"] == "not initialized"
        assert all(reply.result().json() == {"withdrawn": True} for reply in withdrawals)
        assert bool(withdrawals) == (transport == "socket-local")
    else:
        assert client.post(_COMPILE, json={"iaf_hz": 9.5}).status_code == 200
        assert client.post("/api/v1/scpn/step").status_code == 409
        layers = client.get("/api/v1/scpn/layers/frequency-band?mode=compiled").json()
        assert layers["layers"][0]["name"] != "auditory_a1_left"


def test_invalidated_http_step_preserves_a_new_programme(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Late rejection of an old step cannot delete the replacement in the same slot."""
    from typing import Any

    from fluctara.api.v1.privacy import get_rights_store
    from fluctara.scpn.bridge import CompiledKuramotoBridge

    assert client.post(_CONSENT, json=_GRANT).status_code == 200
    assert client.post(_COMPILE, json={"iaf_hz": 8.5}).status_code == 200
    step = CompiledKuramotoBridge.step

    def replace(bridge: CompiledKuramotoBridge, count: int) -> dict[str, Any]:
        """Replace the programme before returning its predecessor's pending output."""
        result = step(bridge, count)
        _replace_decision(str(get_rights_store().path))
        assert client.post(_COMPILE, json={"iaf_hz": 12.5}).status_code == 200
        return result

    monkeypatch.setattr(CompiledKuramotoBridge, "step", replace)
    assert client.post("/api/v1/scpn/step").status_code == 409
    layers = client.get("/api/v1/scpn/layers/frequency-band?mode=compiled").json()
    assert layers["layers"][0]["name"] == "auditory_a1_left"
    assert layers["layers"][0]["frequency_hz"] == pytest.approx(12.5, abs=0.5)


def test_local_cleanup_during_socket_recheck(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A local cleanup can finish while a socket is consulting the journal."""
    from fluctara.scpn.calibration_access import CompileChoices

    assert client.post(_CONSENT, json=_GRANT).status_code == 200
    verify = CompileChoices.verify
    withdrawals: list[Future[Response]] = []

    def withdraw(choices: CompileChoices) -> None:
        """Deliver real cleanup to the socket before finishing its current check."""
        withdrawals.append(withdraw_beside(pool, lambda: client.post(_WITHDRAW)))
        verify(choices)

    with ThreadPoolExecutor(1) as pool, client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "compile", "iaf_hz": 8.5})
        assert ws.receive_json()["type"] == "compiled"
        with monkeypatch.context() as local:
            local.setattr(CompileChoices, "verify", withdraw)
            ws.send_json({"action": "audio"})
            assert ws.receive_json() == {"type": "error", **_DENIED, "reason": "withdrawn"}
        assert withdrawals[0].result().json() == {"withdrawn": True}
        ws.send_json({"action": "step"})
        assert ws.receive_json() == {"type": "error", "msg": "not initialized"}


def test_personalisation_withdrawal_invalidates_both_installed_passport_programmes(
    client: TestClient,
) -> None:
    """Removing permission to use a passport invalidates its solver even with biometrics on."""
    from fluctara.api.v1.privacy import get_rights_store

    for purpose in ("PUR-PERSONALISE", "PUR-BIOMETRIC"):
        assert client.post(_CONSENT, json={"purpose": purpose, "granted": True}).status_code == 200
    # The passport store outlives the per-test grant history, so write against the
    # revision this account holds now, as every real client does.
    current = client.get("/api/v1/calibration/passport").json()["passport"]
    profile = {
        "expected_revision": current["revision"] if current else 0,
        "idempotency_key": "runtime-passport",
        "components": {
            "iaf": {
                "iaf_hz": 8.5,
                "provenance": "user_entered",
                "measured_at": "2026-01-01T00:00:00Z",
            }
        },
    }
    assert client.post("/api/v1/calibration/passport", json=profile).status_code == 200
    compiled = client.post(_COMPILE, json={})
    assert compiled.status_code == 200
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "compile"})
        assert ws.receive_json()["program_sha256"] == compiled.json()["program_sha256"]
        _replace_decision(str(get_rights_store().path), "PUR-PERSONALISE", renew=False)
        assert client.get("/api/v1/scpn/state").status_code == 409
        ws.send_json({"action": "step"})
        assert ws.receive_json() == {
            "type": "error",
            "code": "privacy_choice_required",
            "purpose": "PUR-PERSONALISE",
            "reason": "withdrawn",
        }
        ws.send_json({"action": "compile"})
        assert ws.receive_json()["program_sha256"] != compiled.json()["program_sha256"]
