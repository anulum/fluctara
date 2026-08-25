# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Active-Sensing Admission Tests
"""Fail-closed public-runtime tests for active-sensing admission."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from fluctara.active_sensing import (
    ActiveSensingObservationError,
    admit_active_sensing,
    verify_active_sensing_observation,
)
from fluctara.contracts.active_sensing import (
    ActiveSensingAdmissionResult,
    ActiveSensingObservation,
    ActiveSensingPlan,
)
from fluctara.contracts.actuation import InterventionIR, canonical_contract_json
from fluctara.contracts.capability import CapabilityDescriptor
from fluctara.contracts.delivery import DeliveryReceipt
from fluctara.contracts.frames import FrameEnvelope, parse_frame
from fluctara.contracts.qualification import (
    QualificationClaim,
    qualification_claim_digest,
)

FIXTURE_PATH = Path("tests/fixtures/active_sensing_v1_examples.json")


@pytest.fixture(scope="module")
def payloads() -> dict[str, Any]:
    """Load shared active-sensing and bound-authority fixtures."""

    return json.loads(FIXTURE_PATH.read_text())


@pytest.fixture(scope="module")
def contracts(
    payloads: dict[str, Any],
) -> tuple[
    ActiveSensingPlan,
    InterventionIR,
    CapabilityDescriptor,
    QualificationClaim,
    ActiveSensingAdmissionResult,
    ActiveSensingObservation,
    DeliveryReceipt,
    FrameEnvelope,
]:
    """Validate every production object used by the admission fixture."""

    return (
        ActiveSensingPlan.model_validate(payloads["plan"]),
        InterventionIR.model_validate(payloads["intervention_ir"]),
        CapabilityDescriptor.model_validate(payloads["capability"]),
        QualificationClaim.model_validate(payloads["qualification"]),
        ActiveSensingAdmissionResult.model_validate(payloads["accepted_admission"]),
        ActiveSensingObservation.model_validate(payloads["observation"]),
        DeliveryReceipt.model_validate(payloads["delivery_receipt"]),
        parse_frame(payloads["signal_frame"]),
    )


def _reason_codes(result: ActiveSensingAdmissionResult) -> set[str]:
    return {item.reason_code for item in result.rejections}


def _ir_digest(ir: InterventionIR) -> str:
    canonical = canonical_contract_json(ir)
    return f"sha256:{hashlib.sha256(canonical.encode()).hexdigest()}"


def _frame_digest(frame: FrameEnvelope) -> str:
    canonical = json.dumps(
        frame.model_dump(by_alias=True, mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    )
    return f"sha256:{hashlib.sha256(canonical.encode()).hexdigest()}"


def _bind_plan_to_ir(plan: ActiveSensingPlan, ir: InterventionIR) -> ActiveSensingPlan:
    payload = plan.model_dump(by_alias=True, mode="json")
    payload["ir_id"] = ir.ir_id
    payload["ir_sha256"] = _ir_digest(ir)
    return ActiveSensingPlan.model_validate(payload)


def _rehashed_qualification(
    qualification: QualificationClaim, **changes: object
) -> QualificationClaim:
    payload = qualification.model_dump(by_alias=True, mode="json")
    payload.update(changes)
    temporary = QualificationClaim.model_validate(payload)
    fields = (
        "qualification_id",
        "version",
        "target",
        "status",
        "evidence",
        "limitations",
        "expires_at",
        "created_at",
        "operator_id",
        "previous_claim_sha256",
    )
    payload["claim_sha256"] = qualification_claim_digest(
        **{field: getattr(temporary, field) for field in fields}
    )
    return QualificationClaim.model_validate(payload)


def test_exact_bound_authorities_are_admitted(
    contracts: tuple[ActiveSensingPlan, ...],
) -> None:
    """Accept the shared real-surface composition deterministically."""

    plan, ir, capability, qualification, expected, *_ = contracts
    assert admit_active_sensing(plan, ir, capability, qualification) == expected


def test_plan_authority_mismatches_are_rejected(
    contracts: tuple[ActiveSensingPlan, ...],
) -> None:
    """Reject stale IR, capability, application, and qualification bindings."""

    plan, ir, capability, qualification, *_ = contracts
    cases: list[tuple[ActiveSensingPlan, CapabilityDescriptor, QualificationClaim, str]] = []

    payload = plan.model_dump(by_alias=True, mode="json")
    payload["ir_id"] = "ir.active.ppg.stale"
    cases.append(
        (ActiveSensingPlan.model_validate(payload), capability, qualification, "ir_id_mismatch")
    )
    payload = plan.model_dump(by_alias=True, mode="json")
    payload["ir_sha256"] = "sha256:" + "0" * 64
    cases.append(
        (
            ActiveSensingPlan.model_validate(payload),
            capability,
            qualification,
            "ir_digest_mismatch",
        )
    )
    payload = plan.model_dump(by_alias=True, mode="json")
    payload["capability_revision"] += 1
    cases.append(
        (
            ActiveSensingPlan.model_validate(payload),
            capability,
            qualification,
            "capability_revision_mismatch",
        )
    )
    payload = plan.model_dump(by_alias=True, mode="json")
    payload["platform"]["application_version"] = "0.3.0"
    cases.append(
        (
            ActiveSensingPlan.model_validate(payload),
            capability,
            qualification,
            "capability_application_mismatch",
        )
    )
    payload = plan.model_dump(by_alias=True, mode="json")
    payload["qualification"]["version"] += 1
    cases.append(
        (
            ActiveSensingPlan.model_validate(payload),
            capability,
            qualification,
            "qualification_reference_mismatch",
        )
    )
    for candidate, candidate_capability, candidate_qualification, expected in cases:
        result = admit_active_sensing(
            candidate,
            ir,
            candidate_capability,
            candidate_qualification,
        )
        assert expected in _reason_codes(result)


def test_unavailable_capability_and_stale_qualification_are_rejected(
    contracts: tuple[ActiveSensingPlan, ...],
) -> None:
    """Fail closed after permission loss or qualification suspension."""

    plan, ir, capability, qualification, *_ = contracts
    capability_payload = capability.model_dump(by_alias=True, mode="json")
    capability_payload["state"] = "permission_lost"
    capability_payload["permissions"][0]["state"] = "denied"
    unavailable = CapabilityDescriptor.model_validate(capability_payload)
    result = admit_active_sensing(plan, ir, unavailable, qualification)
    assert {
        "capability_state_unavailable",
        "channel_permission_unavailable",
    } <= _reason_codes(result)

    suspended = _rehashed_qualification(qualification, status="suspended")
    plan_payload = plan.model_dump(by_alias=True, mode="json")
    plan_payload["qualification"]["claim_sha256"] = suspended.claim_sha256
    suspended_plan = ActiveSensingPlan.model_validate(plan_payload)
    result = admit_active_sensing(suspended_plan, ir, capability, suspended)
    assert "qualification_not_active" in _reason_codes(result)


def test_invalid_qualification_digest_target_and_io_are_rejected(
    contracts: tuple[ActiveSensingPlan, ...],
) -> None:
    """Require authentic claims for the exact platform, site, measure, and actuator."""

    plan, ir, capability, qualification, *_ = contracts
    payload = qualification.model_dump(by_alias=True, mode="json")
    payload["claim_sha256"] = "0" * 64
    invalid_digest = QualificationClaim.model_validate(payload)
    assert "qualification_digest_invalid" in _reason_codes(
        admit_active_sensing(plan, ir, capability, invalid_digest)
    )

    target = qualification.target.model_dump(mode="json")
    target["firmware_version"] = "2.2.0"
    target_mismatch = _rehashed_qualification(qualification, target=target)
    target_plan_payload = plan.model_dump(by_alias=True, mode="json")
    target_plan_payload["qualification"]["claim_sha256"] = target_mismatch.claim_sha256
    target_plan = ActiveSensingPlan.model_validate(target_plan_payload)
    assert "qualification_target_mismatch" in _reason_codes(
        admit_active_sensing(target_plan, ir, capability, target_mismatch)
    )

    target = qualification.target.model_dump(mode="json")
    target["site_ids"] = ["finger"]
    target["measure_ids"] = ["measure.other"]
    target["actuator_ids"] = ["other.led"]
    io_mismatch = _rehashed_qualification(qualification, target=target)
    io_plan_payload = plan.model_dump(by_alias=True, mode="json")
    io_plan_payload["qualification"]["claim_sha256"] = io_mismatch.claim_sha256
    io_plan = ActiveSensingPlan.model_validate(io_plan_payload)
    assert "qualification_io_mismatch" in _reason_codes(
        admit_active_sensing(io_plan, ir, capability, io_mismatch)
    )


@pytest.mark.parametrize(
    ("mutate", "expected"),
    [
        (
            lambda data: data["bindings"][0].update(active_channel_id="active.missing"),
            "active_channel_missing",
        ),
        (
            lambda data: data["bindings"][0].update(actuator_id="ppg.other"),
            "actuator_binding_mismatch",
        ),
        (
            lambda data: data["bindings"][0]["calibrations"].update(emitter="cal.optical.other"),
            "ir_emitter_calibration_mismatch",
        ),
        (
            lambda data: data["bindings"][0].update(
                emitter_capability_channel_id="emitter.missing"
            ),
            "emitter_channel_missing",
        ),
        (
            lambda data: data["bindings"][0].update(
                receiver_capability_channel_id="receiver.missing"
            ),
            "receiver_channel_missing",
        ),
        (
            lambda data: data["acquisition_windows"][0].update(duration_ns=2_000_000_001),
            "acquisition_window_outside_ir",
        ),
        (
            lambda data: data["acquisition_windows"][0].update(clock_domain_id="host.monotonic"),
            "acquisition_clock_mismatch",
        ),
        (
            lambda data: data["budgets"][0].update(duty_window_ns=1_500_000_000),
            "duty_window_too_short",
        ),
        (
            lambda data: data["budgets"][0].update(maximum_on_time_ns=500_000_000),
            "duty_budget_exceeded",
        ),
        (
            lambda data: data["budgets"][0].update(maximum_instantaneous=0.25),
            "instantaneous_budget_exceeded",
        ),
        (
            lambda data: data.update(fallback_mode="passive_measurement_only"),
            "passive_fallback_unproven",
        ),
    ],
)
def test_plan_binding_budget_and_fallback_fail_closed(
    contracts: tuple[ActiveSensingPlan, ...],
    mutate: Callable[[dict[str, Any]], None],
    expected: str,
) -> None:
    """Reject unresolved channels, unsafe windows, excess output, and unproven fallback."""

    plan, ir, capability, qualification, *_ = contracts
    payload = plan.model_dump(by_alias=True, mode="json")
    mutate(payload)
    candidate = ActiveSensingPlan.model_validate(payload)
    assert expected in _reason_codes(admit_active_sensing(candidate, ir, capability, qualification))


def test_active_channel_stop_contract_is_required(
    contracts: tuple[ActiveSensingPlan, ...],
) -> None:
    """Require active live output, bounded TTL, and stop-together coupling."""

    plan, ir, capability, qualification, *_ = contracts
    payload = ir.model_dump(by_alias=True, mode="json")
    payload["channels"][0]["modality_id"] = "audio_air"
    payload["channels"][0]["emitted_energy_modality_id"] = None
    not_active = InterventionIR.model_validate(payload)
    candidate = _bind_plan_to_ir(plan, not_active)
    assert "active_channel_not_emitting" in _reason_codes(
        admit_active_sensing(candidate, not_active, capability, qualification)
    )

    payload = ir.model_dump(by_alias=True, mode="json")
    payload["channels"][0]["command_ttl_ns"] = 1_000_000
    short_ttl = InterventionIR.model_validate(payload)
    candidate = _bind_plan_to_ir(plan, short_ttl)
    assert "stop_latency_exceeds_ttl" in _reason_codes(
        admit_active_sensing(candidate, short_ttl, capability, qualification)
    )

    payload = ir.model_dump(by_alias=True, mode="json")
    payload["coupling_groups"][0]["stop_together"] = False
    uncoupled = InterventionIR.model_validate(payload)
    candidate = _bind_plan_to_ir(plan, uncoupled)
    assert "stop_group_not_coupled" in _reason_codes(
        admit_active_sensing(candidate, uncoupled, capability, qualification)
    )

    payload = ir.model_dump(by_alias=True, mode="json")
    payload["channels"][0]["route"]["device_profile_id"] = "device.other"
    wrong_device = InterventionIR.model_validate(payload)
    candidate = _bind_plan_to_ir(plan, wrong_device)
    assert "route_device_mismatch" in _reason_codes(
        admit_active_sensing(candidate, wrong_device, capability, qualification)
    )


@pytest.mark.parametrize(
    ("mutate", "expected"),
    [
        (
            lambda data: data["channels"][0].update(qualification_state="unqualified_output"),
            "emitter_not_qualified",
        ),
        (
            lambda data: data["channels"][0].update(modality_id="audio_air"),
            "emitter_modality_mismatch",
        ),
        (
            lambda data: data["channels"][0].update(site_ids=["finger"]),
            "emitter_site_mismatch",
        ),
        (
            lambda data: data["channels"][1].update(site_ids=["finger"]),
            "receiver_site_mismatch",
        ),
        (
            lambda data: data["channels"][1]["clock"].update(maximum_error_ns=3_000_000),
            "receiver_clock_quality",
        ),
        (
            lambda data: data["channels"][0]["calibration"].update(state="expired"),
            "channel_calibration_unavailable",
        ),
    ],
)
def test_capability_channels_must_remain_qualified_and_current(
    contracts: tuple[ActiveSensingPlan, ...],
    mutate: Callable[[dict[str, Any]], None],
    expected: str,
) -> None:
    """Reject capability drift in role, modality, site, clock, or calibration."""

    plan, ir, capability, qualification, *_ = contracts
    payload = capability.model_dump(by_alias=True, mode="json")
    mutate(payload)
    candidate = CapabilityDescriptor.model_validate(payload)
    assert expected in _reason_codes(admit_active_sensing(plan, ir, candidate, qualification))


def test_emitter_and_receiver_roles_cannot_be_exchanged(
    contracts: tuple[ActiveSensingPlan, ...],
) -> None:
    """Reject role-swapped channels even when each descriptor is structurally valid."""

    plan, ir, capability, qualification, *_ = contracts
    payload = capability.model_dump(by_alias=True, mode="json")
    payload["channels"][0]["role"] = "sensor"
    payload["channels"][0]["qualification_state"] = "passive_read_only"
    emitter_sensor = CapabilityDescriptor.model_validate(payload)
    assert "emitter_role_mismatch" in _reason_codes(
        admit_active_sensing(plan, ir, emitter_sensor, qualification)
    )

    payload = capability.model_dump(by_alias=True, mode="json")
    payload["channels"][1]["role"] = "actuator"
    payload["channels"][1]["qualification_state"] = "constrained_output"
    receiver_actuator = CapabilityDescriptor.model_validate(payload)
    assert "receiver_role_mismatch" in _reason_codes(
        admit_active_sensing(plan, ir, receiver_actuator, qualification)
    )


def test_current_capability_limits_must_cover_ir_segments(
    contracts: tuple[ActiveSensingPlan, ...],
) -> None:
    """Reject an IR command outside the emitter's current discovered limit."""

    plan, ir, capability, qualification, *_ = contracts
    payload = capability.model_dump(by_alias=True, mode="json")
    payload["channels"][0]["limits"][0]["maximum"] = 0.25
    constrained = CapabilityDescriptor.model_validate(payload)
    assert "emitter_limit_unavailable" in _reason_codes(
        admit_active_sensing(plan, ir, constrained, qualification)
    )


