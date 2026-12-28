# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session device activation and release
"""Exercise actual synthetic producers and a local LSL inlet without claiming their data."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from uuid import uuid4

import pytest

from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.errors import DeviceNotIntegratedError
from fluctara.devices.orchestrator import DeviceOrchestrator
from fluctara.evs.scorer import EVSScorer
from fluctara.sessions.models import StartSessionRequest
from fluctara.sessions.orchestrator import SessionOrchestrator
from tests.device_python import run_device_python
from tests.unit._session_signals import advance, run


@pytest.mark.parametrize("device", [DeviceType.SYNTHETIC_EEG, DeviceType.SYNTHETIC_HR])
@pytest.mark.parametrize("end", ["complete", "abort", "withdraw"])
def test_session_owns_the_device_until_it_ends(device: DeviceType, end: str) -> None:
    """Exercise all exits and keep the connected device separate from the scored signal."""
    devices = DeviceOrchestrator()
    session = SessionOrchestrator()
    session.configure(device_manager=devices, evs=EVSScorer(window_seconds=1.0))
    try:
        if end == "complete":
            result = run(session, device_type=device.value)
            assert result["device_integration"] == "simulated_unqualified"
            assert result["signal_source"] == "client_supplied"
            assert result["aborted"] is False
        else:
            started = session.start(
                StartSessionRequest(device_type=device.value, baseline_duration_s=900)
            )
            [active] = devices.status()["connections"].values()
            assert active["device_type"] == device.value
            assert active["simulated"] is True
            event = advance(session, {}, "baseline")
            for report in (started, session.status(), event):
                assert report["device_integration"] == "simulated_unqualified"
                assert report["signal_source"] == "client_supplied"
            if end == "abort":
                result = session.abort()
                assert result["signal_source"] == "client_supplied"
                assert result["device_integration"] == "simulated_unqualified"
                assert result["aborted"] is True
            else:
                session.end_without_record()
                assert session.telemetry() == []
        assert not devices.status()["connections"]
        assert session.status()["device_integration"] is None
    finally:
        session.end_without_record()


def test_a_device_the_server_cannot_connect_leaves_no_session() -> None:
    """A refused connection leaves no partial session and a fresh start works."""
    devices = DeviceOrchestrator()
    session = SessionOrchestrator()
    session.configure(device_manager=devices)
    with pytest.raises(DeviceNotIntegratedError, match="cannot be connected by this server"):
        session.start(StartSessionRequest(device_type="oura_ring"))
    status = session.status()
    assert status["state"] == "idle"
    assert status["session_id"] is None
    assert status["signal_source"] is None
    assert status["device_integration"] is None
    assert status["elapsed_s"] == 0.0
    assert session.abort() == {"state": "idle"}
    try:
        started = session.start(StartSessionRequest(device_type="synthetic_eeg"))
        assert started["signal_source"] == "client_supplied"
        assert started["device_integration"] == "simulated_unqualified"
        assert session.abort()["aborted"] is True
        assert not devices.status()["connections"]
    finally:
        session.end_without_record()


def test_a_connected_adapter_is_named_apart_from_the_signal(tmp_path: Path) -> None:
    """A local LSL stream exercises the same catalogue tier as an unqualified headset."""
    config = tmp_path / "lsl.cfg"
    config.write_text(
        "[ports]\nIPv6 = disable\n[multicast]\nResolveScope = machine\nListenAddress = 127.0.0.1\n"
        f"[lab]\nSessionID = session-{uuid4().hex}\n[log]\nlevel = -1\n",
        encoding="utf-8",
    )
    run_device_python(
        __file__,
        pythonpath=os.pathsep.join(sys.path),
        LSLAPICFG=str(config),
    )


def _check_local_stream() -> None:
    """Open the inlet in the child after liblsl has its private discovery scope."""
    import pylsl

    source = f"session-{uuid4().hex}"
    info = pylsl.StreamInfo(source, "EEG", 1, 256.0, "float32", source)
    outlet = pylsl.StreamOutlet(info)
    devices = DeviceOrchestrator()
    session = SessionOrchestrator()
    session.configure(device_manager=devices)
    try:
        started = session.start(
            StartSessionRequest(device_type="lsl_stream", baseline_duration_s=900)
        )
        assert outlet.wait_for_consumers(120)
        for i in range(12):
            outlet.push_sample([float(i)])
        deadline = time.monotonic() + 120
        while devices.latest_data() is None:
            if time.monotonic() > deadline:
                raise AssertionError("The opened session never received the LSL samples")
            time.sleep(0.01)
        [connection] = devices.status()["connections"].values()
        assert connection["device_type"] == "lsl_stream"
        assert connection["samples_received"] > 0
        assert not session.telemetry()
        event = advance(session, {}, "baseline")
        integration = DEVICE_CATALOG[DeviceType.MUSE_2].integration.value
        assert integration == "adapter_implemented_unqualified"
        for response in (started, session.status(), event, session.abort()):
            assert response["signal_source"] == "client_supplied"
            assert response["device_integration"] == integration
        assert not devices.status()["connections"]
    finally:
        session.end_without_record()


if __name__ == "__main__":
    _check_local_stream()
