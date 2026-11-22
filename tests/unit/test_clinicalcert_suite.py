# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Clinical Certification Suite
"""Tests for the clinical certification suite: regulatory, trials, insurance, roadmap."""

from __future__ import annotations

from fluctara.clinicalcert.suite import (
    ClinicalCertificationSuite,
    ClinicalTrialManager,
    DeviceClass,
    InsuranceCodeLibrary,
    RegulatoryPathwayManager,
    RegulatoryRegion,
    get_suite,
)
from tests.unit._optional import must


def test_regulatory_create_submission() -> None:
    mgr = RegulatoryPathwayManager()
    sub = mgr.create_submission(RegulatoryRegion.FDA_USA, DeviceClass.CLASS_II, "510(k)", "QMT")
    assert sub.region == "fda_usa"
    assert sub.device_class == "class_ii"
    assert sub.status == "pending"
    assert sub.submission_id


def test_regulatory_get_submission() -> None:
    mgr = RegulatoryPathwayManager()
    sub = mgr.create_submission(
        RegulatoryRegion.CE_EU, DeviceClass.CLASS_II, "Technical File", "QMT"
    )
    fetched = mgr.get_submission(sub.submission_id)
    assert fetched is not None
    assert fetched["submission_id"] == sub.submission_id
    assert mgr.get_submission("nonexistent") is None


def test_510k_checklist() -> None:
    mgr = RegulatoryPathwayManager()
    checklist = mgr.get_510k_checklist()
    assert len(checklist) == 10
    required = [item for item in checklist if item["required"]]
    assert len(required) == 9


def test_ce_marking_requirements() -> None:
    mgr = RegulatoryPathwayManager()
    reqs = mgr.get_ce_marking_requirements()
    assert len(reqs) == 9
    assert any("MDR" in r["regulation"] for r in reqs)


def test_compliance_gap_none_completed() -> None:
    mgr = RegulatoryPathwayManager()
    result = mgr.assess_compliance_gap([])
    assert result["total_items"] == 10
    assert result["completed"] < 10
    assert not result["ready_to_submit"]
    assert result["compliance_score_pct"] < 100


def test_compliance_gap_all_completed() -> None:
    mgr = RegulatoryPathwayManager()
    checklist = mgr.get_510k_checklist()
    all_items = [item["item"] for item in checklist]
    result = mgr.assess_compliance_gap(all_items)
    assert result["ready_to_submit"]
    assert result["compliance_score_pct"] == 100.0


def test_trial_create() -> None:
    mgr = ClinicalTrialManager()
    trial = mgr.create_trial(
        template="efficacy_study",
        sponsor="Anulum Labs",
        principal_investigator="Dr. Smith",
        sites=["Site A", "Site B"],
    )
    assert trial.trial_id
    assert trial.nct_number.startswith("NCT")
    assert trial.target_enrollment == 120
    assert trial.current_enrollment == 0
    assert len(trial.primary_endpoints) == 2


def test_trial_enroll() -> None:
    mgr = ClinicalTrialManager()
    trial = mgr.create_trial("efficacy_study", "Anulum", "Dr. A", ["Site 1"])
    result = mgr.enroll_participant(trial.trial_id, {"age": 35})
    assert result is not None
    assert result["participant_number"] == 1

    result2 = mgr.enroll_participant(trial.trial_id, {"age": 42})
    assert must(result2)["participant_number"] == 2


def test_trial_enroll_nonexistent() -> None:
    mgr = ClinicalTrialManager()
    assert mgr.enroll_participant("fake", {"age": 30}) is None


def test_trial_enroll_full() -> None:
    mgr = ClinicalTrialManager()
    trial = mgr.create_trial("efficacy_study", "X", "Dr. X", ["S1"])
    trial.target_enrollment = 2
    mgr.enroll_participant(trial.trial_id, {})
    mgr.enroll_participant(trial.trial_id, {})
    result = mgr.enroll_participant(trial.trial_id, {})
    assert result is not None and "error" in result


def test_trial_report_adverse_event() -> None:
    mgr = ClinicalTrialManager()
    trial = mgr.create_trial("efficacy_study", "X", "Dr. X", ["S1"])
    ae = mgr.report_adverse_event(trial.trial_id, {"description": "Nausea", "serious": False})
    assert ae is not None
    assert ae["description"] == "Nausea"
    assert mgr.report_adverse_event("fake", {}) is None


def test_trial_metrics() -> None:
    mgr = ClinicalTrialManager()
    trial = mgr.create_trial("efficacy_study", "X", "Dr. X", ["S1", "S2"])
    mgr.enroll_participant(trial.trial_id, {})
    mgr.report_adverse_event(trial.trial_id, {"description": "Headache", "serious": True})

    metrics = mgr.get_trial_metrics(trial.trial_id)
    assert metrics is not None
    assert metrics["current_enrollment"] == 1
    assert metrics["ae_count"] == 1
    assert metrics["serious_ae_count"] == 1
    assert metrics["sites"] == 2
    assert mgr.get_trial_metrics("fake") is None


def test_trial_get_and_list() -> None:
    mgr = ClinicalTrialManager()
    assert mgr.list_trials() == []
    trial = mgr.create_trial("efficacy_study", "X", "Dr. X", ["S1"])
    assert mgr.get_trial(trial.trial_id) is not None
    assert mgr.get_trial("fake") is None
    assert len(mgr.list_trials()) == 1


def test_insurance_get_applicable_codes() -> None:
    mgr = InsuranceCodeLibrary()
    codes = mgr.get_applicable_codes("biofeedback")
    assert len(codes) == 2
    code_ids = {c["code"] for c in codes}
    assert "90901" in code_ids

    assert mgr.get_applicable_codes("nonexistent") == []


def test_insurance_calculate_reimbursement_is_refused() -> None:
    """No fee schedule is loaded, so no amount is stated."""
    mgr = InsuranceCodeLibrary()
    result = mgr.calculate_reimbursement("90901", units=4, payer="medicare")
    assert result["amount"] is None
    assert "No fee schedule" in result["reason"]
    assert not {"gross_charge", "estimated_reimbursement"} & set(result)


def test_insurance_unknown_code() -> None:
    mgr = InsuranceCodeLibrary()
    result = mgr.calculate_reimbursement("FAKE", units=1, payer="medicare")
    assert "error" in result


def test_insurance_get_all_codes() -> None:
    mgr = InsuranceCodeLibrary()
    codes = mgr.get_all_codes()
    assert len(codes) == 4


def test_certification_manager_roadmap() -> None:
    """The route lists its steps and their rules, and no cost, timeline or class."""
    mgr = ClinicalCertificationSuite()
    roadmap = mgr.get_certification_roadmap()
    assert len(roadmap["phases"]) == 5
    assert "no regulatory submission" in roadmap["regulatory_status"]
    assert not {
        "recommended_device_class",
        "baseline_estimate_usd",
        "timeline_months",
        "total_estimated_cost_usd_range",
    } & set(roadmap)


def test_certification_manager_subengines() -> None:
    mgr = ClinicalCertificationSuite()
    assert isinstance(mgr.regulatory, RegulatoryPathwayManager)
    assert isinstance(mgr.trials, ClinicalTrialManager)
    assert isinstance(mgr.insurance, InsuranceCodeLibrary)


def test_get_suite_returns_shared_certification_suite() -> None:
    """``get_suite`` lazily constructs and reuses the module-level suite."""

    first = get_suite()
    second = get_suite()
    assert isinstance(first, ClinicalCertificationSuite)
    assert second is first
    assert len(first.get_certification_roadmap()["phases"]) == 5
