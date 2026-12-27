# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cross-Modal Substitution Atlas v2 Compiler & Route Tests
"""End-to-end compiler, API route, and negative-control tests for substitution atlas v2."""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from fluctara.contracts.capability import CapabilityDescriptor
from fluctara.contracts.programme_catalogue import ProgrammeLifecycle
from fluctara.contracts.protocol_package import (
    LegacyProtocolPackageV0,
    ProtocolPackageV1,
    migrate_protocol_package_v0,
)
from fluctara.contracts.qualification import QualificationClaim, qualification_claim_digest
from fluctara.db.engine import sqlite_url_for_path
from fluctara.personalization.constraint_compiler import (
    PersonalConstraintCompilationError,
    compile_personal_constraints,
)
from fluctara.personalization.constraint_contracts import (
    AdaptationPreference,
    ConstraintCandidate,
    PersonalConstraintInput,
)
from fluctara.personalization.substitution_atlas import (
    load_accessibility_substitution_atlas,
    load_accessibility_substitution_atlas_v2,
)
from fluctara.personalization.substitution_selection import select_substitution_recipes
from fluctara.privacy.registry import PURPOSE_REGISTRY_VERSION, notice_version_for
from fluctara.profiles.policy import PROFILE_SCHEMA_VERSION
from tests.integration.test_personal_constraint_compiler_api import (
    OWNER,
    _client,
)
from tests.integration.test_personal_constraint_compiler_api import (
    constraint_runtime as constraint_runtime,
)
from tests.unit.test_personal_constraint_compiler import (
    COMPILE_AT,
    _candidate,
    _multimodal_capability,
    _profile,
    _profile_field,
    _programme,
    _readiness,
    _visual_package,
    _visual_qualification,
)
from tests.unit.test_personal_constraint_compiler import (
    examples as examples,
)


def _bone_package(examples: dict[str, Any]) -> ProtocolPackageV1:
    """Build an authenticated bone-conduction audio protocol package."""

    payload = deepcopy(examples["legacy_v0"])
    payload["package_id"] = "package.audio.bone"
    payload["compatibility"]["bindings"][0]["capability_channel_id"] = "audio.bone.output"
    channel = payload["ir_template"]["channels"][0]
    channel["modality_id"] = "audio_bone"
    channel["site"] = {
        "site_id": "mastoid",
        "laterality": "bilateral",
        "placement": "transducer",
        "reference_frame": "subject",
    }
    channel["route"] = {
        "device_profile_id": "device.audio.1",
        "setup_profile_id": "setup-bone-1",
        "actuator_id": "bone_transducer",
        "physical_channel_ids": ["audio.bone.output"],
        "calibration_ref": "cal-bone-1",
    }
    return migrate_protocol_package_v0(LegacyProtocolPackageV0.model_validate(payload))


def _tactile_package(examples: dict[str, Any]) -> ProtocolPackageV1:
    """Build an authenticated local-tactile protocol package."""

    payload = deepcopy(examples["legacy_v0"])
    payload["package_id"] = "package.tactile.focus"
    payload["compatibility"]["bindings"][0]["capability_channel_id"] = "tactile.output"
    channel = payload["ir_template"]["channels"][0]
    channel["modality_id"] = "tactile_local"
    channel["site"] = {
        "site_id": "wrist",
        "laterality": "bilateral",
        "placement": "actuator",
        "reference_frame": "subject",
    }
    channel["route"] = {
        "device_profile_id": "device.audio.1",
        "setup_profile_id": "setup-tactile-1",
        "actuator_id": "haptic_actuator",
        "physical_channel_ids": ["tactile.output"],
        "calibration_ref": "cal-tactile-1",
    }
    rule = payload["allowed_adaptations"][0]
    rule.update(
        {
            "adaptation_id": "tactile.intensity.target",
            "quantity_id": "acceleration",
            "unit_ucum": "m/s2",
            "minimum": 0.0,
            "maximum": 2.0,
        }
    )
    channel["segments"][0].update(
        {
            "quantity_id": "acceleration",
            "target": {"value": 0.4, "unit_ucum": "m/s2"},
        }
    )
    channel["limits"][0].update(
        {
            "quantity_id": "acceleration",
            "unit_ucum": "m/s2",
            "minimum": 0.0,
            "maximum": 2.0,
        }
    )
    return migrate_protocol_package_v0(LegacyProtocolPackageV0.model_validate(payload))


