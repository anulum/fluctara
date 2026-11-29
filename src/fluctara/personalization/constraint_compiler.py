# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personal Constraint Compiler
"""Deterministic selection that can only narrow authenticated package bounds."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from fluctara.context.contracts import ContextValueState, ReadinessInputState
from fluctara.contracts.capability import CalibrationState, canonical_capability_json
from fluctara.contracts.programme_catalogue import ProgrammeLifecycle, programme_catalogue_digest
from fluctara.contracts.protocol_package import (
    AdaptationProposal,
    ProposalSource,
    ProtocolCompilationRequest,
    ProtocolCompilationResult,
)
from fluctara.contracts.qualification import QualificationClaim
from fluctara.profiles.contracts import ProfileValueState
from fluctara.protocol_compiler import ProtocolCompilationError, compile_protocol_package

from .constraint_contracts import (
    CompiledRoute,
    ConstraintCandidate,
    ConstraintExplanation,
    EnvironmentalBedSelection,
    ExcludedOption,
    PersonalConstraintInput,
    PersonalConstraintResult,
    ScalarEnvelope,
)
from .substitution_contracts import AccessibilitySubstitutionRecipe, AlternativePreference
from .substitution_selection import (
    build_substitution_decisions,
    select_substitution_recipes,
)


class PersonalConstraintCompilationError(ValueError):
    """No safe deterministic personal constraint result can be emitted."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code


@dataclass(frozen=True)
class _CompiledCandidate:
    candidate: ConstraintCandidate
    qualification: QualificationClaim
    compilation: ProtocolCompilationResult
    bed: EnvironmentalBedSelection | None
    preference_rank: int
    substitution_recipes: tuple[AccessibilitySubstitutionRecipe, ...]


_AUDIO_MODALITIES = frozenset({"audio_air", "audio_bone"})
_TACTILE_MODALITIES = frozenset({"tactile_local", "vibration_hand_arm", "vibration_whole_body"})
_VISUAL_MODALITIES = frozenset({"visual_display", "optical_emitter"})
_GENTLE_DISALLOWED_TAGS = frozenset({"high_sensory_load", "motion", "visual_pulse"})


