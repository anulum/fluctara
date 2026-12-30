# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL inlet clock timeout
"""Check the clock timeout with a real publisher and an isolated native probe schedule."""

from __future__ import annotations

import time
from pathlib import Path
from queue import Queue
from uuid import uuid4

from fluctara.contracts.frames import EventFrame, SignalFrame, TimeOrigin, TimeRole
from fluctara.devices.neuro.lsl_adapter import LslAdapter
from fluctara.devices.neuro.lsl_markers import LslMarkersAdapter
from tests.device_driver_installation import check_installation


def test_late_clock_recovers_after_inlet_connection(tmp_path: Path) -> None:
    """Force native clock probes to finish after the inlet's two-second handshake."""
    # A hundred probes close their window about 2.6 s after the start, however many answers are
    # asked for. Nearly 90 arrive on a fast machine, so asking for 80 left none on a slow one.
    config = tmp_path / "lsl.cfg"
    config.write_text(
        "[ports]\nIPv6 = disable\n[multicast]\nResolveScope = machine\nListenAddress = 127.0.0.1\n"
        f"[lab]\nSessionID = clock-{uuid4().hex}\n[log]\nlevel = -1\n"
        "[tuning]\nTimeSameClockDetection = 0\nTimeProbeInterval = 0.05\n"
        "TimeProbeCount = 100\nTimeUpdateMinProbes = 6\nTimeUpdateInterval = 30\n",
        encoding="utf-8",
    )
    # liblsl reads its clock configuration once per process.
    check_installation(tmp_path, "unversioned", __file__, driver="pylsl", LSLAPICFG=str(config))


def _observe_clock_recovery(marker: bool) -> None:
    """Wait for periodic synchronisation and verify the next received sample."""
    import pylsl

    name = f"delay-{uuid4().hex}"
    kind = "Markers" if marker else "EEG"
    info = pylsl.StreamInfo(
        name, kind, 1, 0.0 if marker else 256.0, "string" if marker else "float32", name
    )
    outlet = pylsl.StreamOutlet(info)
    adapter = (
        LslMarkersAdapter(name=name, time_correction_interval_s=0.25)
        if marker
        else LslAdapter(name=name, stall_timeout=120, time_correction_interval_s=0.25)
    )
    events: Queue[EventFrame | SignalFrame] = Queue()
    try:
        adapter.connect()
        if isinstance(adapter, LslMarkersAdapter):
            early = adapter.build_marker_event(["cue"], pylsl.local_clock(), arrival_mono_ns=5_000)
            assert early.time.role is TimeRole.HOST_RECEIVE
            assert early.time.origin is TimeOrigin.HOST_OBSERVED
            assert early.time.ticks == 5_000
            assert any(q.code == "lsl_source_clock_unverified" for q in early.quality)
        else:
            assert adapter.last_time_correction_s is None
            assert adapter.last_clock_uncertainty_ns is None
        adapter.start_stream(events.put)
        assert outlet.wait_for_consumers(120)
        deadline = time.monotonic() + 120
        while True:
            outlet.push_sample(["cue"] if marker else [4.5])
            event = events.get(timeout=120)
            if isinstance(event, EventFrame):
                assert marker and event.fields["marker"].value == "cue"
            else:
                assert not marker and event.samples.values == [4.5]
            if event.time.role is TimeRole.EXPERIMENT_CORRECTED:
                break
            assert event.time.role is TimeRole.HOST_RECEIVE
            assert any(q.code == "lsl_source_clock_unverified" for q in event.quality)
            assert time.monotonic() < deadline
            time.sleep(0.1)
        assert event.time.origin is TimeOrigin.CORRECTED_ESTIMATE
        assert event.time.uncertainty_ns >= 1_000_000
        assert all(q.code != "lsl_source_clock_unverified" for q in event.quality)
        assert adapter.is_streaming
        assert adapter.lost_reason is None
    finally:
        adapter.disconnect()


if __name__ == "__main__":
    _observe_clock_recovery(marker=True)
    _observe_clock_recovery(marker=False)