def _rich_capability(examples: dict[str, Any]) -> CapabilityDescriptor:
    """Return a capability descriptor supporting air audio, bone audio, visual, and tactile."""

    payload = _multimodal_capability(examples).model_dump(mode="json", by_alias=True)
    bone = deepcopy(payload["channels"][0])
    bone.update(
        {
            "channel_id": "audio.bone.output",
            "modality_id": "audio_bone",
            "site_ids": ["mastoid"],
            "calibration": {
                "state": "current",
                "calibration_id": "cal-bone-1",
                "observed_at_ns": 1,
                "expires_at_ns": 9_000_000_000_000_000,
                "authority": "device_reported",
                "source_ref": "bone-test-calibration",
            },
        }
    )
    tactile = deepcopy(payload["channels"][0])
    tactile.update(
        {
            "channel_id": "tactile.output",
            "modality_id": "tactile_local",
            "site_ids": ["wrist"],
            "calibration": {
                "state": "current",
                "calibration_id": "cal-tactile-1",
                "observed_at_ns": 1,
                "expires_at_ns": 9_000_000_000_000_000,
                "authority": "device_reported",
                "source_ref": "tactile-test-calibration",
            },
        }
    )
    payload["channels"].extend([bone, tactile])
    return CapabilityDescriptor.model_validate(payload)


