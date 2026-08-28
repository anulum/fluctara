# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multichannel Audio Routing Contract Tests
"""Closed plan, endpoint, receipt, digest and downmix contract tests."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from fluctara.contracts.audio_routing import (
    AudioEndpointInventory,
    AudioRoutingEnvelope,
    AudioRoutingInventory,
    AudioRoutingPlan,
    AudioRoutingReceipt,
    CheckState,
    DownmixMode,
    DownmixPolicy,
    RouteExpectation,
    RouteObservation,
    RoutingCheck,
    RoutingThresholds,
    audio_routing_digest,
    canonical_audio_routing_json,
)

NOW = datetime(2026, 8, 28, 0, 0, tzinfo=UTC)
SCHEMA = Path("schemas/fluctara.audio-routing.v1.schema.json")


def _thresholds() -> RoutingThresholds:
    return RoutingThresholds(
        maximum_round_trip_latency_ms=100.0,
        maximum_channel_skew_ms=2.0,
        maximum_gain_spread_db=1.0,
        minimum_route_gain_db=-40.0,
        minimum_route_snr_db=40.0,
        minimum_crosstalk_rejection_db=50.0,
        minimum_headroom_db=12.0,
    )


def _routes(count: int = 2) -> tuple[RouteExpectation, ...]:
    return tuple(
        RouteExpectation(
            output_channel=index,
            capture_channel=index,
            physical_output_id=f"speaker-{index}",
            physical_capture_id=f"loopback-{index}",
        )
        for index in range(count)
    )


def _plan(**updates: object) -> AudioRoutingPlan:
    payload: dict[str, object] = {
        "schema_version": "fluctara.audio-routing-plan.v1",
        "plan_id": "gcs8-eight-route",
        "setup_id": "studio-main",
        "playback_node": "alsa_output.gcs8",
        "capture_node": "alsa_input.gcs8",
        "sample_rate": 48_000,
        "playback_channels": 14,
        "capture_channels": 20,
        "routes": _routes(),
        "mode": "exclusive",
        "measurement_authority": "digital_loopback",
        "probe_level_dbfs": -48.0,
        "probe_frames": 4_096,
        "gap_frames": 8_192,
        "pre_roll_frames": 2_048,
        "tail_frames": 2_048,
        "launch_uncertainty_frames": 1_024,
        "thresholds": _thresholds(),
        "fallback": "stop_and_report",
        "master_source_sha256": "a" * 64,
    }
    payload.update(updates)
    return AudioRoutingPlan.model_validate(payload)


def _endpoint(name: str, channels: int) -> AudioEndpointInventory:
    return AudioEndpointInventory(
        node_id=78 if "output" in name else 82,
        object_serial=3_561 if "output" in name else 3_562,
        node_name=name,
        description="GCS-8 Multichannel",
        device_identity="BOSS GCS-8 USB",
        driver="snd_usb_audio",
        sample_rate=48_000,
        channels=channels,
        channel_positions=tuple(f"aux{index}" for index in range(channels)),
        resolution_bits=32,
    )


def _inventory() -> AudioRoutingInventory:
    return AudioRoutingInventory(
        observed_at=NOW,
        playback=_endpoint("alsa_output.gcs8", 14),
        capture=_endpoint("alsa_input.gcs8", 20),
        concurrent_playback_streams=0,
    )


def _route(index: int = 0, **updates: object) -> RouteObservation:
    payload: dict[str, object] = {
        "output_channel": index,
        "expected_capture_channel": index,
        "detected_capture_channel": index,
        "physical_output_id": f"speaker-{index}",
        "physical_capture_id": f"loopback-{index}",
        "round_trip_latency_frames": 240,
        "round_trip_latency_ms": 5.0,
        "gain_db": -3.0,
        "peak_dbfs": -48.0,
        "headroom_db": 48.0,
        "snr_db": 80.0,
        "crosstalk_rejection_db": 90.0,
        "capture_gain_db": (-3.0,) + (-93.0,) * 19,
        "dropped": False,
        "swapped": False,
        "clipped": False,
    }
    payload.update(updates)
    return RouteObservation.model_validate(payload)


def _receipt(**updates: object) -> AudioRoutingReceipt:
    checks = (
        RoutingCheck(
            name="route-snr", state=CheckState.PASSED, observed=80.0, limit=40.0, unit="db"
        ),
    )
    payload: dict[str, object] = {
        "schema_version": "fluctara.audio-routing-receipt.v1",
        "plan_id": "gcs8-eight-route",
        "plan_sha256": "a" * 64,
        "started_at": NOW,
        "completed_at": NOW,
        "inventory": _inventory(),
        "post_run_inventory_sha256": "b" * 64,
        "stimulus_sha256": "c" * 64,
        "capture_sha256": "d" * 64,
        "toolchain_sha256": "e" * 64,
        "launch_offset_frames": 2_400,
        "routes": (_route(), _route(1)),
        "checks": checks,
        "raw_capture_retained": False,
        "downmix_applied": False,
        "fallback_activated": False,
        "disconnected": False,
        "passed": True,
        "authority": (
            "measured routing only; not acoustic pressure, hearing safety, "
            "tolerability, or efficacy"
        ),
    }
    payload.update(updates)
    return AudioRoutingReceipt.model_validate(payload)


def test_plan_is_closed_canonical_and_digest_stable() -> None:
    plan = _plan()
    assert plan.routes[0].physical_output_id == "speaker-0"
    assert canonical_audio_routing_json(plan).startswith('{"capture_channels":20')
    assert audio_routing_digest(plan) == audio_routing_digest(plan.model_copy())
    assert len(audio_routing_digest(plan)) == 64
    with pytest.raises(ValidationError, match="Extra inputs"):
        AudioRoutingPlan.model_validate({**plan.model_dump(), "secret": "value"})


def test_plan_requires_time_isolation_between_route_search_windows() -> None:
    with pytest.raises(ValidationError, match="gap does not isolate"):
        _plan(gap_frames=256)


@pytest.mark.parametrize("count", [1, 3, 6])
def test_plan_requires_two_four_or_eight_routes(count: int) -> None:
    with pytest.raises(ValidationError, match="at least 2|exactly 2, 4, or 8"):
        _plan(routes=_routes(count))


@pytest.mark.parametrize(
    ("routes", "message"),
    [
        ((_routes()[0], _routes()[0]), "channel indices"),
        (
            (
                _routes()[0],
                _routes()[1].model_copy(update={"physical_output_id": "speaker-0"}),
            ),
            "physical route",
        ),
        (
            (
                _routes()[0],
                _routes()[1].model_copy(update={"output_channel": 14}),
            ),
            "exceeds",
        ),
    ],
)
def test_plan_rejects_ambiguous_or_out_of_range_routes(
    routes: tuple[RouteExpectation, ...],
    message: str,
) -> None:
    with pytest.raises(ValidationError, match=message):
        _plan(routes=routes)


def test_fallback_requires_exact_calibration_reference() -> None:
    with pytest.raises(ValidationError, match="requires a calibration"):
        _plan(fallback="explicit_stereo_route")
    assert (
        _plan(
            fallback="explicit_stereo_route", fallback_calibration_ref="calibration.stereo-1"
        ).fallback_calibration_ref
        == "calibration.stereo-1"
    )
    with pytest.raises(ValidationError, match="stop fallback"):
        _plan(fallback_calibration_ref="calibration.unused")


def test_downmix_policy_is_either_reject_or_a_bounded_exact_matrix() -> None:
    assert DownmixPolicy().matrix == ()
    explicit = DownmixPolicy(
        mode=DownmixMode.EXPLICIT_MATRIX,
        source_channels=4,
        output_channels=2,
        matrix=((0.5, 0.0, 0.5, 0.0), (0.0, 0.5, 0.0, 0.5)),
    )
    assert explicit.output_channels == 2
    for payload, message in (
        ({"source_channels": 2}, "cannot contain"),
        (
            {
                "mode": "explicit_matrix",
                "source_channels": 2,
                "output_channels": 0,
            },
            "positive channel",
        ),
        (
            {
                "mode": "explicit_matrix",
                "source_channels": 2,
                "output_channels": 2,
                "matrix": ((1.0, 0.0),),
            },
            "dimensions",
        ),
        (
            {
                "mode": "explicit_matrix",
                "source_channels": 2,
                "output_channels": 1,
                "matrix": ((0.8, 0.8),),
            },
            "digital gain",
        ),
        (
            {
                "mode": "explicit_matrix",
                "source_channels": 1,
                "output_channels": 1,
                "matrix": ((float("nan"),),),
            },
            "finite",
        ),
    ):
        with pytest.raises(ValidationError, match=message):
            DownmixPolicy.model_validate(payload)


def test_thresholds_and_probe_level_must_be_finite() -> None:
    with pytest.raises(ValidationError, match="finite|less than or equal"):
        RoutingThresholds.model_validate(
            {**_thresholds().model_dump(), "maximum_channel_skew_ms": float("nan")}
        )
    with pytest.raises(ValidationError, match="finite|less than or equal"):
        _plan(probe_level_dbfs=float("nan"))


def test_endpoint_positions_and_timestamps_are_exact() -> None:
    endpoint = _endpoint("alsa_output.gcs8", 14)
    with pytest.raises(ValidationError, match="positions"):
        AudioEndpointInventory.model_validate(
            {**endpoint.model_dump(), "channel_positions": ("aux0",) * 14}
        )
    inventory = _inventory()
    assert inventory.observed_at == NOW
    with pytest.raises(ValidationError, match="UTC offset"):
        AudioRoutingInventory.model_validate(
            {**inventory.model_dump(), "observed_at": datetime(2026, 8, 28)}
        )


def test_observations_and_checks_reject_non_finite_values() -> None:
    with pytest.raises(ValidationError, match="finite|less than or equal"):
        RouteObservation.model_validate({**_route().model_dump(), "snr_db": float("nan")})
    with pytest.raises(ValidationError, match="finite|less than or equal"):
        RoutingCheck(
            name="route-snr",
            state=CheckState.PASSED,
            observed=float("inf"),
            limit=1.0,
            unit="db",
        )
    with pytest.raises(ValidationError, match="less than or equal"):
        RouteObservation.model_validate(
            {**_route().model_dump(), "capture_gain_db": (float("inf"), -80.0)}
        )


def test_receipt_requires_a_complete_capture_transfer_matrix() -> None:
    with pytest.raises(ValidationError, match="matrix width"):
        _receipt(routes=(_route(capture_gain_db=(-3.0, -80.0)), _route(1)))


@pytest.mark.parametrize(
    "updates",
    [
        {
            "checks": (
                RoutingCheck(
                    name="route-snr",
                    state=CheckState.FAILED,
                    observed=0,
                    limit=40,
                    unit="db",
                ),
            )
        },
        {"routes": (_route(dropped=True), _route(1))},
        {"routes": (_route(swapped=True), _route(1))},
        {"routes": (_route(clipped=True), _route(1))},
        {"downmix_applied": True},
        {"fallback_activated": True},
        {"disconnected": True},
    ],
)
def test_receipt_cannot_claim_pass_with_failed_observations(updates: dict[str, object]) -> None:
    with pytest.raises(ValidationError, match="verdict"):
        _receipt(**updates)


def test_failed_receipt_and_aware_times_are_validated() -> None:
    failed_check = RoutingCheck(
        name="route-snr",
        state=CheckState.FAILED,
        observed=0.0,
        limit=40.0,
        unit="db",
    )
    assert not _receipt(checks=(failed_check,), passed=False).passed
    with pytest.raises(ValidationError, match="UTC offset"):
        _receipt(started_at=datetime(2026, 8, 28))


def test_envelope_binds_the_exact_receipt_digest() -> None:
    receipt = _receipt()
    envelope = AudioRoutingEnvelope(
        schema_version="fluctara.audio-routing-envelope.v1",
        receipt=receipt,
        receipt_sha256=audio_routing_digest(receipt),
    )
    assert envelope.receipt_sha256 == audio_routing_digest(receipt)
    with pytest.raises(ValidationError, match="digest"):
        AudioRoutingEnvelope(
            schema_version="fluctara.audio-routing-envelope.v1",
            receipt=receipt,
            receipt_sha256="0" * 64,
        )


def test_draft_2020_12_schema_accepts_exact_plan_and_envelope() -> None:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    plan = _plan()
    receipt = _receipt()
    envelope = AudioRoutingEnvelope(
        schema_version="fluctara.audio-routing-envelope.v1",
        receipt=receipt,
        receipt_sha256=audio_routing_digest(receipt),
    )
    validator.validate(plan.model_dump(mode="json"))
    validator.validate(envelope.model_dump(mode="json"))
    assert schema["$id"].endswith("fluctara.audio-routing.v1.schema.json")
