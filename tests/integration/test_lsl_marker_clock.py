# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL marker clock timeout
"""Check the clock timeout with a real publisher and an isolated native probe schedule."""

from __future__ import annotations

import time
from pathlib import Path
from queue import Queue
from uuid import uuid4

from fluctara.contracts.frames import EventFrame, TimeOrigin, TimeRole
from fluctara.devices.neuro.lsl_markers import LslMarkersAdapter
from tests.device_driver_installation import check_installation


def test_late_clock_recovers_after_marker_connection(tmp_path: Path) -> None:
    """Force native clock probes to finish after the inlet's two-second handshake."""
    config = tmp_path / "lsl.cfg"
    config.write_text(
        "[ports]\nIPv6 = disable\n[multicast]\nResolveScope = machine\nListenAddress = 127.0.0.1\n"
        f"[lab]\nSessionID = clock-{uuid4().hex}\n[log]\nlevel = -1\n"
        "[tuning]\nTimeSameClockDetection = 0\nTimeProbeInterval = 0.05\n"
        "TimeProbeCount = 100\nTimeUpdateMinProbes = 80\nTimeUpdateInterval = 30\n",
        encoding="utf-8",
    )
    # liblsl reads its clock configuration once per process.
    check_installation(
        tmp_path, "unversioned", __file__, driver="pylsl", timeout=120, LSLAPICFG=str(config)
    )


def _observe_clock_recovery() -> None:
    """Wait for periodic synchronisation and verify the next received marker."""
    import pylsl

    name = f"delay-{uuid4().hex}"
    info = pylsl.StreamInfo(name, "Markers", 1, 0.0, "string", name)
    outlet = pylsl.StreamOutlet(info)
    adapter = LslMarkersAdapter(name=name, time_correction_interval_s=0.25)
    events: Queue[EventFrame] = Queue()
    try:
        adapter.connect()
        early = adapter.build_marker_event(["cue"], pylsl.local_clock(), arrival_mono_ns=5_000)
        assert early.time.role is TimeRole.HOST_RECEIVE
        assert early.time.origin is TimeOrigin.HOST_OBSERVED
        assert early.time.ticks == 5_000
        assert any(q.code == "lsl_source_clock_unverified" for q in early.quality)
        adapter.start_stream(events.put)
        assert outlet.wait_for_consumers(120)
        deadline = time.monotonic() + 120
        while True:
            outlet.push_sample(["cue"])
            event = events.get(timeout=120)
            assert event.fields["marker"].value == "cue"
            if event.time.role is TimeRole.EXPERIMENT_CORRECTED:
                break
            assert event.time.role is TimeRole.HOST_RECEIVE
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
    _observe_clock_recovery()
