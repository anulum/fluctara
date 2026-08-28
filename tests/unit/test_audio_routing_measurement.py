# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multichannel Routing Measurement Tests
"""Deterministic stimulus, transfer-matrix and receipt verdict tests."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TypedDict

import numpy as np
import pytest

from fluctara.audio.routing_measurement import (
    AudioRoutingMeasurementError,
    ProbeSignal,
    analyse_routing_capture,
    array_sha256,
    build_probe_signal,
    build_routing_receipt,
)
from fluctara.contracts.audio_routing import (
    AudioEndpointInventory,
    AudioRoutingInventory,
    AudioRoutingPlan,
    CheckState,
    RouteExpectation,
    RoutingThresholds,
)

NOW = datetime(2026, 8, 28, 0, 0, tzinfo=UTC)


class PlanChanges(TypedDict, total=False):
    mode: str
    thresholds: RoutingThresholds


class CaptureChanges(TypedDict, total=False):
    shifts: tuple[int, ...]
    gains: tuple[float, ...]
    extra_channels: tuple[tuple[int, int, float], ...]


def _plan(count: int = 2, **updates: object) -> AudioRoutingPlan:
    routes = tuple(
        RouteExpectation(
            output_channel=index,
            capture_channel=index,
            physical_output_id=f"speaker-{index}",
            physical_capture_id=f"loopback-{index}",
        )
        for index in range(count)
    )
    payload: dict[str, object] = {
        "schema_version": "fluctara.audio-routing-plan.v1",
        "plan_id": "measurement",
        "setup_id": "fixture",
        "playback_node": "output",
        "capture_node": "input",
        "sample_rate": 48_000,
        "playback_channels": count,
        "capture_channels": count,
        "routes": routes,
        "mode": "exclusive",
        "measurement_authority": "digital_loopback",
        "probe_level_dbfs": -36.0,
        "probe_frames": 2_048,
        "gap_frames": 8_192,
        "pre_roll_frames": 1_024,
        "tail_frames": 1_024,
        "launch_uncertainty_frames": 512,
        "thresholds": RoutingThresholds(
            maximum_round_trip_latency_ms=100.0,
            maximum_channel_skew_ms=1.0,
            maximum_gain_spread_db=1.0,
            minimum_route_gain_db=-40.0,
            minimum_route_snr_db=40.0,
            minimum_crosstalk_rejection_db=50.0,
            minimum_headroom_db=20.0,
        ),
        "fallback": "stop_and_report",
    }
    payload.update(updates)
    return AudioRoutingPlan.model_validate(payload)


def _endpoint(name: str, channels: int, serial: int) -> AudioEndpointInventory:
    return AudioEndpointInventory(
        node_id=serial,
        object_serial=serial,
        node_name=name,
        description="fixture",
        device_identity="fixture-device",
        driver="fixture-driver",
        sample_rate=48_000,
        channels=channels,
        channel_positions=tuple(f"aux{index}" for index in range(channels)),
        resolution_bits=32,
    )


def _inventory(count: int = 2, *, streams: int = 0, serial_delta: int = 0) -> AudioRoutingInventory:
    return AudioRoutingInventory(
        observed_at=NOW,
        playback=_endpoint("output", count, 10 + serial_delta),
        capture=_endpoint("input", count, 20 + serial_delta),
        concurrent_playback_streams=streams,
    )


def _captured(
    plan: AudioRoutingPlan,
    probe: ProbeSignal,
    *,
    launch_offset: int = 3_000,
    shifts: tuple[int, ...] | None = None,
    gains: tuple[float, ...] | None = None,
    extra_channels: tuple[tuple[int, int, float], ...] = (),
) -> np.ndarray:
    shifts = shifts or (0,) * len(plan.routes)
    gains = gains or (0.5,) * len(plan.routes)
    length = launch_offset + probe.samples.shape[0] + max(shifts, default=0) + 1_024
    capture = np.zeros((length, plan.capture_channels), dtype=np.float64)
    for ordinal, (route, slot) in enumerate(zip(plan.routes, probe.slots, strict=True)):
        start = launch_offset + slot.start_frame + shifts[ordinal]
        capture[start : start + plan.probe_frames, route.capture_channel] += (
            slot.samples * gains[ordinal]
        )
    for output_ordinal, capture_channel, gain in extra_channels:
        slot = probe.slots[output_ordinal]
        start = launch_offset + slot.start_frame + shifts[output_ordinal]
        capture[start : start + plan.probe_frames, capture_channel] += slot.samples * gain
    return capture


@pytest.mark.parametrize("count", [2, 4, 8])
def test_probe_signal_has_one_bounded_non_overlapping_slot_per_route(count: int) -> None:
    plan = _plan(count)
    probe = build_probe_signal(plan)
    assert probe.samples.shape[1] == count
    assert len(probe.slots) == count
    assert np.max(np.abs(probe.samples)) == pytest.approx(10 ** (-36 / 20))
    for route, slot in zip(plan.routes, probe.slots, strict=True):
        assert slot.output_channel == route.output_channel
        assert np.count_nonzero(probe.samples[:, route.output_channel]) >= plan.probe_frames - 1


def test_analysis_identifies_routes_gain_latency_headroom_and_clean_residual() -> None:
    plan = _plan()
    probe = build_probe_signal(plan)
    capture = _captured(plan, probe, shifts=(0, 10), gains=(0.5, 0.5))
    routes = analyse_routing_capture(plan, probe, capture, launch_offset_frames=3_000)
    assert [route.detected_capture_channel for route in routes] == [0, 1]
    assert [route.round_trip_latency_frames for route in routes] == [0, 10]
    assert routes[0].gain_db == pytest.approx(-6.020599913, abs=1.0e-8)
    assert routes[0].headroom_db > 40.0
    assert routes[0].snr_db > 200.0
    assert routes[0].crosstalk_rejection_db > 100.0
    assert len(routes[0].capture_gain_db) == plan.capture_channels
    assert routes[0].capture_gain_db[0] == pytest.approx(routes[0].gain_db)
    assert not routes[0].dropped
    assert not routes[0].swapped
    assert not routes[0].clipped


def test_analysis_exposes_swapped_dropped_clipped_and_crosstalk_routes() -> None:
    plan = _plan()
    probe = build_probe_signal(plan)
    swapped = np.zeros((3_000 + probe.samples.shape[0] + 1_024, 2), dtype=np.float64)
    for slot, target in zip(probe.slots, (1, 0), strict=True):
        start = 3_000 + slot.start_frame
        swapped[start : start + plan.probe_frames, target] = slot.samples * 100.0
    routes = analyse_routing_capture(plan, probe, swapped, launch_offset_frames=3_000)
    assert all(route.swapped and route.clipped for route in routes)

    dropped = np.zeros_like(swapped)
    dropped_routes = analyse_routing_capture(plan, probe, dropped, launch_offset_frames=3_000)
    assert all(route.dropped for route in dropped_routes)
    assert dropped_routes[1].swapped
    assert dropped_routes[0].snr_db == -320.0

    crosstalk = _captured(plan, probe, extra_channels=((0, 1, 0.49),))
    crosstalk_routes = analyse_routing_capture(plan, probe, crosstalk, launch_offset_frames=3_000)
    assert crosstalk_routes[0].crosstalk_rejection_db < 1.0

    interference = _captured(plan, probe) + 0.25
    interfered_routes = analyse_routing_capture(
        plan,
        probe,
        interference,
        launch_offset_frames=3_000,
    )
    assert all(route.gain_db > plan.thresholds.minimum_route_gain_db for route in interfered_routes)
    assert all(route.dropped for route in interfered_routes)


def test_array_hash_is_stable_and_rejects_unsafe_shapes() -> None:
    samples = np.arange(12, dtype=np.float64).reshape(6, 2)
    assert array_sha256(samples.copy()) == array_sha256(samples)
    assert len(array_sha256(samples)) == 64
    for invalid in (np.zeros((1, 1, 1)), np.array([np.nan])):
        with pytest.raises(AudioRoutingMeasurementError, match="finite one- or two-dimensional"):
            array_sha256(invalid)


@pytest.mark.parametrize(
    ("probe", "capture", "offset", "message"),
    [
        (
            ProbeSignal(np.zeros((4_096, 1)), ()),
            np.zeros((4_096, 2)),
            0,
            "probe channel count",
        ),
        (
            ProbeSignal(np.zeros((4_096, 2)), ()),
            np.zeros((4_096, 2)),
            0,
            "slot count",
        ),
        (
            None,
            np.zeros((4_096, 1)),
            0,
            "capture channel count",
        ),
        (None, np.zeros((8, 2)), 0, "too short"),
        (None, np.full((4_096, 2), np.nan), 0, "too short"),
        (None, np.zeros((4_096, 2)), -1, "cannot be negative"),
    ],
)
def test_analysis_rejects_mismatched_or_non_finite_arrays(
    probe: ProbeSignal | None,
    capture: np.ndarray,
    offset: int,
    message: str,
) -> None:
    plan = _plan()
    valid_probe = build_probe_signal(plan)
    with pytest.raises(AudioRoutingMeasurementError, match=message):
        analyse_routing_capture(
            plan,
            probe or valid_probe,
            capture,
            launch_offset_frames=offset,
        )


def test_short_search_window_yields_explicit_dropped_routes() -> None:
    plan = _plan(launch_uncertainty_frames=48_000, gap_frames=55_000)
    probe = build_probe_signal(plan)
    capture = np.zeros((plan.probe_frames, 2), dtype=np.float64)
    routes = analyse_routing_capture(plan, probe, capture, launch_offset_frames=48_000)
    assert all(route.dropped for route in routes)
    assert all(route.round_trip_latency_frames == 0 for route in routes)


def test_receipt_passes_exact_routes_and_binds_array_and_inventory_digests() -> None:
    plan = _plan()
    probe = build_probe_signal(plan)
    capture = _captured(plan, probe, shifts=(5, 10))
    receipt = build_routing_receipt(
        plan,
        _inventory(),
        _inventory(),
        probe,
        capture,
        launch_offset_frames=3_000,
        started_at=NOW,
        completed_at=NOW,
        toolchain_sha256="f" * 64,
        raw_capture_retained=False,
    )
    assert receipt.passed
    assert receipt.stimulus_sha256 == array_sha256(probe.samples)
    assert receipt.capture_sha256 == array_sha256(capture)
    assert all(check.state is CheckState.PASSED for check in receipt.checks)


@pytest.mark.parametrize(
    ("plan_updates", "capture_kwargs", "streams", "post_delta", "failed_check"),
    [
        ({"mode": "exclusive"}, {}, 1, 0, "stream-custody"),
        (
            {
                "thresholds": _plan().thresholds.model_copy(
                    update={"maximum_round_trip_latency_ms": 0.1}
                )
            },
            {"shifts": (100, 100)},
            0,
            0,
            "round-trip-latency",
        ),
        (
            {"thresholds": _plan().thresholds.model_copy(update={"maximum_channel_skew_ms": 0.1})},
            {"shifts": (0, 100)},
            0,
            0,
            "channel-skew",
        ),
        (
            {"thresholds": _plan().thresholds.model_copy(update={"maximum_gain_spread_db": 0.1})},
            {"gains": (0.5, 0.1)},
            0,
            0,
            "gain-spread",
        ),
        ({}, {}, 0, 1, "device-continuity"),
    ],
)
def test_receipt_fails_prespecified_aggregate_bounds(
    plan_updates: PlanChanges,
    capture_kwargs: CaptureChanges,
    streams: int,
    post_delta: int,
    failed_check: str,
) -> None:
    plan = _plan(**plan_updates)
    probe = build_probe_signal(plan)
    capture = _captured(plan, probe, **capture_kwargs)
    receipt = build_routing_receipt(
        plan,
        _inventory(streams=streams),
        _inventory(serial_delta=post_delta),
        probe,
        capture,
        launch_offset_frames=3_000,
        started_at=NOW,
        completed_at=NOW,
        toolchain_sha256="f" * 64,
        raw_capture_retained=False,
    )
    assert not receipt.passed
    assert next(check for check in receipt.checks if check.name == failed_check).state is (
        CheckState.FAILED
    )


def test_shared_mode_records_concurrent_streams_without_false_exclusive_failure() -> None:
    plan = _plan(mode="shared")
    probe = build_probe_signal(plan)
    receipt = build_routing_receipt(
        plan,
        _inventory(streams=2),
        _inventory(streams=2),
        probe,
        _captured(plan, probe),
        launch_offset_frames=3_000,
        started_at=NOW,
        completed_at=NOW,
        toolchain_sha256="f" * 64,
        raw_capture_retained=False,
    )
    custody = next(check for check in receipt.checks if check.name == "stream-custody")
    assert custody.state is CheckState.PASSED