def _claim_for(
    examples: dict[str, Any],
    qualification_id: str,
    site_id: str,
    actuator_id: str,
    package: ProtocolPackageV1,
) -> QualificationClaim:
    """Return a valid qualified claim bound to ``package``, ``site_id``, and ``actuator_id``."""

    source = QualificationClaim.model_validate(examples["qualification"])
    target = source.target.model_copy(
        update={
            "site_ids": (site_id,),
            "protocol_id": package.package_id,
            "actuator_ids": (actuator_id,),
        }
    )
    claim = source.model_copy(
        update={
            "qualification_id": qualification_id,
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


def _compile_v2(
    examples: dict[str, Any],
    *,
    profile_fields: tuple[tuple[str, str], ...],
    candidates: tuple[ConstraintCandidate, ...],
    qualifications: tuple[QualificationClaim, ...],
    contraindications: tuple[str, ...] = (),
    use_v1_atlas: bool = False,
) -> Any:
    """Run ``compile_personal_constraints`` against v2 (or v1 for negative control)."""

    bindings = tuple(sorted({f"package-sha256:{c.package.package_sha256}" for c in candidates}))
    atlas = (
        load_accessibility_substitution_atlas()
        if use_v1_atlas
        else load_accessibility_substitution_atlas_v2()
    )
    request = PersonalConstraintInput(
        programme=_programme(ProgrammeLifecycle.ACTIVE, bindings),
        profile=_profile(*(_profile_field(fid, val) for fid, val in profile_fields)),
        readiness=_readiness(contraindications=contraindications),
        capability=_rich_capability(examples),
        qualifications=tuple(sorted(qualifications, key=lambda q: q.qualification_id)),
        substitution_atlas=atlas,
        compile_at=COMPILE_AT,
        candidates=candidates,
    )
    return compile_personal_constraints(request)


def test_v2_visual_to_audio_substitution_resolves_for_photosensitive_profile(
    examples: dict[str, Any],
) -> None:
    """Resolve visual -> audio substitution with zero visual pulse and explicit provenance."""

    audio_pkg = ProtocolPackageV1.model_validate(examples["package_v1"])
    visual_pkg = _visual_package(examples)
    audio_qual = QualificationClaim.model_validate(examples["qualification"])
    visual_qual = _visual_qualification(examples)

    visual_cand = ConstraintCandidate(
        candidate_id="candidate.visual-primary",
        programme_id="programme.focus",
        programme_version="1.0.0",
        qualification_id="qualification.visual.1",
        priority=10,
        package=visual_pkg,
        sensory_tags=("motion",),
    )
    audio_sub = _candidate(
        audio_pkg,
        candidate_id="candidate.audio-sub",
        priority=20,
        sensory_tags=("zero_visual_pulse",),
        substitution_for=("visual_display",),
        substitution_recipe_ids=("alternative.visual-to-audio",),
    )

    result = _compile_v2(
        examples,
        profile_fields=(
            ("FLD-VIS-MOTION", "reduce"),
            ("FLD-ACCESS-ALTERNATIVE", "audio"),
        ),
        candidates=(visual_cand, audio_sub),
        qualifications=(audio_qual, visual_qual),
        contraindications=("contraindication.visual_modulation_avoid",),
    )
    assert result.selected_candidate_id == "candidate.audio-sub"
    assert result.modalities == ("audio_air",)
    assert result.substitutions == ("visual_display",)
    assert len(result.substitution_decisions) == 1
    decision = result.substitution_decisions[0]
    assert decision.recipe_id == "alternative.visual-to-audio"
    assert decision.atlas_version == 2
    assert decision.outcome_equivalence is False
    assert decision.sensory_load.value == "low"


def test_v2_audio_air_to_bone_conduction_substitution_resolves(
    examples: dict[str, Any],
) -> None:
    """Resolve open-ear audio_air -> audio_bone substitution with bone_conduction_eq tag."""

    bone_pkg = _bone_package(examples)
    bone_qual = _claim_for(examples, "qualification.bone.1", "mastoid", "bone_transducer", bone_pkg)
    bone_cand = _candidate(
        bone_pkg,
        candidate_id="candidate.bone-sub",
        qualification_id="qualification.bone.1",
        sensory_tags=("bone_conduction_eq",),
        substitution_for=("audio_air",),
        substitution_recipe_ids=("alternative.audio-air-to-bone",),
    )
    result = _compile_v2(
        examples,
        profile_fields=(("FLD-ACCESS-ALTERNATIVE", "bone_conduction"),),
        candidates=(bone_cand,),
        qualifications=(bone_qual,),
    )
    assert result.selected_candidate_id == "candidate.bone-sub"
    assert result.modalities == ("audio_bone",)
    assert result.substitution_decisions[0].recipe_id == "alternative.audio-air-to-bone"
    assert result.substitution_decisions[0].requested_preference.value == "bone_conduction"


@pytest.mark.parametrize(
    ("recipe_id", "tag"),
    [
        ("alternative.binaural-to-monaural", "monaural"),
        ("alternative.binaural-to-spatial-am", "spatial_am"),
    ],
)
def test_v2_binaural_to_monaural_and_spatial_am_substitutions_resolve(
    examples: dict[str, Any],
    recipe_id: str,
    tag: str,
) -> None:
    """Resolve binaural -> monaural and spatial_am routes while rejecting binaural candidates."""

    audio_pkg = ProtocolPackageV1.model_validate(examples["package_v1"])
    audio_qual = QualificationClaim.model_validate(examples["qualification"])
    binaural_primary = _candidate(
        audio_pkg,
        candidate_id="candidate.binaural-primary",
        priority=10,
        sensory_tags=("binaural",),
    )
    mono_sub = _candidate(
        audio_pkg,
        candidate_id="candidate.mono-sub",
        priority=20,
        sensory_tags=(tag,),
        substitution_for=("audio_binaural",),
        substitution_recipe_ids=(recipe_id,),
    )
    result = _compile_v2(
        examples,
        profile_fields=(("FLD-ACCESS-ALTERNATIVE", "monaural"),),
        candidates=(binaural_primary, mono_sub),
        qualifications=(audio_qual,),
    )
    assert result.selected_candidate_id == "candidate.mono-sub"
    assert result.substitution_decisions[0].recipe_id == recipe_id
    excluded = {opt.candidate_id: opt.reason_codes for opt in result.excluded_options}
    assert "profile_monaural_required" in excluded["candidate.binaural-primary"]


def test_v2_binaural_to_tactile_substitution_resolves(examples: dict[str, Any]) -> None:
    """Resolve binaural -> tactile entrainment substitution with explicit provenance."""

    tactile_pkg = _tactile_package(examples)
    tactile_qual = _claim_for(
        examples, "qualification.tactile.1", "wrist", "haptic_actuator", tactile_pkg
    )
    tactile_cand = ConstraintCandidate(
        candidate_id="candidate.tactile-sub",
        programme_id="programme.focus",
        programme_version="1.0.0",
        qualification_id="qualification.tactile.1",
        package=tactile_pkg,
        sensory_tags=("tactile_entrainment",),
        substitution_for=("audio_binaural",),
        substitution_recipe_ids=("alternative.binaural-to-tactile",),
        adaptation_preferences=(
            AdaptationPreference(
                adaptation_id="tactile.intensity.target",
                conservative_value=0.2,
                standard_value=0.6,
            ),
        ),
    )
    result = _compile_v2(
        examples,
        profile_fields=(
            ("FLD-AUD-BINAURAL", "avoid"),
            ("FLD-ACCESS-ALTERNATIVE", "tactile"),
        ),
        candidates=(tactile_cand,),
        qualifications=(tactile_qual,),
    )
    assert result.selected_candidate_id == "candidate.tactile-sub"
    assert result.modalities == ("tactile_local",)
    assert result.substitution_decisions[0].recipe_id == "alternative.binaural-to-tactile"


def test_v2_high_sensory_load_to_gentle_enforces_conservative_bounds_and_zero_visual_pulse(
    examples: dict[str, Any],
) -> None:
    """Gentle substitution blocks visual/high-load options and enforces conservative intensity."""

    audio_pkg = ProtocolPackageV1.model_validate(examples["package_v1"])
    visual_pkg = _visual_package(examples)
    audio_qual = QualificationClaim.model_validate(examples["qualification"])
    visual_qual = _visual_qualification(examples)

    loud_visual = ConstraintCandidate(
        candidate_id="candidate.high-load-visual",
        programme_id="programme.focus",
        programme_version="1.0.0",
        qualification_id="qualification.visual.1",
        priority=5,
        package=visual_pkg,
        sensory_tags=("high_sensory_load", "visual_pulse"),
    )
    gentle_sub = _candidate(
        audio_pkg,
        candidate_id="candidate.gentle-sub",
        priority=50,
        sensory_tags=("gentle_low_brightness", "slower_ramps", "zero_visual_pulse"),
        substitution_for=("high_sensory_load", "visual_display"),
        substitution_recipe_ids=("alternative.high-sensory-load-to-gentle",),
    )

    result = _compile_v2(
        examples,
        profile_fields=(
            ("FLD-PREF-INTENSITY", "standard"),
            ("FLD-ACCESS-ALTERNATIVE", "gentle"),
        ),
        candidates=(loud_visual, gentle_sub),
        qualifications=(audio_qual, visual_qual),
    )
    assert result.selected_candidate_id == "candidate.gentle-sub"
    assert result.substitution_decisions[0].recipe_id == "alternative.high-sensory-load-to-gentle"
    assert result.substitution_decisions[0].sensory_load.value == "low"
    # Gentle mode strictly narrows to conservative_value (0.01) even under standard intensity.
    assert result.scalar_envelopes[0].applied == pytest.approx(0.01)
    excluded = {opt.candidate_id: opt.reason_codes for opt in result.excluded_options}
    assert "profile_gentle_sensory_load_exceeded" in excluded["candidate.high-load-visual"]


def test_mono_only_plus_photosensitive_resolves_on_v2_and_fails_closed_without_v2_atlas(
    examples: dict[str, Any],
) -> None:
    """Mono-only + photosensitive profile succeeds on v2 atlas and fails closed on v1 atlas."""

    audio_pkg = ProtocolPackageV1.model_validate(examples["package_v1"])
    visual_pkg = _visual_package(examples)
    audio_qual = QualificationClaim.model_validate(examples["qualification"])
    visual_qual = _visual_qualification(examples)

    binaural_primary = _candidate(
        audio_pkg,
        candidate_id="candidate.binaural-primary",
        priority=10,
        sensory_tags=("binaural",),
    )
    v1_visual_fallback = ConstraintCandidate(
        candidate_id="candidate.v1-visual",
        programme_id="programme.focus",
        programme_version="1.0.0",
        qualification_id="qualification.visual.1",
        priority=20,
        package=visual_pkg,
        sensory_tags=("motion",),
        substitution_for=("audio_air",),
        substitution_recipe_ids=("alternative.audio-to-visual",),
    )
    v2_mono_nonvisual = _candidate(
        audio_pkg,
        candidate_id="candidate.v2-monaural-nonvisual",
        priority=30,
        sensory_tags=("monaural", "zero_visual_pulse"),
        substitution_for=("audio_binaural", "visual_display"),
        substitution_recipe_ids=(
            "alternative.binaural-to-monaural",
            "alternative.visual-to-audio",
        ),
    )

    profile_fields = (
        ("FLD-AUD-BINAURAL", "avoid"),
        ("FLD-VIS-MOTION", "reduce"),
        ("FLD-ACCESS-ALTERNATIVE", "monaural"),
    )
    contraindications = ("contraindication.visual_modulation_avoid",)

    # Positive control: v2 atlas resolves the combined mono-only + photosensitive profile cleanly.
    v2_result = _compile_v2(
        examples,
        profile_fields=profile_fields,
        candidates=(binaural_primary, v1_visual_fallback, v2_mono_nonvisual),
        qualifications=(audio_qual, visual_qual),
        contraindications=contraindications,
        use_v1_atlas=False,
    )
    assert v2_result.selected_candidate_id == "candidate.v2-monaural-nonvisual"
    assert v2_result.modalities == ("audio_air",)
    assert tuple(d.recipe_id for d in v2_result.substitution_decisions) == (
        "alternative.binaural-to-monaural",
        "alternative.visual-to-audio",
    )
    assert all(
        d.atlas_version == 2 and d.outcome_equivalence is False
        for d in v2_result.substitution_decisions
    )

    # Negative control: without the v2 atlas (v1 only), every candidate is refused cleanly.
    with pytest.raises(PersonalConstraintCompilationError) as caught:
        _compile_v2(
            examples,
            profile_fields=profile_fields,
            candidates=(binaural_primary, v1_visual_fallback, v2_mono_nonvisual),
            qualifications=(audio_qual, visual_qual),
            contraindications=contraindications,
            use_v1_atlas=True,
        )
    assert caught.value.code == "no_safe_candidate"


def test_non_string_and_unknown_preference_fail_closed_in_substitution_selection(
    examples: dict[str, Any],
) -> None:
    """Reject non-string or unknown preference values deterministically."""

    audio_pkg = ProtocolPackageV1.model_validate(examples["package_v1"])
    cand = _candidate(
        audio_pkg,
        candidate_id="candidate.audio-sub",
        sensory_tags=("zero_visual_pulse",),
        substitution_for=("visual_display",),
        substitution_recipe_ids=("alternative.visual-to-audio",),
    )
    atlas = load_accessibility_substitution_atlas_v2()

    _, non_str_reasons = select_substitution_recipes(atlas, cand, 42, COMPILE_AT, ())
    assert "substitution_preference_mismatch" in non_str_reasons

    _, unknown_reasons = select_substitution_recipes(atlas, cand, "unsupported", COMPILE_AT, ())
    assert "substitution_preference_mismatch" in unknown_reasons


def test_real_api_compiles_v2_monaural_nonvisual_candidate_through_routes(
    constraint_runtime: tuple[Any, Path, datetime, dict[str, Any]],
    examples: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A mono-only, photosensitive candidate registers and compiles while its atlas is current."""

    app, _, compile_at, _ = constraint_runtime
    client = _client(app)
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", OWNER)

    for purpose in ("PUR-PERSONALISE", "PUR-DEVICE"):
        consent = client.post("/api/v1/privacy/consent", json={"purpose": purpose, "granted": True})
        assert consent.status_code == 200, consent.text

    profile = client.post(
        "/api/v1/body-profile/revisions",
        json={
            "idempotency_key": "v2-mono-photo-profile-1",
            "expected_revision": 0,
            "schema_version": PROFILE_SCHEMA_VERSION,
            "notice_version": notice_version_for("PUR-PERSONALISE"),
            "purpose_id": "PUR-PERSONALISE",
            "fields": [
                {
                    "field_id": "FLD-AUD-BINAURAL",
                    "state": "value",
                    "value": "avoid",
                    "provenance": "self_report",
                    "confidence": "declared",
                    "effective_at": compile_at.isoformat(),
                    "expires_at": (compile_at + timedelta(hours=12)).isoformat(),
                },
                {
                    "field_id": "FLD-VIS-MOTION",
                    "state": "value",
                    "value": "reduce",
                    "provenance": "self_report",
                    "confidence": "declared",
                    "effective_at": compile_at.isoformat(),
                    "expires_at": (compile_at + timedelta(hours=12)).isoformat(),
                },
                {
                    "field_id": "FLD-ACCESS-ALTERNATIVE",
                    "state": "value",
                    "value": "monaural",
                    "provenance": "self_report",
                    "confidence": "declared",
                    "effective_at": compile_at.isoformat(),
                    "expires_at": (compile_at + timedelta(hours=12)).isoformat(),
                },
            ],
        },
    )
    assert profile.status_code == 201, profile.text

    context = client.post(
        "/api/v1/context-profile/events",
        json={
            "idempotency_key": "v2-mono-photo-context-1",
            "expected_revision": 0,
            "schema_version": "fluctara.context-profile.v1",
            "notice_version": PURPOSE_REGISTRY_VERSION,
            "fields": [
                {
                    "field_id": "CTX-ACTIVITY",
                    "state": "value",
                    "value": "resting",
                    "source": "self_report",
                    "quality": "declared",
                    "observed_at": compile_at.isoformat(),
                    "expires_at": (compile_at + timedelta(minutes=30)).isoformat(),
                    "uncertainty": 0.1,
                },
                {
                    "field_id": "CTX-SELF-REPORT",
                    "state": "value",
                    "value": "ready",
                    "source": "self_report",
                    "quality": "declared",
                    "observed_at": compile_at.isoformat(),
                    "expires_at": (compile_at + timedelta(minutes=30)).isoformat(),
                    "uncertainty": 0.1,
                },
                {
                    "field_id": "CTX-SENSOR-QUALITY",
                    "state": "value",
                    "value": "good",
                    "source": "device_import",
                    "quality": "measured_with_quality",
                    "method": "integration-frame-quality",
                    "frame_id": "v2-frame-1",
                    "observed_at": compile_at.isoformat(),
                    "expires_at": (compile_at + timedelta(minutes=30)).isoformat(),
                    "uncertainty": 0.1,
                },
            ],
        },
    )
    assert context.status_code == 201, context.text

    audio_pkg = ProtocolPackageV1.model_validate(examples["package_v1"])
    reg_cand = {
        "candidate_id": "candidate.v2-mono-registered",
        "programme_id": "programme.focus",
        "programme_version": "1.0.0",
        "qualification_id": "qualification.audio.1",
        "package": audio_pkg.model_dump(mode="json", by_alias=True),
        "sensory_tags": ["monaural", "zero_visual_pulse"],
        "substitution_for": ["audio_binaural", "visual_display"],
        "substitution_recipe_ids": [
            "alternative.binaural-to-monaural",
            "alternative.visual-to-audio",
        ],
    }
    expires_at = load_accessibility_substitution_atlas_v2().review.expires_at
    started_at = datetime.now(UTC)
    registered = client.post(
        "/api/v1/personalization/constraint-candidates",
        json={
            "idempotency_key": "v2-mono-reg-1",
            "display_name": "Monaural non-visual focus substitute",
            "candidate": reg_cand,
        },
    )
    # Registration can finish before the review expires and be observed afterwards.
    if registered.status_code == 422:
        assert datetime.now(UTC) >= expires_at
        assert registered.json() == {"detail": "the substitution atlas review is not current"}
        return
    assert registered.status_code == 201, registered.text
    assert started_at < expires_at

    compiled = client.post(
        "/api/v1/personalization/constraint-compile/registered",
        json={
            "programme_id": "programme.focus",
            "programme_version": "1.0.0",
            "expected_profile_revision": 1,
            "context_revision": 1,
            "device_id": "device.audio.1",
            "compile_at": compile_at.isoformat(),
            "candidate_ids": ["candidate.v2-mono-registered"],
        },
    )
    assert compiled.status_code == 200, compiled.text
    body = compiled.json()
    assert body["selected_candidate_id"] == "candidate.v2-mono-registered"
    assert body["modalities"] == ["audio_air"]
    assert [d["recipe_id"] for d in body["substitution_decisions"]] == [
        "alternative.binaural-to-monaural",
        "alternative.visual-to-audio",
    ]
    assert all(
        d["atlas_version"] == 2 and d["outcome_equivalence"] is False
        for d in body["substitution_decisions"]
    )


def test_candidate_rejects_inverted_conservative_above_standard(
    examples: dict[str, Any],
) -> None:
    """Candidate metadata fails closed when conservative_value exceeds standard_value."""
    from fluctara.personalization.constraint_contracts import AdaptationPreference

    package = ProtocolPackageV1.model_validate(examples["package_v1"])
    with pytest.raises(ValueError, match="conservative_value must not exceed standard_value"):
        ConstraintCandidate(
            candidate_id="candidate.inverted",
            programme_id="programme.focus",
            programme_version="1.0.0",
            qualification_id="qualification.audio.1",
            priority=100,
            package=package,
            adaptation_preferences=(
                AdaptationPreference(
                    adaptation_id="audio.pressure.target",
                    conservative_value=0.03,
                    standard_value=0.01,
                ),
            ),
        )


def test_gentle_never_increases_ordinary_or_recipe_bound_output_above_standard(
    examples: dict[str, Any],
) -> None:
    """Switching FLD-ACCESS-ALTERNATIVE to gentle never increases compiled intensity."""
    from fluctara.personalization.constraint_contracts import AdaptationPreference

    package = ProtocolPackageV1.model_validate(examples["package_v1"])
    qual = QualificationClaim.model_validate(examples["qualification"])
    ordinary_above_baseline = ConstraintCandidate(
        candidate_id="candidate.audio.ordinary",
        programme_id="programme.focus",
        programme_version="1.0.0",
        qualification_id=qual.qualification_id,
        priority=100,
        package=package,
        adaptation_preferences=(
            AdaptationPreference(
                adaptation_id="audio.pressure.target",
                conservative_value=0.025,
                standard_value=0.03,
            ),
        ),
    )

    # Case A: No explicit intensity preference -> baseline is IR default; gentle must not exceed it.
    res_baseline = _compile_v2(
        examples,
        profile_fields=(("FLD-ACCESS-ALTERNATIVE", "none"),),
        candidates=(ordinary_above_baseline,),
        qualifications=(qual,),
    )
    res_gentle_unset = _compile_v2(
        examples,
        profile_fields=(("FLD-ACCESS-ALTERNATIVE", "gentle"),),
        candidates=(ordinary_above_baseline,),
        qualifications=(qual,),
    )
    base_val = res_baseline.compilation.ir.channels[0].segments[0].target.value
    gentle_unset_val = res_gentle_unset.compilation.ir.channels[0].segments[0].target.value
    assert gentle_unset_val <= base_val

    # Case B: Explicit standard intensity -> gentle narrows down to conservative_value <= standard.
    res_std = _compile_v2(
        examples,
        profile_fields=(
            ("FLD-PREF-INTENSITY", "standard"),
            ("FLD-ACCESS-ALTERNATIVE", "none"),
        ),
        candidates=(ordinary_above_baseline,),
        qualifications=(qual,),
    )
    res_gentle_std = _compile_v2(
        examples,
        profile_fields=(
            ("FLD-PREF-INTENSITY", "standard"),
            ("FLD-ACCESS-ALTERNATIVE", "gentle"),
        ),
        candidates=(ordinary_above_baseline,),
        qualifications=(qual,),
    )
    assert res_gentle_std.scalar_envelopes[0].applied == 0.025
    assert res_gentle_std.scalar_envelopes[0].applied <= res_std.scalar_envelopes[0].applied
    assert (
        res_gentle_std.compilation.ir.channels[0].segments[0].target.value
        <= res_std.compilation.ir.channels[0].segments[0].target.value
    )


def test_profile_taxonomy_matches_v2_alternative_preferences() -> None:
    """Packaged profile taxonomy and policy allow all v2 accessibility alternatives."""
    import json

    from fluctara.profiles.policy import field_policies

    policy = field_policies()["FLD-ACCESS-ALTERNATIVE"]
    expected = {
        "none",
        "audio",
        "bone_conduction",
        "monaural",
        "visual",
        "tactile",
        "text",
        "gentle",
    }
    assert set(policy.allowed_values) == expected

    taxonomy_path = Path(__file__).resolve().parents[2] / "privacy/profile_field_taxonomy_v1.json"
    rows = json.loads(taxonomy_path.read_text(encoding="utf-8"))["fields"]
    alt_row = next(row for row in rows if row["id"] == "FLD-ACCESS-ALTERNATIVE")
    for token in ("audio", "bone_conduction", "monaural", "visual", "tactile", "text", "gentle"):
        assert token in alt_row["value_shape"]


def test_legacy_stored_inverted_candidate_normalises_safely_in_store_while_fresh_write_rejects(
    examples: dict[str, Any],
    tmp_path: Path,
) -> None:
    """Legacy inverted rows stay readable and safely narrowed; fresh writes fail."""
    import hashlib
    import json
    from datetime import UTC, datetime

    from fluctara.db.engine import get_session, init_db
    from fluctara.db.models import ConstraintCandidateRecord
    from fluctara.personalization.constraint_candidate_store import ConstraintCandidateStore
    from fluctara.personalization.constraint_contracts import ConstraintCandidateRegistration

    package = deepcopy(examples["package_v1"])
    qual = deepcopy(examples["qualification"])
    first_rule = package["allowed_adaptations"][0]
    adapt_id = first_rule["adaptation_id"]
    lo = float(first_rule["minimum"])
    hi = float(first_rule["maximum"])
    low_std = round(lo + (hi - lo) * 0.25, 6)
    high_cons = round(lo + (hi - lo) * 0.75, 6)
    assert low_std < high_cons

    inverted_payload: dict[str, Any] = {
        "display_name": "Legacy Inverted Candidate",
        "idempotency_key": "legacy-inverted-key-001",
        "candidate": {
            "candidate_id": "cand-legacy-inverted-001",
            "programme_id": "programme.focus",
            "programme_version": "1.0.0",
            "qualification_id": str(qual["qualification_id"]),
            "priority": 100,
            "package": package,
            "adaptation_preferences": [
                {
                    "adaptation_id": adapt_id,
                    "conservative_value": high_cons,
                    "standard_value": low_std,
                }
            ],
        },
    }

    with pytest.raises(ValueError, match="conservative_value must not exceed standard_value"):
        ConstraintCandidateRegistration.model_validate(inverted_payload)

    init_db(sqlite_url_for_path(tmp_path / "legacy_unit.db"))
    raw_json = json.dumps(inverted_payload, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(raw_json.encode("utf-8")).hexdigest()
    db = get_session()
    try:
        db.add(
            ConstraintCandidateRecord(
                owner_id="owner-legacy-1",
                candidate_id="cand-legacy-inverted-001",
                programme_id="programme.focus",
                programme_version="1.0.0",
                idempotency_key="legacy-inverted-key-001",
                request_sha256=digest,
                registration_json=raw_json,
                created_at=datetime.now(UTC),
            )
        )
        db.commit()

        store = ConstraintCandidateStore(db)
        summaries = store.list_summaries("owner-legacy-1")
        assert len(summaries) == 1
        assert summaries[0].candidate_id == "cand-legacy-inverted-001"

        loaded = store.load_candidates("owner-legacy-1", ("cand-legacy-inverted-001",))
        assert len(loaded) == 1
        pref = loaded[0].adaptation_preferences[0]
        assert pref.conservative_value <= pref.standard_value
        assert pref.conservative_value == low_std
        assert pref.standard_value == low_std
    finally:
        db.close()
