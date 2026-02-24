# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

import time
from unittest.mock import MagicMock

import pytest

from fluctara.devices.catalog import DeviceType
from fluctara.devices.manager import DeviceManager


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