def test_disabled_channel_and_interference_decisions_fail_closed(
    contracts: tuple[ActiveSensingPlan, ...],
) -> None:
    """Reject a degraded emitter and every unknown or forbidden overlap."""

    plan, ir, capability, qualification, *_ = contracts
    payload = capability.model_dump(by_alias=True, mode="json")
    payload["state"] = "degraded"
    payload["degraded_modes"] = [
        {
            "mode_id": "mode.optical.disabled",
            "reason": "emitter thermal guard",
            "disabled_channel_ids": ["optical.emit"],
            "maximum_rate_hz": None,
        }
    ]
    disabled = CapabilityDescriptor.model_validate(payload)
    assert "channel_disabled_by_degraded_mode" in _reason_codes(
        admit_active_sensing(plan, ir, disabled, qualification)
    )

    ir_payload = ir.model_dump(by_alias=True, mode="json")
    concurrent = deepcopy(ir_payload["channels"][0])
    concurrent["channel_id"] = "audio.concurrent"
    concurrent["modality_id"] = "audio_air"
    concurrent["emitted_energy_modality_id"] = None
    concurrent["route"]["device_profile_id"] = "device.audio.1"
    concurrent["route"]["actuator_id"] = "audio.speaker"
    concurrent["route"]["physical_channel_ids"] = ["speaker.left"]
    concurrent["route"]["calibration_ref"] = "cal.audio.1"
    concurrent["stop_group_id"] = "stop.audio.1"
    concurrent["segments"][0]["segment_id"] = "segment.audio.1"
    ir_payload["channels"].append(concurrent)
    ir_payload["coupling_groups"].append(
        {
            "group_id": "stop.audio.1",
            "channel_ids": ["audio.concurrent"],
            "combination_profile_id": None,
            "stop_together": True,
        }
    )
    overlap = InterventionIR.model_validate(ir_payload)
    overlap_plan = _bind_plan_to_ir(plan, overlap)
    assert "interference_rule_missing" in _reason_codes(
        admit_active_sensing(overlap_plan, overlap, capability, qualification)
    )

    plan_payload = overlap_plan.model_dump(by_alias=True, mode="json")
    plan_payload["interference_rules"] = [
        {
            "active_channel_id": "active.optical",
            "concurrent_channel_id": "audio.concurrent",
            "allowed": False,
            "calibration_ref": None,
        }
    ]
    forbidden_plan = ActiveSensingPlan.model_validate(plan_payload)
    assert "interference_forbidden" in _reason_codes(
        admit_active_sensing(forbidden_plan, overlap, capability, qualification)
    )

    plan_payload = overlap_plan.model_dump(by_alias=True, mode="json")
    plan_payload["bindings"][0]["calibrations"]["crosstalk"] = "cal.crosstalk.bound"
    plan_payload["interference_rules"] = [
        {
            "active_channel_id": "active.optical",
            "concurrent_channel_id": "audio.concurrent",
            "allowed": True,
            "calibration_ref": "cal.crosstalk.other",
        }
    ]
    mismatched_plan = ActiveSensingPlan.model_validate(plan_payload)
    assert "crosstalk_calibration_mismatch" in _reason_codes(
        admit_active_sensing(mismatched_plan, overlap, capability, qualification)
    )

    plan_payload["interference_rules"][0]["calibration_ref"] = "cal.crosstalk.bound"
    calibrated_plan = ActiveSensingPlan.model_validate(plan_payload)
    assert not _reason_codes(
        admit_active_sensing(calibrated_plan, overlap, capability, qualification)
    )

    plan_payload = plan.model_dump(by_alias=True, mode="json")
    plan_payload["interference_rules"] = [
        {
            "active_channel_id": "active.missing",
            "concurrent_channel_id": "audio.missing",
            "allowed": False,
            "calibration_ref": None,
        }
    ]
    missing_rule_channel_plan = ActiveSensingPlan.model_validate(plan_payload)
    assert "interference_rule_channel_missing" in _reason_codes(
        admit_active_sensing(
            missing_rule_channel_plan,
            ir,
            capability,
            qualification,
        )
    )


