# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Every refusal and warning of the personal constraint compiler
"""Each personal constraint rule refuses or warns through the public compiler.

Global refusals end compilation with their own code. A candidate refusal is read
from the result: the refused candidate is excluded, with the rule's own reason
code, next to a candidate that compiles. Every input is a validated contract.
"""

from __future__ import annotations

import hashlib
from copy import deepcopy
from typing import Any

import pytest

from fluctara.context.contracts import ContextField, ReadinessInputs
from fluctara.contracts.capability import CapabilityDescriptor, canonical_capability_json
from fluctara.contracts.programme_catalogue import ProgrammeLifecycle
from fluctara.contracts.protocol_package import (
    LegacyProtocolPackageV0,
    ProtocolPackageV1,
    migrate_protocol_package_v0,
)
from fluctara.contracts.qualification import QualificationClaim
from fluctara.personalization.constraint_compiler import (
    PersonalConstraintCompilationError,
    compile_personal_constraints,
)
from fluctara.personalization.constraint_contracts import (
    ConstraintCandidate,
    EnvironmentalBedOption,
    EnvironmentalBedRequest,
    PersonalConstraintInput,
)
from fluctara.profiles.contracts import SelectiveProfileResponse
from tests.unit.test_personal_constraint_compiler import (
    _candidate,
    _capability,
    _context_field,
    _environment_package,
    _multimodal_capability,
    _profile,
    _profile_field,
    _readiness,
    _request,
    _visual_package,
    _visual_qualification,
)
from tests.unit.test_personal_constraint_compiler import examples as examples

REFUSED = "candidate.refused"


def _readiness_with(*fields: ContextField) -> ReadinessInputs:
    """Return the available readiness with ``fields`` added."""
    payload = _readiness().model_dump(mode="json")
    payload["fields"] = [*payload["fields"], *(field.model_dump(mode="json") for field in fields)]
    return ReadinessInputs.model_validate(payload)


def _device_value(field_id: str, value: str) -> ContextField:
    """Return a device-imported context value, as the device setup reports it."""
    payload = _context_field(field_id, value).model_dump(mode="json")
    payload.update(source="device_import", quality="measured_with_quality")
    return ContextField.model_validate(payload)


def _unavailable(field_id: str) -> ContextField:
    """Return a context field its source said it cannot provide."""
    payload = _context_field(field_id, "quiet").model_dump(mode="json")
    payload.update(state="unavailable", value=None)
    return ContextField.model_validate(payload)


def _variant(candidate: ConstraintCandidate, **fields: Any) -> ConstraintCandidate:
    """Return ``candidate`` as the refused candidate with ``fields`` replaced, revalidated."""
    payload = candidate.model_dump(mode="json")
    payload.update(candidate_id=REFUSED, **fields)
    return ConstraintCandidate.model_validate(payload)


def _reasons(request: PersonalConstraintInput) -> tuple[str, ...]:
    """Compile ``request`` and return the reason codes that excluded the refused candidate."""
    result = compile_personal_constraints(request)
    for option in result.excluded_options:
        if option.candidate_id == REFUSED:
            return tuple(option.reason_codes)
    raise AssertionError(f"{REFUSED} was not excluded")


def _audio(examples: dict[str, Any]) -> ConstraintCandidate:
    """Return the audio candidate that compiles against the shared fixtures."""
    return _candidate(ProtocolPackageV1.model_validate(examples["package_v1"]))


def test_global_refusals_end_compilation_with_their_own_code(examples: dict[str, Any]) -> None:
    """An inactive programme, a foreign purpose, another device and an unready setup refuse."""
    foreign = SelectiveProfileResponse.model_validate(
        {**_profile().model_dump(mode="json"), "purpose_id": "PUR-DEVICE"}
    )
    other_device = "sha256:" + hashlib.sha256(b"another descriptor").hexdigest()
    cases = (
        (_request(examples, lifecycle=ProgrammeLifecycle.DRAFT), "programme_not_active"),
        (_request(examples, profile=foreign), "profile_purpose_mismatch"),
        (
            _request(
                examples,
                readiness=_readiness_with(_device_value("CTX-DEVICE-CAPABILITIES", other_device)),
            ),
            "capability_context_conflict",
        ),
        (
            _request(
                examples, readiness=_readiness_with(_device_value("CTX-SETUP-STATE", "unverified"))
            ),
            "setup_not_qualified",
        ),
    )
    for request, code in cases:
        with pytest.raises(PersonalConstraintCompilationError) as refused:
            compile_personal_constraints(request)
        assert refused.value.code == code


