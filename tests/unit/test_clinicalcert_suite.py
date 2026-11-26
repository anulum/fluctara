# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Clinical Certification Suite
"""Tests for the clinical certification suite: regulatory, trials, insurance, roadmap."""

from __future__ import annotations

import json

import pytest

from fluctara.clinicalcert.reference import FDA_510K_CONTENTS, mdr_requirements, procedure_codes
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


def test_510k_checklist_is_the_reference_contents_with_no_status() -> None:
    assert RegulatoryPathwayManager().get_510k_checklist() == list(FDA_510K_CONTENTS)


def test_ce_marking_requirements_name_their_articles() -> None:
    reqs = RegulatoryPathwayManager().get_ce_marking_requirements()
    assert reqs == mdr_requirements()
    assert all("2017/745" in r["source"] for r in reqs)


def test_compliance_gap_names_what_was_not_reported_and_scores_nothing() -> None:
    mgr = RegulatoryPathwayManager()
    none_done = mgr.assess_compliance_gap([])
    assert none_done["outstanding"] == list(FDA_510K_CONTENTS)
    assert none_done["total"] == len(FDA_510K_CONTENTS)
    assert "no regulatory submission" in none_done["regulatory_status"]
    all_done = mgr.assess_compliance_gap([f" {item.upper()} " for item in FDA_510K_CONTENTS])
    assert all_done["outstanding"] == []
    assert not {"compliance_score_pct", "ready_to_submit"} & set(all_done)


def test_trial_create() -> None:
    mgr = ClinicalTrialManager()
    trial = mgr.create_trial(
        template="efficacy_study",
        sponsor="Anulum Labs",
        principal_investigator="Dr. Smith",
        sites=["Site A", "Site B"],
    )
    assert trial.trial_id
    assert trial.nct_number is None
    assert trial.nct_number_verified is False
    assert trial.target_enrollment == 120
    assert trial.current_enrollment == 0
    assert len(trial.primary_endpoints) == 2


def test_a_supplied_registry_number_is_stored_unverified() -> None:
    trial = ClinicalTrialManager().create_trial(
        template="efficacy_study",
        sponsor="Anulum Labs",
        principal_investigator="Dr. Smith",
        sites=["Site A"],
        nct_number="NCT04055376",
    )
    assert (trial.nct_number, trial.nct_number_verified) == ("NCT04055376", False)


@pytest.mark.parametrize(
    "malformed", ["NCT123", "nct04055376", "NCT0405537X", "NCT040553761", "ISRCTN12345678", ""]
)
def test_a_malformed_registry_number_is_refused(malformed: str) -> None:
    with pytest.raises(ValueError, match="NCT followed by eight digits"):
        ClinicalTrialManager().create_trial(
            template="efficacy_study",
            sponsor="S",
            principal_investigator="PI",
            sites=[],
            nct_number=malformed,
        )


def test_no_trial_output_carries_a_generated_registry_number() -> None:
    """Many trials, listed and fetched: no NCT value appears unless a caller gave one."""
    mgr = ClinicalTrialManager()
    trials = [
        mgr.create_trial(
            template="efficacy_study", sponsor=f"S{n}", principal_investigator="PI", sites=[]
        )
        for n in range(50)
    ]
    outputs = mgr.list_trials() + [mgr.get_trial(t.trial_id) for t in trials]
    assert "NCT" not in json.dumps(outputs)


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
    ae = mgr.report_adverse_event(
        trial.trial_id, {"description": "Nausea", "serious": False, "severity": "mild"}
    )
    assert ae is not None
    assert ae["description"] == "Nausea"
    assert mgr.report_adverse_event("fake", {"severity": "mild"}) is None


def test_trial_adverse_event_severity_outside_the_vocabulary_is_refused() -> None:
    """A missing or unknown severity raises and the trial records nothing."""
    mgr = ClinicalTrialManager()
    trial = mgr.create_trial("efficacy_study", "X", "Dr. X", ["S1"])
    for event in ({"description": "Nausea"}, {"description": "Nausea", "severity": "low"}):
        with pytest.raises(ValueError, match="urgent_help_suggested"):
            mgr.report_adverse_event(trial.trial_id, event)
    assert trial.adverse_events == []


def test_trial_metrics() -> None:
    mgr = ClinicalTrialManager()
    trial = mgr.create_trial("efficacy_study", "X", "Dr. X", ["S1", "S2"])
    mgr.enroll_participant(trial.trial_id, {})
    mgr.report_adverse_event(
        trial.trial_id, {"description": "Headache", "serious": True, "severity": "severe"}
    )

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


def test_insurance_codes_apply_by_their_descriptor() -> None:
    """Every reference descriptor names biofeedback; none names neurofeedback."""
    mgr = InsuranceCodeLibrary()
    codes = mgr.get_applicable_codes("Biofeedback")
    assert {c["code"] for c in codes} == {"90901", "90875", "90876"}
    assert mgr.get_applicable_codes("neurofeedback") == []
    assert mgr.get_applicable_codes("  ") == []


def test_insurance_calculate_reimbursement_is_refused() -> None:
    """No fee schedule is loaded, so no amount is stated."""
    mgr = InsuranceCodeLibrary()
    result = mgr.calculate_reimbursement("90901", units=4, payer="medicare")
    assert result["amount"] is None
    assert "No fee schedule" in result["reason"]
    assert not {"gross_charge", "estimated_reimbursement"} & set(result)


@pytest.mark.parametrize("code", ["FAKE", "96152", "S9470", "90912"])
def test_insurance_unknown_or_unsourced_code(code: str) -> None:
    """A deleted or misdescribed code from the old table is no longer known."""
    result = InsuranceCodeLibrary().calculate_reimbursement(code, units=1, payer="medicare")
    assert "error" in result


def test_insurance_codes_are_the_reference_list_without_rates() -> None:
    codes = InsuranceCodeLibrary().get_all_codes()
    assert codes == procedure_codes()
    assert all(
        set(code) == {"code", "code_system", "description", "unit", "also_requires"}
        for code in codes
    )
    assert "rate" not in json.dumps(codes)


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
