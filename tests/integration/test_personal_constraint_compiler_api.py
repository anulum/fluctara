# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personal Constraint Compiler API Integration Tests
"""Real auth, privacy, encrypted stores, owner scope, conflicts, and restart tests."""

from __future__ import annotations

import json
from collections.abc import Iterator
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import reset_rights_store
from fluctara.contracts.capability import CapabilityDescriptor
from fluctara.contracts.programme_catalogue import (
    EvidenceCeiling,
    ProgrammeCreate,
    ProgrammeLifecycle,
    ProgrammeVersionCreate,
    ProgrammeVersionTransition,
)
from fluctara.contracts.protocol_package import (
    LegacyProtocolPackageV0,
    ProtocolPackageV1,
    migrate_protocol_package_v0,
)
from fluctara.contracts.qualification import (
    QualificationClaim,
    QualificationClaimCreate,
    QualificationStatus,
    QualificationTransitionRequest,
)
from fluctara.db import engine as engine_mod
from fluctara.db.engine import sqlite_url_for_path
from fluctara.devices.capability import CapabilityDiscoveryService
from fluctara.personalization.substitution_atlas import load_accessibility_substitution_atlas_v2
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import PURPOSE_REGISTRY_VERSION, notice_version_for
from fluctara.profiles.policy import PROFILE_SCHEMA_VERSION
from fluctara.programmes.store import ProgrammeStore
from fluctara.qualification.registry import QualificationRegistry
from fluctara.server import _AUTH_SECRET, create_app
from tests.qualification_support import current_evidence

FIXTURE = Path("tests/fixtures/protocol_package_v1_examples.json")
API = "/api/v1/personalization/constraint-compile"
REGISTERED_API = f"{API}/registered"
CANDIDATE_API = "/api/v1/personalization/constraint-candidates"
OWNER = "constraint-owner"


def _visual_package(examples: dict[str, Any]) -> ProtocolPackageV1:
    payload = deepcopy(examples["legacy_v0"])
    payload["package_id"] = "package.visual.focus"
    payload["compatibility"]["bindings"][0]["capability_channel_id"] = "visual.output"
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


@pytest.fixture(scope="module")
def examples() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))


