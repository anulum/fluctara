# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Device Routes
from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from threading import RLock
from types import TracebackType
from typing import Any, NoReturn

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import fluctara.api.v1.devices as devices_mod
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.errors import DeviceNotIntegratedError
from fluctara.devices.orchestrator import DeviceOrchestrator
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")

_FIXTURES = (
    Path(__file__).resolve().parents[1] / "fixtures" / "capability_descriptor_v1_examples.json"
)


class _HoldTrackingRLock:
    """RLock wrapper counting acquisitions to pin lock-guarded manager paths."""

    def __init__(self) -> None:
        self._lock = RLock()
        self.hold_count = 0

    def __enter__(self) -> _HoldTrackingRLock:
        self._lock.acquire()
        self.hold_count += 1
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._lock.release()


def _fresh_client() -> TestClient:
    devices_mod._manager = DeviceOrchestrator()
    c = TestClient(create_app())
    _tok = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_tok}"
    return c


def _generated_sample() -> dict[str, Any]:
    """Wait until the connected generator has delivered a sample for this account."""
    manager = devices_mod._manager
    assert manager is not None
    deadline = time.monotonic() + 120
    while (sample := manager.latest_data(owner="test")) is None:
        assert time.monotonic() < deadline, "no generated sample within ten seconds"
        time.sleep(0.01)
    return sample


def test_get_catalog() -> None:
    client = _fresh_client()
    r = client.get("/api/v1/devices/catalog")
    assert r.status_code == 200
    devices = r.json()["devices"]
    assert len(devices) >= 6
    types = {d["device_type"] for d in devices}
    assert "synthetic_eeg" in types
    assert r.json()["authority"] == "catalogue_only"
    assert r.json()["negotiation_required_for_physical"] is True


