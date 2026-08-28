# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personal Constraint Compiler Unit Tests
"""Decision-table, permutation, missingness, and safety-dominance tests."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from itertools import permutations
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from fluctara.context.contracts import (
    ContextField,
    ContextValueState,
    ReadinessInputs,
    ReadinessInputState,
)
from fluctara.contracts.capability import CapabilityDescriptor
from fluctara.contracts.programme_catalogue import (
    EvidenceCeiling,
    ProgrammeLifecycle,
    ProgrammeVersion,
)
from fluctara.contracts.protocol_package import (
    LegacyProtocolPackageV0,
    ProtocolPackageV1,
    migrate_protocol_package_v0,
)
from fluctara.contracts.qualification import QualificationClaim, qualification_claim_digest
from fluctara.personalization.constraint_compiler import (
    PersonalConstraintCompilationError,
    compile_personal_constraints,
)
from fluctara.personalization.constraint_contracts import (
    AdaptationPreference,
    ConstraintCandidate,
    EnvironmentalBedOption,
    EnvironmentalBedRequest,
    PersonalConstraintInput,
)
from fluctara.personalization.substitution_atlas import load_accessibility_substitution_atlas
from fluctara.profiles.contracts import (
    ProfileField,
    ProfileValueState,
    SelectiveProfileResponse,
)

FIXTURE = Path("tests/fixtures/protocol_package_v1_examples.json")
COMPILE_AT = datetime(2026, 8, 28, 2, tzinfo=UTC)


@pytest.fixture(scope="module")
def examples() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))


def _profile_field(
    field_id: str,
    value: str | None,
    state: ProfileValueState = ProfileValueState.VALUE,
) -> ProfileField:
    return ProfileField(
        field_id=field_id,
        path=f"profile.{field_id}",
        state=state,
        value=value,
        provenance="user_entry",
        confidence="declared",
        effective_at=COMPILE_AT,
    )


def _profile(*fields: ProfileField, expired: tuple[str, ...] = ()) -> SelectiveProfileResponse:
    return SelectiveProfileResponse(
        profile_id="profile-owner",
        revision=4,
        purpose_id="PUR-PERSONALISE",
        fields=fields,
        omitted_expired=expired,
    )


def _context_field(field_id: str, value: str) -> ContextField:
    purpose = "PUR-DEVICE" if field_id.startswith(("CTX-DEVICE", "CTX-SETUP")) else "PUR-SESSION"
    return ContextField(
        field_id=field_id,
        path=f"context.{field_id}",
        purpose_id=purpose,
        state=ContextValueState.VALUE,
        value=value,
        source="self_report",
        quality="declared",
        observed_at=COMPILE_AT,
        expires_at=COMPILE_AT + timedelta(minutes=30),
    )


def _readiness(
    state: ReadinessInputState = ReadinessInputState.AVAILABLE,
    *,
    activity: str = "resting",
    expired: tuple[str, ...] = (),
    contraindications: tuple[str, ...] = (),
) -> ReadinessInputs:
    return ReadinessInputs(
        context_id="context-owner",
        revision=8,
        state=state,
        reasons=("live_context_inputs_available",),
        fields=(
            _context_field("CTX-ACTIVITY", activity),
            _context_field("CTX-SELF-REPORT", "ready"),
        ),
        missing_field_ids=(),
        expired_field_ids=expired,
        user_stop_active=state is ReadinessInputState.BLOCKED,
        contraindication_refs=contraindications,
    )


def _programme(
    lifecycle: ProgrammeLifecycle = ProgrammeLifecycle.ACTIVE,
    compatibility: tuple[str, ...] = (),
) -> ProgrammeVersion:
    return ProgrammeVersion(
        programme_id="programme.focus",
        version="1.0.0",
        name="Focus",
        description="Bounded focus programme",
        locales=("en-US",),
        compatibility=compatibility,
        evidence_ceiling=EvidenceCeiling.WELLNESS_NON_DIAGNOSTIC,
        content_sha256="1" * 64,
        lifecycle=lifecycle,
        state_revision=2,
        created_at=COMPILE_AT - timedelta(days=1),
        state_changed_at=COMPILE_AT - timedelta(hours=1),
    )


def _candidate(
    package: ProtocolPackageV1,
    candidate_id: str = "candidate.audio",
    *,
    priority: int = 100,
    sensory_tags: tuple[str, ...] = (),
    substitution_for: tuple[str, ...] = (),
    substitution_recipe_ids: tuple[str, ...] = (),
    required_profile: tuple[str, ...] = (),
    qualification_id: str = "qualification.audio.1",
) -> ConstraintCandidate:
    return ConstraintCandidate(
        candidate_id=candidate_id,
        programme_id="programme.focus",
        programme_version="1.0.0",
        qualification_id=qualification_id,
        priority=priority,
        package=package,
        sensory_tags=sensory_tags,
        substitution_for=substitution_for,
        substitution_recipe_ids=substitution_recipe_ids,
        required_profile_field_ids=required_profile,
        adaptation_preferences=(
            AdaptationPreference(
                adaptation_id="audio.pressure.target",
                conservative_value=0.01,
                standard_value=0.03,
            ),
        ),
    )


def _capability(examples: dict[str, Any]) -> CapabilityDescriptor:
    payload = deepcopy(examples["capability"])
    payload["channels"][0]["calibration"] = {
        "state": "current",
        "calibration_id": "cal-audio-1",
        "observed_at_ns": 1,
        "expires_at_ns": 9_000_000_000_000_000,
        "authority": "device_reported",
        "source_ref": "test-calibration",
    }
    return CapabilityDescriptor.model_validate(payload)


def _request(
    examples: dict[str, Any],
    *,
    profile: SelectiveProfileResponse | None = None,
    readiness: ReadinessInputs | None = None,
    candidates: tuple[ConstraintCandidate, ...] | None = None,
    capability: CapabilityDescriptor | None = None,
    qualifications: tuple[QualificationClaim, ...] | None = None,
    lifecycle: ProgrammeLifecycle = ProgrammeLifecycle.ACTIVE,
    bed: EnvironmentalBedRequest | None = None,
) -> PersonalConstraintInput:
    package = ProtocolPackageV1.model_validate(examples["package_v1"])
    selected_candidates = candidates or (_candidate(package),)
    bindings = tuple(
        sorted(
            {
                f"package-sha256:{candidate.package.package_sha256}"
                for candidate in selected_candidates
            }
        )
    )
    return PersonalConstraintInput(
        programme=_programme(lifecycle, bindings),
        profile=profile or _profile(),
        readiness=readiness or _readiness(),
        capability=capability or _capability(examples),
        qualifications=qualifications
        or (QualificationClaim.model_validate(examples["qualification"]),),
        substitution_atlas=load_accessibility_substitution_atlas(),
        compile_at=COMPILE_AT,
        candidates=selected_candidates,
        requested_environment_bed=bed,
    )


def _visual_package(examples: dict[str, Any]) -> ProtocolPackageV1:
    payload = deepcopy(examples["legacy_v0"])
    payload["package_id"] = "package.visual.focus"
    compatibility = payload["compatibility"]
    compatibility["bindings"][0]["capability_channel_id"] = "visual.output"
    channel = payload["ir_template"]["channels"][0]
    channel["modality_id"] = "visual_display"
    channel["site"] = {
        "site_id": "eyes",
        "laterality": "bilateral",
        "placement": "display",
        "reference_frame": "subject",
    }
    channel["route"] = {
        "device_profile_id": "device.audio.1",
        "setup_profile_id": "setup-visual-1",
        "actuator_id": "display",
        "physical_channel_ids": ["visual.output"],
        "calibration_ref": "cal-visual-1",
    }
    rule = payload["allowed_adaptations"][0]
    rule.update(
        {
            "adaptation_id": "visual.luminance.target",
            "quantity_id": "luminance",
            "unit_ucum": "cd/m2",
            "minimum": 0.0,
            "maximum": 100.0,
        }
    )
    channel["segments"][0].update(
        {
            "quantity_id": "luminance",
            "target": {"value": 20.0, "unit_ucum": "cd/m2"},
        }
    )
    channel["limits"][0].update(
        {
            "quantity_id": "luminance",
            "unit_ucum": "cd/m2",
            "minimum": 0.0,
            "maximum": 100.0,
        }
    )
    return migrate_protocol_package_v0(LegacyProtocolPackageV0.model_validate(payload))


def _multimodal_capability(examples: dict[str, Any]) -> CapabilityDescriptor:
    payload = _capability(examples).model_dump(mode="json", by_alias=True)
    visual = deepcopy(payload["channels"][0])
    visual.update(
        {
            "channel_id": "visual.output",
            "modality_id": "visual_display",
            "site_ids": ["eyes"],
            "calibration": {
                "state": "current",
                "calibration_id": "cal-visual-1",
                "observed_at_ns": 1,
                "expires_at_ns": 9_000_000_000_000_000,
                "authority": "device_reported",
                "source_ref": "visual-test-calibration",
            },
        }
    )
    payload["channels"].append(visual)
    return CapabilityDescriptor.model_validate(payload)


def _visual_qualification(examples: dict[str, Any]) -> QualificationClaim:
    source = QualificationClaim.model_validate(examples["qualification"])
    target = source.target.model_copy(
        update={
            "site_ids": ("eyes",),
            "protocol_id": "package.visual.focus",
            "actuator_ids": ("display",),
        }
    )
    claim = source.model_copy(
        update={
            "qualification_id": "qualification.visual.1",
            "target": target,
            "claim_sha256": "0" * 64,
        }
    )
    digest = qualification_claim_digest(
        qualification_id=claim.qualification_id,
        version=claim.version,
        target=claim.target,
        status=claim.status,
        evidence=claim.evidence,
        limitations=claim.limitations,
        expires_at=claim.expires_at,
        created_at=claim.created_at,
        operator_id=claim.operator_id,
        previous_claim_sha256=claim.previous_claim_sha256,
    )
    return claim.model_copy(update={"claim_sha256": digest})


def _text_package(examples: dict[str, Any]) -> ProtocolPackageV1:
    payload = deepcopy(examples["legacy_v0"])
    payload["package_id"] = "package.text.focus"
    channel = payload["ir_template"]["channels"][0]
    channel.update(
        {
            "delivery_mode": "non_actuating_artifact",
            "qualification_state": "unqualified_output",
            "route": None,
            "command_ttl_ns": None,
        }
    )
    payload["compatibility"]["bindings"] = []
    return migrate_protocol_package_v0(LegacyProtocolPackageV0.model_validate(payload))


def _text_qualification(examples: dict[str, Any]) -> QualificationClaim:
    source = QualificationClaim.model_validate(examples["qualification"])
    claim = source.model_copy(
        update={
            "qualification_id": "qualification.text.1",
            "target": source.target.model_copy(update={"protocol_id": "package.text.focus"}),
            "claim_sha256": "0" * 64,
        }
    )
    digest = qualification_claim_digest(
        qualification_id=claim.qualification_id,
        version=claim.version,
        target=claim.target,
        status=claim.status,
        evidence=claim.evidence,
        limitations=claim.limitations,
        expires_at=claim.expires_at,
        created_at=claim.created_at,
        operator_id=claim.operator_id,
        previous_claim_sha256=claim.previous_claim_sha256,
    )
    return claim.model_copy(update={"claim_sha256": digest})


def test_same_inputs_and_candidate_permutations_are_byte_deterministic(
    examples: dict[str, Any],
) -> None:
    """Candidate input order is not a hidden decision input."""

    package = ProtocolPackageV1.model_validate(examples["package_v1"])
    candidates = (
        _candidate(package, "candidate.z", priority=30),
        _candidate(package, "candidate.a", priority=10),
        _candidate(package, "candidate.m", priority=20),
    )
    outputs = [
        compile_personal_constraints(_request(examples, candidates=order))
        for order in permutations(candidates)
    ]
    assert {item.selected_candidate_id for item in outputs} == {"candidate.a"}
    assert len({item.model_dump_json(by_alias=True) for item in outputs}) == 1


@pytest.mark.parametrize(
    ("conservative", "standard"),
    [(0.0, 0.0), (0.0, 0.04), (0.01, 0.03), (0.039, 0.04)],
)
def test_caution_never_increases_candidate_declared_intensity(
    examples: dict[str, Any], conservative: float, standard: float
) -> None:
    """A safety-caution input is monotone toward the conservative value."""

    package = ProtocolPackageV1.model_validate(examples["package_v1"])
    candidate = _candidate(package).model_copy(
        update={
            "adaptation_preferences": (
                AdaptationPreference(
                    adaptation_id="audio.pressure.target",
                    conservative_value=conservative,
                    standard_value=standard,
                ),
            )
        }
    )
    available = (
        compile_personal_constraints(
            _request(
                examples,
                profile=_profile(_profile_field("FLD-PREF-INTENSITY", "standard")),
                candidates=(candidate,),
            )
        )
        .scalar_envelopes[0]
        .applied
    )
    caution = (
        compile_personal_constraints(
            _request(
                examples,
                readiness=_readiness(ReadinessInputState.CAUTION),
                candidates=(candidate,),
            )
        )
        .scalar_envelopes[0]
        .applied
    )
    assert caution == conservative
    assert available == standard
    assert caution <= available


@pytest.mark.parametrize(
    ("state", "code"),
    [
        (ReadinessInputState.BLOCKED, "readiness_blocked"),
        (ReadinessInputState.INSUFFICIENT, "readiness_insufficient"),
    ],
)
def test_safety_dominance_emits_no_ir(
    examples: dict[str, Any], state: ReadinessInputState, code: str
) -> None:
    with pytest.raises(PersonalConstraintCompilationError) as caught:
        compile_personal_constraints(_request(examples, readiness=_readiness(state)))
    assert caught.value.code == code


def test_unknown_required_profile_and_unsupported_hardware_fail_closed(
    examples: dict[str, Any],
) -> None:
    package = ProtocolPackageV1.model_validate(examples["package_v1"])
    unknown_profile = _profile(
        _profile_field(
            "FLD-AUD-BINAURAL",
            None,
            ProfileValueState.UNKNOWN,
        )
    )
    required = _candidate(
        package,
        required_profile=("FLD-AUD-BINAURAL",),
    )
    with pytest.raises(PersonalConstraintCompilationError, match="no candidate"):
        compile_personal_constraints(
            _request(examples, profile=unknown_profile, candidates=(required,))
        )
    optional_unknown = compile_personal_constraints(_request(examples, profile=unknown_profile))
    assert optional_unknown.scalar_envelopes[0].applied == 0.02
    assert "profile_input_explicitly_unavailable" in optional_unknown.warnings

    unavailable = _capability(examples).model_dump(mode="json", by_alias=True)
    unavailable["state"] = "disconnected"
    with pytest.raises(PersonalConstraintCompilationError, match="no candidate"):
        compile_personal_constraints(
            _request(
                examples,
                capability=CapabilityDescriptor.model_validate(unavailable),
            )
        )


def test_conflicting_projected_fields_are_rejected(examples: dict[str, Any]) -> None:
    duplicate = _profile(
        _profile_field("FLD-AUD-BINAURAL", "low"),
        _profile_field("FLD-AUD-BINAURAL", "high"),
    )
    with pytest.raises(ValidationError, match="conflicting field states"):
        _request(examples, profile=duplicate)


def test_profile_exclusions_and_accessibility_substitution_are_explicit(
    examples: dict[str, Any],
) -> None:
    package = ProtocolPackageV1.model_validate(examples["package_v1"])
    visual_package = _visual_package(examples)
    avoided = _candidate(package, "candidate.binaural", priority=0, sensory_tags=("binaural",))
    ordinary = _candidate(package, "candidate.audio", priority=1)
    visual = ConstraintCandidate(
        candidate_id="candidate.visual-substitution",
        programme_id="programme.focus",
        programme_version="1.0.0",
        qualification_id="qualification.visual.1",
        priority=100,
        package=visual_package,
        substitution_for=("audio_air",),
        substitution_recipe_ids=("alternative.audio-to-visual",),
        adaptation_preferences=(
            AdaptationPreference(
                adaptation_id="visual.luminance.target",
                conservative_value=10.0,
                standard_value=20.0,
            ),
        ),
    )
    profile = _profile(
        _profile_field("FLD-AUD-BINAURAL", "avoid"),
        _profile_field("FLD-ACCESS-ALTERNATIVE", "visual"),
    )
    result = compile_personal_constraints(
        _request(
            examples,
            profile=profile,
            candidates=(ordinary, avoided, visual),
            capability=_multimodal_capability(examples),
            qualifications=(
                QualificationClaim.model_validate(examples["qualification"]),
                _visual_qualification(examples),
            ),
        )
    )
    assert result.selected_candidate_id == "candidate.visual-substitution"
    assert result.modalities == ("visual_display",)
    assert result.substitutions == ("audio_air",)
    assert len(result.substitution_decisions) == 1
    decision = result.substitution_decisions[0]
    assert decision.recipe_id == "alternative.audio-to-visual"
    assert decision.target_modality_ids == ("visual_display",)
    assert decision.requested_preference.value == "visual"
    assert decision.evidence_label.value == "engineering_contract_only"
    assert decision.uncertainty == "unquantified"
    assert decision.outcome_equivalence is False
    assert "not equivalent" in decision.user_explanation
    assert any(
        item.code == "accessibility_alternative_user_selected" and "not equivalent" in item.detail
        for item in result.explanation
    )
    exclusions = {item.candidate_id: item.reason_codes for item in result.excluded_options}
    assert exclusions["candidate.binaural"] == ("profile_binaural_avoid",)
    assert exclusions["candidate.audio"] == ("lower_deterministic_rank",)


def test_non_stimulatory_text_alternative_emits_no_live_route(
    examples: dict[str, Any],
) -> None:
    candidate = ConstraintCandidate(
        candidate_id="candidate.text-substitution",
        programme_id="programme.focus",
        programme_version="1.0.0",
        qualification_id="qualification.text.1",
        priority=0,
        package=_text_package(examples),
        sensory_tags=("non_stimulatory", "text"),
        substitution_for=("audio_air",),
        substitution_recipe_ids=("alternative.sensory-to-text",),
    )
    result = compile_personal_constraints(
        _request(
            examples,
            profile=_profile(_profile_field("FLD-ACCESS-ALTERNATIVE", "text")),
            candidates=(candidate,),
            qualifications=(_text_qualification(examples),),
        )
    )
    assert result.modalities == ()
    assert result.routes == ()
    assert result.substitution_decisions[0].target_modality_ids == ()
    assert result.substitution_decisions[0].sensory_load.value == "none"
    assert result.substitution_decisions[0].outcome_equivalence is False


def test_substitution_is_not_selected_without_explicit_user_preference(
    examples: dict[str, Any],
) -> None:
    package = ProtocolPackageV1.model_validate(examples["package_v1"])
    visual = ConstraintCandidate(
        candidate_id="candidate.visual-substitution",
        programme_id="programme.focus",
        programme_version="1.0.0",
        qualification_id="qualification.visual.1",
        priority=0,
        package=_visual_package(examples),
        substitution_for=("audio_air",),
        substitution_recipe_ids=("alternative.audio-to-visual",),
    )
    result = compile_personal_constraints(
        _request(
            examples,
            candidates=(_candidate(package), visual),
            capability=_multimodal_capability(examples),
            qualifications=(
                QualificationClaim.model_validate(examples["qualification"]),
                _visual_qualification(examples),
            ),
        )
    )
    assert result.selected_candidate_id == "candidate.audio"
    exclusions = {item.candidate_id: item.reason_codes for item in result.excluded_options}
    assert exclusions["candidate.visual-substitution"] == ("substitution_not_requested",)


def test_substitution_recipe_must_exist_in_the_reviewed_atlas(
    examples: dict[str, Any],
) -> None:
    visual = ConstraintCandidate(
        candidate_id="candidate.visual-substitution",
        programme_id="programme.focus",
        programme_version="1.0.0",
        qualification_id="qualification.visual.1",
        package=_visual_package(examples),
        substitution_for=("audio_air",),
        substitution_recipe_ids=("alternative.absent",),
    )
    with pytest.raises(PersonalConstraintCompilationError, match="no candidate"):
        compile_personal_constraints(
            _request(
                examples,
                profile=_profile(_profile_field("FLD-ACCESS-ALTERNATIVE", "visual")),
                candidates=(visual,),
                capability=_multimodal_capability(examples),
                qualifications=(_visual_qualification(examples),),
            )
        )


def test_substitution_contraindication_conflict_fails_closed(
    examples: dict[str, Any],
) -> None:
    visual = ConstraintCandidate(
        candidate_id="candidate.visual-substitution",
        programme_id="programme.focus",
        programme_version="1.0.0",
        qualification_id="qualification.visual.1",
        package=_visual_package(examples),
        substitution_for=("audio_air",),
        substitution_recipe_ids=("alternative.audio-to-visual",),
    )
    with pytest.raises(PersonalConstraintCompilationError, match="no candidate"):
        compile_personal_constraints(
            _request(
                examples,
                profile=_profile(_profile_field("FLD-ACCESS-ALTERNATIVE", "visual")),
                readiness=_readiness(
                    contraindications=("contraindication.visual_modulation_avoid",)
                ),
                candidates=(visual,),
                capability=_multimodal_capability(examples),
                qualifications=(_visual_qualification(examples),),
            )
        )


def test_substitution_recipe_source_and_target_must_match_candidate(
    examples: dict[str, Any],
) -> None:
    package = ProtocolPackageV1.model_validate(examples["package_v1"])
    mismatched = _candidate(
        package,
        "candidate.mismatched-substitution",
        substitution_for=("visual_display",),
        substitution_recipe_ids=("alternative.audio-to-visual",),
    )
    with pytest.raises(PersonalConstraintCompilationError, match="no candidate"):
        compile_personal_constraints(
            _request(
                examples,
                profile=_profile(_profile_field("FLD-ACCESS-ALTERNATIVE", "visual")),
                candidates=(mismatched,),
            )
        )


@pytest.mark.parametrize(
    ("case_id", "preference", "recipe_id", "sensory_tags", "policy_digest", "reason"),
    [
        (
            "preference",
            "tactile",
            "alternative.audio-to-visual",
            (),
            None,
            "substitution_preference_mismatch",
        ),
        (
            "live-text",
            "text",
            "alternative.sensory-to-text",
            ("non_stimulatory", "text"),
            None,
            "substitution_non_stimulatory_live_target",
        ),
        (
            "missing-tag",
            "text",
            "alternative.sensory-to-text",
            (),
            None,
            "substitution_target_tag_missing",
        ),
        (
            "policy",
            "visual",
            "alternative.audio-to-visual",
            (),
            "0" * 64,
            "substitution_policy_mismatch",
        ),
    ],
)
def test_substitution_preference_target_tag_and_policy_mismatches_are_explained(
    examples: dict[str, Any],
    case_id: str,
    preference: str,
    recipe_id: str,
    sensory_tags: tuple[str, ...],
    policy_digest: str | None,
    reason: str,
) -> None:
    source = deepcopy(examples)
    if policy_digest is not None:
        source["legacy_v0"]["ir_template"]["policy_refs"][0]["policy_digest"] = (
            f"sha256:{policy_digest}"
        )
    visual = ConstraintCandidate(
        candidate_id=f"candidate.visual-{case_id}",
        programme_id="programme.focus",
        programme_version="1.0.0",
        qualification_id="qualification.visual.1",
        priority=0,
        package=_visual_package(source),
        sensory_tags=sensory_tags,
        substitution_for=("audio_air",),
        substitution_recipe_ids=(recipe_id,),
    )
    audio_package = ProtocolPackageV1.model_validate(examples["package_v1"])
    result = compile_personal_constraints(
        _request(
            examples,
            profile=_profile(_profile_field("FLD-ACCESS-ALTERNATIVE", preference)),
            candidates=(visual, _candidate(audio_package)),
            capability=_multimodal_capability(examples),
            qualifications=(
                QualificationClaim.model_validate(examples["qualification"]),
                _visual_qualification(examples),
            ),
        )
    )
    exclusions = {item.candidate_id: item.reason_codes for item in result.excluded_options}
    assert reason in exclusions[visual.candidate_id]


def _environment_package(
    examples: dict[str, Any], *, default_mix: float = 0.0
) -> ProtocolPackageV1:
    payload = deepcopy(examples["legacy_v0"])
    payload["assets"] = [
        {
            "asset_id": "bed.rain",
            "media_type": "audio/wav",
            "sha256": "9" * 64,
            "size_bytes": 1,
        }
    ]
    rule = payload["allowed_adaptations"][0]
    rule.update(
        {
            "adaptation_id": "environment.mix",
            "quantity_id": "mix_fraction",
            "unit_ucum": "1",
            "minimum": 0.0,
            "maximum": 0.4,
        }
    )
    segment = payload["ir_template"]["channels"][0]["segments"][0]
    segment.update(
        {
            "quantity_id": "mix_fraction",
            "target": {"value": default_mix, "unit_ucum": "1"},
        }
    )
    limit = payload["ir_template"]["channels"][0]["limits"][0]
    limit.update(
        {
            "quantity_id": "mix_fraction",
            "unit_ucum": "1",
            "minimum": 0.0,
            "maximum": 0.4,
        }
    )
    return migrate_protocol_package_v0(LegacyProtocolPackageV0.model_validate(payload))


def test_environment_bed_is_off_by_default_and_bounded_when_explicit(
    examples: dict[str, Any],
) -> None:
    package = _environment_package(examples)
    candidate = ConstraintCandidate(
        candidate_id="candidate.rain",
        programme_id="programme.focus",
        programme_version="1.0.0",
        qualification_id="qualification.audio.1",
        package=package,
        environmental_beds=(
            EnvironmentalBedOption(
                bed_id="rain",
                asset_id="bed.rain",
                mix_adaptation_id="environment.mix",
                maximum_mix_level=0.25,
            ),
        ),
    )
    off = compile_personal_constraints(_request(examples, candidates=(candidate,)))
    assert off.environmental_bed is None
    assert off.scalar_envelopes[0].applied == 0.0
    assert "environmental_bed_off" in off.warnings

    on = compile_personal_constraints(
        _request(
            examples,
            candidates=(candidate,),
            bed=EnvironmentalBedRequest(bed_id="rain", mix_level=0.2),
        )
    )
    assert on.environmental_bed is not None
    assert on.environmental_bed.mix_level == 0.2
    assert on.scalar_envelopes[0].applied == 0.2
    with pytest.raises(PersonalConstraintCompilationError, match="no candidate"):
        compile_personal_constraints(
            _request(
                examples,
                candidates=(candidate,),
                bed=EnvironmentalBedRequest(bed_id="rain", mix_level=0.3),
            )
        )

    with pytest.raises(ValidationError, match="template must default to off"):
        ConstraintCandidate(
            candidate_id="candidate.autoplay",
            programme_id="programme.focus",
            programme_version="1.0.0",
            qualification_id="qualification.audio.1",
            package=_environment_package(examples, default_mix=0.1),
            environmental_beds=candidate.environmental_beds,
        )


def test_expiry_and_calibration_failures_are_never_silent(examples: dict[str, Any]) -> None:
    profile = _profile(expired=("FLD-PREF-INTENSITY",))
    readiness = _readiness(expired=("CTX-ENV-NOISE",))
    result = compile_personal_constraints(_request(examples, profile=profile, readiness=readiness))
    assert {"expired_profile_excluded", "expired_context_excluded"} <= set(result.warnings)

    mismatched = _capability(examples).model_dump(mode="json", by_alias=True)
    mismatched["channels"][0]["calibration"]["calibration_id"] = "cal-other"
    with pytest.raises(PersonalConstraintCompilationError, match="no candidate"):
        compile_personal_constraints(
            _request(
                examples,
                capability=CapabilityDescriptor.model_validate(mismatched),
            )
        )


def test_inactive_programme_and_out_of_envelope_preference_are_rejected(
    examples: dict[str, Any],
) -> None:
    with pytest.raises(PersonalConstraintCompilationError) as caught:
        compile_personal_constraints(_request(examples, lifecycle=ProgrammeLifecycle.WITHDRAWN))
    assert caught.value.code == "programme_not_active"
    unbound = _request(examples)
    unbound = unbound.model_copy(
        update={"programme": unbound.programme.model_copy(update={"compatibility": ()})}
    )
    with pytest.raises(PersonalConstraintCompilationError, match="no candidate"):
        compile_personal_constraints(unbound)
    package = ProtocolPackageV1.model_validate(examples["package_v1"])
    with pytest.raises(ValidationError, match="exceeds the package envelope"):
        ConstraintCandidate(
            candidate_id="candidate.unsafe",
            programme_id="programme.focus",
            programme_version="1.0.0",
            qualification_id="qualification.audio.1",
            package=package,
            adaptation_preferences=(
                AdaptationPreference(
                    adaptation_id="audio.pressure.target",
                    conservative_value=0.01,
                    standard_value=0.5,
                ),
            ),
        )
