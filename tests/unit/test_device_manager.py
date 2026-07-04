# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Device Manager

from __future__ import annotations

import time
from queue import Full
from unittest.mock import MagicMock

import pytest

from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.manager import DeviceConnection, DeviceManager


def _insert(mgr: DeviceManager, device_id: str, owner: str | None) -> None:
    """Insert a thread-free connection so owner scoping is deterministic."""
    info = DEVICE_CATALOG[DeviceType.SYNTHETIC_HR]
    mgr._connections[device_id] = DeviceConnection(
        device_info=info, device_id=device_id, owner=owner
    )


def test_list_catalog_returns_all():
    mgr = DeviceManager()
    catalog = mgr.list_catalog()
    types = {d["device_type"] for d in catalog}
    for dt in DeviceType:
        assert dt.value in types


def test_connect_disconnect_synthetic():
    mgr = DeviceManager()
    result = mgr.connect(DeviceType.SYNTHETIC_EEG)
    assert result["status"] == "connected"
    assert "device_id" in result

    mgr.disconnect(result["device_id"])
    assert result["device_id"] not in mgr.status()["connections"]


def test_disconnect_unknown_raises():
    mgr = DeviceManager()
    with pytest.raises(KeyError):
        mgr.disconnect("nonexistent_id")


def test_status_empty_then_populated():
    mgr = DeviceManager()
    assert mgr.status()["connections"] == {}

    result = mgr.connect(DeviceType.SYNTHETIC_EEG)
    status = mgr.status()
    assert result["device_id"] in status["connections"]
    mgr.disconnect(result["device_id"])


def test_data_routing_to_evs_engine():
    mgr = DeviceManager()
    mock_evs = MagicMock()
    mock_evs.add_sample = MagicMock(return_value=None)
    mgr.set_evs_engine(mock_evs)

    result = mgr.connect(DeviceType.SYNTHETIC_EEG)
    time.sleep(0.4)
    mgr.disconnect(result["device_id"])

    assert mock_evs.add_sample.call_count > 0


def test_data_routing_to_biometrics_engine():
    mgr = DeviceManager()
    mock_bio = MagicMock()
    mock_bio.eeg_band_powers = MagicMock(return_value={})
    mock_bio.add_rr_interval = MagicMock()
    mgr.set_biometrics_engine(mock_bio)

    result = mgr.connect(DeviceType.SYNTHETIC_EEG)
    time.sleep(0.4)
    mgr.disconnect(result["device_id"])


# --- Owner scoping (opt-in caller identity) -------------------------------


def test_disconnect_foreign_owner_raises_like_missing():
    mgr = DeviceManager()
    _insert(mgr, "dev_alice", owner="alice")
    with pytest.raises(KeyError):
        mgr.disconnect("dev_alice", owner="mallory")
    # untouched — mallory's refused disconnect did not remove alice's device
    assert "dev_alice" in mgr.status()["connections"]


def test_disconnect_owner_match_removes():
    mgr = DeviceManager()
    _insert(mgr, "dev_alice", owner="alice")
    mgr.disconnect("dev_alice", owner="alice")
    assert "dev_alice" not in mgr.status()["connections"]


def test_disconnect_none_owner_is_trusted():
    mgr = DeviceManager()
    _insert(mgr, "dev_alice", owner="alice")
    # the trusted in-process path disconnects regardless of owner
    mgr.disconnect("dev_alice")
    assert "dev_alice" not in mgr.status()["connections"]


def test_status_scoped_by_owner():
    mgr = DeviceManager()
    _insert(mgr, "dev_alice", owner="alice")
    _insert(mgr, "dev_bob", owner="bob")
    assert set(mgr.status(owner="alice")["connections"]) == {"dev_alice"}
    assert set(mgr.status(owner="bob")["connections"]) == {"dev_bob"}
    # trusted caller sees both
    assert set(mgr.status()["connections"]) == {"dev_alice", "dev_bob"}


def test_latest_data_scoped_by_owner():
    mgr = DeviceManager()
    _insert(mgr, "dev_alice", owner="alice")
    _insert(mgr, "dev_bob", owner="bob")
    mgr._on_device_data("dev_alice", {"hr_rr_ms": 800.0})
    mgr._on_device_data("dev_bob", {"hr_rr_ms": 900.0})
    assert mgr.latest_data(owner="alice")["hr_rr_ms"] == 800.0
    assert mgr.latest_data(owner="bob")["hr_rr_ms"] == 900.0
    # a caller with no device of their own sees nothing
    assert mgr.latest_data(owner="carol") is None
    # trusted caller sees the global most-recent blob
    assert mgr.latest_data()["hr_rr_ms"] == 900.0


def test_owner_of():
    mgr = DeviceManager()
    _insert(mgr, "dev_alice", owner="alice")
    assert mgr.owner_of("dev_alice") == "alice"
    assert mgr.owner_of("nonexistent") is None


def test_on_device_data_unowned_skips_owner_map():
    mgr = DeviceManager()
    _insert(mgr, "dev_trusted", owner=None)
    mgr._on_device_data("dev_trusted", {"hr_rr_ms": 750.0})
    # global blob is updated; no per-owner entry accrues for an unowned device
    assert mgr.latest_data()["hr_rr_ms"] == 750.0
    assert mgr._owner_latest == {}


def test_on_device_data_unknown_device_ignored():
    mgr = DeviceManager()
    mgr._on_device_data("ghost", {"hr_rr_ms": 1.0})
    assert mgr.latest_data() is None


# --- Hardware adapter + data-routing edge branches ------------------------


def test_connect_disconnect_hardware_adapter(monkeypatch):
    """A non-synthetic device drives the BrainFlow adapter branch."""
    mgr = DeviceManager()
    fake_adapter = MagicMock()
    monkeypatch.setattr(
        "fluctara.devices.manager.BrainFlowAdapter",
        MagicMock(return_value=fake_adapter),
    )
    result = mgr.connect(DeviceType.MUSE_2, serial_port="/dev/ttyUSB0", owner="alice")
    assert result["status"] == "connected"
    fake_adapter.connect.assert_called_once()
    fake_adapter.start_stream.assert_called_once()

    mgr.disconnect(result["device_id"], owner="alice")
    fake_adapter.disconnect.assert_called_once()
    assert result["device_id"] not in mgr.status()["connections"]


def test_on_device_data_full_window_drives_band_powers():
    mgr = DeviceManager()
    mock_bio = MagicMock()
    mock_bio.eeg_band_powers = MagicMock(return_value={})
    mgr.set_biometrics_engine(mock_bio)
    _insert(mgr, "dev_x", owner=None)
    # a channel with >= 256 samples triggers the band-power window
    mgr._on_device_data("dev_x", {"eeg_channels": [[0.1] * 300]})
    mock_bio.eeg_band_powers.assert_called_once()


def test_on_device_data_listener_full_then_inner_error_is_swallowed():
    mgr = DeviceManager()
    _insert(mgr, "dev_x", owner=None)

    class _BadQueue:
        def put_nowait(self, item: object) -> None:
            raise Full

        def get_nowait(self) -> object:
            raise RuntimeError("boom")

    mgr.add_listener(_BadQueue())  # type: ignore[arg-type]
    # a misbehaving listener must not break the fan-out
    mgr._on_device_data("dev_x", {"hr_rr_ms": 800.0})
    assert mgr.latest_data()["hr_rr_ms"] == 800.0
