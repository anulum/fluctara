# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personal Constraint Compiler Benchmark
"""Loaded-workstation regression benchmark for bounded control-plane selection."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest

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
from fluctara.contracts.protocol_package import ProtocolPackageV1
from fluctara.contracts.qualification import QualificationClaim
from fluctara.personalization.constraint_compiler import compile_personal_constraints
from fluctara.personalization.constraint_contracts import (
    AdaptationPreference,
    ConstraintCandidate,
    PersonalConstraintInput,
)
from fluctara.personalization.substitution_atlas import (
    load_accessibility_substitution_atlas,
)
from fluctara.profiles.contracts import SelectiveProfileResponse

FIXTURE = Path("tests/fixtures/protocol_package_v1_examples.json")


def _request() -> PersonalConstraintInput:
    fixture = cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))
    instant = datetime(2026, 7, 30, 20, tzinfo=UTC)
    capability_payload = deepcopy(fixture["capability"])
    capability_payload["channels"][0]["calibration"] = {
        "state": "current",
        "calibration_id": "cal-audio-1",
        "observed_at_ns": 1,
        "expires_at_ns": 9_000_000_000_000_000,
        "authority": "device_reported",
        "source_ref": "benchmark-calibration",
    }
    package = ProtocolPackageV1.model_validate(fixture["package_v1"])
    candidates = tuple(
        ConstraintCandidate(
            candidate_id=f"candidate.{index:03d}",
            programme_id="programme.focus",
            programme_version="1.0.0",
            qualification_id="qualification.audio.1",
            priority=index,
            package=package,
            adaptation_preferences=(
                AdaptationPreference(
                    adaptation_id="audio.pressure.target",
                    conservative_value=0.01,
                    standard_value=0.03,
                ),
            ),
        )
        for index in range(32)
    )
    return PersonalConstraintInput(
        substitution_atlas=load_accessibility_substitution_atlas(),
        programme=ProgrammeVersion(
            programme_id="programme.focus",
            version="1.0.0",
            name="Focus",
            description="Benchmark programme",
            locales=("en-US",),
            compatibility=(f"package-sha256:{package.package_sha256}",),
            evidence_ceiling=EvidenceCeiling.WELLNESS_NON_DIAGNOSTIC,
            content_sha256="1" * 64,
            lifecycle=ProgrammeLifecycle.ACTIVE,
            state_revision=1,
            created_at=instant,
            state_changed_at=instant,
        ),
        profile=SelectiveProfileResponse(
            profile_id="benchmark-profile",
            revision=1,
            purpose_id="PUR-PERSONALISE",
            fields=(),
            omitted_expired=(),
        ),
        readiness=ReadinessInputs(
            context_id="benchmark-context",
            revision=1,
            state=ReadinessInputState.AVAILABLE,
            reasons=("live_context_inputs_available",),
            fields=(
                ContextField(
                    field_id="CTX-ACTIVITY",
                    path="context.activity",
                    purpose_id="PUR-SESSION",
                    state=ContextValueState.VALUE,
                    value="resting",
                    source="self_report",
                    quality="declared",
                    observed_at=instant,
                    expires_at=instant + timedelta(minutes=30),
                ),
            ),
            missing_field_ids=(),
            expired_field_ids=(),
            user_stop_active=False,
            contraindication_refs=(),
        ),
        capability=CapabilityDescriptor.model_validate(capability_payload),
        qualifications=(QualificationClaim.model_validate(fixture["qualification"]),),
        compile_at=instant,
        candidates=candidates,
    )


@pytest.mark.benchmark(group="personal-constraint-compiler")
def test_compile_32_qualified_candidates(benchmark: Any) -> None:
    """Track deterministic 32-candidate selection; this is not an isolated claim."""

    request = _request()
    result = benchmark(compile_personal_constraints, request)
    assert result.selected_candidate_id == "candidate.000"
    assert len(result.excluded_options) == 31
