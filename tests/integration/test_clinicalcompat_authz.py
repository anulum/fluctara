# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Validation Compat Study-Ownership Authorisation Tests
"""Two-real-token authorisation tests for /api/v3/clinical/*.

The clinical validation surface (RCT studies, participants with demographics
and baseline clinical assessments, adverse events, regulatory compliance) was
ported from the single-user CCW standalone with no owner concept, so every
route acted on a study / participant / compliance record by id with no caller
identity — any authenticated user could read another investigator's
participant PII and clinical scores, list and enumerate foreign studies, enrol
planted participants (corrupting the trial), tamper with adverse events and
compliance, and aggregate foreign data through the dashboard.

These tests drive an owner and a separate attacker (two distinct bearer
tokens) and assert cross-investigator access is refused (404 for study/
participant reads — identical to a missing id; 400 folded into the contract's
conflated errors for enrol/record/report/compliance-update), the owner's data
is left untouched, and the owner's own access still works.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.clinicalcompat as cc_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _as(user_id: str) -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    cc_module._studies.clear()
    cc_module._participants.clear()
    cc_module._adverse_events.clear()
    cc_module._compliance_records.clear()
    cc_module._audit_trail.clear()
    cc_module._study_owners.clear()


@pytest.fixture
def owner() -> TestClient:
    return _as("investigator_alice")


@pytest.fixture
def attacker() -> TestClient:
    return _as("outsider_bob")


def _seed_trial(client: TestClient) -> tuple[str, str]:
    """Create a study, enrol a participant with PII + clinical scores, report an
    adverse event, and register compliance. Return (study_id, participant_id)."""
    study = client.post(
        "/api/v3/clinical/studies/create",
        json={"name": "Confidential RCT", "description": "private", "target_enrollment": 30},
    ).json()["study"]
    sid = study["study_id"]
    enroll = client.post(
        "/api/v3/clinical/participants/enroll",
        json={
            "study_id": sid,
            "demographics": {"age": 34, "sex": "F", "postcode": "SW1A 1AA"},
            "baseline_assessments": {"PHQ9": 21.0},
        },
    ).json()
    pid = enroll["enrollment"]["participant_id"]
    client.post(
        "/api/v3/clinical/adverse-events/report",
        json={
            "participant_id": pid,
            "description": "serious reaction",
            "severity": "severe",
            "seriousness": "serious",
            "relatedness": "probable",
            "reporter": "Dr Alice",
        },
    )
    client.post(
        "/api/v3/clinical/compliance/register",
        json={"study_id": sid, "jurisdiction": "EU"},
    )
    return sid, pid


# -----------------------------------------------------------------------------
# Confidentiality — the attacker cannot read another investigator's data
# -----------------------------------------------------------------------------


class TestAttackerCannotReadStudyData:
    def test_attacker_cannot_get_study(self, owner: TestClient, attacker: TestClient) -> None:
        sid, _ = _seed_trial(owner)
        r = attacker.get(f"/api/v3/clinical/studies/{sid}")
        assert r.status_code == 404
        assert "Confidential RCT" not in r.text

    def test_non_owned_study_is_indistinguishable_from_missing(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid, _ = _seed_trial(owner)
        foreign = attacker.get(f"/api/v3/clinical/studies/{sid}")
        missing = attacker.get("/api/v3/clinical/studies/cs_does_not_exist")
        assert foreign.status_code == missing.status_code == 404

    def test_attacker_cannot_read_participant_pii(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        _, pid = _seed_trial(owner)
        r = attacker.get(f"/api/v3/clinical/participants/{pid}")
        assert r.status_code == 404
        # Neither the demographics PII nor the clinical scores may leak.
        assert "SW1A 1AA" not in r.text
        assert "PHQ9" not in r.text

    def test_attacker_cannot_list_study_participants(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid, _ = _seed_trial(owner)
        assert attacker.get(f"/api/v3/clinical/studies/{sid}/participants").status_code == 404

    def test_attacker_cannot_analyse_study(self, owner: TestClient, attacker: TestClient) -> None:
        sid, _ = _seed_trial(owner)
        assert attacker.get(f"/api/v3/clinical/studies/{sid}/analysis").status_code == 404

    def test_attacker_cannot_read_study_adverse_events(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid, _ = _seed_trial(owner)
        r = attacker.get(f"/api/v3/clinical/studies/{sid}/adverse-events")
        assert r.status_code == 404
        assert "serious reaction" not in r.text

    def test_list_studies_is_scoped_to_caller(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        _seed_trial(owner)
        # The attacker owns nothing; the owner's study must not appear.
        assert attacker.get("/api/v3/clinical/studies").json()["count"] == 0
        assert owner.get("/api/v3/clinical/studies").json()["count"] == 1


# -----------------------------------------------------------------------------
# Integrity — the attacker cannot tamper with another investigator's trial
# -----------------------------------------------------------------------------


class TestAttackerCannotTamper:
    def test_attacker_cannot_enrol_into_foreign_study(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid, _ = _seed_trial(owner)
        r = attacker.post(
            "/api/v3/clinical/participants/enroll",
            json={"study_id": sid, "demographics": {"planted": "bob"}, "baseline_assessments": {}},
        )
        assert r.status_code == 400
        # The owner's study still holds exactly the one genuine participant.
        assert (
            owner.get(f"/api/v3/clinical/studies/{sid}/participants").json()["participant_count"]
            == 1
        )

    def test_attacker_cannot_record_assessment_on_foreign_participant(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        _, pid = _seed_trial(owner)
        r = attacker.post(
            "/api/v3/clinical/assessments/record",
            json={"participant_id": pid, "instrument_id": "PHQ9", "responses": [3, 3, 3]},
        )
        assert r.status_code == 400

    def test_attacker_cannot_report_adverse_event_on_foreign_participant(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        _, pid = _seed_trial(owner)
        r = attacker.post(
            "/api/v3/clinical/adverse-events/report",
            json={
                "participant_id": pid,
                "description": "planted",
                "severity": "mild",
                "seriousness": "non-serious",
                "relatedness": "unlikely",
                "reporter": "Bob",
            },
        )
        assert r.status_code == 400


# -----------------------------------------------------------------------------
# Compliance — regulatory records are confined to their registrant
# -----------------------------------------------------------------------------


class TestComplianceOwnership:
    def test_attacker_cannot_update_foreign_compliance(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid, _ = _seed_trial(owner)
        r = attacker.post(
            "/api/v3/clinical/compliance/update",
            json={"study_id": sid, "requirement": "irb", "status": "revoked"},
        )
        assert r.status_code == 400

    def test_attacker_cannot_read_foreign_compliance_report(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid, _ = _seed_trial(owner)
        assert attacker.get(f"/api/v3/clinical/compliance/{sid}/report").status_code == 404

    def test_attacker_cannot_read_foreign_audit_trail(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid, _ = _seed_trial(owner)
        assert attacker.get(f"/api/v3/clinical/compliance/{sid}/audit-trail").status_code == 404

    def test_attacker_cannot_clobber_or_read_foreign_compliance(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid, _ = _seed_trial(owner)
        # The compliance namespace is per-caller, so the attacker registering the
        # same study_id writes into their OWN namespace (200) — it neither clobbers
        # nor reveals the owner's record.
        r = attacker.post(
            "/api/v3/clinical/compliance/register",
            json={"study_id": sid, "jurisdiction": "US"},
        )
        assert r.status_code == 200
        # The owner's record is intact and still reads EU.
        assert owner.get(f"/api/v3/clinical/compliance/{sid}/report").json()["jurisdiction"] == "EU"
        # The attacker only ever sees their own record for the id, never the owner's.
        assert (
            attacker.get(f"/api/v3/clinical/compliance/{sid}/report").json()["jurisdiction"] == "US"
        )

    def test_attacker_cannot_squat_a_study_id_before_the_owner(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        # The attacker registers a compliance id first; because the namespace is
        # per-caller this cannot deny the owner the same id.
        attacker.post(
            "/api/v3/clinical/compliance/register",
            json={"study_id": "shared-id", "jurisdiction": "US"},
        )
        r = owner.post(
            "/api/v3/clinical/compliance/register",
            json={"study_id": "shared-id", "jurisdiction": "EU"},
        )
        assert r.status_code == 200
        # Each caller reads only their own record for the shared id.
        assert (
            owner.get("/api/v3/clinical/compliance/shared-id/report").json()["jurisdiction"] == "EU"
        )
        assert (
            attacker.get("/api/v3/clinical/compliance/shared-id/report").json()["jurisdiction"]
            == "US"
        )


# -----------------------------------------------------------------------------
# Dashboard aggregates are scoped to the caller
# -----------------------------------------------------------------------------


class TestDashboardScoping:
    def test_overview_excludes_foreign_studies(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        _seed_trial(owner)
        summary = attacker.get("/api/v3/clinical/dashboard/overview").json()["summary"]
        assert summary["total_studies"] == 0
        assert summary["total_participants"] == 0
        assert summary["adverse_events"] == 0
        # The owner sees their own.
        owner_summary = owner.get("/api/v3/clinical/dashboard/overview").json()
        assert owner_summary["summary"]["total_studies"] == 1
        assert owner_summary["summary"]["total_participants"] == 1
        assert owner_summary["recent_studies"][0]["name"] == "Confidential RCT"
        assert owner_summary["compliance_overview"]["registered_studies"] == 1

    def test_evidence_summary_excludes_foreign_data(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        _seed_trial(owner)
        body = attacker.get("/api/v3/clinical/dashboard/evidence-summary").json()
        assert body["total_participants_ever"] == 0
        owner_body = owner.get("/api/v3/clinical/dashboard/evidence-summary").json()
        assert owner_body["total_participants_ever"] == 1


# -----------------------------------------------------------------------------
# Owner access is unaffected by the ownership gate
# -----------------------------------------------------------------------------


class TestOwnerAccessUnaffected:
    def test_owner_reads_own_study_and_participant(self, owner: TestClient) -> None:
        sid, pid = _seed_trial(owner)
        assert owner.get(f"/api/v3/clinical/studies/{sid}").status_code == 200
        part = owner.get(f"/api/v3/clinical/participants/{pid}")
        assert part.status_code == 200
        assert part.json()["demographics"]["postcode"] == "SW1A 1AA"

    def test_owner_updates_own_compliance(self, owner: TestClient) -> None:
        sid, _ = _seed_trial(owner)
        r = owner.post(
            "/api/v3/clinical/compliance/update",
            json={"study_id": sid, "requirement": "irb", "status": "approved"},
        )
        assert r.status_code == 200
        trail = owner.get(f"/api/v3/clinical/compliance/{sid}/audit-trail").json()
        assert trail["entries_count"] >= 2

    def test_owner_can_reregister_own_compliance(self, owner: TestClient) -> None:
        sid, _ = _seed_trial(owner)
        # The registrant may re-register their own record (idempotent overwrite).
        r = owner.post(
            "/api/v3/clinical/compliance/register",
            json={"study_id": sid, "jurisdiction": "US"},
        )
        assert r.status_code == 200


# -----------------------------------------------------------------------------
# The stateless calculator / catalogue routes require identity
# -----------------------------------------------------------------------------


class TestCalculatorRoutesRequireIdentity:
    """The instrument catalogue/scorer, the statistics calculators and the
    randomisation-method reference answered any caller. Each now takes
    `Depends(get_current_user_id)`; an anonymous call with an otherwise-valid body
    is refused 401 (the authenticated 200 paths are covered by the routes suite)."""

    ANON_CASES = [
        ("get", "/api/v3/clinical/instruments", None),
        ("get", "/api/v3/clinical/instruments/PHQ-9", None),
        ("post", "/api/v3/clinical/instruments/PHQ-9/score", [1, 2, 3]),
        (
            "post",
            "/api/v3/clinical/statistics/effect-size",
            {"treatment_scores": [1.0, 2.0], "control_scores": [3.0, 4.0]},
        ),
        (
            "post",
            "/api/v3/clinical/statistics/t-test",
            {"group1": [1.0, 2.0], "group2": [3.0, 4.0]},
        ),
        (
            "post",
            "/api/v3/clinical/statistics/responder-rate",
            {"baseline_scores": [10.0], "endpoint_scores": [5.0], "mcid": 2.0},
        ),
        ("post", "/api/v3/clinical/statistics/sample-size", {"effect_size": 0.5}),
        ("get", "/api/v3/clinical/randomization/methods", None),
    ]

    @pytest.fixture
    def anon(self) -> TestClient:
        # Explicitly token-less — the `_as()`/owner/attacker clients all carry a token.
        return TestClient(create_app())

    @pytest.mark.parametrize(("method", "path", "body"), ANON_CASES)
    def test_anonymous_is_401(self, anon: TestClient, method: str, path: str, body: object) -> None:
        kwargs: dict[str, Any] = {"json": body} if body is not None else {}
        assert anon.request(method.upper(), path, **kwargs).status_code == 401