@pytest.fixture
def constraint_runtime(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    examples: dict[str, Any],
) -> Iterator[tuple[Any, Path, datetime, dict[str, Any]]]:
    """Start an isolated production app and seed exact runtime authorities."""

    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    database = tmp_path / "app.db"
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "constraint-api-test-key")
    reset_rights_store()
    engine_mod.init_db(sqlite_url_for_path(database))
    compile_at = datetime.now(UTC).replace(microsecond=0)
    visual_package = _visual_package(examples)
    capability_payload = deepcopy(examples["capability"])
    capability_payload["channels"][0]["calibration"] = {
        "state": "current",
        "calibration_id": "cal-audio-1",
        "observed_at_ns": 1,
        "expires_at_ns": 9_000_000_000_000_000,
        "authority": "device_reported",
        "source_ref": "integration-calibration",
    }
    visual_channel = deepcopy(capability_payload["channels"][0])
    visual_channel.update(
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
                "source_ref": "integration-visual-calibration",
            },
        }
    )
    capability_payload["channels"].append(visual_channel)
    capability = CapabilityDescriptor.model_validate(capability_payload)
    qualification_fixture = QualificationClaim.model_validate(examples["qualification"])
    session = engine_mod.get_session()
    try:
        programmes = ProgrammeStore(session)
        programmes.create_programme(
            OWNER,
            OWNER,
            ProgrammeCreate(
                idempotency_key="constraint-programme-create",
                programme_id="programme.focus",
                slug="constraint-focus",
                title="Constraint Focus",
            ),
        )
        programmes.create_version(
            OWNER,
            OWNER,
            "programme.focus",
            ProgrammeVersionCreate(
                idempotency_key="constraint-programme-version",
                expected_revision=1,
                version="1.0.0",
                name="Constraint Focus One",
                description="A bounded local technical programme.",
                locales=("en-US",),
                compatibility=(
                    f"package-sha256:{examples['package_v1']['package_sha256']}",
                    f"package-sha256:{visual_package.package_sha256}",
                ),
                evidence_ceiling=EvidenceCeiling.WELLNESS_NON_DIAGNOSTIC,
            ),
        )
        programmes.transition_version(
            OWNER,
            OWNER,
            "programme.focus",
            "1.0.0",
            ProgrammeVersionTransition(
                idempotency_key="constraint-programme-active",
                expected_revision=2,
                target=ProgrammeLifecycle.ACTIVE,
                reason="local exact-version activation",
            ),
        )
        CapabilityDiscoveryService(session).record_descriptor(OWNER, capability)
        qualifications = QualificationRegistry(session)
        draft = qualifications.create_claim(
            OWNER,
            OWNER,
            QualificationClaimCreate(
                qualification_id="qualification.audio.1",
                target=qualification_fixture.target,
                evidence=current_evidence(qualification_fixture, compile_at),
                limitations=(),
                expires_at=compile_at + timedelta(days=30),
            ),
        )
        review = qualifications.transition(
            OWNER,
            OWNER,
            draft.qualification_id,
            QualificationTransitionRequest(
                expected_version=1,
                target_status=QualificationStatus.UNDER_REVIEW,
                reason_code="integration.review",
                evidence_ids=("evidence.audio.positive",),
            ),
        )
        qualifications.transition(
            OWNER,
            OWNER,
            draft.qualification_id,
            QualificationTransitionRequest(
                expected_version=review.version,
                target_status=QualificationStatus.QUALIFIED,
                reason_code="integration.qualified",
                evidence_ids=("evidence.audio.positive",),
            ),
        )
        visual_target = qualification_fixture.target.model_copy(
            update={
                "site_ids": ("eyes",),
                "protocol_id": visual_package.package_id,
                "actuator_ids": ("display",),
            }
        )
        visual_draft = qualifications.create_claim(
            OWNER,
            OWNER,
            QualificationClaimCreate(
                qualification_id="qualification.visual.1",
                target=visual_target,
                evidence=current_evidence(qualification_fixture, compile_at),
                limitations=(),
                expires_at=compile_at + timedelta(days=30),
            ),
        )
        visual_review = qualifications.transition(
            OWNER,
            OWNER,
            visual_draft.qualification_id,
            QualificationTransitionRequest(
                expected_version=1,
                target_status=QualificationStatus.UNDER_REVIEW,
                reason_code="integration.visual.review",
                evidence_ids=("evidence.audio.positive",),
            ),
        )
        qualifications.transition(
            OWNER,
            OWNER,
            visual_draft.qualification_id,
            QualificationTransitionRequest(
                expected_version=visual_review.version,
                target_status=QualificationStatus.QUALIFIED,
                reason_code="integration.visual.qualified",
                evidence_ids=("evidence.audio.positive",),
            ),
        )
    finally:
        session.close()
    try:
        yield create_app(), database, compile_at, capability_payload
    finally:
        reset_rights_store()
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_factory


def _client(app: Any, owner_id: str = OWNER) -> TestClient:
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(owner_id, _AUTH_SECRET)}"
    return client


def _grant(client: TestClient, purpose: str) -> None:
    response = client.post(
        "/api/v1/privacy/consent",
        json={"purpose": purpose, "granted": True},
    )
    assert response.status_code == 200, response.text


def _seed_personal_inputs(
    client: TestClient,
    observed: datetime,
    *,
    accessibility_alternative: str | None = None,
) -> None:
    _grant(client, "PUR-PERSONALISE")
    _grant(client, "PUR-DEVICE")
    profile_fields = [
        {
            "field_id": "FLD-PREF-INTENSITY",
            "state": "value",
            "value": "conservative",
            "provenance": "self_report",
            "confidence": "declared",
            "effective_at": observed.isoformat(),
            "expires_at": (observed + timedelta(hours=12)).isoformat(),
        }
    ]
    if accessibility_alternative is not None:
        profile_fields.append(
            {
                "field_id": "FLD-ACCESS-ALTERNATIVE",
                "state": "value",
                "value": accessibility_alternative,
                "provenance": "self_report",
                "confidence": "declared",
                "effective_at": observed.isoformat(),
                "expires_at": (observed + timedelta(hours=12)).isoformat(),
            }
        )
    profile = client.post(
        "/api/v1/body-profile/revisions",
        json={
            "idempotency_key": "constraint-profile-1",
            "expected_revision": 0,
            "schema_version": PROFILE_SCHEMA_VERSION,
            "notice_version": notice_version_for("PUR-PERSONALISE"),
            "purpose_id": "PUR-PERSONALISE",
            "fields": profile_fields,
        },
    )
    assert profile.status_code == 201, profile.text

    def field(field_id: str, value: str) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "field_id": field_id,
            "state": "value",
            "value": value,
            "observed_at": observed.isoformat(),
            "expires_at": (observed + timedelta(minutes=30)).isoformat(),
            "uncertainty": 0.1,
        }
        if field_id == "CTX-SENSOR-QUALITY":
            payload.update(
                {
                    "source": "device_import",
                    "quality": "measured_with_quality",
                    "method": "integration-frame-quality",
                    "frame_id": "constraint-frame-1",
                }
            )
        else:
            payload.update({"source": "self_report", "quality": "declared"})
        return payload

    context = client.post(
        "/api/v1/context-profile/events",
        json={
            "idempotency_key": "constraint-context-1",
            "expected_revision": 0,
            "schema_version": "fluctara.context-profile.v1",
            "notice_version": PURPOSE_REGISTRY_VERSION,
            "fields": [
                field("CTX-ACTIVITY", "resting"),
                field("CTX-SELF-REPORT", "ready"),
                field("CTX-SENSOR-QUALITY", "good"),
            ],
        },
    )
    assert context.status_code == 201, context.text