def compile_personal_constraints(request: PersonalConstraintInput) -> PersonalConstraintResult:
    """Select and compile one candidate without expanding any safety envelope."""

    _validate_global_inputs(request)
    profile = {field.field_id: field for field in request.profile.fields}
    context = {field.field_id: field for field in request.readiness.fields}
    qualifications = {claim.qualification_id: claim for claim in request.qualifications}
    profile_sha256 = _digest(request.profile)
    context_sha256 = _digest(request.readiness)
    programme_sha256 = programme_catalogue_digest(request.programme)
    warnings = _input_warnings(request)
    explanations = _base_explanations(request, warnings)
    excluded: list[ExcludedOption] = []
    compiled: list[_CompiledCandidate] = []

    for candidate in sorted(request.candidates, key=lambda item: item.candidate_id):
        reasons = _candidate_rejections(request, candidate, profile, context)
        substitution_recipes, substitution_reasons = select_substitution_recipes(
            request.substitution_atlas,
            candidate,
            _profile_value(profile, "FLD-ACCESS-ALTERNATIVE"),
            request.compile_at,
            request.readiness.contraindication_refs,
        )
        reasons.extend(substitution_reasons)
        qualification = qualifications.get(candidate.qualification_id)
        if qualification is None:
            reasons.append("qualification_not_loaded")
        bed, bed_reasons = _environmental_bed(request, candidate)
        reasons.extend(bed_reasons)
        if reasons:
            excluded.append(_excluded(candidate, reasons))
            continue
        assert qualification is not None
        proposals = _adaptation_proposals(request, candidate, profile, bed, substitution_recipes)
        try:
            compilation = compile_protocol_package(
                ProtocolCompilationRequest(
                    package=candidate.package,
                    profile_sha256=profile_sha256,
                    context_sha256=context_sha256,
                    compile_at=request.compile_at,
                    capability=request.capability,
                    qualification=qualification,
                    proposals=proposals,
                )
            )
        except ProtocolCompilationError:
            excluded.append(_excluded(candidate, ["safety_or_qualification_rejected"]))
            continue
        compiled.append(
            _CompiledCandidate(
                candidate=candidate,
                qualification=qualification,
                compilation=compilation,
                bed=bed,
                preference_rank=_accessibility_rank(candidate, profile),
                substitution_recipes=substitution_recipes,
            )
        )

    if not compiled:
        raise PersonalConstraintCompilationError(
            "no_safe_candidate",
            "no candidate satisfied the current personal, runtime, and safety constraints",
        )
    selected = min(
        compiled,
        key=lambda item: (
            item.preference_rank,
            item.candidate.priority,
            item.candidate.candidate_id,
        ),
    )
    for item in compiled:
        if item is not selected:
            excluded.append(_excluded(item.candidate, ["lower_deterministic_rank"]))
    excluded.sort(key=lambda item: item.candidate_id)
    explanations.extend(_selection_explanations(request, selected))
    routes = _routes(selected.compilation)
    envelopes = _scalar_envelopes(selected)
    calibration = tuple(
        sorted(
            {
                channel.route.calibration_ref
                for channel in selected.compilation.ir.channels
                if channel.route is not None
            }
        )
    )
    modalities = tuple(sorted({item.modality_id for item in routes}))
    substitutions = tuple(sorted(selected.candidate.substitution_for))
    substitution_decisions = build_substitution_decisions(
        request.substitution_atlas,
        selected.candidate,
        selected.compilation,
        selected.substitution_recipes,
    )
    constraint_payload = {
        "personal_input_sha256": _decision_input_digest(request),
        "selected_candidate_id": selected.candidate.candidate_id,
        "programme_sha256": programme_sha256,
        "profile_sha256": profile_sha256,
        "context_sha256": context_sha256,
        "compile_at": request.compile_at.isoformat(),
        "compilation_inputs_sha256": selected.compilation.inputs_sha256,
        "excluded_options": [item.model_dump(mode="json") for item in excluded],
        "warnings": list(warnings),
    }
    return PersonalConstraintResult(
        selected_candidate_id=selected.candidate.candidate_id,
        programme_id=request.programme.programme_id,
        programme_version=request.programme.version,
        profile_revision=request.profile.revision,
        context_revision=request.readiness.revision,
        capability_id=request.capability.descriptor_id,
        capability_revision=request.capability.revision,
        qualification_id=selected.qualification.qualification_id,
        qualification_version=selected.qualification.version,
        compile_at=request.compile_at,
        programme_sha256=programme_sha256,
        profile_sha256=profile_sha256,
        context_sha256=context_sha256,
        constraint_sha256=_digest(constraint_payload),
        modalities=modalities,
        routes=routes,
        scalar_envelopes=envelopes,
        duration_ns=selected.compilation.ir.timing.duration_ns,
        environmental_bed=selected.bed,
        substitutions=substitutions,
        substitution_decisions=substitution_decisions,
        calibration_requirements=calibration,
        warnings=warnings,
        excluded_options=tuple(excluded),
        explanation=tuple(explanations),
        compilation=selected.compilation,
    )


def _validate_global_inputs(request: PersonalConstraintInput) -> None:
    if request.programme.lifecycle is not ProgrammeLifecycle.ACTIVE:
        raise PersonalConstraintCompilationError(
            "programme_not_active", "the exact programme version is not active"
        )
    if request.profile.purpose_id != "PUR-PERSONALISE":
        raise PersonalConstraintCompilationError(
            "profile_purpose_mismatch", "profile disclosure is not authorised for personalization"
        )
    if request.readiness.state is ReadinessInputState.BLOCKED:
        raise PersonalConstraintCompilationError(
            "readiness_blocked", "stop, contraindication, or self-report blocks compilation"
        )
    if request.readiness.state is ReadinessInputState.INSUFFICIENT:
        raise PersonalConstraintCompilationError(
            "readiness_insufficient", "required live context is missing or unusable"
        )
    context = {field.field_id: field for field in request.readiness.fields}
    capability_digest = context.get("CTX-DEVICE-CAPABILITIES")
    if capability_digest is not None and capability_digest.state is ContextValueState.VALUE:
        expected = (
            "sha256:"
            + hashlib.sha256(canonical_capability_json(request.capability).encode()).hexdigest()
        )
        if capability_digest.value != expected:
            raise PersonalConstraintCompilationError(
                "capability_context_conflict",
                "live context references a different capability descriptor",
            )
    setup = context.get("CTX-SETUP-STATE")
    if (
        setup is not None
        and setup.state is ContextValueState.VALUE
        and setup.value
        in {
            "unavailable",
            "unverified",
        }
    ):
        raise PersonalConstraintCompilationError(
            "setup_not_qualified", "current setup state cannot support live compilation"
        )


