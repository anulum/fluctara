# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Compat Routes Tests
"""Integration tests for 24 /api/v3/clinical/* compat routes."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.clinicalcompat as cc_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    cc_module._studies.clear()
    cc_module._participants.clear()
    cc_module._adverse_events.clear()
    cc_module._compliance_records.clear()
    cc_module._audit_trail.clear()
    cc_module._study_owners.clear()


class TestStudies:
    def _create(self, client: TestClient, **overrides: object) -> str:
        body = {
            "name": "My Study",
            "description": "desc",
            "study_type": "RCT",
            "primary_outcome": "PHQ9",
            "target_enrollment": 30,
        }
        body.update(overrides)
        r = client.post("/api/v3/clinical/studies/create", json=body)
        return str(r.json()["study"]["study_id"])

    def test_create(self, client: TestClient) -> None:
        sid = self._create(client)
        assert sid.startswith("cs_")
        for bad_field in ({"target_enrollment": True}, {"study_duration_weeks": False}):
            bad = client.post(
                "/api/v3/clinical/studies/create",
                json={"name": "Bool Study", "description": "d", **bad_field},
            )
            assert bad.status_code == 422

    def test_create_invalid_blinding(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical/studies/create",
            json={
                "name": "X",
                "description": "y",
                "blinding": "BOGUS",
            },
        )
        assert r.status_code == 400
        assert r.json() == {"detail": "Invalid blinding"}

    def test_create_invalid_randomization(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical/studies/create",
            json={
                "name": "X",
                "description": "y",
                "randomization": "BOGUS",
            },
        )
        assert r.status_code == 400
        assert r.json() == {"detail": "Invalid randomization"}

    def test_create_invalid_instrument(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical/studies/create",
            json={
                "name": "X",
                "description": "y",
                "primary_outcome": "BOGUS",
            },
        )
        assert r.status_code == 400

    def test_list_studies(self, client: TestClient) -> None:
        self._create(client)
        r = client.get("/api/v3/clinical/studies")
        assert r.json()["count"] == 1

    def test_list_with_status_filter(self, client: TestClient) -> None:
        self._create(client)
        r = client.get("/api/v3/clinical/studies?status=active")
        assert r.json()["count"] == 1
        r2 = client.get("/api/v3/clinical/studies?status=nonexistent")
        assert r2.json()["count"] == 0

    def test_get_study(self, client: TestClient) -> None:
        sid = self._create(client)
        r = client.get(f"/api/v3/clinical/studies/{sid}")
        assert r.json()["study_id"] == sid

    def test_get_study_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical/studies/nonexistent")
        assert r.status_code == 404

    def test_analyze_study(self, client: TestClient) -> None:
        sid = self._create(client)
        enroll = client.post(
            "/api/v3/clinical/participants/enroll",
            json={"study_id": sid, "demographics": {}, "baseline_assessments": {}},
        )
        pid = enroll.json()["enrollment"]["participant_id"]
        client.post(
            "/api/v3/clinical/adverse-events/report",
            json={
                "participant_id": pid,
                "description": "mild fatigue",
                "severity": "mild",
                "seriousness": "non-serious",
                "relatedness": "possible",
                "reporter": "Dr A",
            },
        )
        r = client.get(f"/api/v3/clinical/studies/{sid}/analysis")
        body = r.json()
        assert body["study_id"] == sid
        assert body["participant_count"] == 1
        assert body["adverse_events"] == 1

    def test_analyze_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical/studies/nonexistent/analysis")
        assert r.status_code == 404

    def test_analyze_zero_target(self, client: TestClient) -> None:
        """Zero target enrollment → rate 0.0."""
        # White-box: inject the study directly, so also record its owner (the
        # analysis route is now owner-scoped and would otherwise 404).
        cc_module._study_owners["forced"] = "test_user"
        cc_module._studies["forced"] = {
            "study_id": "forced",
            "name": "F",
            "target_enrollment": 0,
            "current_enrollment": 0,
            "status": "active",
            "phase": "enrolling",
            "arms": [],
            "primary_outcome": "PHQ9",
            "secondary_outcomes": [],
            "created_at": "2026-04-01T00:00:00+00:00",
            "description": "",
            "study_type": "RCT",
            "study_duration_weeks": 12,
            "blinding": "single_blind",
            "randomization": "block",
        }
        r = client.get("/api/v3/clinical/studies/forced/analysis")
        assert r.json()["enrollment_rate_percent"] == 0.0


class TestParticipants:
    def _create_study(self, client: TestClient, arms: list[dict[str, str]] | None = None) -> str:
        body: dict[str, object] = {
            "name": "X",
            "description": "y",
            "target_enrollment": 5,
        }
        if arms is not None:
            body["arms"] = arms
        r = client.post("/api/v3/clinical/studies/create", json=body)
        return str(r.json()["study"]["study_id"])

    def test_enroll(self, client: TestClient) -> None:
        sid = self._create_study(client, arms=[{"name": "treatment"}, {"name": "control"}])
        r = client.post(
            "/api/v3/clinical/participants/enroll",
            json={
                "study_id": sid,
                "demographics": {"age": 30},
                "baseline_assessments": {"PHQ9": 10.0},
            },
        )
        assert r.json()["success"] is True
        bad = client.post(
            "/api/v3/clinical/participants/enroll",
            json={
                "study_id": sid,
                "demographics": {},
                "baseline_assessments": {"PHQ9": True},
            },
        )
        assert bad.status_code == 422

    def test_enroll_unknown_study(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical/participants/enroll",
            json={
                "study_id": "nonexistent",
                "demographics": {},
                "baseline_assessments": {},
            },
        )
        assert r.status_code == 400

    def test_enroll_full_study(self, client: TestClient) -> None:
        sid = self._create_study(client)
        for _ in range(5):
            client.post(
                "/api/v3/clinical/participants/enroll",
                json={
                    "study_id": sid,
                    "demographics": {},
                    "baseline_assessments": {},
                },
            )
        r = client.post(
            "/api/v3/clinical/participants/enroll",
            json={"study_id": sid, "demographics": {}, "baseline_assessments": {}},
        )
        assert r.status_code == 400

    def test_get_participant(self, client: TestClient) -> None:
        sid = self._create_study(client)
        enroll = client.post(
            "/api/v3/clinical/participants/enroll",
            json={"study_id": sid, "demographics": {}, "baseline_assessments": {}},
        )
        pid = enroll.json()["enrollment"]["participant_id"]
        r = client.get(f"/api/v3/clinical/participants/{pid}")
        assert r.json()["participant_id"] == pid

    def test_get_participant_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical/participants/nonexistent")
        assert r.status_code == 404

    def test_list_study_participants(self, client: TestClient) -> None:
        sid = self._create_study(client)
        for _ in range(2):
            client.post(
                "/api/v3/clinical/participants/enroll",
                json={"study_id": sid, "demographics": {}, "baseline_assessments": {}},
            )
        r = client.get(f"/api/v3/clinical/studies/{sid}/participants")
        assert r.json()["participant_count"] == 2


class TestInstruments:
    def test_list(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical/instruments")
        ids = {i["instrument_id"] for i in r.json()["instruments"]}
        assert {"PHQ9", "GAD7", "PSQI"} == ids

    def test_list_filter_domain(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical/instruments?domain=depression")
        assert r.json()["count"] == 1

    def test_get(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical/instruments/PHQ9")
        assert r.json()["abbreviation"] == "PHQ-9"

    def test_get_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical/instruments/NONEXISTENT")
        assert r.status_code == 404

    def test_score(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical/instruments/PHQ9/score",
            json=[1, 2, 1, 2, 1, 2, 1, 2, 2],  # total 14
        )
        assert r.json()["total_score"] == 14
        assert r.json()["category"] == "moderate"
        # Item 9 above zero: flagged with the verified crisis contacts whatever the total.
        assert r.json()["safety_flags"] != []
        assert r.json()["crisis_support"]["helplines"]

    def test_score_minimal(self, client: TestClient) -> None:
        """A zero total falls in the catalogue's lowest band, named as Kroenke names it."""
        r = client.post("/api/v3/clinical/instruments/PHQ9/score", json=[0] * 9)
        assert r.json()["category"] == "minimal"
        assert r.json()["safety_flags"] == []
        assert "crisis_support" not in r.json()

    def test_an_unlicensed_instrument_is_refused(self, client: TestClient) -> None:
        """The PSQI is listed with its licence and cannot be scored or studied."""
        listed = client.get("/api/v3/clinical/instruments/PSQI").json()
        assert listed["available"] is False
        assert "University of Pittsburgh" in listed["licence"]
        assert listed["items"] == 19
        assert listed["scored_items"] == 7
        scored = client.post("/api/v3/clinical/instruments/PSQI/score", json=[1] * 7)
        assert scored.status_code == 409
        assert "commercial licence" in scored.json()["detail"]
        study = client.post(
            "/api/v3/clinical/studies/create",
            json={"name": "Sleep", "description": "x", "primary_outcome": "PSQI"},
        )
        assert study.status_code == 409

    def test_an_unlicensed_secondary_outcome_is_refused(self, client: TestClient) -> None:
        """A study may not name an unlicensed instrument as a secondary outcome either."""
        study = client.post(
            "/api/v3/clinical/studies/create",
            json={
                "name": "Mood and sleep",
                "description": "x",
                "primary_outcome": "PHQ9",
                "secondary_outcomes": ["PSQI"],
            },
        )
        assert study.status_code == 409
        assert "commercial licence" in study.json()["detail"]

    def test_score_unknown_instrument(self, client: TestClient) -> None:
        r = client.post("/api/v3/clinical/instruments/NONEXISTENT/score", json=[1, 2])
        assert r.status_code == 400
        assert r.json() == {"detail": "Unknown instrument"}

    def test_answers_that_do_not_fit_are_refused(self, client: TestClient) -> None:
        """Three answers of 10 no longer sum past the PHQ-9 maximum: they are refused."""
        r = client.post(
            "/api/v3/clinical/instruments/PHQ9/score",
            json=[10, 10, 10],
        )
        assert r.status_code == 422
        assert r.json() == {"detail": "PHQ-9 needs 9 answers, got 3"}
        bool_resp = client.post(
            "/api/v3/clinical/instruments/PHQ9/score",
            json=[True] * 9,
        )
        assert bool_resp.status_code == 422


