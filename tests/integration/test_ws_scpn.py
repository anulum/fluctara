# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real SCPN WebSocket runtime tests
"""Exercise SCPN through authenticated ASGI WebSockets and the compiled engine."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import ExitStack
from importlib.util import find_spec
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.skipif(
    find_spec("fluctara_engine") is None,
    reason="compiled Rust engine required",
)


@pytest.fixture(autouse=True, scope="module")
def _paying_account(pro_members: None) -> None:
    """Every test of this module uses a tool of the Pro plan."""


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(create_app()) as connected:
        yield connected


def _url() -> str:
    token = create_token("scpn-runtime-user", _AUTH_SECRET)
    return f"/ws/scpn?token={token}"


def _initialise(ws: WebSocketTestSession) -> None:
    ws.send_json(
        {
            "action": "init",
            "dt": 0.01,
            "field_pressure": 0.0,
            "noise_amplitude": 0.0,
            "initial_theta": [0.0] * 16,
        }
    )
    assert ws.receive_json() == {"type": "initialized"}


def test_scpn_websocket_rejects_an_unauthenticated_upgrade(client: TestClient) -> None:
    """Reject an unauthenticated handshake before the client can receive frames."""
    with ExitStack() as stack, pytest.raises(WebSocketDisconnect) as rejected:
        stack.enter_context(client.websocket_connect("/ws/scpn"))

    assert rejected.value.code == 1008


def test_scpn_websocket_initialises_a_reproducible_phase_state(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        _initialise(ws)
        ws.send_json({"action": "audio"})
        response = ws.receive_json()

    assert response["type"] == "audio_mapping"
    assert response["data"]["entrainment_intensity"] == pytest.approx(1.0)
    assert response["data"]["spatial_angle_deg"] == 0.0


def test_scpn_websocket_rejects_an_invalid_initial_phase_state(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "init", "initial_theta": [0.0] * 15})
        response = ws.receive_json()

    assert response == {
        "type": "error",
        "msg": "initial_theta must contain 16 finite phase values",
    }


_THETA = "initial_theta must contain 16 finite phase values"


@pytest.mark.parametrize(
    ("fields", "msg"),
    [
        ({"dt": "abc"}, "dt must be a number"),
        ({"dt": True}, "dt must be a number"),
        ({"dt": 10**400}, "dt must be finite and greater than zero"),
        ({"field_pressure": "x"}, "field_pressure must be a number"),
        ({"field_pressure": 10**400}, "field_pressure must be finite"),
        ({"noise_amplitude": []}, "noise_amplitude must be a number"),
        ({"initial_theta": 5}, _THETA),
        ({"initial_theta": ["a"] * 16}, _THETA),
        ({"initial_theta": [True] * 16}, _THETA),
        ({"initial_theta": [10**400] * 16}, _THETA),
        ({"initial_theta": [float("nan")] * 16}, _THETA),
    ],
)
def test_scpn_websocket_refuses_raw_json_of_the_wrong_kind(
    client: TestClient, fields: dict[str, object], msg: str
) -> None:
    """A string, boolean, list or oversized number gets the field's sentence, not Python's."""
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "init", **fields})
        response = ws.receive_json()
        # The socket stays usable after a refusal.
        _initialise(ws)

    assert response == {"type": "error", "msg": msg}


def test_scpn_websocket_refuses_a_non_number_sec_interval(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        _initialise(ws)
        ws.send_json({"action": "sec", "dt": "fast"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "dt must be a number"}


def test_scpn_websocket_rejects_step_before_initialisation(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "step"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "not initialized"}


def test_scpn_websocket_preserves_cumulative_state_across_steps(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        _initialise(ws)
        ws.send_json({"action": "step", "n_steps": 2})
        first = ws.receive_json()
        first_audio = ws.receive_json()
        ws.send_json({"action": "step", "n_steps": 3})
        second = ws.receive_json()
        second_audio = ws.receive_json()

    assert first["data"]["step_count"] == 2
    assert first["data"]["t"] == pytest.approx(0.02)
    assert first_audio["type"] == "audio_mapping"
    assert second["data"]["step_count"] == 5
    assert second["data"]["t"] == pytest.approx(0.05)
    assert second_audio["type"] == "audio_mapping"


def test_scpn_websocket_rejects_a_non_positive_step_count(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        _initialise(ws)
        ws.send_json({"action": "step", "n_steps": 0})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "n_steps must be a positive integer"}


def test_scpn_websocket_limits_the_steps_of_one_frame(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        _initialise(ws)
        ws.send_json({"action": "step", "n_steps": 100_001})
        refusal = ws.receive_json()
        ws.send_json({"action": "step", "n_steps": 1})
        after = ws.receive_json()

    assert refusal == {"type": "error", "msg": "n_steps must be between 1 and 100000"}
    assert after["data"]["step_count"] == 1


def test_scpn_websocket_rejects_run_before_initialisation(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "run"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "not initialized"}


def test_scpn_websocket_streams_each_requested_run_chunk(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        _initialise(ws)
        ws.send_json({"action": "run", "n_steps": 25, "emit_every": 10})
        snapshots = [ws.receive_json(), ws.receive_json(), ws.receive_json()]
        completion = ws.receive_json()

    assert [snapshot["data"]["step_count"] for snapshot in snapshots] == [10, 20, 25]
    assert completion["type"] == "run_complete"
    assert completion["total_steps"] == 25
    assert completion["audio_mapping"]["beat_hz"] >= 0.5


def test_scpn_websocket_rejects_a_non_positive_run_length(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        _initialise(ws)
        ws.send_json({"action": "run", "n_steps": 0})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "n_steps must be a positive integer"}


def test_scpn_websocket_rejects_a_non_positive_emit_interval(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        _initialise(ws)
        ws.send_json({"action": "run", "n_steps": 5, "emit_every": 0})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "emit_every must be a positive integer"}


def test_scpn_websocket_rejects_sec_before_initialisation(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "sec"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "not initialized"}


def test_scpn_websocket_returns_the_compiled_sec_functional(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        _initialise(ws)
        ws.send_json({"action": "step"})
        ws.receive_json()
        ws.receive_json()
        ws.send_json({"action": "sec", "dt": 0.01})
        response = ws.receive_json()

    assert response["type"] == "sec_snapshot"
    assert response["data"]["v"] >= 0.0
    assert 0.0 <= response["data"]["coherence_score"] <= 1.0


def test_scpn_websocket_rejects_a_non_positive_sec_interval(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        _initialise(ws)
        ws.send_json({"action": "sec", "dt": 0.0})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "dt must be finite and greater than zero"}


def test_scpn_websocket_rejects_audio_before_initialisation(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "audio"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "not initialized"}


def test_scpn_websocket_reset_restarts_the_compiled_state(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        _initialise(ws)
        ws.send_json({"action": "step", "n_steps": 4})
        ws.receive_json()
        ws.receive_json()
        ws.send_json({"action": "reset"})
        assert ws.receive_json() == {"type": "reset"}
        ws.send_json({"action": "step"})
        response = ws.receive_json()
        ws.receive_json()

    assert response["data"]["step_count"] == 1
    assert response["data"]["t"] == pytest.approx(0.01)


def test_scpn_websocket_reset_succeeds_before_initialisation(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "reset"})
        response = ws.receive_json()

    assert response == {"type": "reset"}


def test_scpn_websocket_rejects_an_unknown_action(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "unsupported"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "unknown action: unsupported"}


def test_scpn_websocket_compiles_observes_streams_and_refuses_invalid_inputs(
    client: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise real Kuramoto-Sakaguchi-PRC compilation, validation and observations."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    assert (
        client.post(
            "/api/v1/privacy/consent",
            json={"purpose": "PUR-BIOMETRIC", "granted": True},
            headers={"Authorization": f"Bearer {create_token('scpn-runtime-user', _AUTH_SECRET)}"},
        ).status_code
        == 200
    )
    with client.websocket_connect(_url()) as ws:
        ws.send_json([1, 2, 3])
        assert ws.receive_json() == {"type": "error", "msg": "message must be an object"}

        # Observations before compiling are refused cleanly.
        ws.send_json({"action": "observe", "observations": []})
        assert ws.receive_json() == {
            "type": "error",
            "msg": "compiled solver required for observations",
        }

        # Client-sent calibrated_from_measurement is explicitly refused.
        ws.send_json({"action": "compile", "calibrated_from_measurement": True})
        assert ws.receive_json() == {
            "type": "error",
            "msg": "calibrated_from_measurement is server-derived and not accepted from clients",
        }

        # Invalid compile fields keep socket usable.
        for bad_compile in (
            {"action": "compile", "objective": "bad"},
            {"action": "compile", "iaf_hz": "ten"},
            {"action": "compile", "seed": True},
            {"action": "compile", "seed_decimal": "not_digits"},
            {"action": "compile", "dt_s": 5.0},
        ):
            ws.send_json(bad_compile)
            assert ws.receive_json()["type"] == "error"

        ws.send_json({"action": "compile", "dt_s": 10**400})
        assert ws.receive_json() == {"type": "error", "msg": "dt_s must be a finite number"}

        ws.send_json(
            {
                "action": "compile",
                "objective": "phase_synchronisation",
                "dt_s": 0.001,
                "seed_decimal": "18446744073709551615",
                "iaf_hz": 10.2,
                "respiratory_resonance_hz": 0.10,
            }
        )
        compiled = ws.receive_json()
        assert compiled["type"] == "compiled"
        assert compiled["seed_decimal"] == "18446744073709551615"
        assert compiled["calibrated"] is False
        assert compiled["passport_sha256"] is None
        assert len(compiled["program_sha256"]) == 64

        # Hot-plug a live sensor observation on slot 0 (posterior EEG alpha).
        ws.send_json(
            {
                "action": "observe",
                "observations": [
                    {
                        "obs_idx": 0,
                        "phase_rad": 0.5,
                        "omega_rad_s": 62.831853,
                        "quality": 0.9,
                        "latency_s": 0.010,
                    }
                ],
            }
        )
        assert ws.receive_json() == {
            "type": "observations_updated",
            "active_observations": 1,
        }

        # Step and run chunks emit compiled_snapshot messages.
        ws.send_json({"action": "step", "n_steps": 10})
        snap = ws.receive_json()
        aud = ws.receive_json()
        assert snap["type"] == "compiled_snapshot"
        assert snap["data"]["step_count"] == 10
        assert snap["data"]["active_observations"] == 1
        assert aud["type"] == "audio_mapping"

        ws.send_json({"action": "run", "n_steps": 100_001, "emit_every": 10})
        assert ws.receive_json() == {
            "type": "error",
            "msg": "n_steps must be between 1 and 100000",
        }

        ws.send_json({"action": "run", "n_steps": 20, "emit_every": 10})
        c1 = ws.receive_json()
        c2 = ws.receive_json()
        done = ws.receive_json()
        assert [c1["data"]["step_count"], c2["data"]["step_count"]] == [20, 30]
        assert done["type"] == "run_complete"

        # Detach sensor cleanly by setting quality = 0.0.
        ws.send_json(
            {
                "action": "observe",
                "observations": [
                    {
                        "obs_idx": 0,
                        "phase_rad": 0.5,
                        "omega_rad_s": 62.831853,
                        "quality": 0.0,
                        "latency_s": 0.010,
                    }
                ],
            }
        )
        assert ws.receive_json() == {
            "type": "observations_updated",
            "active_observations": 0,
        }

        # Invalid observation entries are refused without closing the socket.
        for bad_obs in (
            {"action": "observe", "observations": "not_a_list"},
            {"action": "observe", "observations": [123]},
            {"action": "observe", "observations": [{"obs_idx": -1}]},
            {"action": "observe", "observations": [{"obs_idx": 0}]},
            {
                "action": "observe",
                "observations": [
                    {
                        "obs_idx": 99,
                        "phase_rad": 0.0,
                        "omega_rad_s": 1.0,
                        "quality": 0.5,
                        "latency_s": 0.0,
                    }
                ],
            },
        ):
            ws.send_json(bad_obs)
            assert ws.receive_json()["type"] == "error"

        ws.send_json({"action": "reset"})
        assert ws.receive_json() == {"type": "reset"}


def test_scpn_websocket_compile_matches_installed_native_capability(client: TestClient) -> None:
    """A genuine older wheel refuses compilation and leaves the socket usable."""
    import fluctara_engine

    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "compile", "seed": 42})
        if hasattr(fluctara_engine, "RustCompiledKuramoto"):
            compiled = ws.receive_json()
            assert compiled["type"] == "compiled"
            assert compiled["seed_decimal"] == "42"
        else:
            assert ws.receive_json() == {
                "type": "error",
                "msg": "Compiled SCPN engine is currently unavailable",
            }
            ws.send_json({"action": "step"})
            assert ws.receive_json() == {"type": "error", "msg": "not initialized"}
        ws.send_json({"action": "reset"})
        assert ws.receive_json() == {"type": "reset"}


def test_scpn_websocket_passport_calibration_consent_and_custody_errors(
    tmp_path: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify both passport choices over REST and WebSocket, including sealed storage errors."""
    from datetime import UTC, datetime
    from typing import Any

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from fluctara.api.v1.privacy import reset_rights_store
    from fluctara.contracts.calibration_passport import (
        BreathResonanceComponent,
        BreathResonanceProvenance,
        IafComponent,
        IafProvenance,
    )
    from fluctara.db.deps import get_db
    from fluctara.db.models import Base
    from fluctara.personalization.calibration_passport import CalibrationPassportService

    root = Path(str(tmp_path))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(root / "rights.db"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "ws-scpn-passport-key")
    reset_rights_store()

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def _gen_db() -> Iterator[Any]:
        with session_factory() as db:
            yield db

    app = create_app()
    app.dependency_overrides[get_db] = _gen_db
    uid = "ws-passport-user"
    tok = create_token(uid, _AUTH_SECRET)
    now = datetime(2026, 11, 19, 9, 15, tzinfo=UTC)

    try:
        with session_factory() as db:
            passport = CalibrationPassportService(db).record_measured(
                uid,
                iaf=IafComponent(
                    iaf_hz=10.1,
                    provenance=IafProvenance.MEASURED_EEG,
                    measured_at=now,
                    source_record_id="eeg.iaf.ws.1",
                ),
                breath_resonance=BreathResonanceComponent(
                    frequency_hz=0.10,
                    provenance=BreathResonanceProvenance.MEASURED_HRV_SWEEP,
                    measured_at=now,
                    source_record_id="hrv.sweep.ws.1",
                ),
                now=now,
            )

        with TestClient(app) as local_client:
            local_client.headers["Authorization"] = f"Bearer {tok}"

            # Without PUR-PERSONALISE grant -> calibrated is False.
            with local_client.websocket_connect(f"/ws/scpn?token={tok}") as ws:
                ws.send_json({"action": "compile"})
                unconsented = ws.receive_json()
                assert unconsented["type"] == "compiled"
                assert unconsented["calibrated"] is False
                assert unconsented["passport_sha256"] is None

            # Personalisation alone must not use the recorded anchors or expose their IDs.
            assert (
                local_client.post(
                    "/api/v1/privacy/consent",
                    json={"purpose": "PUR-PERSONALISE", "granted": True},
                ).status_code
                == 200
            )
            rest = local_client.post("/api/v1/scpn/compile", json={})
            assert rest.status_code == 200
            with local_client.websocket_connect(f"/ws/scpn?token={tok}") as ws:
                ws.send_json({"action": "compile"})
                personal_only = ws.receive_json()
                assert personal_only["type"] == "compiled"
            for result in (personal_only, rest.json()):
                assert result["calibrated"] is False
                assert result["passport_sha256"] is None
                assert result["iaf_source_record_id"] is None
                assert result["breath_resonance_source_record_id"] is None
                assert result["program_sha256"] == unconsented["program_sha256"]

            assert (
                local_client.post(
                    "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": True}
                ).status_code
                == 200
            )
            with local_client.websocket_connect(f"/ws/scpn?token={tok}") as ws:
                ws.send_json({"action": "compile"})
                consented = ws.receive_json()
                assert consented["type"] == "compiled"
                assert consented["calibrated"] is True
                assert consented["passport_sha256"] == passport.passport_sha256
                assert consented["iaf_source_record_id"] == "eeg.iaf.ws.1"
                assert consented["breath_resonance_source_record_id"] == "hrv.sweep.ws.1"

                # Missing PHI key emits caller-safe error and keeps socket open.
                monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
                ws.send_json({"action": "compile"})
                assert ws.receive_json() == {
                    "type": "error",
                    "msg": "Personal calibration passport custody is unavailable",
                }
                monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "ws-scpn-passport-key")

                # Direct non-generator dependency override succeeds, then refuses corruption.
                app.dependency_overrides[get_db] = session_factory
                ws.send_json({"action": "compile"})
                assert ws.receive_json()["calibrated"] is True
                with session_factory() as db:
                    svc = CalibrationPassportService(db)
                    svc._store("passport", svc._owner_key(uid), {"passport": "bad"}, user_id=uid)
                ws.send_json({"action": "compile"})
                assert ws.receive_json() == {
                    "type": "error",
                    "msg": "Stored calibration passport cannot be verified",
                }
    finally:
        reset_rights_store()