def test_observed_delivery_and_frame_evidence_verify(
    contracts: tuple[ActiveSensingPlan, ...],
) -> None:
    """Accept exact observed emission and acquired-frame evidence."""

    plan, _, _, _, admission, observation, receipt, frame = contracts
    verify_active_sensing_observation(
        observation,
        plan,
        admission,
        receipt,
        [frame],
    )


def test_lower_authority_delivery_and_incomplete_frames_are_rejected(
    contracts: tuple[ActiveSensingPlan, ...],
) -> None:
    """Keep declared delivery and incomplete frame sets below active attribution."""

    plan, _, _, _, admission, observation, receipt, frame = contracts
    receipt_payload = receipt.model_dump(by_alias=True, mode="json")
    receipt_payload["events"][0].update(
        checkpoint="scheduled",
        availability="declared",
        observation_layer="scheduler",
        delivery_fraction=None,
    )
    declared_receipt = DeliveryReceipt.model_validate(receipt_payload)
    with pytest.raises(ActiveSensingObservationError) as caught:
        verify_active_sensing_observation(
            observation,
            plan,
            admission,
            declared_receipt,
            [frame],
        )
    assert {
        "delivery_event_not_observed",
        "delivery_event_not_emission_evidence",
    } <= set(caught.value.reason_codes)

    observation_payload = observation.model_dump(by_alias=True, mode="json")
    observation_payload["measurement_attribution"] = "unattributed"
    observation_payload["frame_evidence"] = []
    observation_payload["channel_evidence"][0].update(
        availability="declared",
        delivery_event_ids=[],
    )
    declared_observation = ActiveSensingObservation.model_validate(observation_payload)
    verify_active_sensing_observation(
        declared_observation,
        plan,
        admission,
        receipt,
        [],
    )

    with pytest.raises(ActiveSensingObservationError) as caught:
        verify_active_sensing_observation(
            observation,
            plan,
            admission,
            receipt,
            [],
        )
    assert {"frame_missing", "frame_evidence_incomplete"} <= set(caught.value.reason_codes)