def _candidate_rejections(
    request: PersonalConstraintInput,
    candidate: ConstraintCandidate,
    profile: dict[str, Any],
    context: dict[str, Any],
) -> list[str]:
    reasons: list[str] = []
    if (
        candidate.programme_id != request.programme.programme_id
        or candidate.programme_version != request.programme.version
    ):
        reasons.append("programme_binding_mismatch")
    package_binding = f"package-sha256:{candidate.package.package_sha256}"
    if package_binding not in request.programme.compatibility:
        reasons.append("programme_package_digest_unbound")
    for field_id in candidate.required_profile_field_ids:
        field = profile.get(field_id)
        if field is None or field.state is not ProfileValueState.VALUE:
            reasons.append("required_profile_input_unavailable")
            break
    for field_id in candidate.required_context_field_ids:
        field = context.get(field_id)
        if field is None or field.state is not ContextValueState.VALUE:
            reasons.append("required_context_input_unavailable")
            break
    modalities = {
        channel.modality_id
        for channel in candidate.package.ir_template.channels
        if channel.delivery_mode.value == "live_output"
    }
    if _profile_value(profile, "FLD-TACTILE-ENABLED") == "disabled" and (
        modalities & _TACTILE_MODALITIES
    ):
        reasons.append("profile_tactile_disabled")
    if _profile_value(profile, "FLD-THERMAL-ENABLED") == "disabled" and (
        "thermal_contact" in modalities
    ):
        reasons.append("profile_thermal_disabled")
    if _profile_value(profile, "FLD-VIS-MOTION") == "reduce" and (
        "motion" in candidate.sensory_tags or "vestibular_motion" in modalities
    ):
        reasons.append("profile_reduced_motion")
    if _profile_value(profile, "FLD-AUD-BINAURAL") == "avoid" and (
        "binaural" in candidate.sensory_tags
    ):
        reasons.append("profile_binaural_avoid")
    alternative_preference = _profile_value(profile, "FLD-ACCESS-ALTERNATIVE")
    if alternative_preference == "monaural" and "binaural" in candidate.sensory_tags:
        reasons.append("profile_monaural_required")
    if alternative_preference == "gentle" and (
        bool(modalities & _VISUAL_MODALITIES)
        or bool(set(candidate.sensory_tags) & _GENTLE_DISALLOWED_TAGS)
    ):
        reasons.append("profile_gentle_sensory_load_exceeded")
    activity = _context_value(context, "CTX-ACTIVITY")
    if activity is not None and activity not in candidate.allowed_activity:
        reasons.append("activity_not_supported")
    noise = _context_value(context, "CTX-ENV-NOISE")
    if noise is not None and noise not in candidate.allowed_environment_noise:
        reasons.append("environment_noise_not_supported")
    light = _context_value(context, "CTX-ENV-LIGHT")
    if light is not None and light not in candidate.allowed_environment_light:
        reasons.append("environment_light_not_supported")
    reasons.extend(_calibration_rejections(request, candidate))
    return reasons


def _calibration_rejections(
    request: PersonalConstraintInput, candidate: ConstraintCandidate
) -> list[str]:
    channels = {channel.channel_id: channel for channel in request.capability.channels}
    ir_channels = {
        channel.channel_id: channel for channel in candidate.package.ir_template.channels
    }
    for binding in candidate.package.compatibility.bindings:
        capability_channel = channels.get(binding.capability_channel_id)
        ir_channel = ir_channels[binding.ir_channel_id]
        if capability_channel is None:
            return ["capability_channel_unavailable"]
        calibration = capability_channel.calibration
        if ir_channel.route is not None and calibration.state is not CalibrationState.CURRENT:
            return ["calibration_not_current"]
        if (
            calibration.state is CalibrationState.CURRENT
            and ir_channel.route is not None
            and calibration.calibration_id != ir_channel.route.calibration_ref
        ):
            return ["calibration_reference_mismatch"]
    return []


def _environmental_bed(
    request: PersonalConstraintInput, candidate: ConstraintCandidate
) -> tuple[EnvironmentalBedSelection | None, list[str]]:
    requested = request.requested_environment_bed
    if requested is None:
        return None, []
    option = next(
        (item for item in candidate.environmental_beds if item.bed_id == requested.bed_id),
        None,
    )
    if option is None:
        return None, ["environmental_bed_not_supported"]
    if requested.mix_level > option.maximum_mix_level:
        return None, ["environmental_bed_mix_exceeds_envelope"]
    return (
        EnvironmentalBedSelection(
            bed_id=option.bed_id,
            asset_id=option.asset_id,
            mix_level=requested.mix_level,
            maximum_mix_level=option.maximum_mix_level,
        ),
        [],
    )