def within_atlas_review(at: datetime) -> datetime:
    """Return ``at``, or the last second of the packaged atlas's review once that has ended.

    A substitution compiles only while the review of the atlas is current. A caller names the
    compile time, so a test of a permitted substitution stays inside the review that exists.
    """
    review = load_accessibility_substitution_atlas_v2().review
    return min(at, review.expires_at - timedelta(seconds=1))


def _command(examples: dict[str, Any], compile_at: datetime) -> dict[str, Any]:
    return {
        "programme_id": "programme.focus",
        "programme_version": "1.0.0",
        "expected_profile_revision": 1,
        "context_revision": 1,
        "device_id": "device.audio.1",
        "compile_at": compile_at.isoformat(),
        "candidates": [
            {
                "candidate_id": "candidate.audio",
                "programme_id": "programme.focus",
                "programme_version": "1.0.0",
                "qualification_id": "qualification.audio.1",
                "package": examples["package_v1"],
                "adaptation_preferences": [
                    {
                        "adaptation_id": "audio.pressure.target",
                        "conservative_value": 0.01,
                        "standard_value": 0.03,
                    }
                ],
            }
        ],
    }


def test_real_api_is_private_deterministic_restart_safe_and_owner_scoped(
    constraint_runtime: tuple[Any, Path, datetime, dict[str, Any]],
    examples: dict[str, Any],
) -> None:
    app, database, compile_at, _ = constraint_runtime
    owner = _client(app)
    command = _command(examples, compile_at)
    assert TestClient(app).post(API, json=command).status_code == 401
    assert owner.post(API, json=command).status_code == 403
    _seed_personal_inputs(owner, compile_at)

    first = owner.post(API, json=command)
    second = owner.post(API, json=command)
    assert first.status_code == 200, first.text
    assert first.json() == second.json()
    assert first.json()["modalities"] == ["audio_air"]
    assert first.json()["scalar_envelopes"][0]["applied"] == 0.01
    assert (
        first.json()["compilation"]["ir"]["channels"][0]["segments"][0]["target"]["value"] == 0.01
    )

    stale = deepcopy(command)
    stale["expected_profile_revision"] = 99
    refused_stale = owner.post(API, json=stale)
    assert (refused_stale.status_code, refused_stale.json()) == (
        409,
        {"detail": "requested profile revision 99, current revision is 1"},
    )
    stopped = deepcopy(command)
    stopped["user_stop_active"] = True
    stop_response = owner.post(API, json=stopped)
    assert stop_response.status_code == 422
    assert stop_response.json() == {
        "detail": {
            "code": "readiness_blocked",
            "message": "stop, contraindication, or self-report blocks compilation",
        }
    }

    stranger = _client(app, "constraint-stranger")
    _grant(stranger, "PUR-PERSONALISE")
    foreign_profile = stranger.post(API, json=command)
    assert (foreign_profile.status_code, foreign_profile.json()) == (
        404,
        {"detail": "profile not found"},
    )

    reset_rights_store()
    engine_mod.init_db(sqlite_url_for_path(database))
    restarted = _client(create_app())
    after_restart = restarted.post(API, json=command)
    assert after_restart.status_code == 200, after_restart.text
    assert after_restart.json() == first.json()


