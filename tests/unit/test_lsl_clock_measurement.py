# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL clock measurement and recording
"""Preserve the measured offset, including clock steps and the limits of a saved packet."""

from __future__ import annotations

import pytest

from fluctara.contracts.frames import TimeOrigin, TimeRole
from fluctara.devices.bench.lsl_codec import (
    REPLAY_HOST_BASE_NS,
    decode_lsl_chunk_payload,
    encode_lsl_chunk_payload,
)
from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from fluctara.devices.neuro.lsl_clock import MIN_CLOCK_UNCERTAINTY_NS, LslInletClock
from fluctara.devices.neuro.lsl_frames import build_lsl_chunk_frame
from fluctara.devices.neuro.lsl_xml import default_lsl_channels


def test_recorded_shift_and_clock_step_correct_back_to_the_host() -> None:
    """Correct a remote clock 12.5 seconds ahead and retain a four-millisecond step."""
    clock = LslInletClock()
    assert clock.snapshot is None
    start = 6_000_000_000
    clock.observe(-12.5, 100.0, before_ns=start - 8, after_ns=start + 9)
    first = clock.snapshot
    assert first is not None
    assert first.anchor_mono_ns == start
    assert first.corrected_ns(112.5) == start
    assert first.uncertainty_ns == MIN_CLOCK_UNCERTAINTY_NS + 8

    second = start + 1_000_000_000
    clock.observe(-12.504, 101.0, before_ns=second - 12, after_ns=second + 12)
    updated = clock.snapshot
    assert updated is not None
    assert updated.offset_s == -12.504
    assert updated.uncertainty_ns == MIN_CLOCK_UNCERTAINTY_NS + 4_000_000 + 12
    assert first.offset_s == -12.5
    assert first.corrected_ns(112.5) == start
    samples = [[1.5] * 4, [-2.5] * 4]
    stamps = [113.504 + i / 200 for i in range(4)]
    payload = encode_lsl_chunk_payload(samples, stamps, updated, start_ns=start)
    packet = decode_lsl_chunk_payload(payload)
    factory = SignalFrameFactory(
        stream_id="lsl:shift",
        source_id="shift",
        source_kind="lsl.eeg",
        channels=[
            SignalChannel("lsl.channel.0", "eeg.potential", "uV"),
            SignalChannel("lsl.channel.1", "eeg.potential", "uV"),
        ],
        sample_rate_hz=200.0,
        epoch_id="replay",
        simulated=False,
    )
    expected = REPLAY_HOST_BASE_NS + 1_015_000_000
    frame = build_lsl_chunk_frame(
        factory,
        packet.raw_channel_major,
        default_lsl_channels("EEG", 2),
        packet.timestamps,
        sequence=1,
        arrival_mono_ns=expected + 250,
        clock_state=packet.replay_clock_state(),
    )
    assert frame.time.role is TimeRole.EXPERIMENT_CORRECTED
    assert frame.time.origin is TimeOrigin.CORRECTED_ESTIMATE
    assert frame.time.uncertainty_ns == updated.uncertainty_ns
    assert frame.time.ticks == expected
    assert frame.source_timestamp_ns == expected
    assert frame.model_dump()["source_timestamp_first_ns"] == expected - 15_000_000
    assert frame.clock_drift_ns == -250


@pytest.mark.parametrize("value", [True, None, "1.2", float("nan"), float("inf"), 10**400])
def test_invalid_reading_does_not_replace_a_valid_clock(value: object) -> None:
    """Missing, non-numeric and non-finite readings cannot establish a correction."""
    clock = LslInletClock()
    clock.observe(value, 100.0, before_ns=1, after_ns=10)
    assert clock.snapshot is None
    clock.observe(0.25, 100.0, before_ns=15, after_ns=19)
    valid = clock.snapshot
    assert valid is not None
    clock.observe(0.1, value, before_ns=20, after_ns=30)
    assert clock.snapshot is valid
    clock.observe(value, 102.0, before_ns=41, after_ns=45)
    assert clock.snapshot is valid
    clock.observe(0.2, 102.0, before_ns=51, after_ns=50)
    assert clock.snapshot is valid


@pytest.mark.parametrize("jump", [1e10, -1e10, 1e308])
def test_unrecordable_step_requires_a_fresh_anchor(jump: float) -> None:
    """Drop the old estimate if its change cannot fit a signed packet field."""
    clock = LslInletClock()
    clock.observe(0.0, 10.0, before_ns=100, after_ns=100)
    assert clock.snapshot is not None
    clock.observe(jump, 11.0, before_ns=110, after_ns=110)
    assert clock.snapshot is None
    saved = encode_lsl_chunk_payload([[2.0]], [11.0], clock.snapshot, start_ns=100)
    assert not decode_lsl_chunk_payload(saved).has_clock_sync
    clock.observe(0.5, 12.0, before_ns=120, after_ns=120)
    assert clock.snapshot is not None
    assert clock.snapshot.uncertainty_ns == MIN_CLOCK_UNCERTAINTY_NS
    assert clock.snapshot.corrected_ns(11.5) == 120


def test_largest_encodable_uncertainty_survives_the_packet() -> None:
    """Keep all 63 positive bits of the recording format exactly."""
    limit = 2**63 - 1
    half_width = limit - MIN_CLOCK_UNCERTAINTY_NS
    clock = LslInletClock()
    clock.observe(0.0, 0.0, before_ns=0, after_ns=half_width * 2)
    saved = encode_lsl_chunk_payload([[2.0]], [1.0], clock.snapshot, start_ns=0)
    assert decode_lsl_chunk_payload(saved).uncertainty_ns == limit
    clock.observe(0.0, 0.0, before_ns=0, after_ns=(half_width + 1) * 2)
    assert clock.snapshot is None
