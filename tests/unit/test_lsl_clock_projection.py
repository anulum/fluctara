# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL clock projection
"""Retain arrival times and data when an LSL clock cannot express a chunk's endpoints."""

from __future__ import annotations

import pytest

from fluctara.contracts.frames import SignalFrame, TimeOrigin, TimeRole
from fluctara.devices.bench.lsl_codec import (
    REPLAY_HOST_BASE_NS,
    decode_lsl_chunk_payload,
    encode_lsl_chunk_payload,
)
from fluctara.devices.bench.replay import decoded_content_digest
from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from fluctara.devices.neuro.lsl_frames import LslChunkClockState, build_lsl_chunk_frame
from fluctara.devices.neuro.lsl_xml import default_lsl_channels


def _frame(
    clock: LslChunkClockState | None,
    timestamps: list[float],
    *,
    arrival: int,
    samples: list[list[float]] | None = None,
) -> SignalFrame:
    """Build a two-sample packet with a known receive time and scale."""
    factory = SignalFrameFactory(
        stream_id="lsl:bounds",
        source_id="clock-bounds",
        source_kind="lsl.eeg",
        channels=[SignalChannel("lsl.channel.0", "eeg.potential", "uV")],
        sample_rate_hz=256.0,
        epoch_id="bounds",
        simulated=False,
    )
    return build_lsl_chunk_frame(
        factory,
        samples if samples is not None else [[1.0, -1.0]],
        default_lsl_channels("EEG", 1),
        timestamps,
        sequence=1,
        arrival_mono_ns=arrival,
        clock_state=clock,
    )


@pytest.mark.parametrize("bad_time", [1e11, 1e308, -1e308, float("nan"), float("inf")])
@pytest.mark.parametrize("index", [0, 1], ids=["first", "last"])
def test_invalid_endpoint_keeps_samples_and_arrival_when_replayed(
    index: int, bad_time: float
) -> None:
    """Do not claim clock correction for only half a chunk or encode invalid provenance."""
    start = 8_000_000_000
    clock = LslChunkClockState(0.25, 10.0, start + 50_000, 1_000_000)
    times = [9.75, 9.75 + 1 / 256]
    times[index] = bad_time
    live = _frame(clock, times, arrival=start + 5_000_000)
    payload = encode_lsl_chunk_payload([[1.0, -1.0]], times, clock, start_ns=start)
    saved = decode_lsl_chunk_payload(payload)
    replay = _frame(
        saved.replay_clock_state(),
        saved.timestamps,
        arrival=REPLAY_HOST_BASE_NS + 5_000_000,
        samples=saved.raw_channel_major,
    )
    assert saved.raw_channel_major == [[1.0, -1.0]]
    assert live.time.ticks == start + 5_000_000
    assert replay.time.ticks == REPLAY_HOST_BASE_NS + 5_000_000
    assert decoded_content_digest(live) == decoded_content_digest(replay)
    for frame in (live, replay):
        assert frame.time.role is TimeRole.HOST_RECEIVE
        assert frame.time.origin is TimeOrigin.HOST_OBSERVED
        assert frame.samples.values == [1.0, -1.0]
        assert frame.source_timestamp_ns is None
        assert frame.clock_drift_ns is None
        assert "source_timestamp_first_ns" not in frame.model_dump()
        assert [q.code for q in frame.quality].count("lsl_source_clock_unverified") == 1


def test_corrected_time_fits_the_last_unsigned_tick() -> None:
    """A valid projection may reach the inclusive maximum even when a nanosecond more fails."""
    limit = 2**64 - 1
    times = [1.0, 1.25]
    valid = _frame(LslChunkClockState(-1.0, 0.0, limit - 250_000_000, 1), times, arrival=17)
    assert valid.time.role is TimeRole.EXPERIMENT_CORRECTED
    assert valid.time.ticks == limit
    assert valid.source_timestamp_ns == limit
    assert valid.model_dump()["source_timestamp_first_ns"] == limit - 250_000_000
    later = _frame(LslChunkClockState(-1.0, 0.0, limit - 249_999_999, 1), times, arrival=17)
    assert later.time.role is TimeRole.HOST_RECEIVE
    assert later.time.ticks == 17


def test_extreme_clock_correction_has_no_source_authority() -> None:
    """The sum can overflow even though both the timestamp and the offset are finite."""
    frame = _frame(LslChunkClockState(1e308, 0.0, 1_000, 7), [1e308, 1e308], arrival=45)
    assert frame.time.role is TimeRole.HOST_RECEIVE
    assert frame.time.ticks == 45
    assert any(q.code == "lsl_source_clock_unverified" for q in frame.quality)


@pytest.mark.parametrize("uncertainty", [-1, 2**64])
def test_unrepresentable_uncertainty_uses_the_host_clock(uncertainty: int) -> None:
    """Neither a negative interval nor a value above the wire limit may establish sync."""
    frame = _frame(LslChunkClockState(0.0, 1.0, 1_000, uncertainty), [1.0, 2.0], arrival=50)
    assert frame.time.role is TimeRole.HOST_RECEIVE
    assert frame.time.ticks == 50
    assert "lsl_time_correction_s" not in frame.model_dump()