def _adaptation_proposals(
    request: PersonalConstraintInput,
    candidate: ConstraintCandidate,
    profile: dict[str, Any],
    bed: EnvironmentalBedSelection | None,
    substitution_recipes: tuple[AccessibilitySubstitutionRecipe, ...] = (),
) -> tuple[AdaptationProposal, ...]:
    intensity_preference = _profile_value(profile, "FLD-PREF-INTENSITY")
    gentle_requested = _profile_value(profile, "FLD-ACCESS-ALTERNATIVE") == "gentle" or any(
        recipe.requested_preference is AlternativePreference.GENTLE
        for recipe in substitution_recipes
    )
    conservative = (
        request.readiness.state is ReadinessInputState.CAUTION
        or intensity_preference == "conservative"
        or gentle_requested
    )
    apply_intensity_preference = conservative or intensity_preference == "standard"
    proposals: dict[str, AdaptationProposal] = {}
    if apply_intensity_preference:
        rules = {item.adaptation_id: item for item in candidate.package.allowed_adaptations}
        segment_defaults = {
            (channel.channel_id, segment.segment_id): segment.target.value
            for channel in candidate.package.ir_template.channels
            for segment in channel.segments
        }
        for item in candidate.adaptation_preferences:
            if conservative:
                narrowed = min(item.conservative_value, item.standard_value)
                # Under Gentle with no explicit intensity preference, cap at IR template baseline.
                if gentle_requested and intensity_preference is None:
                    rule = rules.get(item.adaptation_id)
                    if rule is not None:
                        baseline = segment_defaults.get((rule.channel_id, rule.segment_id))
                        if baseline is not None:
                            narrowed = min(narrowed, baseline)
                target_value = narrowed
            else:
                target_value = item.standard_value
            proposals[item.adaptation_id] = AdaptationProposal(
                adaptation_id=item.adaptation_id,
                value=target_value,
                source=(
                    ProposalSource.CONTEXT
                    if request.readiness.state is ReadinessInputState.CAUTION
                    else ProposalSource.PROFILE
                ),
            )
    if bed is not None:
        option = next(item for item in candidate.environmental_beds if item.bed_id == bed.bed_id)
        proposals[option.mix_adaptation_id] = AdaptationProposal(
            adaptation_id=option.mix_adaptation_id,
            value=bed.mix_level,
            source=ProposalSource.PROFILE,
        )
    return tuple(proposals[key] for key in sorted(proposals))


def _accessibility_rank(candidate: ConstraintCandidate, profile: dict[str, Any]) -> int:
    preference = _profile_value(profile, "FLD-ACCESS-ALTERNATIVE")
    if preference in {None, "none"}:
        return 0
    modalities = {
        channel.modality_id
        for channel in candidate.package.ir_template.channels
        if channel.delivery_mode.value == "live_output"
    }
    tags = set(candidate.sensory_tags)
    matches = (
        (preference == "visual" and bool(modalities & _VISUAL_MODALITIES))
        or (preference == "tactile" and bool(modalities & _TACTILE_MODALITIES))
        or (preference == "text" and "text" in tags)
        or (
            preference == "audio"
            and bool(modalities & _AUDIO_MODALITIES)
            and not (modalities & _VISUAL_MODALITIES)
        )
        or (preference == "bone_conduction" and "audio_bone" in modalities)
        or (
            preference == "monaural"
            and ("monaural" in tags or "spatial_am" in tags)
            and "binaural" not in tags
        )
        or (
            preference == "gentle"
            and "gentle_low_brightness" in tags
            and "zero_visual_pulse" in tags
            and not (modalities & _VISUAL_MODALITIES)
        )
    )
    return 0 if matches else 1


def _input_warnings(request: PersonalConstraintInput) -> tuple[str, ...]:
    warnings: set[str] = set()
    if request.readiness.state is ReadinessInputState.CAUTION:
        warnings.add("context_conservative_handling")
    for profile_field in request.profile.fields:
        if profile_field.state is not ProfileValueState.VALUE:
            warnings.add("profile_input_explicitly_unavailable")
    for context_field in request.readiness.fields:
        if context_field.state is not ContextValueState.VALUE:
            warnings.add("context_input_explicitly_unavailable")
    if request.readiness.expired_field_ids:
        warnings.add("expired_context_excluded")
    if request.profile.omitted_expired:
        warnings.add("expired_profile_excluded")
    setup = next(
        (field for field in request.readiness.fields if field.field_id == "CTX-SETUP-STATE"),
        None,
    )
    if setup is not None and setup.value == "limited":
        warnings.add("setup_limited")
    if request.requested_environment_bed is None:
        warnings.add("environmental_bed_off")
    return tuple(sorted(warnings))