class TestAssessmentsAndAdverseEvents:
    def _create_participant(self, client: TestClient) -> str:
        sc = client.post(
            "/api/v3/clinical/studies/create",
            json={"name": "X", "description": "y", "target_enrollment": 10},
        )
        sid = sc.json()["study"]["study_id"]
        enroll = client.post(
            "/api/v3/clinical/participants/enroll",
            json={"study_id": sid, "demographics": {}, "baseline_assessments": {}},
        )
        return str(enroll.json()["enrollment"]["participant_id"])

    def test_record_assessment(self, client: TestClient) -> None:
        pid = self._create_participant(client)
        r = client.post(
            "/api/v3/clinical/assessments/record",
            json={
                "participant_id": pid,
                "instrument_id": "PHQ9",
                "responses": [1, 2, 1, 2, 1, 2, 1, 2, 1],
                "visit": "week_4",
            },
        )
        assert r.json()["success"] is True
        assessment = r.json()["assessment"]
        assert assessment["total_score"] == 13
        assert assessment["category"] == "moderate"
        assert assessment["crisis_support"]["helplines"]
        quiet = client.post(
            "/api/v3/clinical/assessments/record",
            json={"participant_id": pid, "instrument_id": "GAD7", "responses": [0] * 7},
        ).json()["assessment"]
        assert quiet["safety_flags"] == [] and "crisis_support" not in quiet
        unfit = client.post(
            "/api/v3/clinical/assessments/record",
            json={"participant_id": pid, "instrument_id": "PHQ9", "responses": [1]},
        )
        assert unfit.status_code == 422
        bool_unfit = client.post(
            "/api/v3/clinical/assessments/record",
            json={"participant_id": pid, "instrument_id": "PHQ9", "responses": [True] * 9},
        )
        assert bool_unfit.status_code == 422

    def test_record_unknown_participant(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical/assessments/record",
            json={
                "participant_id": "nonexistent",
                "instrument_id": "PHQ9",
                "responses": [1],
            },
        )
        assert r.status_code == 400

    def test_record_unknown_instrument(self, client: TestClient) -> None:
        pid = self._create_participant(client)
        r = client.post(
            "/api/v3/clinical/assessments/record",
            json={
                "participant_id": pid,
                "instrument_id": "BOGUS",
                "responses": [1],
            },
        )
        assert r.status_code == 400

    def test_report_adverse_event(self, client: TestClient) -> None:
        pid = self._create_participant(client)
        r = client.post(
            "/api/v3/clinical/adverse-events/report",
            json={
                "participant_id": pid,
                "description": "headache",
                "severity": "mild",
                "seriousness": "non-serious",
                "relatedness": "possible",
                "reporter": "Dr Smith",
            },
        )
        assert r.json()["success"] is True

    def test_report_ae_severity_outside_the_vocabulary_is_refused(self, client: TestClient) -> None:
        """Free text is no longer stored: unknown or omitted severity answers 422."""
        pid = self._create_participant(client)
        event = {
            "participant_id": pid,
            "description": "x",
            "seriousness": "non-serious",
            "relatedness": "possible",
            "reporter": "A",
        }
        unknown = client.post(
            "/api/v3/clinical/adverse-events/report", json={**event, "severity": "severe-ish"}
        )
        assert unknown.status_code == 422
        assert all(
            label in unknown.text
            for label in ("mild", "moderate", "severe", "urgent_help_suggested")
        )
        assert client.post("/api/v3/clinical/adverse-events/report", json=event).status_code == 422
        sid = cc_module._participants[pid]["study_id"]
        assert (
            client.get(f"/api/v3/clinical/studies/{sid}/adverse-events").json()["total_count"] == 0
        )
        urgent = client.post(
            "/api/v3/clinical/adverse-events/report",
            json={**event, "severity": "urgent_help_suggested"},
        )
        assert urgent.json()["adverse_event"]["severity"] == "urgent_help_suggested"

    def test_report_ae_unknown_participant(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical/adverse-events/report",
            json={
                "participant_id": "nonexistent",
                "description": "x",
                "severity": "mild",
                "seriousness": "non-serious",
                "relatedness": "possible",
                "reporter": "X",
            },
        )
        assert r.status_code == 400

    def test_get_study_adverse_events(self, client: TestClient) -> None:
        pid = self._create_participant(client)
        client.post(
            "/api/v3/clinical/adverse-events/report",
            json={
                "participant_id": pid,
                "description": "x",
                "severity": "mild",
                "seriousness": "non-serious",
                "relatedness": "possible",
                "reporter": "A",
            },
        )
        # Get study_id from participant
        participant_data = cc_module._participants[pid]
        sid = participant_data["study_id"]
        r = client.get(f"/api/v3/clinical/studies/{sid}/adverse-events")
        assert r.json()["total_count"] == 1


