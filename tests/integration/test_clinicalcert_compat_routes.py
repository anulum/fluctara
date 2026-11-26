# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Cert Compat Routes Tests
"""Integration tests for 13 /api/v3/clinical-cert/* compat routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.clinicalcertcompat as cc_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    cc_module._submissions.clear()
    cc_module._trials.clear()
    cc_module._trial_owners.clear()
    cc_module._submission_owners.clear()


class TestRoadmapRegulatory:
    def test_roadmap_claims_no_progress(self, client: TestClient) -> None:
        """The roadmap lists steps and rules; it no longer claims a phase is under way."""
        body = client.get("/api/v3/clinical-cert/roadmap").json()
        assert [step["step"] for step in body["roadmap"]][0] == "regulatory_strategy"
        assert "no regulatory submission" in body["regulatory_status"]
        assert "current_phase" not in body
        assert all("status" not in step for step in body["roadmap"])

    def test_510k_checklist(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical-cert/regulatory/fda/510k-checklist")
        assert len(r.json()["checklist"]) >= 8

    def test_ce_requirements(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical-cert/regulatory/eu/ce-requirements")
        assert len(r.json()["requirements"]) >= 5

    def test_gap_analysis_is_refused(self, client: TestClient) -> None:
        """Nothing inspects the product, so no gaps, effort or readiness are published."""
        r = client.get("/api/v3/clinical-cert/regulatory/gap-analysis/fda")
        assert r.status_code == 501
        assert "No gap analysis is performed" in r.json()["detail"]

    def test_gap_analysis_invalid_region(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical-cert/regulatory/gap-analysis/BOGUS")
        assert r.status_code == 400


class TestSubmission:
    def test_create_submission(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-cert/regulatory/submission",
            json={"region": "fda", "device_class": "class_ii", "submission_type": "510k"},
        )
        assert r.status_code == 200
        assert r.json()["region"] == "fda"

    def test_create_submission_invalid_region(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-cert/regulatory/submission",
            json={"region": "BOGUS", "device_class": "class_ii"},
        )
        assert r.status_code == 400

    def test_create_submission_invalid_device_class(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-cert/regulatory/submission",
            json={"region": "fda", "device_class": "BOGUS"},
        )
        assert r.status_code == 400


class TestTrials:
    def test_templates(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical-cert/trials/templates")
        assert "efficacy_study" in r.json()["templates"]

    def test_create_trial(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-cert/trials",
            json={
                "template": "efficacy_study",
                "sponsor": "Anulum",
                "principal_investigator": "Dr Smith",
                "sites": [{"name": "Site A", "city": "Oxford"}],
            },
        )
        assert r.status_code == 200
        assert r.json()["phase"] == "phase_ii"

    def test_create_trial_unknown_template(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-cert/trials",
            json={
                "template": "BOGUS",
                "sponsor": "A",
                "principal_investigator": "B",
                "sites": [],
            },
        )
        assert r.status_code == 400

    def test_trial_metrics(self, client: TestClient) -> None:
        create = client.post(
            "/api/v3/clinical-cert/trials",
            json={
                "template": "efficacy_study",
                "sponsor": "A",
                "principal_investigator": "B",
                "sites": [],
            },
        )
        tid = create.json()["trial_id"]
        r = client.get(f"/api/v3/clinical-cert/trials/{tid}/metrics")
        body = r.json()
        assert body["target_enrollment"] == 60

    def test_trial_metrics_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical-cert/trials/nonexistent/metrics")
        assert r.status_code == 404

    def test_enroll_participant(self, client: TestClient) -> None:
        create = client.post(
            "/api/v3/clinical-cert/trials",
            json={
                "template": "efficacy_study",
                "sponsor": "A",
                "principal_investigator": "B",
                "sites": [],
            },
        )
        tid = create.json()["trial_id"]
        r = client.post(
            f"/api/v3/clinical-cert/trials/{tid}/enroll",
            json={
                "participant_id": "P001",
                "consent_date": "2026-04-01",
                "demographics": {"age": 30},
            },
        )
        assert r.status_code == 200

    def test_enroll_unknown_trial(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-cert/trials/nonexistent/enroll",
            json={"participant_id": "X", "consent_date": "2026-04-01", "demographics": {}},
        )
        assert r.status_code == 400

    def test_enroll_full_trial(self, client: TestClient) -> None:
        create = client.post(
            "/api/v3/clinical-cert/trials",
            json={
                "template": "safety_study",  # target 30
                "sponsor": "A",
                "principal_investigator": "B",
                "sites": [],
            },
        )
        tid = create.json()["trial_id"]
        # Fill to target
        for i in range(30):
            client.post(
                f"/api/v3/clinical-cert/trials/{tid}/enroll",
                json={
                    "participant_id": f"P{i}",
                    "consent_date": "2026-04-01",
                    "demographics": {},
                },
            )
        # Next enroll should fail
        r = client.post(
            f"/api/v3/clinical-cert/trials/{tid}/enroll",
            json={
                "participant_id": "P99",
                "consent_date": "2026-04-01",
                "demographics": {},
            },
        )
        assert r.status_code == 400

    def test_adverse_event(self, client: TestClient) -> None:
        create = client.post(
            "/api/v3/clinical-cert/trials",
            json={
                "template": "efficacy_study",
                "sponsor": "A",
                "principal_investigator": "B",
                "sites": [],
            },
        )
        tid = create.json()["trial_id"]
        r = client.post(
            f"/api/v3/clinical-cert/trials/{tid}/adverse-event",
            json={
                "participant_id": "P001",
                "event_type": "headache",
                "severity": "mild",
                "description": "slight headache",
                "onset_date": "2026-04-02",
            },
        )
        assert r.json()["status"] == "reported"

    def test_adverse_event_severity_outside_the_vocabulary_is_refused(
        self, client: TestClient
    ) -> None:
        """An unknown or omitted severity answers 422 with the labels; the counter stays."""
        create = client.post(
            "/api/v3/clinical-cert/trials",
            json={
                "template": "efficacy_study",
                "sponsor": "A",
                "principal_investigator": "B",
                "sites": [],
            },
        )
        tid = create.json()["trial_id"]
        event = {
            "participant_id": "P001",
            "event_type": "headache",
            "description": "headache",
            "onset_date": "2026-04-02",
        }
        url = f"/api/v3/clinical-cert/trials/{tid}/adverse-event"
        unknown = client.post(url, json={**event, "severity": "Mild"})
        assert unknown.status_code == 422
        assert all(
            label in unknown.text
            for label in ("mild", "moderate", "severe", "urgent_help_suggested")
        )
        assert client.post(url, json=event).status_code == 422
        metrics = client.get(f"/api/v3/clinical-cert/trials/{tid}/metrics").json()
        assert metrics["adverse_events"] == 0
        urgent = client.post(url, json={**event, "severity": "urgent_help_suggested"})
        assert urgent.json()["severity"] == "urgent_help_suggested"

    def test_adverse_event_unknown(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-cert/trials/nonexistent/adverse-event",
            json={
                "participant_id": "X",
                "event_type": "x",
                "severity": "mild",
                "description": "x",
                "onset_date": "2026-04-01",
            },
        )
        assert r.status_code == 404


class TestInsurance:
    def test_codes_default(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical-cert/insurance/codes")
        assert any(c["code"] == "90901" for c in r.json()["codes"])

    def test_codes_unknown_service(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical-cert/insurance/codes?service_type=nonexistent")
        assert r.json()["codes"] == []

    def test_calculate_is_refused_without_a_fee_schedule(self, client: TestClient) -> None:
        """An amount would be invented, so the route refuses and says why."""
        r = client.post(
            "/api/v3/clinical-cert/insurance/calculate",
            json={"code": "90901", "units": 2, "payer": "medicare"},
        )
        assert r.status_code == 501
        assert "No fee schedule" in r.json()["detail"]

    def test_codes_are_published_without_rates(self, client: TestClient) -> None:
        """A code carries what it is for; the money it earns is not ours to state."""
        codes = client.get("/api/v3/clinical-cert/insurance/codes").json()["codes"]
        assert [code["code"] for code in codes] == ["90901", "90875", "90876"]
        assert all("rate" not in code for code in codes)

    def test_codes_follow_their_descriptors(self, client: TestClient) -> None:
        """No descriptor names neurofeedback, and the psychotherapy codes say they need it.

        This surface used to answer 90876 for neurofeedback and 90901 + 90875 for
        biofeedback from a table of its own.
        """
        neuro = client.get("/api/v3/clinical-cert/insurance/codes?service_type=neurofeedback")
        assert neuro.json() == {"codes": [], "service_type": "neurofeedback"}
        codes = client.get("/api/v3/clinical-cert/insurance/codes").json()["codes"]
        needs = {code["code"]: code["also_requires"] for code in codes}
        assert needs == {"90901": "", "90875": "psychotherapy", "90876": "psychotherapy"}

    def test_calculate_unknown_code(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-cert/insurance/calculate",
            json={"code": "BOGUS", "units": 1, "payer": "medicare"},
        )
        assert r.status_code == 404

    def test_calculate_unknown_payer_is_refused_too(self, client: TestClient) -> None:
        """A payer nobody has a contract with changes nothing: still no amount."""
        r = client.post(
            "/api/v3/clinical-cert/insurance/calculate",
            json={"code": "90901", "units": 1, "payer": "unknown_payer"},
        )
        assert r.status_code == 501


class TestStatus:
    def test_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical-cert/status")
        assert r.json()["phase"] == 23
