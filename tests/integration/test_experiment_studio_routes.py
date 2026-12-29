# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — N-of-1 Experiment Studio route tests
"""Real authenticated HTTP, relational prerequisites, BOLA, and safety vetoes."""

from __future__ import annotations

import json
from collections.abc import Iterator
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, update
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.contracts.self_tracking_results import StudyAnalysisV2, StudyExport
from fluctara.db.deps import get_db
from fluctara.db.models import (
    Base,
    OutcomeRegistryRevisionRecord,
    ProgrammeVersionRecord,
    QualificationClaimRecord,
)
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app
from tests.qualification_support import current_claim_request

PROGRAMME_FIXTURE = Path("tests/fixtures/programme_catalogue_v1.json")
QUALIFICATION_FIXTURE = Path("tests/fixtures/qualification_claim_v1_examples.json")
OUTCOME_FIXTURE = Path("tests/fixtures/outcome_registry_v1_examples.json")
API = "/api/v1/self-tracking-studies"

_ENGINE = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_Session = sessionmaker(bind=_ENGINE, autoflush=False, expire_on_commit=False)


def _override_db() -> Iterator[Any]:
    with _Session() as db:
        yield db


_APP = create_app()
_APP.dependency_overrides[get_db] = _override_db


@pytest.fixture(autouse=True)
def _fresh_db(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    Base.metadata.drop_all(_ENGINE)
    Base.metadata.create_all(_ENGINE)
    monkeypatch.delenv("FLUCTARA_OPERATOR_USERS", raising=False)
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    yield
    reset_rights_store()


@pytest.fixture(scope="module")
def examples() -> dict[str, Any]:
    return {
        "programme": cast(
            dict[str, Any], json.loads(PROGRAMME_FIXTURE.read_text(encoding="utf-8"))
        ),
        "qualification": cast(
            dict[str, Any], json.loads(QUALIFICATION_FIXTURE.read_text(encoding="utf-8"))
        ),
        "outcome": cast(dict[str, Any], json.loads(OUTCOME_FIXTURE.read_text(encoding="utf-8"))),
    }


def _as(user_id: str) -> TestClient:
    """Return a client for ``user_id``, whose studies keep health records under PUR-BIOMETRIC."""
    get_rights_store().record_grant(
        user_id,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )
    client = TestClient(_APP)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _programme(
    client: TestClient,
    fixture: dict[str, Any],
    label: str,
) -> tuple[str, str]:
    programme_id = f"programme.{label}"
    create = deepcopy(fixture["programme_create"])
    create.update(
        {
            "idempotency_key": f"programme.create.{label}",
            "programme_id": programme_id,
            "slug": f"{label}-programme",
            "title": f"Programme {label.upper()}",
        }
    )
    assert client.post("/api/v1/programmes", json=create).status_code == 201
    version = deepcopy(fixture["version_create"])
    version["idempotency_key"] = f"programme.version.{label}"
    assert (
        client.post(f"/api/v1/programmes/{programme_id}/versions", json=version).status_code == 201
    )
    active = client.post(
        f"/api/v1/programmes/{programme_id}/versions/1.0.0/transitions",
        json={
            "idempotency_key": f"programme.transition.{label}",
            "expected_revision": 2,
            "target": "active",
            "reason": "Eligible local self-tracking input",
        },
    )
    assert active.status_code == 200, active.text
    return programme_id, active.json()["content_sha256"]


def _qualification(
    client: TestClient,
    fixture: dict[str, Any],
    label: str,
    programme_id: str,
) -> str:
    """Create and qualify a separate unexpired claim for one programme."""
    qualification_id = f"qualification.{label}"
    create = current_claim_request(fixture["create_request"])
    create["qualification_id"] = qualification_id
    create["target"]["protocol_id"] = programme_id
    create["target"]["protocol_version"] = "1.0.0"
    create["evidence"][0]["evidence_id"] = f"evidence.dataset.{label}"
    created = client.post("/api/v1/qualification/claims", json=create)
    assert created.status_code == 201, created.text
    for version, target in ((1, "under_review"), (2, "qualified")):
        transitioned = client.post(
            f"/api/v1/qualification/claims/{qualification_id}/transitions",
            json={
                "expected_version": version,
                "target_status": target,
                "reason_code": f"self_tracking.{target}",
                "evidence_ids": [f"evidence.dataset.{label}"],
            },
        )
        assert transitioned.status_code == 200, transitioned.text
    return qualification_id


def _setup(
    monkeypatch: pytest.MonkeyPatch,
    examples: dict[str, Any],
    user_id: str = "owner-experiment",
) -> tuple[TestClient, dict[str, Any], tuple[str, str]]:
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", user_id)
    client = _as(user_id)
    programme_a, _ = _programme(client, examples["programme"], "alpha")
    programme_b, _ = _programme(client, examples["programme"], "beta")
    qualification_a = _qualification(client, examples["qualification"], "alpha", programme_a)
    qualification_b = _qualification(client, examples["qualification"], "beta", programme_b)
    registry = client.post(
        "/api/v1/outcome-registries",
        json=examples["outcome"]["self_regulation"],
    )
    assert registry.status_code == 201, registry.text
    body = {
        "title": "Alpha versus beta focus",
        "programme_a": {
            "programme_id": programme_a,
            "version": "1.0.0",
            "qualification_id": qualification_a,
        },
        "programme_b": {
            "programme_id": programme_b,
            "version": "1.0.0",
            "qualification_id": qualification_b,
        },
        "outcome_registry_id": registry.json()["registry_id"],
        "primary_outcome_id": "measure.session_calm_rating",
        "baseline_days": 2,
        "period_days": 3,
        "washout_days": 1,
        "early_measurement_exclusion_days": 1,
        "cycles": 2,
        "minimum_adherence": 0.8,
        "limitations_acknowledged": True,
    }
    return client, body, (qualification_a, qualification_b)


def _record_scaled_pairs(
    client: TestClient,
    protocol: dict[str, Any],
    values: tuple[int, ...],
    factor: Fraction,
    *,
    exclude_periods: bool,
) -> None:
    """Submit the exact modelled values through the ordinary observation route."""
    for period in protocol["schedule"]:
        cycle = period["cycle_index"]
        if period["phase"] != "intervention":
            continue
        contrast = values[cycle]
        a, b = max(-contrast, 0), max(contrast, 0)
        outcome = float((b if period["condition"] == "B" else a) * factor)
        payload = {
            "protocol_sha256": protocol["protocol_sha256"],
            "adherence": 1.0,
            "outcome_value": outcome,
        }
        if exclude_periods and period["condition"] == "B":
            if cycle == 4:
                payload["outcome_value"] = None
                payload["missing_reason"] = "Synthetic missing observation"
            elif cycle == 5:
                payload["adherence"] = 0.5
        response = client.post(
            f"{API}/{protocol['study_id']}/periods/{period['period_index']}/observation",
            json=payload,
        )
        assert response.status_code == 200, response.text


def test_exact_ties_and_calculation_version_reach_analysis_and_export(
    monkeypatch: pytest.MonkeyPatch, examples: dict[str, Any]
) -> None:
    """Exercise real stored observations, unit changes, and v2 digest verification."""
    owner, request, _ = _setup(monkeypatch, examples)
    for index, (unit, factor, mixed_p) in enumerate(
        (
            ("ps", Fraction(1), 52 / 64),
            ("s", Fraction(1, 10**12), 48 / 64),
            ("{scaled-score}", Fraction(1, 2**44), 52 / 64),
        )
    ):
        registry = deepcopy(examples["outcome"]["self_regulation"])
        registry["registry_id"] = f"outcome-registry.sign-flip-{index}"
        outcome = next(
            measure
            for measure in registry["outcomes"]
            if measure["outcome_id"] == request["primary_outcome_id"]
        )
        outcome["unit"] = unit
        registry_response = owner.post("/api/v1/outcome-registries", json=registry)
        assert registry_response.status_code == 201, registry_response.text
        for contrasts, omit, expected, cycles in (
            ((1, 1, 1, 1, 1, 1), False, 2 / 64, 6),
            ((3, -2, 0, 1, 1, -1), False, mixed_p, 6),
            ((1, 2, 0, 4, 13, -17), True, 0.25, 4),
        ):
            created = owner.post(
                API,
                json={
                    **request,
                    "cycles": 6,
                    "outcome_registry_id": registry_response.json()["registry_id"],
                },
            )
            assert created.status_code == 201, created.text
            protocol = cast(dict[str, Any], created.json()["protocol"])
            _record_scaled_pairs(owner, protocol, contrasts, factor, exclude_periods=omit)
            study_path = f"{API}/{protocol['study_id']}"
            result = owner.get(study_path + "/analysis")
            assert result.status_code == 200, result.text
            analysis = StudyAnalysisV2.model_validate(result.json())
            assert analysis.unit == unit
            assert analysis.analyzable_cycles == cycles
            assert analysis.exact_randomization_p_value == expected
            assert analysis.calculation_version == "sign_flip_binary64_v2"
            assert analysis.claim_ceiling == "within_person_descriptive_comparison"
            assert owner.get(study_path + "/analysis").json() == result.json()

            exported = owner.get(study_path + "/export")
            assert exported.status_code == 200, exported.text
            export = StudyExport.model_validate(exported.json())
            assert export.schema_id == "fluctara.self-tracking-export.v2"
            assert export.analysis == analysis
            assert (
                exported.json()["analysis"]["calculation_version"] == analysis.calculation_version
            )


def test_authenticated_lifecycle_is_frozen_owner_scoped_and_exportable(
    monkeypatch: pytest.MonkeyPatch,
    examples: dict[str, Any],
) -> None:
    owner, request, _ = _setup(monkeypatch, examples)
    assert TestClient(_APP).get(API).status_code == 401
    created_response = owner.post(API, json=request)
    assert created_response.status_code == 201, created_response.text
    created = created_response.json()
    study_id = created["protocol"]["study_id"]
    digest = created["protocol"]["protocol_sha256"]

    assert created["status"] == "active"
    assert created["protocol"]["authority"] == "general_self_tracking"
    assert created["protocol"]["masking"] == "open_label_self_administered"
    assert owner.get(API).json() == [created]
    assert owner.get(f"{API}/{study_id}").json() == created
    foreign = _as("foreign-owner").get(f"{API}/{study_id}")
    assert (foreign.status_code, foreign.json()) == (
        404,
        {"detail": "self-tracking study not found"},
    )

    assignment = owner.get(f"{API}/{study_id}/next-assignment")
    assert assignment.status_code == 200
    assert assignment.json()["eligible"] is True
    assert assignment.json()["period"]["phase"] == "baseline"
    baseline_index = assignment.json()["period"]["period_index"]
    recorded = owner.post(
        f"{API}/{study_id}/periods/{baseline_index}/observation",
        json={"protocol_sha256": digest, "adherence": 1.0, "outcome_value": 4.0},
    )
    assert recorded.status_code == 200, recorded.text
    assert len(recorded.json()["observations"]) == 1

    deviation = owner.post(
        f"{API}/{study_id}/events",
        json={
            "protocol_sha256": digest,
            "kind": "deviation",
            "description": "Started one hour later than planned",
        },
    )
    assert deviation.status_code == 201
    assert deviation.json()["events"][0]["kind"] == "deviation"
    analysis = owner.get(f"{API}/{study_id}/analysis")
    assert analysis.status_code == 200
    assert analysis.json()["status"] == "insufficient_data"
    assert analysis.json()["claim_ceiling"] == "within_person_descriptive_comparison"
    exported = owner.get(f"{API}/{study_id}/export")
    assert exported.status_code == 200
    assert len(exported.json()["export_sha256"]) == 64

    conflict = owner.post(
        f"{API}/{study_id}/periods/{baseline_index}/observation",
        json={"protocol_sha256": digest, "adherence": 1.0, "outcome_value": 7.0},
    )
    assert (conflict.status_code, conflict.json()) == (
        409,
        {"detail": "period observation is already frozen"},
    )
    wrong_digest = owner.post(
        f"{API}/{study_id}/events",
        json={
            "protocol_sha256": "f" * 64,
            "kind": "deviation",
            "description": "Wrong frozen protocol",
        },
    )
    assert (wrong_digest.status_code, wrong_digest.json()) == (
        409,
        {"detail": "protocol digest does not match the frozen study"},
    )


def test_authority_and_ineligible_inputs_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
    examples: dict[str, Any],
) -> None:
    """Refuse ineligible studies, including one linked to a valid but unqualified draft."""
    owner, request, _ = _setup(monkeypatch, examples)
    clinical = deepcopy(request)
    clinical["authority"] = "clinical_research"
    assert owner.post(API, json=clinical).status_code == 422

    missing_qualification = deepcopy(request)
    missing_qualification["programme_a"]["qualification_id"] = "qualification.absent"
    response = owner.post(API, json=missing_qualification)
    assert response.status_code == 422
    assert response.json()["detail"] == "Selected study input is not eligible"

    missing_outcome = deepcopy(request)
    missing_outcome["primary_outcome_id"] = "outcome.absent"
    assert owner.post(API, json=missing_outcome).status_code == 422

    nonprimary = deepcopy(request)
    nonprimary["primary_outcome_id"] = "adherence.session_completion"
    assert owner.post(API, json=nonprimary).status_code == 422

    mismatch = deepcopy(request)
    mismatch["programme_a"]["qualification_id"] = request["programme_b"]["qualification_id"]
    assert owner.post(API, json=mismatch).status_code == 422

    draft = current_claim_request(examples["qualification"]["create_request"])
    draft["qualification_id"] = "qualification.draft"
    draft["target"]["protocol_id"] = request["programme_a"]["programme_id"]
    draft["target"]["protocol_version"] = "1.0.0"
    draft["evidence"][0]["evidence_id"] = "evidence.dataset.draft"
    assert owner.post("/api/v1/qualification/claims", json=draft).status_code == 201
    unqualified = deepcopy(request)
    unqualified["programme_a"]["qualification_id"] = "qualification.draft"
    assert owner.post(API, json=unqualified).status_code == 422

    withdrawn = owner.post(
        "/api/v1/programmes/programme.alpha/versions/1.0.0/transitions",
        json={
            "idempotency_key": "programme.transition.alpha.withdrawn",
            "expected_revision": 3,
            "target": "withdrawn",
            "reason": "No longer available",
        },
    )
    assert withdrawn.status_code == 200
    assert owner.post(API, json=request).status_code == 422