def test_the_exact_descriptor_and_a_limited_setup_compile_with_a_warning(
    examples: dict[str, Any],
) -> None:
    """Live context may name the exact descriptor; a limited setup compiles and says so."""
    digest = (
        "sha256:"
        + hashlib.sha256(canonical_capability_json(_capability(examples)).encode()).hexdigest()
    )
    readiness = _readiness_with(
        _device_value("CTX-DEVICE-CAPABILITIES", digest),
        _device_value("CTX-SETUP-STATE", "limited"),
    )
    result = compile_personal_constraints(_request(examples, readiness=readiness))
    assert "setup_limited" in result.warnings


@pytest.mark.parametrize(
    ("fields", "context", "reason"),
    [
        ({"programme_version": "2.0.0"}, (), "programme_binding_mismatch"),
        ({"qualification_id": "qualification.absent"}, (), "qualification_not_loaded"),
        (
            {"required_context_field_ids": ["CTX-ENV-NOISE"]},
            (),
            "required_context_input_unavailable",
        ),
        ({"allowed_activity": ["walking"]}, (), "activity_not_supported"),
        (
            {"allowed_environment_noise": ["quiet"]},
            ("CTX-ENV-NOISE", "loud"),
            "environment_noise_not_supported",
        ),
        (
            {"allowed_environment_light": ["dim"]},
            ("CTX-ENV-LIGHT", "bright"),
            "environment_light_not_supported",
        ),
    ],
)
def test_a_candidate_is_excluded_by_its_bindings_and_the_live_context(
    examples: dict[str, Any], fields: dict[str, Any], context: tuple[str, ...], reason: str
) -> None:
    """A wrong binding, a missing qualification and unsupported live context exclude a candidate."""
    audio = _audio(examples)
    readiness = _readiness_with(_context_field(*context)) if context else None
    request = _request(examples, readiness=readiness, candidates=(audio, _variant(audio, **fields)))
    assert reason in _reasons(request)


def test_an_explicitly_unavailable_required_context_excludes_and_warns(
    examples: dict[str, Any],
) -> None:
    """A context source that says it cannot provide a required input excludes the candidate."""
    audio = _audio(examples)
    refused = _variant(audio, required_context_field_ids=["CTX-ENV-NOISE"])
    request = _request(
        examples,
        readiness=_readiness_with(_unavailable("CTX-ENV-NOISE")),
        candidates=(audio, refused),
    )
    assert "required_context_input_unavailable" in _reasons(request)
    assert "context_input_explicitly_unavailable" in compile_personal_constraints(request).warnings


def test_required_inputs_that_are_present_let_a_candidate_compile(examples: dict[str, Any]) -> None:
    """A candidate whose required profile and context inputs are present is selected."""
    required = _variant(
        _audio(examples),
        required_profile_field_ids=["FLD-PREF-INTENSITY"],
        required_context_field_ids=["CTX-ACTIVITY", "CTX-SELF-REPORT"],
    )
    profile = _profile(_profile_field("FLD-PREF-INTENSITY", "conservative"))
    result = compile_personal_constraints(
        _request(examples, profile=profile, candidates=(required,))
    )
    assert result.selected_candidate_id == REFUSED


def test_reduced_motion_excludes_a_moving_candidate(examples: dict[str, Any]) -> None:
    """A profile that asks for reduced motion excludes a candidate tagged with motion."""
    audio = _audio(examples)
    profile = _profile(_profile_field("FLD-VIS-MOTION", "reduce"))
    request = _request(
        examples, profile=profile, candidates=(audio, _variant(audio, sensory_tags=["motion"]))
    )
    assert "profile_reduced_motion" in _reasons(request)


