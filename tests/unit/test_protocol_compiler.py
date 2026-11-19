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


@pytest.mark.parametrize("value", [-0.001, 0.041, 1.0])
def test_out_of_bound_proposals_fail_closed(
    examples: dict[str, Any],
    value: float,
) -> None:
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
    capability = deepcopy(examples["capability"])
    capability[field] = value
    with pytest.raises(ProtocolCompilationError, match=message):
        compile_protocol_package(_request(examples, capability=capability))


def test_unqualified_and_expired_claims_fail_closed(examples: dict[str, Any]) -> None:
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


def test_refuses_visual_ir_repeating_inside_photoparoxysmal_band(examples: dict[str, Any]) -> None:
    """Live visual IR channels repeating in (3, 30) Hz are refused at compile time."""
    pkg_v0 = deepcopy(examples["legacy_v0"])
    cap = deepcopy(examples["capability"])
    pkg_v0["ir_template"]["channels"][0]["modality_id"] = "visual_display"
    pkg_v0["ir_template"]["channels"][0]["limits"][0]["quantity_id"] = "luminance"
    pkg_v0["ir_template"]["channels"][0]["limits"][0]["unit_ucum"] = "cd/m2"
    pkg_v0["ir_template"]["channels"][0]["limits"][0]["maximum"] = 100.0
    pkg_v0["ir_template"]["channels"][0]["segments"] = [
        {
            "segment_id": f"seg-{idx}",
            "offset_ns": idx * 25_000_000,
            "duration_ns": 25_000_000,
            "quantity_id": "luminance",
            "target": {"value": 45.0 if idx % 2 == 0 else 0.2, "unit_ucum": "cd/m2"},
        }
        for idx in range(4)
    ]
    pkg_v0["ir_template"]["timing"]["duration_ns"] = 100_000_000
    pkg_v0["allowed_adaptations"] = []
    cap["channels"][0]["modality_id"] = "visual_display"
    pkg_20 = migrate_protocol_package_v0(LegacyProtocolPackageV0.model_validate(pkg_v0))

    req_20hz = _request(examples, package=pkg_20, capability=cap, proposals=[])
    with pytest.raises(ProtocolCompilationError, match="photoparoxysmal provocation band"):
        compile_protocol_package(req_20hz)

    # 40 Hz (12.5 ms ON / 12.5 ms OFF >= 30 Hz) clears the compile-time provocation gate.
    pkg_40_v0 = deepcopy(pkg_v0)
    for idx, seg in enumerate(pkg_40_v0["ir_template"]["channels"][0]["segments"]):
        seg["offset_ns"] = idx * 12_500_000
        seg["duration_ns"] = 12_500_000
    pkg_40_v0["ir_template"]["timing"]["duration_ns"] = 50_000_000
    pkg_40 = migrate_protocol_package_v0(LegacyProtocolPackageV0.model_validate(pkg_40_v0))
    compiled_40 = compile_protocol_package(
        _request(examples, package=pkg_40, capability=cap, proposals=[])
    )
    assert len(compiled_40.ir.channels[0].segments) == 4