class TestCompliance:
    def test_register(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical/compliance/register",
            json={"study_id": "S1", "jurisdiction": "EU"},
        )
        assert r.json()["success"] is True

    def test_update(self, client: TestClient) -> None:
        client.post(
            "/api/v3/clinical/compliance/register",
            json={"study_id": "S1"},
        )
        r = client.post(
            "/api/v3/clinical/compliance/update",
            json={
                "study_id": "S1",
                "requirement": "irb_approval",
                "status": "approved",
                "notes": "Done",
            },
        )
        assert r.json()["success"] is True

    def test_update_unknown_study(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical/compliance/update",
            json={"study_id": "nonexistent", "requirement": "x", "status": "y"},
        )
        assert r.status_code == 400

    def test_report(self, client: TestClient) -> None:
        client.post(
            "/api/v3/clinical/compliance/register",
            json={"study_id": "S1"},
        )
        r = client.get("/api/v3/clinical/compliance/S1/report")
        assert r.status_code == 200

    def test_report_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical/compliance/nonexistent/report")
        assert r.status_code == 404

    def test_audit_trail(self, client: TestClient) -> None:
        client.post(
            "/api/v3/clinical/compliance/register",
            json={"study_id": "S1"},
        )
        client.post(
            "/api/v3/clinical/compliance/update",
            json={"study_id": "S1", "requirement": "x", "status": "y"},
        )
        r = client.get("/api/v3/clinical/compliance/S1/audit-trail")
        assert r.json()["entries_count"] >= 2