def test_delivery_event_channel_identity_must_match_evidence(
    contracts: tuple[ActiveSensingPlan, ...],
) -> None:
    """Reject an observed event borrowed from another receipt channel."""

    plan, _, _, _, admission, observation, receipt, frame = contracts
    payload = receipt.model_dump(by_alias=True, mode="json")
    payload["expected_channel_ids"].append("active.other")
    payload["events"][0]["channel_id"] = "active.other"
    mismatched = DeliveryReceipt.model_validate(payload)
    with pytest.raises(ActiveSensingObservationError) as caught:
        verify_active_sensing_observation(
            observation,
            plan,
            admission,
            mismatched,
            [frame],
        )
    assert "delivery_event_channel_mismatch" in caught.value.reason_codes


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("authorization_refs", [], "frame_authorization_mismatch"),
        ("calibration_refs", [], "frame_receiver_calibration_mismatch"),
        ("measure_id", "measure.other", "frame_measure_mismatch"),
    ],
)
def test_frame_authorization_calibration_and_measure_are_bound(
    contracts: tuple[ActiveSensingPlan, ...],
    field: str,
    value: object,
    expected: str,
) -> None:
    """Reject a frame that does not carry the plan's acquisition authorities."""

    plan, _, _, _, admission, observation, receipt, frame = contracts
    payload = frame.model_dump(by_alias=True, mode="json")
    if field == "measure_id":
        payload["channels"][0]["measure_id"] = value
    else:
        payload[field] = value
    candidate_frame = parse_frame(payload)
    observation_payload = observation.model_dump(by_alias=True, mode="json")
    observation_payload["frame_evidence"][0]["frame_sha256"] = _frame_digest(candidate_frame)
    candidate_observation = ActiveSensingObservation.model_validate(observation_payload)
    with pytest.raises(ActiveSensingObservationError) as caught:
        verify_active_sensing_observation(
            candidate_observation,
            plan,
            admission,
            receipt,
            [candidate_frame],
        )
    assert expected in caught.value.reason_codes


