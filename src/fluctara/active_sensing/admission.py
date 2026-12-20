# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Active-Sensing Admission
"""Deterministic admission and evidence verification for active sensing."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence

from fluctara.contracts.active_sensing import (
    ActiveSensingAdmissionResult,
    ActiveSensingBinding,
    ActiveSensingObservation,
    ActiveSensingPlan,
    AdmissionRejection,
    AdmissionStatus,
    EmissionBudget,
    EvidenceAvailability,
    FallbackMode,
    MeasurementAttribution,
    active_sensing_digest,
)
from fluctara.contracts.actuation import (
    DeliveryMode,
    InterventionChannel,
    InterventionIR,
    LimitCertainty,
    QualificationState,
    canonical_contract_json,
)
from fluctara.contracts.capability import (
    CalibrationState,
    CapabilityChannel,
    CapabilityDescriptor,
    CapabilityRole,
    DeviceCapabilityState,
    PermissionState,
    canonical_capability_json,
)
from fluctara.contracts.delivery import (
    DeliveryCheckpoint,
    DeliveryReceipt,
    canonical_delivery_json,
)
from fluctara.contracts.delivery import (
    EvidenceAvailability as DeliveryEvidenceAvailability,
)
from fluctara.contracts.frames import EventFrame, FrameEnvelope, SignalFrame
from fluctara.contracts.qualification import QualificationClaim, QualificationStatus


class ActiveSensingObservationError(ValueError):
    """Raised when observation evidence does not match its bound contracts."""

    def __init__(self, reason_codes: tuple[str, ...]) -> None:
        """Record the reason codes identifying rejected evidence.

        Parameters
        ----------
        reason_codes : tuple[str, ...]
            Deterministic ascending failure identifiers.
        """
        self.reason_codes = reason_codes
        super().__init__(", ".join(reason_codes))


def admit_active_sensing(
    plan: ActiveSensingPlan,
    ir: InterventionIR,
    capability: CapabilityDescriptor,
    qualification: QualificationClaim,
) -> ActiveSensingAdmissionResult:
    """Admit active emission only when every bound authority agrees.

    Parameters
    ----------
    plan : ActiveSensingPlan
        Validated composition plan carrying consent, budgets, windows, and
        exact object references.
    ir : InterventionIR
        Deterministic intervention containing the active-emission commands.
    capability : CapabilityDescriptor
        Current discovered device descriptor for emitter and receiver channels.
    qualification : QualificationClaim
        Immutable current qualification claim for the exact hardware and
        software tuple.

    Returns
    -------
    ActiveSensingAdmissionResult
        Accepted binding identities or deterministic fail-closed reasons.
    """
    reasons: list[AdmissionRejection] = []
    _validate_plan_authorities(plan, ir, capability, qualification, reasons)
    _validate_bindings(plan, ir, capability, reasons)
    _validate_interference(plan, ir, reasons)
    if plan.fallback_mode is FallbackMode.PASSIVE_MEASUREMENT_ONLY:
        _reject(
            reasons,
            "passive_fallback_unproven",
            plan.plan_id,
            "capability v1 does not prove that acquisition remains passive without emission",
        )

    plan_sha256 = active_sensing_digest(plan)
    unique_reasons = {(item.reason_code, item.subject_id): item for item in reasons}
    ordered = tuple(unique_reasons[key] for key in sorted(unique_reasons))
    if ordered:
        return ActiveSensingAdmissionResult(
            schema="fluctara.active-sensing-admission-result.v1",
            status=AdmissionStatus.REJECTED,
            plan_id=plan.plan_id,
            plan_sha256=plan_sha256,
            rejections=ordered,
            fallback_mode=plan.fallback_mode,
        )

    binding_ids = tuple(item.binding_id for item in plan.bindings)
    admission_material = "\n".join(
        (
            plan_sha256,
            _sha256(canonical_contract_json(ir)),
            _sha256(canonical_capability_json(capability)),
            qualification.claim_sha256,
        )
    )
    admission_id = f"admission.{hashlib.sha256(admission_material.encode()).hexdigest()[:32]}"
    return ActiveSensingAdmissionResult(
        schema="fluctara.active-sensing-admission-result.v1",
        status=AdmissionStatus.ACCEPTED,
        plan_id=plan.plan_id,
        plan_sha256=plan_sha256,
        admission_id=admission_id,
        accepted_binding_ids=binding_ids,
        fallback_mode=plan.fallback_mode,
    )


def verify_active_sensing_observation(
    observation: ActiveSensingObservation,
    plan: ActiveSensingPlan,
    admission: ActiveSensingAdmissionResult,
    receipt: DeliveryReceipt,
    frames: Sequence[FrameEnvelope],
) -> None:
    """Verify observation digests and real delivery/frame relationships.

    Parameters
    ----------
    observation : ActiveSensingObservation
        Evidence composition to verify.
    plan : ActiveSensingPlan
        Exact active-sensing plan bound by the observation.
    admission : ActiveSensingAdmissionResult
        Accepted admission result for the plan.
    receipt : DeliveryReceipt
        Delivery receipt containing referenced emission events.
    frames : Sequence[FrameEnvelope]
        Acquired production frame objects named by the observation.

    Raises
    ------
    ActiveSensingObservationError
        If any identifier, digest, event, frame, clock, or attribution binding
        is inconsistent.
    """
    failures: set[str] = set()
    if admission.status is not AdmissionStatus.ACCEPTED or admission.admission_id is None:
        failures.add("admission_not_accepted")
    elif observation.admission_id != admission.admission_id:
        failures.add("admission_id_mismatch")
    if observation.admission_sha256 != active_sensing_digest(admission):
        failures.add("admission_digest_mismatch")
    if observation.plan_id != plan.plan_id:
        failures.add("plan_id_mismatch")
    if observation.plan_sha256 != active_sensing_digest(plan):
        failures.add("plan_digest_mismatch")
    if observation.delivery_receipt_id != receipt.receipt_id:
        failures.add("delivery_receipt_id_mismatch")
    if observation.delivery_receipt_sha256 != _sha256(canonical_delivery_json(receipt)):
        failures.add("delivery_receipt_digest_mismatch")
    if receipt.ir_id != plan.ir_id or receipt.ir_digest != plan.ir_sha256:
        failures.add("delivery_receipt_ir_mismatch")

    binding_by_id = {item.binding_id: item for item in plan.bindings}
    event_by_id = {item.event_id: item for item in receipt.events}
    active_channels = {item.active_channel_id for item in plan.bindings}
    observed_channels: set[str] = set()
    for channel_evidence in observation.channel_evidence:
        if channel_evidence.channel_id not in active_channels:
            failures.add("unknown_active_channel_evidence")
        if channel_evidence.availability is not EvidenceAvailability.OBSERVED:
            continue
        observed_channels.add(channel_evidence.channel_id)
        for event_id in channel_evidence.delivery_event_ids:
            event = event_by_id.get(event_id)
            if event is None:
                failures.add("delivery_event_missing")
                continue
            if event.channel_id != channel_evidence.channel_id:
                failures.add("delivery_event_channel_mismatch")
            if event.availability is not DeliveryEvidenceAvailability.OBSERVED:
                failures.add("delivery_event_not_observed")
            if event.checkpoint not in {
                DeliveryCheckpoint.DELIVERED,
                DeliveryCheckpoint.MEASURED,
            }:
                failures.add("delivery_event_not_emission_evidence")

    frame_by_id = {item.frame_id: item for item in frames}
    required_authorizations = {
        (item.authority_id, item.purpose_id, item.basis, item.policy_version)
        for item in plan.authorization_refs
    }
    for frame_evidence in observation.frame_evidence:
        binding = binding_by_id.get(frame_evidence.binding_id)
        if binding is None:
            failures.add("frame_binding_missing")
        frame = frame_by_id.get(frame_evidence.frame_id)
        if frame is None:
            failures.add("frame_missing")
            continue
        if frame.stream_id != frame_evidence.stream_id:
            failures.add("frame_stream_mismatch")
        if _frame_digest(frame) != frame_evidence.frame_sha256:
            failures.add("frame_digest_mismatch")
        frame_authorizations = {
            (item.authority_id, item.purpose_id, item.basis, item.policy_version)
            for item in frame.authorization_refs
        }
        if not required_authorizations <= frame_authorizations:
            failures.add("frame_authorization_mismatch")
        if binding is not None:
            if binding.calibrations.receiver not in frame.calibration_refs:
                failures.add("frame_receiver_calibration_mismatch")
            if not _frame_carries_measure(frame, binding.measure_id):
                failures.add("frame_measure_mismatch")
        if (
            frame.time.domain_id != frame_evidence.window_start.domain_id
            or frame.time.epoch_id != frame_evidence.window_start.epoch_id
            or not frame_evidence.window_start.ticks
            <= frame.time.ticks
            <= frame_evidence.window_end.ticks
        ):
            failures.add("frame_time_outside_window")

    if observation.measurement_attribution is MeasurementAttribution.ACTIVE_EMISSION_OBSERVED:
        if observed_channels != active_channels:
            failures.add("active_emission_evidence_incomplete")
        if len(observation.frame_evidence) != len(frames):
            failures.add("frame_evidence_incomplete")
    if failures:
        raise ActiveSensingObservationError(tuple(sorted(failures)))


def _validate_plan_authorities(
    plan: ActiveSensingPlan,
    ir: InterventionIR,
    capability: CapabilityDescriptor,
    qualification: QualificationClaim,
    reasons: list[AdmissionRejection],
) -> None:
    if plan.ir_id != ir.ir_id:
        _reject(reasons, "ir_id_mismatch", plan.ir_id, "plan and intervention ids differ")
    if plan.ir_sha256 != _sha256(canonical_contract_json(ir)):
        _reject(reasons, "ir_digest_mismatch", ir.ir_id, "intervention digest differs")
    if (
        plan.capability_descriptor_id != capability.descriptor_id
        or plan.capability_revision != capability.revision
    ):
        _reject(
            reasons,
            "capability_revision_mismatch",
            capability.descriptor_id,
            "plan does not bind this capability descriptor revision",
        )
    if capability.state not in {DeviceCapabilityState.PRESENT, DeviceCapabilityState.DEGRADED}:
        _reject(
            reasons,
            "capability_state_unavailable",
            capability.descriptor_id,
            f"device state {capability.state.value} cannot emit",
        )
    if capability.identity.application_version != plan.platform.application_version:
        _reject(
            reasons,
            "capability_application_mismatch",
            capability.descriptor_id,
            "capability and plan application versions differ",
        )
    reference = plan.qualification
    if (
        reference.qualification_id != qualification.qualification_id
        or reference.version != qualification.version
        or reference.claim_sha256 != qualification.claim_sha256
    ):
        _reject(
            reasons,
            "qualification_reference_mismatch",
            reference.qualification_id,
            "plan does not bind this qualification claim",
        )
    if not qualification.verify_hash():
        _reject(
            reasons,
            "qualification_digest_invalid",
            qualification.qualification_id,
            "qualification claim digest does not authenticate its content",
        )
    allowed_status = qualification.status is QualificationStatus.QUALIFIED or (
        qualification.status is QualificationStatus.LIMITED and reference.allow_limited
    )
    if not allowed_status:
        _reject(
            reasons,
            "qualification_not_active",
            qualification.qualification_id,
            f"qualification status {qualification.status.value} is not admitted",
        )
    target = qualification.target
    expected_platform = plan.platform
    expected_target = (
        capability.descriptor_id,
        capability.identity.firmware_version,
        expected_platform.operating_system,
        expected_platform.operating_system_version,
        expected_platform.application_id,
        expected_platform.application_version,
        plan.protocol_id,
        plan.protocol_version,
    )
    actual_target = (
        target.device_id,
        target.firmware_version,
        target.operating_system,
        target.operating_system_version,
        target.application_id,
        target.application_version,
        target.protocol_id,
        target.protocol_version,
    )
    if actual_target != expected_target:
        _reject(
            reasons,
            "qualification_target_mismatch",
            qualification.qualification_id,
            "qualification hardware, software, or protocol tuple differs",
        )
    measures = {item.measure_id for item in plan.bindings}
    actuators = {item.actuator_id for item in plan.bindings}
    active_channels = {item.channel_id: item for item in ir.channels}
    sites = {
        active_channels[item.active_channel_id].site.site_id
        for item in plan.bindings
        if item.active_channel_id in active_channels
    }
    if (
        not measures <= set(target.measure_ids)
        or not actuators <= set(target.actuator_ids)
        or not sites <= set(target.site_ids)
    ):
        _reject(
            reasons,
            "qualification_io_mismatch",
            qualification.qualification_id,
            "qualification does not include every bound measure and actuator",
        )


def _validate_bindings(
    plan: ActiveSensingPlan,
    ir: InterventionIR,
    capability: CapabilityDescriptor,
    reasons: list[AdmissionRejection],
) -> None:
    ir_channels = {item.channel_id: item for item in ir.channels}
    capability_channels = {item.channel_id: item for item in capability.channels}
    permission_states = {item.permission_id: item.state for item in capability.permissions}
    disabled = {
        channel_id for mode in capability.degraded_modes for channel_id in mode.disabled_channel_ids
    }
    stop_together_by_channel = {
        channel_id: group.stop_together
        for group in ir.coupling_groups
        for channel_id in group.channel_ids
    }
    budget_by_binding = {item.binding_id: item for item in plan.budgets}
    for binding in plan.bindings:
        active = ir_channels.get(binding.active_channel_id)
        emitter = capability_channels.get(binding.emitter_capability_channel_id)
        receiver = capability_channels.get(binding.receiver_capability_channel_id)
        if active is None:
            _reject(
                reasons, "active_channel_missing", binding.active_channel_id, "IR channel absent"
            )
            continue
        _validate_active_channel(
            plan,
            binding,
            active,
            stop_together_by_channel.get(active.channel_id, False),
            reasons,
        )
        if emitter is None:
            _reject(
                reasons, "emitter_channel_missing", binding.binding_id, "emitter capability absent"
            )
        if receiver is None:
            _reject(
                reasons,
                "receiver_channel_missing",
                binding.binding_id,
                "receiver capability absent",
            )
        if emitter is not None:
            _validate_emitter(binding, active, emitter, permission_states, disabled, reasons)
        if receiver is not None:
            _validate_receiver(
                binding,
                active,
                receiver,
                permission_states,
                disabled,
                reasons,
            )
        budget = budget_by_binding[binding.binding_id]
        _validate_budget(binding, active, budget, ir.timing.duration_ns, reasons)
        for window in (
            item for item in plan.acquisition_windows if item.binding_id == binding.binding_id
        ):
            if window.offset_ns + window.duration_ns > ir.timing.duration_ns:
                _reject(
                    reasons,
                    "acquisition_window_outside_ir",
                    window.window_id,
                    "acquisition window exceeds intervention duration",
                )
            if receiver is not None and window.clock_domain_id != receiver.clock.domain:
                _reject(
                    reasons,
                    "acquisition_clock_mismatch",
                    window.window_id,
                    "window and receiver clock domains differ",
                )


def _validate_active_channel(
    plan: ActiveSensingPlan,
    binding: ActiveSensingBinding,
    active: InterventionChannel,
    stop_together: bool,
    reasons: list[AdmissionRejection],
) -> None:
    if (
        active.modality_id != "active_sensing"
        or active.emitted_energy_modality_id is None
        or active.delivery_mode is not DeliveryMode.LIVE_OUTPUT
        or active.route is None
    ):
        _reject(
            reasons,
            "active_channel_not_emitting",
            active.channel_id,
            "bound IR channel is not qualified live active sensing",
        )
        return
    if active.route.actuator_id != binding.actuator_id:
        _reject(
            reasons,
            "actuator_binding_mismatch",
            binding.binding_id,
            "IR route and plan actuator ids differ",
        )
    if active.route.device_profile_id != plan.capability_descriptor_id:
        _reject(
            reasons,
            "route_device_mismatch",
            binding.binding_id,
            "IR route does not target the bound capability descriptor",
        )
    if active.route.calibration_ref != binding.calibrations.emitter:
        _reject(
            reasons,
            "ir_emitter_calibration_mismatch",
            binding.binding_id,
            "IR route and plan emitter calibration differ",
        )
    if active.command_ttl_ns is None or plan.stop_policy.maximum_latency_ns > active.command_ttl_ns:
        _reject(
            reasons,
            "stop_latency_exceeds_ttl",
            active.channel_id,
            "local stop latency must not exceed command TTL",
        )
    if not stop_together:
        _reject(
            reasons,
            "stop_group_not_coupled",
            active.channel_id,
            "active sensing requires stop-together coupling",
        )


def _validate_emitter(
    binding: ActiveSensingBinding,
    active: InterventionChannel,
    emitter: CapabilityChannel,
    permission_states: dict[str, PermissionState],
    disabled: set[str],
    reasons: list[AdmissionRejection],
) -> None:
    if emitter.role is not CapabilityRole.ACTUATOR:
        _reject(reasons, "emitter_role_mismatch", emitter.channel_id, "emitter is not an actuator")
    if emitter.qualification_state not in {
        QualificationState.QUALIFIED_OUTPUT,
        QualificationState.CONSTRAINED_OUTPUT,
    }:
        _reject(
            reasons,
            "emitter_not_qualified",
            emitter.channel_id,
            "emitter capability is not qualified for physical output",
        )
    if emitter.modality_id != active.emitted_energy_modality_id:
        _reject(
            reasons,
            "emitter_modality_mismatch",
            emitter.channel_id,
            "emitter capability does not match emitted energy",
        )
    if active.site.site_id not in emitter.site_ids:
        _reject(
            reasons, "emitter_site_mismatch", emitter.channel_id, "emitter site is not supported"
        )
    if any(
        not any(
            limit.quantity == segment.quantity_id
            and limit.unit == segment.target.unit_ucum
            and limit.certainty is not LimitCertainty.UNKNOWN
            and (limit.minimum is None or segment.target.value >= limit.minimum)
            and (limit.maximum is None or segment.target.value <= limit.maximum)
            for limit in emitter.limits
        )
        for segment in active.segments
    ):
        _reject(
            reasons,
            "emitter_limit_unavailable",
            emitter.channel_id,
            "current capability limits do not cover every IR segment",
        )
    _validate_capability_channel(binding, emitter, permission_states, disabled, True, reasons)


def _validate_receiver(
    binding: ActiveSensingBinding,
    active: InterventionChannel,
    receiver: CapabilityChannel,
    permission_states: dict[str, PermissionState],
    disabled: set[str],
    reasons: list[AdmissionRejection],
) -> None:
    if receiver.role is not CapabilityRole.SENSOR:
        _reject(reasons, "receiver_role_mismatch", receiver.channel_id, "receiver is not a sensor")
    if active.site.site_id not in receiver.site_ids:
        _reject(
            reasons,
            "receiver_site_mismatch",
            receiver.channel_id,
            "receiver site does not match the active channel site",
        )
    if receiver.clock.maximum_error_ns > binding.maximum_clock_error_ns:
        _reject(
            reasons,
            "receiver_clock_quality",
            receiver.channel_id,
            "receiver clock error exceeds the plan ceiling",
        )
    _validate_capability_channel(binding, receiver, permission_states, disabled, False, reasons)


def _validate_capability_channel(
    binding: ActiveSensingBinding,
    channel: CapabilityChannel,
    permission_states: dict[str, PermissionState],
    disabled: set[str],
    emitter: bool,
    reasons: list[AdmissionRejection],
) -> None:
    expected_calibration = (
        binding.calibrations.emitter if emitter else binding.calibrations.receiver
    )
    if (
        channel.calibration.state is not CalibrationState.CURRENT
        or channel.calibration.calibration_id != expected_calibration
    ):
        _reject(
            reasons,
            "channel_calibration_unavailable",
            channel.channel_id,
            "bound current calibration is unavailable",
        )
    if any(
        permission_states.get(item) is not PermissionState.GRANTED
        for item in channel.permission_ids
    ):
        _reject(
            reasons,
            "channel_permission_unavailable",
            channel.channel_id,
            "required runtime permission is not granted",
        )
    if channel.channel_id in disabled:
        _reject(
            reasons,
            "channel_disabled_by_degraded_mode",
            channel.channel_id,
            "current degraded mode disables this channel",
        )


def _validate_budget(
    binding: ActiveSensingBinding,
    active: InterventionChannel,
    budget: EmissionBudget,
    ir_duration_ns: int,
    reasons: list[AdmissionRejection],
) -> None:
    if budget.duty_window_ns < ir_duration_ns:
        _reject(
            reasons, "duty_window_too_short", binding.binding_id, "duty window is shorter than IR"
        )
    if sum(item.duration_ns for item in active.segments) > budget.maximum_on_time_ns:
        _reject(
            reasons, "duty_budget_exceeded", binding.binding_id, "IR on-time exceeds the budget"
        )
    if any(
        item.quantity_id != budget.quantity_id
        or item.target.unit_ucum != budget.unit_ucum
        or item.target.value < 0
        or item.target.value > budget.maximum_instantaneous
        for item in active.segments
    ):
        _reject(
            reasons,
            "instantaneous_budget_exceeded",
            binding.binding_id,
            "IR command quantity, unit, or target exceeds the emission budget",
        )


def _validate_interference(
    plan: ActiveSensingPlan,
    ir: InterventionIR,
    reasons: list[AdmissionRejection],
) -> None:
    channel_by_id = {item.channel_id: item for item in ir.channels}
    rules = {
        (item.active_channel_id, item.concurrent_channel_id): item
        for item in plan.interference_rules
    }
    for declared_rule in plan.interference_rules:
        if (
            declared_rule.active_channel_id not in channel_by_id
            or declared_rule.concurrent_channel_id not in channel_by_id
        ):
            _reject(
                reasons,
                "interference_rule_channel_missing",
                declared_rule.active_channel_id,
                "interference rule references an absent IR channel",
            )
    for binding in plan.bindings:
        active = channel_by_id.get(binding.active_channel_id)
        if active is None:
            continue
        for concurrent in ir.channels:
            if (
                concurrent.channel_id == active.channel_id
                or concurrent.delivery_mode is not DeliveryMode.LIVE_OUTPUT
                or not _channels_overlap(active, concurrent)
            ):
                continue
            overlap_rule = rules.get((active.channel_id, concurrent.channel_id))
            if overlap_rule is None:
                _reject(
                    reasons,
                    "interference_rule_missing",
                    concurrent.channel_id,
                    f"overlap with active channel {active.channel_id} has no decision",
                )
            elif not overlap_rule.allowed:
                _reject(
                    reasons,
                    "interference_forbidden",
                    concurrent.channel_id,
                    f"overlap with active channel {active.channel_id} is forbidden",
                )
            elif overlap_rule.calibration_ref != binding.calibrations.crosstalk:
                _reject(
                    reasons,
                    "crosstalk_calibration_mismatch",
                    concurrent.channel_id,
                    "allowed overlap does not bind the plan crosstalk calibration",
                )


def _channels_overlap(first: InterventionChannel, second: InterventionChannel) -> bool:
    return any(
        left.offset_ns < right.offset_ns + right.duration_ns
        and right.offset_ns < left.offset_ns + left.duration_ns
        for left in first.segments
        for right in second.segments
    )


def _reject(
    reasons: list[AdmissionRejection],
    reason_code: str,
    subject_id: str,
    detail: str,
) -> None:
    reasons.append(
        AdmissionRejection(reason_code=reason_code, subject_id=subject_id, detail=detail)
    )


def _sha256(payload: str) -> str:
    return f"sha256:{hashlib.sha256(payload.encode()).hexdigest()}"


def _frame_digest(frame: FrameEnvelope) -> str:
    payload = json.dumps(
        frame.model_dump(by_alias=True, mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    )
    return _sha256(payload)


def _frame_carries_measure(frame: FrameEnvelope, measure_id: str) -> bool:
    if isinstance(frame, SignalFrame):
        return any(channel.measure_id == measure_id for channel in frame.channels)
    if isinstance(frame, EventFrame):
        return frame.event_type == measure_id or measure_id in frame.fields
    return any(feature.feature_id == measure_id for feature in frame.features)


__all__ = [
    "ActiveSensingObservationError",
    "admit_active_sensing",
    "verify_active_sensing_observation",
]