def test_current_adverse_qualification_evidence_vetoes_future_assignment(
    monkeypatch: pytest.MonkeyPatch,
    examples: dict[str, Any],
) -> None:
    owner, request, (qualification_a, _) = _setup(monkeypatch, examples)
    created_for_assignment = owner.post(API, json=request).json()
    created_for_observation = owner.post(API, json=request).json()
    study_id = created_for_assignment["protocol"]["study_id"]
    adverse = deepcopy(examples["qualification"]["adverse_evidence"])
    adverse["evidence_id"] = "evidence.adverse.alpha"
    suspended = owner.post(
        f"/api/v1/qualification/claims/{qualification_a}/evidence",
        json={"expected_version": 3, "evidence": [adverse]},
    )
    assert suspended.status_code == 200
    assert suspended.json()["status"] == "suspended"

    observation_veto = owner.post(
        f"{API}/{created_for_observation['protocol']['study_id']}/periods/0/observation",
        json={
            "protocol_sha256": created_for_observation["protocol"]["protocol_sha256"],
            "adherence": 1.0,
            "outcome_value": 5.0,
        },
    )
    assert observation_veto.status_code == 409

    assignment = owner.get(f"{API}/{study_id}/next-assignment")
    assert assignment.status_code == 200
    assert assignment.json()["eligible"] is False
    assert "no longer qualified" in assignment.json()["veto_reasons"][0]
    stopped = owner.get(f"{API}/{study_id}").json()
    assert stopped["status"] == "stopped"
    assert stopped["events"][-1]["kind"] == "safety_veto"