def test_registered_compile_keeps_packages_server_side_and_survives_restart(
    constraint_runtime: tuple[Any, Path, datetime, dict[str, Any]],
    examples: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, database, compile_at, _ = constraint_runtime
    owner = _client(app)
    registration = {
        "idempotency_key": "constraint-candidate-registration-1",
        "display_name": "Calibrated audio",
        "candidate": _command(examples, compile_at)["candidates"][0],
    }
    assert TestClient(app).post(CANDIDATE_API, json=registration).status_code == 401
    assert owner.post(CANDIDATE_API, json=registration).status_code == 403
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", OWNER)
    created = owner.post(CANDIDATE_API, json=registration)
    assert created.status_code == 201, created.text
    assert created.json().keys().isdisjoint({"candidate", "package"})
    assert owner.post(CANDIDATE_API, json=registration).json() == created.json()

    listing = owner.get(CANDIDATE_API)
    assert listing.status_code == 200
    assert listing.json() == [created.json()]
    assert owner.get(CANDIDATE_API, params={"programme_id": "other"}).json() == []
    _seed_personal_inputs(owner, compile_at)
    command = _command(examples, compile_at)
    command.pop("candidates")
    command["candidate_ids"] = ["candidate.audio"]
    compiled = owner.post(REGISTERED_API, json=command)
    assert compiled.status_code == 200, compiled.text
    assert compiled.json()["selected_candidate_id"] == "candidate.audio"

    stranger = _client(app, "constraint-stranger")
    _grant(stranger, "PUR-PERSONALISE")
    assert stranger.get(CANDIDATE_API).json() == []
    foreign_candidate = stranger.post(REGISTERED_API, json=command)
    assert (foreign_candidate.status_code, foreign_candidate.json()) == (
        404,
        {"detail": "constraint candidate not found: candidate.audio"},
    )

    reset_rights_store()
    engine_mod.init_db(sqlite_url_for_path(database))
    restarted = _client(create_app())
    assert restarted.get(CANDIDATE_API).json() == [created.json()]
    after_restart = restarted.post(REGISTERED_API, json=command)
    assert after_restart.status_code == 200, after_restart.text
    assert after_restart.json() == compiled.json()


def test_api_rejects_withdrawn_context_purpose_before_decryption(
    constraint_runtime: tuple[Any, Path, datetime, dict[str, Any]],
    examples: dict[str, Any],
) -> None:
    app, _, compile_at, _ = constraint_runtime
    owner = _client(app)
    _seed_personal_inputs(owner, compile_at)
    denied = owner.post(
        "/api/v1/privacy/consent",
        json={"purpose": "PUR-DEVICE", "granted": False},
    )
    assert denied.status_code == 200
    response = owner.post(API, json=_command(examples, compile_at))
    assert response.status_code == 403


def test_real_api_selects_only_explicit_reviewed_accessibility_alternative(
    constraint_runtime: tuple[Any, Path, datetime, dict[str, Any]],
    examples: dict[str, Any],
) -> None:
    """A named substitution compiles from the second its atlas was reviewed, never before."""
    app, _, compile_at, _ = constraint_runtime
    owner = _client(app)
    _seed_personal_inputs(owner, compile_at, accessibility_alternative="visual")
    visual_package = _visual_package(examples)
    command = _command(examples, within_atlas_review(compile_at))
    command["candidates"] = [
        {
            "candidate_id": "candidate.visual-substitution",
            "programme_id": "programme.focus",
            "programme_version": "1.0.0",
            "qualification_id": "qualification.visual.1",
            "package": visual_package.model_dump(mode="json", by_alias=True),
            "substitution_for": ["audio_air"],
            "substitution_recipe_ids": ["alternative.audio-to-visual"],
        }
    ]
    response = owner.post(API, json=command)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["selected_candidate_id"] == "candidate.visual-substitution"
    assert body["modalities"] == ["visual_display"]
    assert body["substitutions"] == ["audio_air"]
    assert body["substitution_decisions"][0]["outcome_equivalence"] is False
    assert body["substitution_decisions"][0]["requested_preference"] == "visual"

    reviewed_at = load_accessibility_substitution_atlas_v2().review.reviewed_at
    command["compile_at"] = reviewed_at.isoformat()
    assert owner.post(API, json=command).status_code == 200
    command["compile_at"] = (reviewed_at - timedelta(seconds=1)).isoformat()
    unreviewed = owner.post(API, json=command)
    assert (unreviewed.status_code, unreviewed.json()["detail"]["code"]) == (
        422,
        "no_safe_candidate",
    )


def test_api_maps_candidate_conflicts_binding_errors_and_stale_context_revision(
    constraint_runtime: tuple[Any, Path, datetime, dict[str, Any]],
    examples: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Candidate conflicts return 409, invalid playback bindings 422, and stale context 409."""

    app, _, compile_at, _ = constraint_runtime
    owner = _client(app)
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", OWNER)
    candidate = _command(examples, compile_at)["candidates"][0]

    bad_binding = {
        "idempotency_key": "constraint-candidate-bad-binding",
        "display_name": "Unbound audio",
        "candidate": candidate,
        "playback_template_id": "nonexistent.template",
        "playback_asset_id": "asset.missing",
    }
    binding_response = owner.post(CANDIDATE_API, json=bad_binding)
    assert binding_response.status_code == 422
    assert "playback template is not in the built-in catalogue" in binding_response.json()["detail"]

    first = owner.post(
        CANDIDATE_API,
        json={
            "idempotency_key": "constraint-candidate-conflict-1",
            "display_name": "Calibrated audio",
            "candidate": candidate,
        },
    )
    assert first.status_code == 201, first.text

    duplicate_id = owner.post(
        CANDIDATE_API,
        json={
            "idempotency_key": "constraint-candidate-conflict-2",
            "display_name": "Calibrated audio",
            "candidate": candidate,
        },
    )
    assert duplicate_id.status_code == 409
    assert "already registered" in duplicate_id.json()["detail"]

    _seed_personal_inputs(owner, compile_at)
    stale_context = _command(examples, compile_at)
    stale_context["context_revision"] = 99
    stale_response = owner.post(API, json=stale_context)
    assert stale_response.status_code == 409
    assert "context revision" in stale_response.json()["detail"].lower()


def test_legacy_inverted_stored_candidate_lists_and_compiles_over_http_while_fresh_post_returns_422(
    constraint_runtime: tuple[Any, Path, datetime, dict[str, Any]],
    examples: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Historical inverted SQLite candidate lists & compiles cleanly (200); fresh writes 422."""
    import hashlib
    import json
    from copy import deepcopy
    from datetime import UTC
    from datetime import datetime as dt

    from fluctara.db.models import ConstraintCandidateRecord

    app, _database, compile_at, _ = constraint_runtime
    owner = _client(app)
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", OWNER)
    _seed_personal_inputs(owner, compile_at)

    base_cmd = _command(examples, compile_at)
    cand = deepcopy(base_cmd["candidates"][0])
    first_rule = cand["package"]["allowed_adaptations"][0]
    lo = float(first_rule["minimum"])
    hi = float(first_rule["maximum"])
    low_std = round(lo + (hi - lo) * 0.25, 6)
    high_cons = round(lo + (hi - lo) * 0.75, 6)
    cand["candidate_id"] = "candidate.legacy.inverted"
    cand["adaptation_preferences"] = [
        {
            "adaptation_id": first_rule["adaptation_id"],
            "conservative_value": high_cons,
            "standard_value": low_std,
        }
    ]
    registration = {
        "idempotency_key": "legacy-inverted-http-reg-1",
        "display_name": "Legacy inverted audio candidate",
        "candidate": cand,
    }

    # Fresh POST with inverted preference MUST return 422.
    fresh = owner.post(CANDIDATE_API, json=registration)
    assert fresh.status_code == 422, fresh.text

    # Reconstruct pre-existing legacy SQLite row using exact schema & digest convention.
    raw_json = json.dumps(registration, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(raw_json.encode("utf-8")).hexdigest()
    db = engine_mod.get_session()
    try:
        db.add(
            ConstraintCandidateRecord(
                owner_id=OWNER,
                candidate_id="candidate.legacy.inverted",
                programme_id=str(cand["programme_id"]),
                programme_version=str(cand["programme_version"]),
                idempotency_key="legacy-inverted-http-reg-1",
                request_sha256=digest,
                registration_json=raw_json,
                created_at=dt.now(UTC),
            )
        )
        db.commit()
    finally:
        db.close()

    # Authenticated listing route returns 200 (never 500).
    listed = owner.get(CANDIDATE_API)
    assert listed.status_code == 200, listed.text
    ids = [item["candidate_id"] for item in listed.json()]
    assert "candidate.legacy.inverted" in ids

    # Authenticated registered compile route returns 200 and safely narrows <= low_std.
    reg_cmd = deepcopy(base_cmd)
    reg_cmd.pop("candidates")
    reg_cmd["candidate_ids"] = ["candidate.legacy.inverted"]
    compiled = owner.post(REGISTERED_API, json=reg_cmd)
    assert compiled.status_code == 200, compiled.text
    body = compiled.json()
    assert body["selected_candidate_id"] == "candidate.legacy.inverted"
    applied = float(body["scalar_envelopes"][0]["applied"])
    assert applied <= low_std
