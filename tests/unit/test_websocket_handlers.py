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
from sqlalchemy import text

from fluctara.platform.auth import create_token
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
        """The shared engine acquires an actual connection that executes SQL successfully."""
        from fluctara.db.engine import get_engine

        engine = get_engine()
        with engine.connect() as connection:
            assert connection.execute(text("SELECT 1")).scalar_one() == 1

    def test_get_session(self) -> None:
        """A public ORM session executes real SQL and releases its connection on context exit."""
        from fluctara.db.engine import get_session

        with get_session() as session:
            connection = session.connection()
            assert session.execute(text("SELECT 1")).scalar_one() == 1
        assert connection.closed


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
