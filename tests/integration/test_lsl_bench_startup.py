# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL recording startup
"""Check when a bench recording may publish samples on the local LSL network."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from types import CodeType
from uuid import uuid4

import pylsl
import pytest

from fluctara.contracts.device_bench import CaptureAuthority, DeviceSessionCapture, EvidenceTier
from fluctara.devices.bench.evidence import unit_serial_digest
from fluctara.devices.bench.replay import replay_lsl_capture
from fluctara.devices.bench.session import record_lsl_session
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.errors import LocalHardwareRuntimeRequiredError
from fluctara.devices.frames import signal_frame_channels
from fluctara.devices.neuro.lsl_adapter import LslAdapter
from fluctara.devices.neuro.lsl_markers import LslMarkersAdapter
from tests.device_driver_installation import check_installation
from tests.unit._device_events import at_entry


def _record(
    name: str, *, serial_digest: str = unit_serial_digest("bench-1"), timeout: float = 120.0
) -> DeviceSessionCapture:
    """Use the public recorder with a named, two-channel synthetic source."""
    return record_lsl_session(
        DeviceType.LSL_STREAM,
        synthetic=True,
        tier=EvidenceTier.SIGNAL_PATH,
        capture_id="bench.discovery",
        duration_s=2.0,
        unit_serial_sha256=serial_digest,
        firmware_version="1",
        site_id="bench.unit",
        stream_name=name,
        resolve_timeout_s=timeout,
    )


@pytest.mark.parametrize(
    ("production", "local"), [("true", "true"), ("false", "false"), ("false", "true")]
)
def test_refusal_opens_no_publisher_or_resolver(
    tmp_path: Path, production: str, local: str
) -> None:
    """A disabled transport or invalid request must not start advertising a signal."""
    config = tmp_path / "lsl.cfg"
    config.write_text(
        "[ports]\nIPv6 = disable\n[multicast]\nResolveScope = machine\nListenAddress = 127.0.0.1\n"
        f"[lab]\nSessionID = startup-{uuid4().hex}\n[log]\nlevel = -1\n",
        encoding="utf-8",
    )
    check_installation(
        tmp_path,
        "unversioned",
        __file__,
        driver="pylsl",
        LSLAPICFG=str(config),
        FLUCTARA_PRODUCTION=production,
        FLUCTARA_LOCAL_HARDWARE_ENABLED=local,
    )


def test_synthetic_capture_uses_its_own_outlet() -> None:
    """An unrelated publisher can have the same type, name and source identifier."""
    name = f"bench-{uuid4().hex}"
    other = pylsl.StreamOutlet(pylsl.StreamInfo(name, "EEG", 1, 125.0, "float32", f"{name}-src"))
    senders: set[threading.Thread] = set()

    def observe(_code: CodeType) -> None:
        senders.add(threading.current_thread())

    with at_entry(observe, pylsl.StreamOutlet.push_chunk.__code__, include_workers=True):
        capture = _record(name)
    assert senders == {threading.current_thread()}
    assert not other.have_consumers()
    assert capture.authority is CaptureAuthority.SYNTHETIC_FIXTURE
    assert capture.lsl_stream is not None
    assert capture.lsl_stream.name == name
    assert capture.lsl_stream.source_id == other.get_info().source_id()
    assert capture.lsl_stream.rate_numerator_hz == 256
    replay = replay_lsl_capture(capture, DEVICE_CATALOG[DeviceType.LSL_STREAM])
    assert replay.matches
    assert replay.frames
    assert replay.frames[0].source.manufacturer == "FluctaraBenchSynthetic"
    first: list[float] = []
    for frame in replay.frames:
        left, right = signal_frame_channels(frame)
        assert right == [-sample for sample in left]
        first.extend(left)
    assert len(first) >= 8
    assert first == pytest.approx(list(range(len(first))))


def _check_refusal() -> None:
    """Observe native method entries in a fresh process, including any producer thread."""
    calls: list[CodeType] = []
    name = f"refused-{uuid4().hex}"
    with at_entry(
        calls.append,
        pylsl.StreamOutlet.__init__.__code__,
        pylsl.ContinuousResolver.__init__.__code__,
        include_workers=True,
    ):
        hosted = os.environ["FLUCTARA_PRODUCTION"] == "true"
        local = os.environ["FLUCTARA_LOCAL_HARDWARE_ENABLED"] == "true"
        if local and not hosted:
            with pytest.raises(ValueError, match="unit_serial_sha256"):
                _record(name, serial_digest="invalid")
            with pytest.raises(ValueError, match="resolve_timeout"):
                _record(name, timeout=0.0)
        else:
            with pytest.raises(LocalHardwareRuntimeRequiredError):
                _record(name)
            for inlet in (LslAdapter(name=name), LslMarkersAdapter(name=name)):
                with pytest.raises(LocalHardwareRuntimeRequiredError):
                    inlet.connect()
                assert not inlet.is_connected
    assert calls == []


if __name__ == "__main__":
    _check_refusal()
