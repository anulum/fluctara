# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Deterministic Protocol Compiler
"""Fail-closed compilation from a package and exact runtime evidence to IR."""

from __future__ import annotations

import hashlib
import json
from typing import Any, cast

from fluctara.contracts.actuation import (
    InterventionIR,
)
from fluctara.contracts.actuation import (
    QualificationState as CapabilityQualificationState,
)
from fluctara.contracts.capability import (
    CapabilityRole,
    DeviceCapabilityState,
)
from fluctara.contracts.protocol_package import (
    AppliedAdaptation,
    ProtocolCompilationRequest,
    ProtocolCompilationResult,
)
from fluctara.contracts.qualification import QualificationStatus
from fluctara.visualization.photosensitivity import (
    MINIMUM_QUALIFIED_GAMMA_HZ,
    screen_flash_timeline,
)

_VISUAL_MODALITIES = frozenset({"visual_display", "optical_emitter"})
_SUPPORTED_VISUAL_LUMINANCE_UNITS = frozenset(
    {
        ("luminance", "cd/m2"),
        ("relative_luminance", "1"),
    }
)


class ProtocolCompilationError(ValueError):
    """Compilation failed before any runnable IR could be emitted."""


def compile_protocol_package(
    request: ProtocolCompilationRequest,
) -> ProtocolCompilationResult:
    """Compile an exact request into byte-reproducible intervention IR.

    The only permitted mutation is a scalar segment target named by an
    ``AdaptationRule``. Structural resources and safety constraints come from
    the authenticated package and remain unchanged.
    """

    _validate_qualification(request)
    _validate_capability(request)
    inputs_sha256 = _digest(
        request.model_dump(mode="json", by_alias=True),
    )
    ir_data = request.package.ir_template.model_dump(mode="json", by_alias=True)
    applied = _apply_proposals(ir_data, request)
    config_digest = _digest(
        request.package.compiler.model_dump(mode="json", by_alias=True),
    )
    ir_data["ir_id"] = f"ir-{inputs_sha256[:32]}"
    ir_data["compiler"] = {
        "compiler_id": request.package.compiler.compiler_id,
        "compiler_version": request.package.compiler.compiler_version,
        "configuration_digest": config_digest,
        "source_intent_digest": request.package.package_sha256,
    }
    try:
        ir = InterventionIR.model_validate(ir_data)
    except ValueError as exc:
        raise ProtocolCompilationError("compiled IR violates package constraints") from exc
    _validate_visual_flash_safety(ir)
    return ProtocolCompilationResult(
        package_sha256=request.package.package_sha256,
        inputs_sha256=inputs_sha256,
        ir_sha256=_digest(ir.model_dump(mode="json", by_alias=True)),
        applied_adaptations=tuple(applied),
        ir=ir,
    )


def _validate_qualification(request: ProtocolCompilationRequest) -> None:
    claim = request.qualification
    package = request.package
    compatibility = package.compatibility
    if not claim.verify_hash():
        raise ProtocolCompilationError("qualification claim hash is invalid")
    allowed_statuses = {QualificationStatus.QUALIFIED}
    if compatibility.allow_limited_qualification:
        allowed_statuses.add(QualificationStatus.LIMITED)
    if claim.status not in allowed_statuses:
        raise ProtocolCompilationError("qualification is not active for this package")
    if claim.expires_at is not None and claim.expires_at <= request.compile_at:
        raise ProtocolCompilationError("qualification is expired at compile time")
    target = claim.target
    exact_pairs = (
        (target.device_id, compatibility.device_id),
        (target.firmware_version, compatibility.firmware_version),
        (target.application_id, compatibility.application_id),
        (target.application_version, compatibility.application_version),
        (target.operating_system, compatibility.operating_system),
        (target.operating_system_version, compatibility.operating_system_version),
        (target.protocol_id, package.package_id),
        (target.protocol_version, package.version),
    )
    if any(actual != expected for actual, expected in exact_pairs):
        raise ProtocolCompilationError("qualification tuple is incompatible with the package")
    live_channels = [
        channel
        for channel in package.ir_template.channels
        if channel.delivery_mode.value == "live_output"
    ]
    sites = {channel.site.site_id for channel in live_channels}
    actuators = {
        channel.route.actuator_id for channel in live_channels if channel.route is not None
    }
    if not sites <= set(target.site_ids) or not actuators <= set(target.actuator_ids):
        raise ProtocolCompilationError("qualification does not cover package sites and actuators")
    if not set(package.measure_ids) <= set(target.measure_ids):
        raise ProtocolCompilationError("qualification does not cover package measures")


