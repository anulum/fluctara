# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real-stack visual runtime browser-test server
"""Seed production services in isolated SQLite stores and serve the real API."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from runpy import run_path
from typing import Any

from fluctara.db.engine import sqlite_url_for_path


def _require(response: Any, status: int) -> dict[str, Any]:
    if response.status_code != status:
        raise RuntimeError(f"seed request failed: {response.status_code} {response.text}")
    value: dict[str, Any] = response.json()
    return value


def main() -> None:
    """Serve real visual qualification APIs and dispose acquired state on graceful stop."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from tests.e2e.disposable_runtime import disposable_runtime
    from tests.qualification_support import current_evidence

    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8766, type=int)
    parser.add_argument("--state", required=True, type=Path)
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[2]
    os.chdir(root)
    with disposable_runtime(args.state, prefix="fluctara-visual-real-") as (temp, state):
        os.environ.update(
            {
                "FLUCTARA_AUTH_SECRET": "visual-real-stack-secret-2026",
                "FLUCTARA_AUTH_DB_PATH": str(temp / "auth.db"),
                "FLUCTARA_RIGHTS_DB_PATH": str(temp / "rights.db"),
                "FLUCTARA_PHI_ENCRYPTION_KEY": "visual-real-stack-phi-key",
                "FLUCTARA_CORS_ORIGINS": "http://127.0.0.1:3100",
            }
        )

        import uvicorn
        from fastapi.testclient import TestClient

        from fluctara.contracts.capability import CapabilityDescriptor
        from fluctara.contracts.programme_catalogue import (
            EvidenceCeiling,
            ProgrammeCreate,
            ProgrammeLifecycle,
            ProgrammeVersionCreate,
            ProgrammeVersionTransition,
        )
        from fluctara.contracts.qualification import (
            QualificationClaimCreate,
            QualificationStatus,
            QualificationTransitionRequest,
        )
        from fluctara.db import engine as engine_mod
        from fluctara.devices.capability import CapabilityDiscoveryService
        from fluctara.personalization.constraint_candidate_store import ConstraintCandidateStore
        from fluctara.personalization.constraint_contracts import (
            AdaptationPreference,
            ConstraintCandidate,
            ConstraintCandidateRegistration,
        )
        from fluctara.platform.auth import create_token
        from fluctara.platform.user_store_provider import get_user_store
        from fluctara.programmes.store import ProgrammeStore
        from fluctara.qualification.registry import QualificationRegistry
        from fluctara.server import create_app

        compiler_api_support = run_path(
            str(root / "tests/integration/test_personal_constraint_compiler_api.py")
        )
        compiler_support = run_path(str(root / "tests/unit/test_personal_constraint_compiler.py"))
        seed_personal_inputs = compiler_api_support["_seed_personal_inputs"]
        multimodal_capability = compiler_support["_multimodal_capability"]
        visual_package = compiler_support["_visual_package"]
        visual_qualification = compiler_support["_visual_qualification"]

        engine_mod.init_db(sqlite_url_for_path(temp / "runtime.db"))
        user = get_user_store().create_user(
            "visual-real@fluctara.test",
            "Visual Runtime Owner",
            "Visual-real-stack-password-2026",
        )
        examples = json.loads(
            (root / "tests/fixtures/protocol_package_v1_examples.json").read_text(encoding="utf-8")
        )
        package = visual_package(examples)
        capability_payload = multimodal_capability(examples).model_dump(mode="json", by_alias=True)
        visual_channel = next(
            channel
            for channel in capability_payload["channels"]
            if channel["modality_id"] == "visual_display"
        )
        visual_channel["calibration"]["authority"] = "measured"
        capability = CapabilityDescriptor.model_validate(capability_payload)
        source_claim = visual_qualification(examples)
        target = source_claim.target.model_copy(
            update={"actuator_ids": ("display", "visual.output")}
        )
        observed = datetime.now(UTC).replace(microsecond=0)

        db = engine_mod.get_session()
        try:
            programmes = ProgrammeStore(db)
            programmes.create_programme(
                user.id,
                user.id,
                ProgrammeCreate(
                    idempotency_key="visual-real-programme-create",
                    programme_id="programme.focus",
                    slug="visual-real-focus",
                    title="Visual Real Stack Focus",
                ),
            )
            programmes.create_version(
                user.id,
                user.id,
                "programme.focus",
                ProgrammeVersionCreate(
                    idempotency_key="visual-real-programme-version",
                    expected_revision=1,
                    version="1.0.0",
                    name="Visual Real Stack Focus",
                    description="A bounded visual runtime integration programme.",
                    locales=("en-US",),
                    compatibility=(f"package-sha256:{package.package_sha256}",),
                    evidence_ceiling=EvidenceCeiling.WELLNESS_NON_DIAGNOSTIC,
                ),
            )
            programmes.transition_version(
                user.id,
                user.id,
                "programme.focus",
                "1.0.0",
                ProgrammeVersionTransition(
                    idempotency_key="visual-real-programme-active",
                    expected_revision=2,
                    target=ProgrammeLifecycle.ACTIVE,
                    reason="real browser integration activation",
                ),
            )
            CapabilityDiscoveryService(db).record_descriptor(user.id, capability)
            qualifications = QualificationRegistry(db)
            draft = qualifications.create_claim(
                user.id,
                user.id,
                QualificationClaimCreate(
                    qualification_id="qualification.visual.1",
                    target=target,
                    evidence=current_evidence(source_claim, observed),
                    limitations=(),
                    expires_at=observed + timedelta(days=30),
                ),
            )
            review = qualifications.transition(
                user.id,
                user.id,
                draft.qualification_id,
                QualificationTransitionRequest(
                    expected_version=1,
                    target_status=QualificationStatus.UNDER_REVIEW,
                    reason_code="visual.real.review",
                    evidence_ids=tuple(item.evidence_id for item in source_claim.evidence),
                ),
            )
            qualifications.transition(
                user.id,
                user.id,
                draft.qualification_id,
                QualificationTransitionRequest(
                    expected_version=review.version,
                    target_status=QualificationStatus.QUALIFIED,
                    reason_code="visual.real.qualified",
                    evidence_ids=tuple(item.evidence_id for item in source_claim.evidence),
                ),
            )
            ConstraintCandidateStore(db).register(
                user.id,
                ConstraintCandidateRegistration(
                    idempotency_key="visual-real-candidate",
                    display_name="Instrumented visual display",
                    candidate=ConstraintCandidate(
                        candidate_id="candidate.visual",
                        programme_id="programme.focus",
                        programme_version="1.0.0",
                        qualification_id="qualification.visual.1",
                        package=package,
                        adaptation_preferences=(
                            AdaptationPreference(
                                adaptation_id="visual.luminance.target",
                                conservative_value=20.0,
                                standard_value=20.0,
                            ),
                        ),
                    ),
                ),
            )
        finally:
            db.close()

        token = create_token(user.id, os.environ["FLUCTARA_AUTH_SECRET"])
        client = TestClient(create_app())
        client.headers["Authorization"] = f"Bearer {token}"
        seed_personal_inputs(client, observed)
        profile_request = {
            "idempotency_key": "visual-real-measurement",
            "profile_id": "visual-real-profile",
            "expected_revision": 0,
            "display_id": capability.descriptor_id,
            "display_fingerprint": "7" * 64,
            "capability_revision": capability.revision,
            "qualification_id": "qualification.visual.1",
            "qualification_version": 3,
            "calibration_id": "cal-visual-1",
            "instrument_id": "visual-real-meter",
            "instrument_calibration_ref": "visual-real-laboratory-record",
            "measured_at": observed.isoformat(),
            "expires_at": (observed + timedelta(days=30)).isoformat(),
            "transfer": [
                {"drive": 0.0, "luminance_cd_m2": 0.2, "cie_x": 0.31, "cie_y": 0.33},
                {"drive": 0.5, "luminance_cd_m2": 45.0, "cie_x": 0.31, "cie_y": 0.33},
                {"drive": 1.0, "luminance_cd_m2": 120.0, "cie_x": 0.31, "cie_y": 0.33},
            ],
            "geometry": {
                "viewing_distance_m": 0.7,
                "horizontal_field_deg": 35.0,
                "vertical_field_deg": 22.0,
                "ambient_illuminance_lx": 80.0,
            },
            "refresh": {"minimum_hz": 120.0, "maximum_hz": 144.0, "variable_refresh": True},
            "uncertainty": {
                "luminance_percent": 2.0,
                "chromaticity_xy": 0.002,
                "timing_ms": 0.1,
                "coverage_factor": 2.0,
            },
        }
        _require(client.post("/api/v1/capabilities/visual-calibrations", json=profile_request), 200)
        client.close()

        args.state.parent.mkdir(parents=True, exist_ok=True)
        json.dump(
            {
                "token": token,
                "csrf": "visual-real-csrf",
                "user": {
                    "id": user.id,
                    "email": user.email,
                    "display_name": user.display_name,
                },
            },
            state,
        )
        state.flush()
        uvicorn.run(create_app(), host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
