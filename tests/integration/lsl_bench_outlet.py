# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — External LSL bench source
"""Publish known samples for the bench recorder on a separate local outlet."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

from fluctara.contracts.device_bench import DeviceSessionCapture, EvidenceTier
from fluctara.devices.bench.evidence import unit_serial_digest
from fluctara.devices.bench.session import record_lsl_session
from fluctara.devices.catalog import DeviceType

if TYPE_CHECKING:
    import pylsl


def record_from_outlet(
    info: pylsl.StreamInfo,
    chunk: list[list[float]],
    *,
    case: str,
    duration_s: float = 4.0,
    once: bool = False,
) -> DeviceSessionCapture:
    """Record an external stream that either sends continuously or falls silent after one chunk."""
    import pylsl

    outlet = pylsl.StreamOutlet(info)
    stop = threading.Event()

    def publish() -> None:
        """Avoid losing the first chunk while the recorder is still connecting."""
        if not outlet.wait_for_consumers(120):
            return
        while not stop.is_set():
            outlet.push_chunk(chunk)
            if once:
                return
            stop.wait(0.02)  # Sample cadence of the external source.

    feeder = threading.Thread(target=publish, daemon=True)
    feeder.start()
    try:
        return record_lsl_session(
            DeviceType.LSL_STREAM,
            synthetic=False,
            tier=EvidenceTier.SIGNAL_PATH,
            capture_id=f"integ.lsl.{case}.0001",
            duration_s=duration_s,
            unit_serial_sha256=unit_serial_digest(f"LSL-{case.upper()}-001"),
            firmware_version="v1.0.0",
            site_id=f"bench.{case}",
            stream_type="EEG",
            stream_name=info.name(),
            resolve_timeout_s=0.4,
        )
    finally:
        stop.set()
        feeder.join(timeout=120)
        assert not feeder.is_alive()
