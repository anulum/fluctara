# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — fNIRS Compat Routes Tests
"""Comprehensive integration tests for /api/v1/fnirs/* covering all routes
including the 6 Batch B compat additions plus full sessions, training,
analysis, fusion, and mapping flows."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_engine() -> Iterator[None]:
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


class TestFnirsStatusAndCatalogues:
    def test_status(self, client: TestClient) -> None:
        r = client.get("/api/v1/fnirs/status")
        assert r.status_code == 200
        body = r.json()
        assert body["available"] is True
        assert body["phase"] == 32

    def test_devices_alias(self, client: TestClient) -> None:
        r = client.get("/api/v1/fnirs/devices")
        assert r.status_code == 200
        assert "devices" in r.json()

    def test_devices_supported_alias(self, client: TestClient) -> None:
        r = client.get("/api/v1/fnirs/devices/supported")
        assert r.status_code == 200
        assert len(r.json()["devices"]) >= 1

    def test_device_supported_legacy(self, client: TestClient) -> None:
        r = client.get("/api/v1/fnirs/device/supported")
        assert r.status_code == 200

    def test_device_list_legacy(self, client: TestClient) -> None:
        r = client.get("/api/v1/fnirs/device/list")
        assert r.status_code == 200

    def test_wavelengths(self, client: TestClient) -> None:
        r = client.get("/api/v1/fnirs/wavelengths")
        assert r.status_code == 200
        body = r.json()
        assert 760 in body["wavelengths_nm"]
        assert 850 in body["wavelengths_nm"]

    def test_regions(self, client: TestClient) -> None:
        r = client.get("/api/v1/fnirs/regions")
        assert r.status_code == 200
        assert len(r.json()["regions"]) >= 1

    def test_info(self, client: TestClient) -> None:
        r = client.get("/api/v1/fnirs/info")
        assert r.status_code == 200
        body = r.json()
        assert "dpf_values" in body
        assert "extinction_coefficients" in body


class TestFnirsDevices:
    def test_connect_device(self, client: TestClient) -> None:
        """A connection returns its persisted, token-owned device identity."""
        r = client.post(
            "/api/v1/fnirs/device/connect",
            json={"device": "generic", "user_id": "u1"},
        )
        assert r.status_code == 200
        body = r.json()
        assert isinstance(body["id"], str) and body["id"]
        assert body["device"] == "generic"
        assert body["user_id"] == "test_user"

    def test_device_status(self, client: TestClient) -> None:
        """The newly connected device must be readable by its exact identity."""
        cr = client.post(
            "/api/v1/fnirs/device/connect",
            json={"device": "generic", "user_id": "u1"},
        )
        assert cr.status_code == 200
        device_id = cr.json()["id"]
        assert isinstance(device_id, str) and device_id
        r = client.get(f"/api/v1/fnirs/device/{device_id}/status")
        assert r.status_code == 200
        assert r.json() == cr.json()

    def test_device_status_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v1/fnirs/device/nonexistent/status")
        assert r.status_code == 404

    def test_disconnect_delete_unknown(self, client: TestClient) -> None:
        r = client.delete("/api/v1/fnirs/device/nonexistent/disconnect")
        assert r.status_code == 404

    def test_disconnect_post_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v1/fnirs/device/nonexistent/disconnect")
        assert r.status_code == 404

    def test_disconnect_delete_after_connect(self, client: TestClient) -> None:
        """DELETE removes the connected device and its readable status."""
        cr = client.post(
            "/api/v1/fnirs/device/connect",
            json={"device": "generic", "user_id": "u1"},
        )
        assert cr.status_code == 200
        device_id = cr.json()["id"]
        assert isinstance(device_id, str) and device_id
        r = client.delete(f"/api/v1/fnirs/device/{device_id}/disconnect")
        assert r.status_code == 200
        assert r.json() == {"disconnected": True, "device_id": device_id, "device": "generic"}
        assert client.get(f"/api/v1/fnirs/device/{device_id}/status").status_code == 404

    def test_disconnect_post_after_connect(self, client: TestClient) -> None:
        """The POST alias removes the connected device and its readable status."""
        cr = client.post(
            "/api/v1/fnirs/device/connect",
            json={"device": "generic", "user_id": "u1"},
        )
        assert cr.status_code == 200
        device_id = cr.json()["id"]
        assert isinstance(device_id, str) and device_id
        r = client.post(f"/api/v1/fnirs/device/{device_id}/disconnect")
        assert r.status_code == 200
        assert r.json() == {"disconnected": True, "device_id": device_id, "device": "generic"}
        assert client.get(f"/api/v1/fnirs/device/{device_id}/status").status_code == 404


class TestFnirsSessions:
    def test_session_lifecycle(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """A session is readable, listed by both aliases, and retired after stopping."""
        body = {"user_id": "u1", "device": "generic"}
        grant_biometrics("u1")
        denied = client.post("/api/v1/fnirs/session/start", json=body)
        assert denied.status_code == 403
        assert denied.json()["detail"]["reason"] == "missing_grant"
        assert client.get("/api/v1/fnirs/session/active").json()["sessions"] == []
        grant_biometrics("test_user")
        r = client.post(
            "/api/v1/fnirs/session/start",
            json=body,
        )
        assert r.status_code == 200
        sid = r.json()["id"]
        assert isinstance(sid, str) and sid
        assert r.json()["user_id"] == "test_user"
        assert r.json()["ended_at"] is None
        r2 = client.get(f"/api/v1/fnirs/session/{sid}")
        assert r2.status_code == 200
        assert r2.json() == r.json()
        # active sessions (singular)
        r3 = client.get("/api/v1/fnirs/session/active")
        assert r3.status_code == 200
        assert r3.json()["sessions"] == [r.json()]
        # active sessions (plural alias)
        r4 = client.get("/api/v1/fnirs/sessions/active")
        assert r4.status_code == 200
        assert r4.json() == r3.json()
        r5 = client.post(f"/api/v1/fnirs/session/{sid}/stop")
        assert r5.status_code == 200
        assert r5.json()["id"] == sid
        assert r5.json()["ended_at"]
        persisted = client.get(f"/api/v1/fnirs/session/{sid}")
        assert persisted.status_code == 200
        assert persisted.json() == r5.json()
        for path in ("/api/v1/fnirs/session/active", "/api/v1/fnirs/sessions/active"):
            active = client.get(path)
            assert active.status_code == 200
            assert active.json() == {"sessions": []}

    def test_session_unknown_get(self, client: TestClient) -> None:
        r = client.get("/api/v1/fnirs/session/nonexistent")
        assert r.status_code == 404

    def test_session_unknown_stop(self, client: TestClient) -> None:
        r = client.post("/api/v1/fnirs/session/nonexistent/stop")
        assert r.status_code == 404


class TestFnirsAnalysis:
    def test_hemodynamics(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("test_user")
        r = client.post(
            "/api/v1/fnirs/analyze/hemodynamics",
            json={
                "raw_intensities": [1.0, 1.1, 1.2, 1.0],
                "baseline_intensities": [1.0, 1.0, 1.0, 1.0],
                "wavelengths": [760, 850],
                "separation_mm": 30,
            },
        )
        assert r.status_code == 200

    def test_signal_quality(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("test_user")
        r = client.post(
            "/api/v1/fnirs/analyze/signal-quality",
            json={"raw_data": [1.0] * 100, "sampling_rate": 10.0},
        )
        assert r.status_code == 200
        assert "quality" in r.json()

    def test_activation(self, client: TestClient, grant_biometrics: Callable[[str], None]) -> None:
        grant_biometrics("test_user")
        r = client.post(
            "/api/v1/fnirs/analyze/activation",
            json={"baseline": 1.0, "current": 1.5, "threshold_sd": 2.0},
        )
        assert r.status_code == 200

    def test_laterality(self, client: TestClient, grant_biometrics: Callable[[str], None]) -> None:
        grant_biometrics("test_user")
        r = client.post(
            "/api/v1/fnirs/analyze/laterality",
            json={"left": 0.6, "right": 0.4},
        )
        assert r.status_code == 200


class TestFnirsTraining:
    def test_start_training(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """Training consumes the created session and persists one feedback sample."""
        grant_biometrics("test_user")
        sr = client.post(
            "/api/v1/fnirs/session/start",
            json={"user_id": "u1", "device": "generic"},
        )
        assert sr.status_code == 200
        sid = sr.json()["id"]
        assert isinstance(sid, str) and sid
        r = client.post(
            "/api/v1/fnirs/training/start",
            json={
                "session_id": sid,
                "protocol": "focus_training",
                "user_id": "u1",
                "difficulty": 3,
            },
        )
        assert r.status_code == 200
        tid = r.json()["id"]
        assert isinstance(tid, str) and tid
        assert r.json()["session_id"] == sid
        assert r.json()["user_id"] == "test_user"
        assert r.json()["protocol"] == "focus_training"
        r2 = client.post(
            f"/api/v1/fnirs/training/{tid}/feedback",
            json={"values": {"hbo": 0.5, "hbr": 0.2}},
        )
        assert r2.status_code == 200
        assert r2.json()["training_id"] == tid
        assert r2.json()["current"] == 0.5
        r3 = client.post(f"/api/v1/fnirs/training/{tid}/end")
        assert r3.status_code == 200
        assert r3.json()["training_id"] == tid
        assert r3.json()["samples_collected"] == 1
        assert r3.json()["avg_value"] == 0.5

    def test_training_feedback_unknown(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("test_user")
        r = client.post(
            "/api/v1/fnirs/training/nonexistent/feedback",
            json={"values": {}},
        )
        assert r.status_code == 404

    def test_training_end_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v1/fnirs/training/nonexistent/end")
        assert r.status_code == 404


class TestFnirsProtocols:
    def test_list_protocols(self, client: TestClient) -> None:
        r = client.get("/api/v1/fnirs/protocols")
        assert r.status_code == 200
        assert "protocols" in r.json()

    def test_get_protocol_known(self, client: TestClient) -> None:
        """The catalogue's known focus protocol must be retrievable."""
        r = client.get("/api/v1/fnirs/protocols/focus_training")
        assert r.status_code == 200
        assert r.json()["id"] == "focus_training"

    def test_get_protocol_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v1/fnirs/protocols/nonexistent")
        assert r.status_code == 404