def test_current_catalogue_integrity_and_availability_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
    examples: dict[str, Any],
) -> None:
    owner, request, (_, qualification_b) = _setup(monkeypatch, examples)
    content_study = owner.post(API, json=request).json()["protocol"]["study_id"]
    missing_study = owner.post(API, json=request).json()["protocol"]["study_id"]
    with _Session.begin() as db:
        db.execute(
            update(ProgrammeVersionRecord)
            .where(ProgrammeVersionRecord.programme_id == "programme.alpha")
            .values(content_sha256="f" * 64)
        )
    content = owner.get(f"{API}/{content_study}/next-assignment").json()
    assert "eligibility is unavailable" in " ".join(content["veto_reasons"])

    with _Session.begin() as db:
        db.execute(
            delete(QualificationClaimRecord).where(
                QualificationClaimRecord.qualification_id == qualification_b
            )
        )
    unavailable = owner.get(f"{API}/{missing_study}/next-assignment").json()
    assert "eligibility is unavailable" in " ".join(unavailable["veto_reasons"])


def test_withdrawn_programme_vetoes_an_existing_study(
    monkeypatch: pytest.MonkeyPatch,
    examples: dict[str, Any],
) -> None:
    owner, request, _ = _setup(monkeypatch, examples)
    study_id = owner.post(API, json=request).json()["protocol"]["study_id"]
    withdrawn = owner.post(
        "/api/v1/programmes/programme.alpha/versions/1.0.0/transitions",
        json={
            "idempotency_key": "programme.transition.alpha.after-study",
            "expected_revision": 3,
            "target": "withdrawn",
            "reason": "Withdrawn after study creation",
        },
    )
    assert withdrawn.status_code == 200
    assignment = owner.get(f"{API}/{study_id}/next-assignment").json()
    assert "no longer active" in " ".join(assignment["veto_reasons"])


