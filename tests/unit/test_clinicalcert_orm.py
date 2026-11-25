# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Clinical Cert ORM
"""Tests for the persistence-backed certification store.

Covers submission creation, lookup and listing, trial registration, lookup and
listing, insurance code registration and listing, participant enrolment,
adverse-event reporting and trial metrics each with the missing-trial return,
and the static regulatory helpers (roadmap, 510(k) and CE checklists,
compliance gap, reimbursement). Uses the in-memory backend (db=None); no Rust
path.
"""

from __future__ import annotations

import pytest

from fluctara.clinicalcert.orm_store import ORMCertificationStore
from tests.unit._optional import must


def _eng() -> ORMCertificationStore:
    return ORMCertificationStore(db=None)


class TestSubmissions:
    def test_create_get_list(self) -> None:
        eng = _eng()
        sub = eng.create_submission("u1", "p1", "body")
        assert must(eng.get_submission(sub["submission_id"]))["status"] == "pending"
        assert len(eng.list_submissions("u1")) == 1
        assert len(eng.list_all_submissions("u1")) == 1

    def test_get_missing(self) -> None:
        assert _eng().get_submission("nope") is None


class TestTrials:
    def test_register_get_list(self) -> None:
        eng = _eng()
        trial = eng.register_trial("Alpha Study", "Sponsor", phase=2)
        assert must(eng.get_trial(trial["trial_id"]))["phase"] == 2
        assert len(eng.list_trials()) == 1

    def test_get_missing(self) -> None:
        assert _eng().get_trial("nope") is None

    def test_enroll_participant(self) -> None:
        eng = _eng()
        trial = eng.register_trial("Study", "Sponsor", owner_id="u1")
        # Caller payload cannot spoof trial_id; generated participant_id is preserved when omitted.
        rec = eng.enroll_participant(
            trial["trial_id"], {"name": "Alice", "trial_id": "spoofed"}, user_id="u1"
        )
        assert must(rec)["trial_id"] == trial["trial_id"]
        assert must(rec)["name"] == "Alice"
        assert must(eng.get_trial_metrics(trial["trial_id"], user_id="u1"))["enrollment"] == 1

    def test_enroll_missing_trial(self) -> None:
        assert _eng().enroll_participant("nope", {}) is None

    def test_report_adverse_event(self) -> None:
        eng = _eng()
        trial = eng.register_trial("Study", "Sponsor", owner_id="u1")
        # Caller payload cannot spoof event_id, trial_id, or reported_at.
        event = eng.report_adverse_event(
            trial["trial_id"],
            {
                "severity": "mild",
                "event_id": "forged",
                "trial_id": "spoofed",
                "reported_at": "1999-01-01T00:00:00+00:00",
            },
            user_id="u1",
        )
        assert must(event)["severity"] == "mild"
        assert must(event)["trial_id"] == trial["trial_id"]
        assert must(event)["event_id"] != "forged"
        assert must(event)["reported_at"] != "1999-01-01T00:00:00+00:00"
        assert must(eng.get_trial_metrics(trial["trial_id"], user_id="u1"))["adverse_events"] == 1

    def test_report_adverse_event_missing_trial(self) -> None:
        assert _eng().report_adverse_event("nope", {"severity": "mild"}) is None

    def test_an_adverse_event_severity_outside_the_vocabulary_counts_nothing(self) -> None:
        """A missing or unknown severity raises; the trial's counter is unchanged."""
        eng = _eng()
        trial = eng.register_trial("Study", "Sponsor", owner_id="u1")
        for data in ({"description": "x"}, {"description": "x", "severity": "fatal"}):
            with pytest.raises(ValueError, match="urgent_help_suggested"):
                eng.report_adverse_event(trial["trial_id"], data, user_id="u1")
        assert must(eng.get_trial_metrics(trial["trial_id"], user_id="u1"))["adverse_events"] == 0

    def test_trial_metrics(self) -> None:
        eng = _eng()
        trial = eng.register_trial("Study", "Sponsor")
        metrics = eng.get_trial_metrics(trial["trial_id"])
        assert must(metrics)["trial_id"] == trial["trial_id"]

    def test_trial_metrics_missing(self) -> None:
        assert _eng().get_trial_metrics("nope") is None


class TestInsuranceCodes:
    def test_add_and_list(self) -> None:
        eng = _eng()
        for idx in range(105):
            eng.add_insurance_code(f"OTH-{idx:03d}", "Other service", "other")
        eng.add_insurance_code("CPT-001", "Neurofeedback", "therapy")
        codes = eng.list_insurance_codes(limit=None)
        assert any(c["code"] == "CPT-001" for c in codes)
        # Filtering by category runs before applying limit so busy categories never hide codes.
        therapy_codes = eng.list_insurance_codes(category="therapy")
        assert [c["code"] for c in therapy_codes] == ["CPT-001"]


class TestRegulatoryHelpers:
    def test_static_helpers(self) -> None:
        """Reference content comes with its sources; nothing claims progress or money."""
        eng = _eng()
        roadmap = eng.get_roadmap()
        assert [phase["step"] for phase in roadmap["phases"]][0] == "regulatory_strategy"
        assert "no regulatory submission" in roadmap["regulatory_status"]
        assert "status" not in roadmap
        checklist = eng.get_510k_checklist()
        assert {"item": "Indications for use statement"} in checklist
        assert all("complete" not in entry for entry in checklist)
        requirements = eng.get_ce_requirements()
        assert any("Article 27" in entry["source"] for entry in requirements)
        gap = eng.assess_compliance_gap(["Indications for use statement", ""])
        assert gap["reported_complete"] == ["indications for use statement"]
        assert "Indications for use statement" not in gap["outstanding"]
        assert gap["total"] == len(checklist)
        reimbursement = eng.calculate_reimbursement("CPT-001", 3.0, "medicare")
        assert reimbursement["amount"] is None
        assert "No fee schedule" in reimbursement["reason"]
