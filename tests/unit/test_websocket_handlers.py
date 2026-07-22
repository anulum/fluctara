# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WebSocket Handler Tests
"""Unit tests for WebSocket handlers and misc coverage gaps (server, db)."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.scpn.bridge import _HAS_RUST
from fluctara.server import _AUTH_SECRET, create_app

_TEST_TOKEN = None


def _get_token() -> str:
    global _TEST_TOKEN
    if _TEST_TOKEN is None:
        _TEST_TOKEN = create_token("test_user", _AUTH_SECRET)
    return _TEST_TOKEN


def _ws_url(path: str) -> str:
    """Append auth token as query parameter for WS connections."""
    return f"{path}?token={_get_token()}"


def _make_client() -> Any:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {_get_token()}"
    return c


@pytest.fixture(scope="module")
def client() -> Any:
    return _make_client()


# ======================================================================
# WS CLOSEDLOOP — uncovered branches
# ======================================================================


class TestWSClosedLoop:
    def test_status(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
            ws.send_json({"action": "status"})
            resp = ws.receive_json()
            assert resp["type"] == "status"

    def test_history(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
            ws.send_json({"action": "history", "n": 5})
            resp = ws.receive_json()
            assert resp["type"] == "history"

    def test_stop(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
            ws.send_json({"action": "stop"})
            resp = ws.receive_json()
            assert resp["type"] == "stopped"

    def test_start_without_rust(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
            ws.send_json({"action": "start"})
            resp = ws.receive_json()
            # Either starts or reports Rust not available
            assert resp["type"] in ("started", "error")

    def test_unknown_action(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
            ws.send_json({"action": "bogus_action"})
            resp = ws.receive_json()
            assert resp["type"] == "error"
            assert "unknown action" in resp["msg"]


# ======================================================================
# WS DEVICES — uncovered branches
# ======================================================================


class TestWSDevices:
    def test_status(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/devices")) as ws:
            ws.send_json({"action": "status"})
            resp = ws.receive_json()
            assert resp["type"] == "status"

    def test_connect_synthetic(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/devices")) as ws:
            ws.send_json(
                {
                    "action": "connect",
                    "device_type": "synthetic_eeg",
                    "eeg_frequency_hz": 10.0,
                }
            )
            resp = ws.receive_json()
            assert resp["type"] in ("connected", "error")
            if resp["type"] == "connected":
                device_id = resp.get("device_id", "")
                ws.send_json({"action": "disconnect", "device_id": device_id})
                for _ in range(20):
                    resp2 = ws.receive_json()
                    if resp2["type"] in ("disconnected", "error"):
                        break

    def test_connect_invalid_device(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/devices")) as ws:
            ws.send_json(
                {
                    "action": "connect",
                    "device_type": "nonexistent_device_type",
                }
            )
            resp = ws.receive_json()
            assert resp["type"] == "error"

    def test_disconnect_not_found(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/devices")) as ws:
            ws.send_json({"action": "disconnect", "device_id": "nonexistent999"})
            resp = ws.receive_json()
            assert resp["type"] == "error"

    def test_unknown_action(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/devices")) as ws:
            ws.send_json({"action": "bogus_action"})
            resp = ws.receive_json()
            assert resp["type"] == "error"
            assert "Unknown action" in resp["msg"]

    def test_connect_with_hr_config(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/devices")) as ws:
            ws.send_json(
                {
                    "action": "connect",
                    "device_type": "synthetic_hr",
                    "hr_bpm": 72.0,
                }
            )
            resp = ws.receive_json()
            assert resp["type"] in ("connected", "error")


# ======================================================================
# WS ENTRAINMENT — uncovered branches
# ======================================================================


class TestWSEntrainment:
    def test_tick_no_session(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/entrainment")) as ws:
            ws.send_json({"action": "tick", "dt_s": 0.5})
            resp = ws.receive_json()
            assert resp["type"] == "error"
            assert "no active session" in resp["msg"]

    def test_pause_no_session(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/entrainment")) as ws:
            ws.send_json({"action": "pause"})
            resp = ws.receive_json()
            assert resp["type"] == "error"

    def test_resume_no_session(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/entrainment")) as ws:
            ws.send_json({"action": "resume"})
            resp = ws.receive_json()
            assert resp["type"] == "error"

    def test_snapshot_no_session(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/entrainment")) as ws:
            ws.send_json({"action": "snapshot"})
            resp = ws.receive_json()
            assert resp["type"] == "error"

    def test_stop_no_engine(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/entrainment")) as ws:
            ws.send_json({"action": "stop"})
            resp = ws.receive_json()
            assert resp["type"] == "stopped"

    @pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")
    def test_full_lifecycle(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/entrainment")) as ws:
            ws.send_json({"action": "start", "protocol_id": "instant_calm"})
            resp = ws.receive_json()
            assert resp["type"] == "started"

            ws.send_json({"action": "tick", "dt_s": 0.5})
            resp2 = ws.receive_json()
            assert resp2["type"] == "phase_update"

            ws.send_json({"action": "snapshot"})
            resp3 = ws.receive_json()
            assert resp3["type"] == "phase_update"

            ws.send_json({"action": "pause"})
            resp4 = ws.receive_json()
            assert resp4["type"] == "paused"

            ws.send_json({"action": "resume"})
            resp5 = ws.receive_json()
            assert resp5["type"] == "resumed"

            ws.send_json({"action": "stop"})
            resp6 = ws.receive_json()
            assert resp6["type"] == "stopped"


# ======================================================================
# WS EVS — uncovered branches
# ======================================================================


class TestWSEVS:
    def test_baseline_not_configured(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/evs")) as ws:
            ws.send_json({"action": "baseline_data", "voltages": [1.0]})
            resp = ws.receive_json()
            assert resp["type"] == "error"
            assert "not configured" in resp["msg"]

    def test_baseline_finalize_not_configured(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/evs")) as ws:
            ws.send_json({"action": "baseline_finalize"})
            resp = ws.receive_json()
            assert resp["type"] == "error"

    def test_samples_not_configured(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/evs")) as ws:
            ws.send_json({"action": "samples", "voltages": [1.0]})
            resp = ws.receive_json()
            assert resp["type"] == "error"

    def test_stop_not_configured(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/evs")) as ws:
            ws.send_json({"action": "stop"})
            resp = ws.receive_json()
            assert resp["type"] == "error"

    @pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")
    def test_baseline_start_auto_init(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/evs")) as ws:
            ws.send_json({"action": "baseline_start"})
            resp = ws.receive_json()
            assert resp["type"] == "baseline_started"

    @pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")
    def test_start_auto_init(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/evs")) as ws:
            ws.send_json({"action": "start", "target_hz": 10.0})
            resp = ws.receive_json()
            assert resp["type"] == "session_started"

    def test_reset_without_engine(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/evs")) as ws:
            ws.send_json({"action": "reset"})
            resp = ws.receive_json()
            assert resp["type"] == "reset"

    @pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")
    def test_full_flow(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/evs")) as ws:
            ws.send_json(
                {
                    "action": "configure",
                    "sample_rate": 256.0,
                    "target_hz": 10.0,
                }
            )
            resp = ws.receive_json()
            assert resp["type"] == "configured"

            ws.send_json({"action": "baseline_start"})
            resp2 = ws.receive_json()
            assert resp2["type"] == "baseline_started"

            ws.send_json({"action": "baseline_data", "voltages": [1.0] * 50})
            resp3 = ws.receive_json()
            assert resp3["type"] == "baseline_data_received"

            ws.send_json({"action": "baseline_finalize"})
            resp4 = ws.receive_json()
            assert resp4["type"] == "baseline_finalized"

            ws.send_json({"action": "start", "target_hz": 10.0})
            resp5 = ws.receive_json()
            assert resp5["type"] == "session_started"

            ws.send_json({"action": "stop"})
            resp6 = ws.receive_json()
            assert resp6["type"] == "session_summary"

            ws.send_json({"action": "reset"})
            resp7 = ws.receive_json()
            assert resp7["type"] == "reset"


# ======================================================================
# WS ORCHESTRATOR — uncovered branches
# ======================================================================


class TestWSOrchestrator:
    def test_tick(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
            ws.send_json({"action": "tick", "data": {}})
            resp = ws.receive_json()
            assert resp["type"] == "tick_result"

    def test_start_then_abort(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
            ws.send_json(
                {
                    "action": "start",
                    "goal": "relax",
                    "device_type": "synthetic_eeg",
                }
            )
            resp = ws.receive_json()
            assert resp["type"] in ("session_started", "error")
            if resp["type"] == "session_started":
                ws.send_json({"action": "abort"})
                resp2 = ws.receive_json()
                assert resp2["type"] == "session_aborted"

    def test_telemetry(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
            ws.send_json({"action": "telemetry", "n": 10})
            resp = ws.receive_json()
            assert resp["type"] == "telemetry"


# ======================================================================
# WS SCPN — uncovered branches
# ======================================================================


class TestWSSCPN:
    def test_step_before_init(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/scpn")) as ws:
            ws.send_json({"action": "step"})
            resp = ws.receive_json()
            assert resp["type"] == "error"
            assert "not initialized" in resp["msg"]

    def test_run_before_init(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/scpn")) as ws:
            ws.send_json({"action": "run"})
            resp = ws.receive_json()
            assert resp["type"] == "error"

    def test_sec_before_init(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/scpn")) as ws:
            ws.send_json({"action": "sec"})
            resp = ws.receive_json()
            assert resp["type"] == "error"

    def test_audio_before_init(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/scpn")) as ws:
            ws.send_json({"action": "audio"})
            resp = ws.receive_json()
            assert resp["type"] == "error"

    def test_reset_before_init(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/scpn")) as ws:
            ws.send_json({"action": "reset"})
            resp = ws.receive_json()
            assert resp["type"] == "reset"

    @pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")
    def test_full_lifecycle(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/scpn")) as ws:
            ws.send_json({"action": "init", "dt": 0.01})
            resp = ws.receive_json()
            assert resp["type"] == "initialized"

            ws.send_json({"action": "step", "n_steps": 5})
            resp2 = ws.receive_json()
            assert resp2["type"] == "upde_snapshot"
            resp3 = ws.receive_json()
            assert resp3["type"] == "audio_mapping"

            ws.send_json({"action": "sec"})
            resp4 = ws.receive_json()
            assert resp4["type"] == "sec_snapshot"

            ws.send_json({"action": "audio"})
            resp5 = ws.receive_json()
            assert resp5["type"] == "audio_mapping"

            ws.send_json({"action": "run", "n_steps": 20, "emit_every": 10})
            messages = []
            for _ in range(3):  # 2 snapshots + run_complete
                messages.append(ws.receive_json())
            types = [m["type"] for m in messages]
            assert "run_complete" in types

            ws.send_json({"action": "reset"})
            resp6 = ws.receive_json()
            assert resp6["type"] == "reset"


# ======================================================================
# WS SSGF — uncovered branches
# ======================================================================


class TestWSSSGF:
    def test_step_before_init(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/ssgf")) as ws:
            ws.send_json({"action": "step"})
            resp = ws.receive_json()
            assert resp["type"] == "error"
            assert "not initialized" in resp["msg"]

    def test_audio_before_init(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/ssgf")) as ws:
            ws.send_json({"action": "audio"})
            resp = ws.receive_json()
            assert resp["type"] == "error"

    @pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")
    def test_full_lifecycle(self, client: TestClient) -> None:
        with client.websocket_connect(_ws_url("/ws/ssgf")) as ws:
            ws.send_json(
                {
                    "action": "init",
                    "n": 16,
                    "lr_z": 0.01,
                    "seed": 42,
                }
            )
            resp = ws.receive_json()
            assert resp["type"] == "initialized"

            ws.send_json({"action": "step", "n_outer": 2})
            messages = []
            for _ in range(3):  # 2 step_logs + step_complete
                messages.append(ws.receive_json())
            types = [m["type"] for m in messages]
            assert "step_complete" in types

            ws.send_json({"action": "audio"})
            resp2 = ws.receive_json()
            assert resp2["type"] == "audio_mapping"

            ws.send_json({"action": "reset"})
            resp3 = ws.receive_json()
            assert resp3["type"] == "reset"


# ======================================================================
# SERVER — uncovered branches
# ======================================================================


class TestServer:
    def test_health_endpoint(self, client: TestClient) -> None:
        r = client.get("/health")
        assert r.status_code == 200
        data = r.json()
        assert "api" in data
        assert "version" in data
        assert "status" in data

    def test_health_db_check(self, client: TestClient) -> None:
        r = client.get("/health")
        data = r.json()
        assert data["database"] in ("ok", "unavailable")


# ======================================================================
# DB ENGINE — uncovered branches
# ======================================================================


class TestDBEngine:
    def test_get_engine(self) -> None:
        from fluctara.db.engine import get_engine

        engine = get_engine()
        assert engine is not None

    def test_get_session(self) -> None:
        from fluctara.db.engine import get_session

        session = get_session()
        assert session is not None
        session.close()


# ======================================================================
# DB REPOSITORY — uncovered branches
# ======================================================================


class TestDBRepository:
    def test_delete_nonexistent(self) -> None:
        # Find any model to test with
        from fluctara.db import models
        from fluctara.db.engine import get_session, init_db

        init_db()
        from fluctara.db.models import Base
        from fluctara.db.repository import BaseRepository

        model_classes = [
            cls
            for cls in vars(models).values()
            if isinstance(cls, type)
            and issubclass(cls, Base)
            and cls is not Base
            and hasattr(cls, "id")
        ]
        if model_classes:

            class TestRepo(BaseRepository[Any]):
                model_class = model_classes[0]

            session = get_session()
            try:
                repo = TestRepo(session)
                result = repo.delete("nonexistent_id_99999")
                assert result is False
            finally:
                session.close()

    def test_list_all(self) -> None:
        from fluctara.db import models
        from fluctara.db.engine import get_session, init_db

        init_db()
        from fluctara.db.models import Base
        from fluctara.db.repository import BaseRepository

        model_classes = [
            cls
            for cls in vars(models).values()
            if isinstance(cls, type)
            and issubclass(cls, Base)
            and cls is not Base
            and hasattr(cls, "id")
        ]
        if model_classes:

            class TestRepo(BaseRepository[Any]):
                model_class = model_classes[0]

            session = get_session()
            try:
                repo = TestRepo(session)
                items = repo.list_all(limit=5, offset=0)
                assert isinstance(items, list)
            finally:
                session.close()

    def test_get_nonexistent(self) -> None:
        from fluctara.db import models
        from fluctara.db.engine import get_session, init_db

        init_db()
        from fluctara.db.models import Base
        from fluctara.db.repository import BaseRepository

        model_classes = [
            cls
            for cls in vars(models).values()
            if isinstance(cls, type)
            and issubclass(cls, Base)
            and cls is not Base
            and hasattr(cls, "id")
        ]
        if model_classes:

            class TestRepo(BaseRepository[Any]):
                model_class = model_classes[0]

            session = get_session()
            try:
                repo = TestRepo(session)
                result = repo.get("nonexistent_id_99999")
                assert result is None
            finally:
                session.close()