def test_tampered_outcome_registry_fails_creation_with_service_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    examples: dict[str, Any],
) -> None:
    owner, request, _ = _setup(monkeypatch, examples)
    with _Session.begin() as db:
        db.execute(update(OutcomeRegistryRevisionRecord).values(registry_json="{invalid"))
    response = owner.post(API, json=request)
    assert response.status_code == 503
    assert response.json()["detail"] == "Outcome registry integrity unavailable"


def test_tampered_programme_and_qualification_fail_creation_with_service_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    examples: dict[str, Any],
) -> None:
    owner, request, (qualification_a, _) = _setup(monkeypatch, examples)
    version_url = "/api/v1/programmes/programme.alpha/versions/1.0.0"
    valid_content_sha256 = owner.get(version_url).json()["content_sha256"]
    with _Session.begin() as db:
        db.execute(
            update(ProgrammeVersionRecord)
            .where(ProgrammeVersionRecord.programme_id == "programme.alpha")
            .values(content_sha256="f" * 64)
        )
    programme_response = owner.post(API, json=request)
    assert programme_response.status_code == 503
    assert programme_response.json()["detail"] == "Programme integrity unavailable"

    with _Session.begin() as db:
        db.execute(
            update(ProgrammeVersionRecord)
            .where(ProgrammeVersionRecord.programme_id == "programme.alpha")
            .values(content_sha256=valid_content_sha256)
        )
        db.execute(
            update(QualificationClaimRecord)
            .where(
                QualificationClaimRecord.qualification_id == qualification_a,
                QualificationClaimRecord.version == 3,
            )
            .values(claim_sha256="f" * 64)
        )
    qualification_response = owner.post(API, json=request)
    assert qualification_response.status_code == 503
    assert qualification_response.json()["detail"] == "Qualification integrity unavailable"


def test_absent_study_routes_return_not_found() -> None:
    owner = _as("owner-experiment")
    for suffix in ("", "/next-assignment", "/analysis", "/export"):
        assert owner.get(f"{API}/study-absent{suffix}").status_code == 404
    assert (
        owner.post(
            f"{API}/study-absent/events",
            json={
                "protocol_sha256": "a" * 64,
                "kind": "manual_stop",
                "description": "Absent",
            },
        ).status_code
        == 404
    )
