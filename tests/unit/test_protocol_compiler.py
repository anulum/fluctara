# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Deterministic Protocol Compiler Tests
"""Reproducibility, compatibility, and constraint-preservation properties."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any, cast

import pytest

from fluctara.contracts.protocol_package import (
    LegacyProtocolPackageV0,
    ProtocolCompilationRequest,
    ProtocolCompilationResult,
    migrate_protocol_package_v0,
)
from fluctara.contracts.qualification import (
    QualificationClaim,
    QualificationStatus,
    qualification_claim_digest,
)
from fluctara.protocol_compiler import (
    ProtocolCompilationError,
    compile_protocol_package,
)

FIXTURE = Path("tests/fixtures/protocol_package_v1_examples.json")


@pytest.fixture(scope="module")
def examples() -> dict[str, Any]:
    """Load the shared v1 protocol-package compiler fixture examples."""
    return cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))


def _request(examples: dict[str, Any], **changes: Any) -> ProtocolCompilationRequest:
    data = {
        **examples["request"],
        "package": deepcopy(examples["package_v1"]),
        "capability": deepcopy(examples["capability"]),
        "qualification": deepcopy(examples["qualification"]),
    }
    data.update(changes)
    return ProtocolCompilationRequest.model_validate(data)


def _canonical(result: ProtocolCompilationResult) -> str:
    return json.dumps(
        result.model_dump(mode="json", by_alias=True),
        separators=(",", ":"),
        sort_keys=True,
    )


def test_same_complete_input_produces_byte_identical_ir(examples: dict[str, Any]) -> None:
    """Identical compilation inputs produce byte-identical IR and invariant SHA-256 digests."""
    request = _request(examples)
    first = compile_protocol_package(request)
    second = compile_protocol_package(request)
    assert _canonical(first) == _canonical(second)
    assert first.ir_sha256 == second.ir_sha256
    assert first.ir.ir_id == f"ir-{first.inputs_sha256[:32]}"
    assert first.inputs_sha256 == "6d5c0f50a9fd89fbb0cbb1f7632d5dd6da8c9f9333ad85e596fe9b6273d63091"
    assert first.ir_sha256 == "060357f6b9be52cbcb60d1990b9043d425572ace0b58f43f3a4663821deb7bf9"


def test_generated_boundary_matrix_preserves_constraints_and_resources(
    examples: dict[str, Any],
) -> None:
    """Every proposal source and multi-channel segment target preserves package constraints."""
    template = examples["package_v1"]["ir_template"]
    for source in ("profile", "context", "operator", "generative"):
        for value in (0.0, 0.01, 0.02, 0.03, 0.04):
            proposal = {
                "adaptation_id": "audio.pressure.target",
                "value": value,
                "source": source,
            }
            result = compile_protocol_package(_request(examples, proposals=[proposal]))
            channel = result.ir.channels[0]
            assert channel.segments[0].target.value == value
            assert channel.limits[0].minimum == 0.0
            assert channel.limits[0].maximum == 0.04
            assert len(result.ir.channels) == len(template["channels"])
            assert sum(len(item.segments) for item in result.ir.channels) == 1
            assert result.ir.policy_refs[0].model_dump(mode="json") == template["policy_refs"][0]
            assert result.ir.coupling_groups[0].stop_together is True

    multi = deepcopy(examples["legacy_v0"])
    audio_ch = deepcopy(multi["ir_template"]["channels"][0])
    base_seg = deepcopy(audio_ch["segments"][0])
    half = base_seg["duration_ns"] // 2
    audio_ch["segments"] = [
        {
            **deepcopy(base_seg),
            "segment_id": "seg-intro",
            "offset_ns": 0,
            "duration_ns": half,
            "target": {**base_seg["target"], "value": 0.01},
        },
        {
            **deepcopy(base_seg),
            "segment_id": "seg-sustain",
            "offset_ns": half,
            "duration_ns": base_seg["duration_ns"] - half,
            "target": {**base_seg["target"], "value": 0.02},
        },
    ]
    artifact_ch = {
        **deepcopy(audio_ch),
        "channel_id": "artifact-cue",
        "delivery_mode": "non_actuating_artifact",
        "qualification_state": "unqualified_output",
        "route": None,
        "command_ttl_ns": None,
        "limits": [],
        "segments": [
            {
                **deepcopy(base_seg),
                "segment_id": "seg-sustain",
                "offset_ns": 0,
                "target": {**base_seg["target"], "value": 0.0},
            }
        ],
    }
    multi["ir_template"]["channels"] = [artifact_ch, audio_ch]
    multi["ir_template"]["coupling_groups"][0]["channel_ids"] = [
        "artifact-cue",
        audio_ch["channel_id"],
    ]
    multi["compiler"]["max_channels"] = max(2, multi["compiler"]["max_channels"])
    multi["compiler"]["max_segments"] = max(3, multi["compiler"]["max_segments"])
    multi["allowed_adaptations"][0]["segment_id"] = "seg-sustain"
    multi_pkg = migrate_protocol_package_v0(LegacyProtocolPackageV0.model_validate(multi))
    multi_result = compile_protocol_package(
        _request(
            examples,
            package=multi_pkg,
            proposals=[
                {
                    "adaptation_id": "audio.pressure.target",
                    "value": 0.03,
                    "source": "profile",
                }
            ],
        )
    )
    assert multi_result.ir.channels[0].segments[0].target.value == 0.0
    assert [segment.target.value for segment in multi_result.ir.channels[1].segments] == [
        0.01,
        0.03,
    ]


@pytest.mark.parametrize("value", [-0.001, 0.041, 1.0])
def test_out_of_bound_proposals_fail_closed(
    examples: dict[str, Any],
    value: float,
) -> None:
    """Proposals outside the declared adaptation envelope are rejected."""
    request = _request(
        examples,
        proposals=[
            {
                "adaptation_id": "audio.pressure.target",
                "value": value,
                "source": "generative",
            }
        ],
    )
    with pytest.raises(ProtocolCompilationError, match="exceeds"):
        compile_protocol_package(request)


def test_undeclared_generation_cannot_alter_constraints(
    examples: dict[str, Any],
) -> None:
    """Proposals referencing undeclared adaptations fail closed."""
    request = _request(
        examples,
        proposals=[
            {
                "adaptation_id": "safety.limit.maximum",
                "value": 1.0,
                "source": "generative",
            }
        ],
    )
    with pytest.raises(ProtocolCompilationError, match="undeclared"):
        compile_protocol_package(request)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("state", "disconnected", "not present"),
        ("revision", 8, "revision"),
    ],
)
def test_incompatible_capability_fails_closed(
    examples: dict[str, Any],
    field: str,
    value: Any,
    message: str,
) -> None:
    """Disconnected or revision-mismatched capabilities cannot compile."""
    capability = deepcopy(examples["capability"])
    capability[field] = value
    with pytest.raises(ProtocolCompilationError, match=message):
        compile_protocol_package(_request(examples, capability=capability))


def test_unqualified_and_expired_claims_fail_closed(examples: dict[str, Any]) -> None:
    """Suspended or expired qualification claims fail closed at compile time."""
    claim = QualificationClaim.model_validate(examples["qualification"])
    suspended = claim.model_copy(update={"status": QualificationStatus.SUSPENDED})
    suspended = suspended.model_copy(
        update={
            "claim_sha256": qualification_claim_digest(
                qualification_id=suspended.qualification_id,
                version=suspended.version,
                target=suspended.target,
                status=suspended.status,
                evidence=suspended.evidence,
                limitations=suspended.limitations,
                expires_at=suspended.expires_at,
                created_at=suspended.created_at,
                operator_id=suspended.operator_id,
                previous_claim_sha256=suspended.previous_claim_sha256,
            )
        }
    )
    with pytest.raises(ProtocolCompilationError, match="not active"):
        compile_protocol_package(_request(examples, qualification=suspended))

    with pytest.raises(ProtocolCompilationError, match="expired"):
        compile_protocol_package(_request(examples, compile_at="2028-01-01T00:00:00Z"))


def _compile_visual_segments(
    examples: dict[str, Any],
    segments: list[tuple[int, float, str, str]],
    *,
    limits: list[dict[str, Any]] | None = None,
) -> ProtocolCompilationResult:
    pkg_v0 = deepcopy(examples["legacy_v0"])
    cap = deepcopy(examples["capability"])
    channel = pkg_v0["ir_template"]["channels"][0]
    channel["modality_id"] = "visual_display"
    channel["limits"] = limits or [
        {
            **channel["limits"][0],
            "quantity_id": "luminance",
            "unit_ucum": "cd/m2",
            "minimum": 0.0,
            "maximum": 100.0,
        }
    ]
    built: list[dict[str, Any]] = []
    offset_ns = 0
    for idx, (dur_ns, val, qty, unit) in enumerate(segments):
        built.append(
            {
                "segment_id": f"seg-{idx}",
                "offset_ns": offset_ns,
                "duration_ns": dur_ns,
                "quantity_id": qty,
                "target": {"value": val, "unit_ucum": unit},
            }
        )
        offset_ns += dur_ns
    channel["segments"] = built
    pkg_v0["ir_template"]["timing"]["duration_ns"] = offset_ns
    pkg_v0["compiler"]["max_segments"] = max(16, len(built))
    pkg_v0["allowed_adaptations"] = []
    cap["channels"][0]["modality_id"] = "visual_display"
    pkg = migrate_protocol_package_v0(LegacyProtocolPackageV0.model_validate(pkg_v0))
    return compile_protocol_package(_request(examples, package=pkg, capability=cap, proposals=[]))


def test_refuses_visual_ir_repeating_inside_photoparoxysmal_band(examples: dict[str, Any]) -> None:
    """Live visual IR channels are screened over all 1 s windows and luminance units."""
    # 1. Standard 20 Hz square wave (20 flashes in 1 s) -> refused.
    with pytest.raises(ProtocolCompilationError, match="photoparoxysmal provocation band"):
        _compile_visual_segments(
            examples,
            [(25_000_000, 45.0 if i % 2 == 0 else 0.2, "luminance", "cd/m2") for i in range(40)],
        )

    # 2. Alternating 45/55 ms periods (~20 Hz, non-periodic) -> refused.
    bimodal_20 = [
        (22_000_000, 45.0, "luminance", "cd/m2"),
        (23_000_000, 0.2, "luminance", "cd/m2"),
        (27_000_000, 45.0, "luminance", "cd/m2"),
        (28_000_000, 0.2, "luminance", "cd/m2"),
    ] * 10
    with pytest.raises(ProtocolCompilationError, match="strictly periodic pulse train"):
        _compile_visual_segments(examples, bimodal_20)

    # 3. Slow lead-in pair (500 ms, 10.0), (500 ms, 10.5), then 20 Hz train -> refused.
    slow_lead_20 = [
        (500_000_000, 10.0, "luminance", "cd/m2"),
        (500_000_000, 10.5, "luminance", "cd/m2"),
    ] + [(25_000_000, 45.0 if i % 2 == 0 else 0.2, "luminance", "cd/m2") for i in range(40)]
    with pytest.raises(ProtocolCompilationError, match="strictly periodic pulse train"):
        _compile_visual_segments(examples, slow_lead_20)

    # 4. Three-level staircase 45.0 / 20.0 / 0.2 at 16.7 ms each (~20 Hz) -> refused.
    staircase_20 = [
        (16_700_000, 45.0, "luminance", "cd/m2"),
        (16_700_000, 20.0, "luminance", "cd/m2"),
        (16_700_000, 0.2, "luminance", "cd/m2"),
    ] * 20
    with pytest.raises(ProtocolCompilationError, match="photoparoxysmal provocation band"):
        _compile_visual_segments(examples, staircase_20)

    # 5. Periodic 40 Hz train starting after a 2 s steady dark segment -> admitted.
    steady_lead_40 = [(2_000_000_000, 0.2, "luminance", "cd/m2")] + [
        (
            8_333_333 if i % 2 == 0 else 16_666_667,
            45.0 if i % 2 == 0 else 0.2,
            "luminance",
            "cd/m2",
        )
        for i in range(80)
    ]
    compiled_40 = _compile_visual_segments(examples, steady_lead_40)
    assert len(compiled_40.ir.channels[0].segments) == 81

    # 6. Unsupported visual quantity (contrast / modulation_depth) fails closed.
    with pytest.raises(ProtocolCompilationError, match="unsupported quantity"):
        _compile_visual_segments(
            examples,
            [(1_000_000_000, 0.5, "contrast", "1")],
            limits=[
                {
                    "limit_id": "visual-contrast",
                    "quantity_id": "contrast",
                    "unit_ucum": "1",
                    "minimum": 0.0,
                    "maximum": 1.0,
                    "certainty": "qualified_device_profile",
                    "policy_ref_id": "safety-v1",
                    "source_refs": ["SRC-AUDIO-PRESSURE"],
                }
            ],
        )

    # 7. Mixing cd/m2 and relative_luminance across segments on one channel fails closed.
    with pytest.raises(ProtocolCompilationError, match="mixes incompatible luminance units"):
        _compile_visual_segments(
            examples,
            [
                (500_000_000, 20.0, "luminance", "cd/m2"),
                (500_000_000, 0.5, "relative_luminance", "1"),
            ],
            limits=[
                {
                    "limit_id": "visual-luminance",
                    "quantity_id": "luminance",
                    "unit_ucum": "cd/m2",
                    "minimum": 0.0,
                    "maximum": 100.0,
                    "certainty": "qualified_device_profile",
                    "policy_ref_id": "safety-v1",
                    "source_refs": ["SRC-AUDIO-PRESSURE"],
                },
                {
                    "limit_id": "visual-rel",
                    "quantity_id": "relative_luminance",
                    "unit_ucum": "1",
                    "minimum": 0.0,
                    "maximum": 1.0,
                    "certainty": "qualified_device_profile",
                    "policy_ref_id": "safety-v1",
                    "source_refs": ["SRC-AUDIO-PRESSURE"],
                },
            ],
        )