def _validate_capability(request: ProtocolCompilationRequest) -> None:
    descriptor = request.capability
    compatibility = request.package.compatibility
    if descriptor.state is not DeviceCapabilityState.PRESENT:
        raise ProtocolCompilationError("capability descriptor is not present")
    if descriptor.identity.unknown_device:
        raise ProtocolCompilationError("unknown devices cannot compile live output")
    if descriptor.descriptor_id != compatibility.device_id:
        raise ProtocolCompilationError("capability device does not match compatibility target")
    if descriptor.revision != compatibility.descriptor_revision:
        raise ProtocolCompilationError("capability revision does not match compatibility target")
    if descriptor.identity.firmware_version != compatibility.firmware_version:
        raise ProtocolCompilationError("capability firmware does not match compatibility target")
    if descriptor.identity.application_version != compatibility.application_version:
        raise ProtocolCompilationError("capability application does not match compatibility target")

    channels = {channel.channel_id: channel for channel in descriptor.channels}
    ir_channels = {channel.channel_id: channel for channel in request.package.ir_template.channels}
    for binding in compatibility.bindings:
        capability_channel = channels.get(binding.capability_channel_id)
        ir_channel = ir_channels[binding.ir_channel_id]
        if capability_channel is None:
            raise ProtocolCompilationError("required capability channel is unavailable")
        if capability_channel.role is not CapabilityRole.ACTUATOR:
            raise ProtocolCompilationError("live IR requires an actuator capability")
        if capability_channel.modality_id != ir_channel.modality_id:
            raise ProtocolCompilationError("capability modality does not match IR")
        if ir_channel.site.site_id not in capability_channel.site_ids:
            raise ProtocolCompilationError("capability site does not cover IR placement")
        if capability_channel.qualification_state not in {
            CapabilityQualificationState.QUALIFIED_OUTPUT,
            CapabilityQualificationState.CONSTRAINED_OUTPUT,
        }:
            raise ProtocolCompilationError("capability channel is not qualified for output")


def _apply_proposals(
    ir_data: dict[str, Any],
    request: ProtocolCompilationRequest,
) -> list[AppliedAdaptation]:
    rules = {rule.adaptation_id: rule for rule in request.package.allowed_adaptations}
    proposals = sorted(request.proposals, key=lambda item: item.adaptation_id)
    applied: list[AppliedAdaptation] = []
    for proposal in proposals:
        rule = rules.get(proposal.adaptation_id)
        if rule is None:
            raise ProtocolCompilationError("proposal names an undeclared adaptation")
        if not rule.minimum <= proposal.value <= rule.maximum:
            raise ProtocolCompilationError("proposal exceeds declared adaptation bounds")
        segment = _segment(ir_data, rule.channel_id, rule.segment_id)
        if (
            segment["quantity_id"] != rule.quantity_id
            or segment["target"]["unit_ucum"] != rule.unit_ucum
        ):
            raise ProtocolCompilationError("proposal target no longer matches package rule")
        previous = float(segment["target"]["value"])
        segment["target"]["value"] = proposal.value
        applied.append(
            AppliedAdaptation(
                adaptation_id=proposal.adaptation_id,
                source=proposal.source,
                previous_value=previous,
                applied_value=proposal.value,
            )
        )
    return applied


def _segment(
    ir_data: dict[str, Any],
    channel_id: str,
    segment_id: str,
) -> dict[str, Any]:
    for channel in ir_data["channels"]:
        if channel["channel_id"] != channel_id:
            continue
        for segment in channel["segments"]:
            if segment["segment_id"] == segment_id:
                return cast(dict[str, Any], segment)
    raise ProtocolCompilationError("package adaptation target is missing")


def _validate_visual_flash_safety(ir: InterventionIR) -> None:
    for channel in ir.channels:
        if (
            channel.delivery_mode.value != "live_output"
            or channel.modality_id not in _VISUAL_MODALITIES
        ):
            continue
        declared_units = {
            (segment.quantity_id, segment.target.unit_ucum) for segment in channel.segments
        }
        unsupported = declared_units - _SUPPORTED_VISUAL_LUMINANCE_UNITS
        if unsupported:
            qty, unit = sorted(unsupported)[0]
            raise ProtocolCompilationError(
                f"compiled visual channel {channel.channel_id} uses unsupported quantity "
                f"{qty!r} ({unit!r}); live visual flash screening requires luminance (cd/m2) "
                "or relative_luminance (1)"
            )
        if len(declared_units) > 1:
            raise ProtocolCompilationError(
                f"compiled visual channel {channel.channel_id} mixes incompatible luminance "
                "units across segments"
            )
        timeline = screen_flash_timeline(
            [(segment.duration_ns, float(segment.target.value)) for segment in channel.segments]
        )
        if not timeline.exceeds_general_flash_limit:
            continue
        if not timeline.periodic:
            raise ProtocolCompilationError(
                f"compiled visual channel {channel.channel_id} exceeds 3 flashes/s without "
                "a single strictly periodic pulse train"
            )
        if timeline.cycle_hz < MINIMUM_QUALIFIED_GAMMA_HZ:
            raise ProtocolCompilationError(
                f"compiled visual channel {channel.channel_id} repeats at "
                f"{timeline.cycle_hz:.1f} Hz inside the (3, 30) Hz photoparoxysmal "
                "provocation band"
            )


def _digest(value: Any) -> str:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


__all__ = ["ProtocolCompilationError", "compile_protocol_package"]