def _hand_package(examples: dict[str, Any], modality: str) -> ProtocolPackageV1:
    """Return the audio package moved onto a hand-worn ``modality`` with a bounded intensity."""
    payload = deepcopy(examples["legacy_v0"])
    payload["package_id"] = f"package.{modality.replace('_', '-')}.focus"
    channel = payload["ir_template"]["channels"][0]
    channel["modality_id"] = modality
    channel["site"] = {
        "site_id": "left_palm",
        "laterality": "left",
        "placement": "handheld",
        "reference_frame": "subject",
    }
    payload["allowed_adaptations"][0].update(
        {
            "adaptation_id": "hand.intensity.target",
            "quantity_id": "normalized_amplitude",
            "unit_ucum": "1",
            "minimum": 0.0,
            "maximum": 0.5,
        }
    )
    channel["segments"][0].update(
        {"quantity_id": "normalized_amplitude", "target": {"value": 0.2, "unit_ucum": "1"}}
    )
    channel["limits"][0].update(
        {"quantity_id": "normalized_amplitude", "unit_ucum": "1", "minimum": 0.0, "maximum": 0.5}
    )
    return migrate_protocol_package_v0(LegacyProtocolPackageV0.model_validate(payload))


@pytest.mark.parametrize(
    ("modality", "field_id", "reason"),
    [
        ("tactile_local", "FLD-TACTILE-ENABLED", "profile_tactile_disabled"),
        ("thermal_contact", "FLD-THERMAL-ENABLED", "profile_thermal_disabled"),
    ],
)
def test_a_disabled_body_channel_excludes_its_candidate(
    examples: dict[str, Any], modality: str, field_id: str, reason: str
) -> None:
    """A profile that disables touch or warmth excludes a candidate that outputs it."""
    audio = _audio(examples)
    hand = _variant(
        audio,
        package=_hand_package(examples, modality).model_dump(mode="json"),
        adaptation_preferences=[],
    )
    profile = _profile(_profile_field(field_id, "disabled"))
    request = _request(examples, profile=profile, candidates=(audio, hand))
    assert reason in _reasons(request)


def test_a_candidate_needs_its_channel_and_a_current_calibration(examples: dict[str, Any]) -> None:
    """A channel the device lacks, or one whose calibration is not current, excludes it."""
    audio = _audio(examples)
    visual = _variant(
        audio, package=_visual_package(examples).model_dump(mode="json"), adaptation_preferences=[]
    )
    qualifications = (
        QualificationClaim.model_validate(examples["qualification"]),
        _visual_qualification(examples),
    )
    missing = _request(examples, candidates=(audio, visual), qualifications=qualifications)
    assert "capability_channel_unavailable" in _reasons(missing)

    expired = _multimodal_capability(examples).model_dump(mode="json", by_alias=True)
    visual_channel = next(
        item for item in expired["channels"] if item["channel_id"] == "visual.output"
    )
    visual_channel["calibration"]["state"] = "expired"
    stale = _request(
        examples,
        candidates=(audio, visual),
        capability=CapabilityDescriptor.model_validate(expired),
        qualifications=qualifications,
    )
    assert "calibration_not_current" in _reasons(stale)


def test_a_requested_background_excludes_a_candidate_without_it(examples: dict[str, Any]) -> None:
    """A comfort background the user asked for excludes a candidate that does not offer it."""
    rain = ConstraintCandidate(
        candidate_id="candidate.rain",
        programme_id="programme.focus",
        programme_version="1.0.0",
        qualification_id="qualification.audio.1",
        package=_environment_package(examples),
        environmental_beds=(
            EnvironmentalBedOption(
                bed_id="rain",
                asset_id="bed.rain",
                mix_adaptation_id="environment.mix",
                maximum_mix_level=0.25,
            ),
        ),
    )
    request = _request(
        examples,
        candidates=(rain, _variant(_audio(examples))),
        bed=EnvironmentalBedRequest(bed_id="rain", mix_level=0.2),
    )
    assert "environmental_bed_not_supported" in _reasons(request)