def test_connect_synthetic_eeg() -> None:
    client = _fresh_client()
    # Before any sample arrives, /data returns the empty placeholder fields.
    empty = client.get("/api/v1/devices/data")
    assert empty.status_code == 200
    assert empty.json() == {"eeg_channels": None, "hr_rr_ms": None, "timestamp": None}

    r = client.post(
        "/api/v1/devices/connect",
        json={"device_type": "synthetic_eeg", "eeg_frequency_hz": 10.0},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "connected"
    assert "device_id" in r.json()
    assert r.json()["qualification"] == "simulated_unqualified"
    assert r.json()["capability_device_id"] is None
    device_id = r.json()["device_id"]
    try:
        first = _generated_sample()
        # The generator goes on, so the route answers with this sample or a later one.
        sample = client.get("/api/v1/devices/data")
        assert sample.status_code == 200
        assert sample.json()["device_id"] == device_id
        assert sample.json()["timestamp"] >= first["timestamp"]
        assert len(sample.json()["eeg_channels"]) == len(first["eeg_channels"])
        status = client.get("/api/v1/devices/status")
        assert status.status_code == 200
        signals = status.json()["connections"][device_id]["recent_signals"]
        assert set(signals["eeg"]) == {"channels", "simulated", "remaining_ms"}
        assert signals["eeg"]["channels"] == len(first["eeg_channels"])
        assert signals["eeg"]["simulated"] is True
        assert 0 < signals["eeg"]["remaining_ms"] <= 4500
    finally:
        gone = client.post("/api/v1/devices/disconnect", json={"device_id": device_id})
    assert gone.json() == {"status": "disconnected"}


def test_connect_unknown_device_returns_400() -> None:
    client = _fresh_client()
    r = client.post("/api/v1/devices/connect", json={"device_type": "nonexistent"})
    assert (r.status_code, r.json()) == (400, {"detail": "Unknown device type: nonexistent"})


class _BrokenManager:
    def __init__(self, error: Exception) -> None:
        self._error = error

    def connect(self, **kwargs: object) -> dict[str, object]:
        raise self._error


def test_connect_driver_fault_is_logged_behind_a_fixed_503(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A missing driver names server setup; the caller reads a fixed sentence."""
    client = _fresh_client()
    fault = RuntimeError("brainflow not installed. Install with: pip install 'fluctara[devices]'")
    monkeypatch.setattr(devices_mod, "_lazy_manager", lambda: _BrokenManager(fault))
    # create_app() reconfigures the root handlers, so capture on the route's own logger.
    route_logger = logging.getLogger("fluctara.api.v1.devices")
    monkeypatch.setattr(route_logger, "handlers", [*route_logger.handlers, caplog.handler])
    with caplog.at_level(logging.WARNING, logger="fluctara.api.v1.devices"):
        r = client.post("/api/v1/devices/connect", json={"device_type": "synthetic_eeg"})
    assert (r.status_code, r.json()) == (
        503,
        {"detail": "The device could not be connected right now. Please try again later."},
    )
    assert "brainflow not installed" in caplog.text


def test_connect_unconnectable_device_keeps_the_catalogue_sentence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A device this server cannot reach answers its catalogue sentence as before."""
    client = _fresh_client()
    info = DEVICE_CATALOG[DeviceType("oura_ring")]
    monkeypatch.setattr(
        devices_mod, "_lazy_manager", lambda: _BrokenManager(DeviceNotIntegratedError(info))
    )
    r = client.post("/api/v1/devices/connect", json={"device_type": "synthetic_eeg"})
    assert (r.status_code, r.json()) == (400, {"detail": str(DeviceNotIntegratedError(info))})


def test_connect_physical_requires_consent_then_discovered_descriptor(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setenv("FLUCTARA_LOCAL_HARDWARE_ENABLED", "0")
    reset_rights_store()
    client = _fresh_client()
    # Non-server-connectable catalogue entries fail fast with 409 before consent/discovery.
    unconnectable = client.post("/api/v1/devices/connect", json={"device_type": "oura_ring"})
    assert unconnectable.status_code == 409
    assert (
        "oura_ring" in unconnectable.json()["detail"].lower()
        or "oura" in unconnectable.json()["detail"].lower()
    )

    r = client.post("/api/v1/devices/connect", json={"device_type": "muse_2"})
    assert r.status_code == 403
    assert r.json()["detail"]["reason"] == "missing_grant"

    get_rights_store().record_grant(
        "test",
        "PUR-DEVICE",
        notice_version_for("PUR-DEVICE"),
        granted=True,
        decision_code="test.granted",
    )
    r = client.post("/api/v1/devices/connect", json={"device_type": "muse_2"})
    assert r.status_code == 409
    assert "discovered capability descriptor" in r.json()["detail"]

    # Unknown discovery_device_id returns 404.
    missing_desc = client.post(
        "/api/v1/devices/connect",
        json={"device_type": "muse_2", "discovery_device_id": "missing_device"},
    )
    assert missing_desc.status_code == 404
    assert missing_desc.json()["detail"] == "capability device not found"

    # Register a real muse_2 capability descriptor for this user.
    descriptor = json.loads(_FIXTURES.read_text(encoding="utf-8"))["known"]
    reg = client.post("/api/v1/capabilities/devices", json=descriptor)
    assert reg.status_code in {200, 201}

    # Mismatched catalogue device_type against the discovered descriptor returns 409.
    mismatch = client.post(
        "/api/v1/devices/connect",
        json={"device_type": "muse_s", "discovery_device_id": descriptor["descriptor_id"]},
    )
    assert mismatch.status_code == 409
    assert "does not match" in mismatch.json()["detail"]

    # Matching descriptor passes capability validation and reaches the local-hardware guard (409).
    local_only = client.post(
        "/api/v1/devices/connect",
        json={"device_type": "muse_2", "discovery_device_id": descriptor["descriptor_id"]},
    )
    assert local_only.status_code == 409
    assert "local" in local_only.json()["detail"].lower()
    reset_rights_store()


def test_disconnect_returns_200() -> None:
    client = _fresh_client()
    r = client.post("/api/v1/devices/connect", json={"device_type": "synthetic_eeg"})
    device_id = r.json()["device_id"]
    r = client.post("/api/v1/devices/disconnect", json={"device_id": device_id})
    assert r.status_code == 200
    assert r.json()["status"] == "disconnected"


def test_disconnect_bad_id_returns_404() -> None:
    client = _fresh_client()
    r = client.post("/api/v1/devices/disconnect", json={"device_id": "bad_id"})
    assert r.status_code == 404


def test_get_status() -> None:
    client = _fresh_client()
    r = client.get("/api/v1/devices/status")
    assert r.status_code == 200
    assert "connections" in r.json()


def test_lazy_manager_initialises_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    tracker = _HoldTrackingRLock()
    monkeypatch.setattr(devices_mod, "_MANAGER_LOCK", tracker)
    devices_mod._manager = None
    # Erasing biometrics while _manager is None returns 0 and acquires _MANAGER_LOCK.
    assert devices_mod.forget_device_biometrics("test", Session()) == 0
    assert tracker.hold_count == 1

    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test', _AUTH_SECRET)}"
    r = c.get("/api/v1/devices/catalog")
    assert r.status_code == 200
    assert devices_mod._manager is not None
    assert tracker.hold_count >= 2

    # disconnect_physical_devices delegates through _lazy_manager under _MANAGER_LOCK.
    before_disconnect = tracker.hold_count
    assert devices_mod.disconnect_physical_devices("test") == 0
    assert tracker.hold_count == before_disconnect + 1

    # Wait for a cached sample, then verify forget_device_biometrics acquires
    # _MANAGER_LOCK and clears it.
    conn = c.post("/api/v1/devices/connect", json={"device_type": "synthetic_eeg"})
    assert conn.status_code == 200
    device_id = conn.json()["device_id"]
    try:
        cached = _generated_sample()
        before_forget = tracker.hold_count
        assert devices_mod.forget_device_biometrics("test", Session()) == 1
        assert tracker.hold_count == before_forget + 1
        # The synthetic generator goes on, so a sample may follow; the cached one is gone.
        left = c.get("/api/v1/devices/data").json()["timestamp"]
        assert left is None or left > cached["timestamp"]
    finally:
        devices_mod._manager.disconnect(device_id)


def test_connect_synthetic_hr_with_bpm() -> None:
    client = _fresh_client()
    r = client.post(
        "/api/v1/devices/connect",
        json={"device_type": "synthetic_hr", "hr_bpm": 65.0},
    )
    assert r.status_code == 200
    mgr = devices_mod._manager
    assert mgr is not None
    mgr.disconnect(r.json()["device_id"])


def test_connect_manager_error_returns_400(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _fresh_client()

    def _boom(*args: object, **kwargs: object) -> NoReturn:
        raise ValueError("bad device config")

    monkeypatch.setattr(devices_mod._manager, "connect", _boom)
    r = client.post("/api/v1/devices/connect", json={"device_type": "synthetic_eeg"})
    assert r.status_code == 400