class TestFnirsFusion:
    def test_fuse_modalities(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("test_user")
        r = client.post(
            "/api/v1/fnirs/fusion/analyze",
            json={
                "fnirs": {"hbo": 0.5},
                "eeg": {"alpha": 0.6},
                "hrv": {"rmssd": 45.0},
            },
        )
        assert r.status_code == 200

    def test_validate_fusion_three(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("test_user")
        r = client.post(
            "/api/v1/fnirs/fusion/validate",
            json={"fnirs": {"x": 1}, "eeg": {"x": 1}, "hrv": {"x": 1}},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["valid"] is True
        assert body["modalities_present"] == 3
        assert body["fusion_quality"] == "high"

    def test_validate_fusion_two(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("test_user")
        r = client.post(
            "/api/v1/fnirs/fusion/validate",
            json={"fnirs": {"x": 1}, "eeg": {"x": 1}},
        )
        assert r.status_code == 200
        assert r.json()["fusion_quality"] == "medium"

    def test_validate_fusion_single(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("test_user")
        r = client.post(
            "/api/v1/fnirs/fusion/validate",
            json={"fnirs": {"x": 1}},
        )
        assert r.status_code == 200
        assert r.json()["fusion_quality"] == "single"


class TestFnirsMapping:
    @pytest.fixture(autouse=True)
    def _biometric_choice(self, grant_biometrics: Callable[[str], None]) -> None:
        """These calculations may take readings, so the caller holds the biometric choice."""
        grant_biometrics("test_user")

    def test_activation_map(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/fnirs/mapping/activation",
            json={"channel_values": {"ch1": 0.5, "ch2": 0.7}},
        )
        assert r.status_code == 200

    def test_heatmap(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/fnirs/mapping/heatmap",
            json={"activation_map": {"ch1": 0.5}, "resolution": 50},
        )
        assert r.status_code == 200