@pytest.mark.parametrize("frame_type", ["event", "feature"])
def test_event_and_feature_frames_use_explicit_measure_identity(
    contracts: tuple[ActiveSensingPlan, ...], frame_type: str
) -> None:
    """Verify non-signal frame variants through the same public evidence boundary."""

    plan, _, _, _, admission, observation, receipt, signal = contracts
    source = signal.model_dump(by_alias=True, mode="json")
    common = {
        key: source[key]
        for key in (
            "schema",
            "frame_id",
            "stream_id",
            "source",
            "time",
            "privacy_class",
            "authorization_refs",
            "quality",
            "calibration_refs",
            "transformation_refs",
        )
    }
    common["frame_type"] = frame_type
    if frame_type == "event":
        common.update(event_type="measure.ppg", duration_ns=0, fields={})
    else:
        common.update(
            window_start=source["time"],
            window_end=source["time"],
            features=[
                {
                    "feature_id": "measure.ppg",
                    "unit_ucum": "1",
                    "value": {"kind": "number", "value": 0.25},
                    "uncertainty": None,
                }
            ],
        )
    frame = parse_frame(common)
    observation_payload = observation.model_dump(by_alias=True, mode="json")
    observation_payload["frame_evidence"][0]["frame_sha256"] = _frame_digest(frame)
    candidate = ActiveSensingObservation.model_validate(observation_payload)
    verify_active_sensing_observation(candidate, plan, admission, receipt, [frame])