class TestStatistics:
    @pytest.fixture(autouse=True)
    def _biometric_choice(self, grant_biometrics: Callable[[str], None]) -> None:
        """These calculations may take readings, so the caller holds the biometric choice."""
        grant_biometrics("test_user")

    def test_effect_size(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical/statistics/effect-size",
            json={
                "treatment_scores": [8.0, 9.0, 10.0, 11.0, 12.0],
                "control_scores": [4.0, 5.0, 6.0, 7.0, 8.0],
            },
        )
        body = r.json()
        assert body["cohens_d"] > 0
        assert body["interpretation"] in ("large", "medium", "small")
        bool_resp = client.post(
            "/api/v3/clinical/statistics/effect-size",
            json={"treatment_scores": [True, False], "control_scores": [1.0, 2.0]},
        )
        assert bool_resp.status_code == 422

    def test_effect_size_zero_pooled_sd_is_refused(self, client: TestClient) -> None:
        """Zero pooled SD leaves d undefined: refused, never reported as a negligible 0."""
        r = client.post(
            "/api/v3/clinical/statistics/effect-size",
            json={
                "treatment_scores": [5.0, 5.0],
                "control_scores": [5.0, 5.0],
            },
        )
        assert r.status_code == 422
        assert r.json() == {"detail": "Cohen's d is undefined when neither group varies."}

    def test_effect_size_medium(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical/statistics/effect-size",
            json={
                "treatment_scores": [10.0, 11.0, 12.0, 13.0],
                "control_scores": [8.0, 9.0, 10.0, 11.0],
            },
        )
        assert r.json()["interpretation"] in ("medium", "small", "large")

    def test_effect_size_small(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical/statistics/effect-size",
            json={
                "treatment_scores": [10.0, 11.0, 10.5, 11.5],
                "control_scores": [9.5, 10.5, 10.0, 11.0],
            },
        )
        body = r.json()
        assert body["interpretation"] in ("small", "medium", "negligible")

    def test_independent_t_test(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical/statistics/t-test",
            json={
                "group1": [10.0, 11.0, 12.0, 13.0, 14.0],
                "group2": [5.0, 6.0, 7.0, 8.0, 9.0],
                "paired": False,
            },
        )
        body = r.json()
        assert body["significant"] is True
        bool_resp = client.post(
            "/api/v3/clinical/statistics/t-test",
            json={"group1": [True, False], "group2": [1.0, 2.0]},
        )
        assert bool_resp.status_code == 422

    def test_paired_t_test(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical/statistics/t-test",
            json={
                "group1": [10.0, 11.0, 12.0, 13.0],
                "group2": [8.0, 9.5, 10.0, 10.5],
                "paired": True,
            },
        )
        assert r.json()["mean_difference"] == 2.0

    def test_paired_t_test_unequal(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical/statistics/t-test",
            json={
                "group1": [10.0, 11.0],
                "group2": [8.0, 9.0, 10.0],
                "paired": True,
            },
        )
        assert r.status_code == 400

    def test_t_test_zero_standard_error_is_refused(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical/statistics/t-test",
            json={
                "group1": [5.0, 5.0],
                "group2": [5.0, 5.0],
                "paired": False,
            },
        )
        assert r.status_code == 422
        assert r.json() == {"detail": "The t-test is undefined when neither group varies."}

    def test_paired_t_test_zero_variance_is_refused(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical/statistics/t-test",
            json={
                "group1": [5.0, 5.0],
                "group2": [6.0, 6.0],
                "paired": True,
            },
        )
        assert r.status_code == 422
        assert r.json() == {
            "detail": "The paired t-test is undefined when the differences do not vary."
        }

    def test_responder_rate_without_pairs_or_threshold_is_refused(self, client: TestClient) -> None:
        empty = client.post(
            "/api/v3/clinical/statistics/responder-rate",
            json={"baseline_scores": [], "endpoint_scores": [], "mcid": 5.0},
        )
        assert empty.status_code == 422
        assert empty.json() == {"detail": "A responder rate needs at least one pair of scores."}
        zero = client.post(
            "/api/v3/clinical/statistics/responder-rate",
            json={
                "baseline_scores": [10.0],
                "endpoint_scores": [5.0],
                "mcid": 5.0,
                "response_threshold": 0.0,
            },
        )
        assert zero.status_code == 422
        assert zero.json() == {"detail": "The responder threshold must be above zero."}

    def test_t_test_p_value_is_exact_student_t(self, client: TestClient) -> None:
        """The p-value is the exact Student-t tail, not the former sigmoid.

        t=1.0 on df=8 → two-tailed p=0.3466 (scipy). The old
        2*(1-1/(1+exp(-|t|))) approximation gave 0.5379 for the same t.
        """
        r = client.post(
            "/api/v3/clinical/statistics/t-test",
            json={
                "group1": [6.0, 7.0, 8.0, 9.0, 10.0],
                "group2": [5.0, 6.0, 7.0, 8.0, 9.0],
                "paired": False,
            },
        )
        body = r.json()
        assert body["t_statistic"] == 1.0
        assert body["degrees_of_freedom"] == 8
        assert body["p_value"] == pytest.approx(0.3466, abs=1e-4)
        assert body["significant"] is False

    def test_responder_rate(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical/statistics/responder-rate",
            json={
                "baseline_scores": [15.0, 14.0, 13.0, 12.0],
                "endpoint_scores": [5.0, 6.0, 7.0, 12.0],
                "mcid": 5.0,
            },
        )
        body = r.json()
        assert body["total"] == 4
        assert body["responders"] >= 1
        bool_resp = client.post(
            "/api/v3/clinical/statistics/responder-rate",
            json={"baseline_scores": [True], "endpoint_scores": [False], "mcid": True},
        )
        assert bool_resp.status_code == 422

    def test_responder_rate_unequal(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical/statistics/responder-rate",
            json={
                "baseline_scores": [1.0, 2.0],
                "endpoint_scores": [1.0],
                "mcid": 1.0,
            },
        )
        assert r.status_code == 400

    def test_sample_size(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical/statistics/sample-size",
            json={"effect_size": 0.5},
        )
        body = r.json()
        assert body["n_per_group"] > 0
        assert body["total_n"] >= body["n_per_group"]
        bool_resp = client.post(
            "/api/v3/clinical/statistics/sample-size",
            json={"effect_size": True},
        )
        assert bool_resp.status_code == 422


class TestRandomizationAndDashboard:
    def test_randomization_methods(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical/randomization/methods")
        ids = {m["id"] for m in r.json()["methods"]}
        assert {"simple", "block", "stratified", "minimization"} == ids

    def test_dashboard_overview_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical/dashboard/overview")
        body = r.json()
        assert body["summary"]["total_studies"] == 0
        # Only licensed available instruments (PHQ-9 and GAD-7); PSQI is unlicensed.
        assert body["instruments_available"] == 2

    def test_dashboard_overview_with_data(self, client: TestClient) -> None:
        client.post(
            "/api/v3/clinical/studies/create",
            json={"name": "X", "description": "y"},
        )
        r = client.get("/api/v3/clinical/dashboard/overview")
        assert r.json()["summary"]["total_studies"] == 1

    def test_evidence_summary(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical/dashboard/evidence-summary")
        body = r.json()
        assert "PHQ9" in body["instruments_used"]
        assert "depression" in body["domains_studied"]