def _base_explanations(
    request: PersonalConstraintInput, warnings: tuple[str, ...]
) -> list[ConstraintExplanation]:
    result = [
        ConstraintExplanation(
            code="safety_envelopes_preserved",
            source="qualification",
            detail="Package, capability, and qualification ceilings remain unchanged.",
        ),
        ConstraintExplanation(
            code="active_programme_exact_version",
            source="programme",
            detail="Compilation used one exact active programme version.",
        ),
    ]
    if "context_conservative_handling" in warnings:
        result.append(
            ConstraintExplanation(
                code="context_conservative_handling",
                source="context",
                detail="Caution context selected candidate-declared conservative values.",
            )
        )
    if request.requested_environment_bed is None:
        result.append(
            ConstraintExplanation(
                code="environmental_bed_off",
                source="user",
                detail="No background was selected because none was explicitly requested.",
            )
        )
    return result


def _selection_explanations(
    request: PersonalConstraintInput, selected: _CompiledCandidate
) -> list[ConstraintExplanation]:
    result = [
        ConstraintExplanation(
            code="deterministic_candidate_selected",
            source="profile",
            detail="The lowest accessibility, declared-priority, and identifier rank was selected.",
        )
    ]
    if selected.bed is not None:
        result.append(
            ConstraintExplanation(
                code="environmental_bed_explicitly_selected",
                source="user",
                detail="The requested background mix remained inside its package envelope.",
            )
        )
    if request.readiness.state is ReadinessInputState.AVAILABLE:
        result.append(
            ConstraintExplanation(
                code="live_context_available",
                source="context",
                detail="Required readiness inputs were live at the exact context revision.",
            )
        )
    for recipe in selected.substitution_recipes:
        result.append(
            ConstraintExplanation(
                code="accessibility_alternative_user_selected",
                source="user",
                detail=recipe.user_explanation,
            )
        )
    return result


def _routes(compilation: ProtocolCompilationResult) -> tuple[CompiledRoute, ...]:
    routes = []
    for channel in compilation.ir.channels:
        if channel.delivery_mode.value != "live_output":
            continue
        route = channel.route
        routes.append(
            CompiledRoute(
                channel_id=channel.channel_id,
                modality_id=channel.modality_id,
                site_id=channel.site.site_id,
                actuator_id=route.actuator_id if route is not None else None,
                physical_channel_ids=(
                    tuple(route.physical_channel_ids) if route is not None else ()
                ),
            )
        )
    return tuple(sorted(routes, key=lambda item: item.channel_id))


def _scalar_envelopes(selected: _CompiledCandidate) -> tuple[ScalarEnvelope, ...]:
    applied = {
        item.adaptation_id: item.applied_value for item in selected.compilation.applied_adaptations
    }
    result = []
    for rule in selected.candidate.package.allowed_adaptations:
        segment = next(
            segment
            for channel in selected.compilation.ir.channels
            if channel.channel_id == rule.channel_id
            for segment in channel.segments
            if segment.segment_id == rule.segment_id
        )
        result.append(
            ScalarEnvelope(
                adaptation_id=rule.adaptation_id,
                quantity_id=rule.quantity_id,
                unit_ucum=rule.unit_ucum,
                minimum=rule.minimum,
                applied=applied.get(rule.adaptation_id, segment.target.value),
                maximum=rule.maximum,
            )
        )
    return tuple(sorted(result, key=lambda item: item.adaptation_id))


def _profile_value(fields: dict[str, Any], field_id: str) -> Any | None:
    field = fields.get(field_id)
    return field.value if field is not None and field.state is ProfileValueState.VALUE else None


def _context_value(fields: dict[str, Any], field_id: str) -> Any | None:
    field = fields.get(field_id)
    return field.value if field is not None and field.state is ContextValueState.VALUE else None


def _excluded(candidate: ConstraintCandidate, reasons: list[str]) -> ExcludedOption:
    return ExcludedOption(
        candidate_id=candidate.candidate_id,
        reason_codes=tuple(sorted(set(reasons))),
    )


def _decision_input_digest(request: PersonalConstraintInput) -> str:
    payload = request.model_dump(mode="json", by_alias=True)
    payload["candidates"] = sorted(
        payload["candidates"],
        key=lambda item: item["candidate_id"],
    )
    return _digest(payload)


def _digest(value: BaseModel | dict[str, Any]) -> str:
    payload = (
        value.model_dump(mode="json", by_alias=True) if isinstance(value, BaseModel) else value
    )
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


__all__ = ["PersonalConstraintCompilationError", "compile_personal_constraints"]