@pytest.mark.parametrize(
    ("target", "value", "expected"),
    [
        ("admission_status", "rejected", "admission_not_accepted"),
        ("observation_admission_id", "admission.other", "admission_id_mismatch"),
        ("observation_admission_sha", "sha256:" + "0" * 64, "admission_digest_mismatch"),
        ("observation_plan_id", "active.plan.other", "plan_id_mismatch"),
        ("observation_plan_sha", "sha256:" + "0" * 64, "plan_digest_mismatch"),
        ("observation_receipt_id", "receipt.other", "delivery_receipt_id_mismatch"),
        ("observation_receipt_sha", "sha256:" + "0" * 64, "delivery_receipt_digest_mismatch"),
        ("receipt_ir_id", "ir.other", "delivery_receipt_ir_mismatch"),
        ("channel_id", "active.other", "unknown_active_channel_evidence"),
        ("event_id", "delivery.missing", "delivery_event_missing"),
        ("frame_stream", "stream.other", "frame_stream_mismatch"),
        ("frame_digest", "sha256:" + "0" * 64, "frame_digest_mismatch"),
        ("window_ticks", 1_600_000_000, "frame_time_outside_window"),
        ("frame_binding", "binding.missing", "frame_binding_missing"),
        ("frame_id", "frame.missing", "frame_missing"),
    ],
)
def test_observation_verifier_reports_exact_evidence_mismatch(
    contracts: tuple[ActiveSensingPlan, ...],
    target: str,
    value: object,
    expected: str,
) -> None:
    """Report deterministic reason codes for every bound evidence mismatch."""

    plan, _, _, _, admission, observation, receipt, frame = contracts
    admission_payload = admission.model_dump(by_alias=True, mode="json")
    observation_payload = observation.model_dump(by_alias=True, mode="json")
    receipt_payload = receipt.model_dump(by_alias=True, mode="json")
    if target == "admission_status":
        admission_payload.update(
            status=value,
            admission_id=None,
            accepted_binding_ids=[],
            rejections=[
                {
                    "reason_code": "qualification_not_active",
                    "subject_id": "qualification.active.ppg.1",
                    "detail": "qualification is inactive",
                }
            ],
        )
    elif target.startswith("observation_"):
        field = {
            "observation_admission_id": "admission_id",
            "observation_admission_sha": "admission_sha256",
            "observation_plan_id": "plan_id",
            "observation_plan_sha": "plan_sha256",
            "observation_receipt_id": "delivery_receipt_id",
            "observation_receipt_sha": "delivery_receipt_sha256",
        }[target]
        observation_payload[field] = value
    elif target == "receipt_ir_id":
        receipt_payload["ir_id"] = value
    elif target == "channel_id":
        observation_payload["channel_evidence"][0]["channel_id"] = value
    elif target == "event_id":
        observation_payload["channel_evidence"][0]["delivery_event_ids"] = [value]
    elif target == "frame_stream":
        observation_payload["frame_evidence"][0]["stream_id"] = value
    elif target == "frame_digest":
        observation_payload["frame_evidence"][0]["frame_sha256"] = value
    elif target == "window_ticks":
        observation_payload["frame_evidence"][0]["window_start"]["ticks"] = value
    elif target == "frame_binding":
        observation_payload["frame_evidence"][0]["binding_id"] = value
    elif target == "frame_id":
        observation_payload["frame_evidence"][0]["frame_id"] = value

    candidate_admission = ActiveSensingAdmissionResult.model_validate(admission_payload)
    candidate_observation = ActiveSensingObservation.model_validate(observation_payload)
    candidate_receipt = DeliveryReceipt.model_validate(receipt_payload)
    with pytest.raises(ActiveSensingObservationError) as caught:
        verify_active_sensing_observation(
            candidate_observation,
            plan,
            candidate_admission,
            candidate_receipt,
            [frame],
        )
    assert expected in caught.value.reason_codes
