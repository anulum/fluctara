# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Ownership and retirement in compatibility studies and reports
"""Keep enrolments, study histories, approvals and submissions with their owners."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.integration.retention_accounts import LARGE, accounts

_CLINICAL = "/api/v3/clinical"
_STUDY = {"name": "Comparison", "description": "Session length", "arms": [{}, {}]}
_RESEARCH = "/api/v3/research"
_PLAN = {
    "title": "Visits",
    "principal_investigator": "Principal",
    "lead_institution": "Institute",
    "protocol_type": "rct_parallel",
}


def test_trials_and_submissions_expire_independently(client: TestClient) -> None:
    """An overlong site list changes neither the trial index nor the draft count."""
    path = "/api/v3/clinical-cert"
    trial = {"sponsor": "Sponsor", "principal_investigator": "Lead", "sites": []}
    body = {"region": "fda", "device_class": "class_ii", "submission_type": "510k"}
    with accounts(client) as (alice, bob):
        foreign = bob.post(f"{path}/trials", trial)["trial_id"]
        ids = [alice.post(f"{path}/trials", trial)["trial_id"] for _ in range(17)]
        alice.post(f"{path}/trials", {**trial, "sites": [{"label": LARGE}]}, status=422)
        alice.get(f"{path}/trials/{ids[0]}/metrics", status=404)
        alice.get(f"{path}/trials/{ids[1]}/metrics")
        bob.get(f"{path}/trials/{foreign}/metrics")
        submit = f"{path}/regulatory/submission"
        alice.post(submit, {**body, "product_code": LARGE}, status=422)
        for _ in range(17):
            alice.post(submit, body)
        status = alice.get(f"{path}/status")
        assert status["total_trials"] == status["total_submissions"] == 16
        assert bob.get(f"{path}/status")["total_trials"] == 1


def test_study_counts_and_rotating_arms_follow_retained_enrolments(client: TestClient) -> None:
    """Events follow their participant. A full window must still advance the study arm."""
    with accounts(client) as (alice, _):
        create = f"{_CLINICAL}/studies/create"
        sid = alice.post(create, _STUDY)["study"]["study_id"]
        study = f"{_CLINICAL}/studies/{sid}"
        enrol = f"{_CLINICAL}/participants/enroll"
        entry = {"study_id": sid, "demographics": {}, "baseline_assessments": {}}
        first = alice.post(enrol, entry)["enrollment"]["participant_id"]
        events = f"{_CLINICAL}/adverse-events/report"
        event = {
            "participant_id": first,
            "description": "Stopped",
            "severity": "mild",
            "seriousness": "non-serious",
            "relatedness": "possible",
            "reporter": "A",
        }
        for n in range(17):
            alice.post(events, {**event, "description": str(n)})
        alice.post(events, {**event, "description": LARGE}, status=422)
        retained = alice.get(f"{study}/adverse-events")
        assert [e["description"] for e in retained["adverse_events"]] == [
            str(i) for i in range(1, 17)
        ]
        person = f"{_CLINICAL}/participants/{first}"
        assert alice.get(person)["adverse_events_count"] == 16
        alice.post(enrol, {**entry, "demographics": {"comment": LARGE}}, status=422)
        rows = [alice.post(enrol, entry)["enrollment"] for _ in range(17)]
        assert [r["arm_id"] for r in rows[-3:]] == ["arm_1", "arm_0", "arm_1"]
        alice.get(person, status=404)
        assert alice.get(study)["current_enrollment"] == 16
        assert alice.get(f"{study}/analysis")["adverse_events"] == 0
        assert alice.get(f"{study}/participants")["participant_count"] == 16
        alice.post(events, {**event, "participant_id": rows[-1]["participant_id"]})
        alice.post(f"{_CLINICAL}/compliance/register", {"study_id": sid})
        for _ in range(16):
            alice.post(create, _STUDY)
        alice.get(study, status=404)
        alice.get(f"{_CLINICAL}/compliance/{sid}/report", status=404)
        dashboard = alice.get(f"{_CLINICAL}/dashboard/overview")["summary"]
        assert dashboard["total_participants"] == dashboard["adverse_events"] == 0


def test_study_expiry_preserves_the_next_study_of_the_same_investigator(client: TestClient) -> None:
    """Keep the independent participant when the older study has no compliance record."""
    with accounts(client) as (alice, _):
        create = f"{_CLINICAL}/studies/create"
        first, next_id = [alice.post(create, _STUDY)["study"]["study_id"] for _ in range(2)]
        entry = {"study_id": next_id, "demographics": {}, "baseline_assessments": {}}
        enrolled = alice.post(f"{_CLINICAL}/participants/enroll", entry)["enrollment"]
        for _ in range(15):
            alice.post(create, _STUDY)
        alice.get(f"{_CLINICAL}/studies/{first}", status=404)
        remaining = alice.get(f"{_CLINICAL}/studies/{next_id}/participants")
        assert remaining["participant_count"] == 1
        assert remaining["participants"][0]["participant_id"] == enrolled["participant_id"]


def test_compliance_eviction_never_restores_an_old_audit_trail(client: TestClient) -> None:
    """A shared external study name has a separate audit history in each account."""
    path = f"{_CLINICAL}/compliance"
    with accounts(client) as (alice, bob):
        for caller in (alice, bob):
            caller.post(f"{path}/register", {"study_id": "same"})
        update = {"study_id": "same", "requirement": "consent", "status": "open"}
        for n in range(17):
            alice.post(f"{path}/update", {**update, "requirement": str(n)})
        alice.post(f"{path}/update", {**update, "notes": LARGE}, status=422)
        trail = alice.get(f"{path}/same/audit-trail")
        assert trail["entries_count"] == 16
        requirements = alice.get(f"{path}/same/report")["requirements"]
        assert list(requirements) == [str(n) for n in range(1, 17)]
        assert [item["requirement"] for item in trail["audit_trail"]] == list(requirements)
        for n in range(16):
            alice.post(f"{path}/register", {"study_id": f"new-{n}"})
        alice.get(f"{path}/same/audit-trail", status=404)
        assert bob.get(f"{path}/same/audit-trail")["entries_count"] == 1
        alice.post(f"{path}/register", {"study_id": "same"})
        assert alice.get(f"{path}/same/audit-trail")["entries_count"] == 1


def test_research_study_removal_retires_its_participants_and_outputs(client: TestClient) -> None:
    """Counts and public references agree through child, then parent, expiry."""
    path = _RESEARCH
    with accounts(client) as (alice, bob):
        study = f"{path}/studies"
        sid = alice.post(study, _PLAN)["study_id"]
        foreign = bob.post(study, _PLAN)["study_id"]
        parent = f"{study}/{sid}"
        people = f"{parent}/participants"
        pid = alice.post(people, {})["participant_id"]
        points = f"{path}/participants/{pid}/data"
        point = {"session_id": "one", "data_type": "score", "values": {"rating": 4}}
        ids = [alice.post(points, point)["data_point_id"] for _ in range(17)]
        alice.post(points, {**point, "values": {LARGE: 1}}, status=422)
        assert [p["id"] for p in alice.get(points)["data_points"]] == ids[1:]
        for _ in range(16):
            remaining = alice.post(people, {})["participant_id"]
        alice.get(points, status=404)
        alice.post(f"{path}/participants/{remaining}/data", point)
        assert alice.get(f"{parent}/statistics")["total_data_points"] == 1
        assert alice.get(parent)["current_enrollment"] == 16
        alice.post(f"{parent}/irb", {"irb_number": "12", "institution": "University"})
        review = {"irb_number": "12", "status": "approved", "expiration_date": LARGE}
        alice.request("PATCH", f"{parent}/irb", review, status=422)
        pub = alice.post(f"{parent}/publications", {"title": "Paper", "authors": ["Lead"]})
        publication = f"{path}/publications/{pub['publication_id']}"
        alice.request("PATCH", publication, {"status": LARGE}, status=422)
        for _ in range(16):
            alice.post(study, _PLAN)
        alice.get(parent, status=404)
        alice.request("PATCH", publication, {"status": "draft"}, status=404)
        assert bob.get(f"{study}/{foreign}")["id"] == foreign
        status = alice.get(f"{path}/status")
        assert status["total_participants"] == status["total_publications"] == 0


def test_research_expiry_keeps_the_other_enrolments_and_reviews(client: TestClient) -> None:
    """Follow the surviving participant, review and publication through a parent retirement."""
    studies = f"{_RESEARCH}/studies"
    with accounts(client) as (alice, _):
        old, live = [alice.post(studies, _PLAN)["study_id"] for _ in range(2)]
        parent = f"{studies}/{live}"
        pid = alice.post(f"{parent}/participants", {})["participant_id"]
        alice.post(f"{parent}/irb", {"irb_number": "24", "institution": "Institute"})
        pub = alice.post(f"{parent}/publications", {"title": "Visits", "authors": ["Lead"]})
        for _ in range(15):
            alice.post(studies, _PLAN)
        alice.get(f"{studies}/{old}", status=404)
        assert alice.get(f"{parent}/participants")["participants"][0]["id"] == pid
        decision = {"irb_number": "24", "status": "approved", "expiration_date": "2028-01-01"}
        assert alice.request("PATCH", f"{parent}/irb", decision)["irb_status"] == "approved"
        publication = f"{_RESEARCH}/publications/{pub['publication_id']}"
        alice.request("PATCH", publication, {"status": "draft"})
        assert alice.get(f"{_RESEARCH}/status")["total_publications"] == 1


def test_collaborators_leave_with_their_profile(client: TestClient) -> None:
    """Replacing the first researcher releases a collaboration in the retained study."""
    path = _RESEARCH
    with accounts(client) as (alice, _):
        sid = alice.post(f"{path}/studies", _PLAN)["study_id"]
        other = alice.post(f"{path}/studies", _PLAN)["study_id"]
        profile = {"name": "Lead", "institution": "Institute", "email": "lead@example.org"}
        researcher = alice.post(f"{path}/researchers", profile)["researcher_id"]
        study = f"{path}/studies/{sid}"
        alice.post(f"{study}/collaborators?researcher_id={researcher}")
        assert alice.get(study)["collaborators"] == [researcher]
        for _ in range(16):
            alice.post(f"{path}/researchers", profile)
        alice.get(f"{path}/researchers/{researcher}", status=404)
        assert alice.get(study)["collaborators"] == []
        assert alice.get(f"{path}/studies/{other}")["collaborators"] == []


def test_research_core_declines_a_large_change_before_approval(client: TestClient) -> None:
    """Participant lists and counts agree after the study leaves the process."""
    path = "/api/v3/research-core/study"
    body = {"title": "Study", "pi_name": "Lead", "institution": "Institute"}
    with accounts(client) as (alice, _):
        sid = alice.post(f"{path}/create", body)["study_id"]
        study = f"{path}/{sid}"
        alice.post(f"{study}/approve-irb", {"irb_number": LARGE}, status=422)
        assert alice.get(study)["irb_approved"] is False
        enrol = f"{study}/participant/enroll"
        ids = [alice.post(enrol, {})["participant_id"] for _ in range(17)]
        alice.post(enrol, {"demographics": {"value": LARGE}}, status=422)
        people = alice.get(f"{study}/participants")["participants"]
        assert [p["participant_id"] for p in people] == ids[1:]
        assert alice.get(study)["current_n"] == 16
        for _ in range(16):
            alice.post(f"{path}/create", body)
        assert alice.get(f"{study}/participants")["participants"] == []


def test_scheduled_report_retires_the_old_draft_with_its_parent(client: TestClient) -> None:
    """Running a schedule shares the report limit with manual requests."""
    path = "/api/v3/reporting"
    report = {"report_type": "compliance_gdpr", "title": "Quarter"}
    with accounts(client) as (alice, _):
        sid = alice.post(
            f"{path}/schedules", {"template_key": "gdpr_monthly", "frequency": "monthly"}
        )["schedule_id"]
        ids = [alice.post(f"{path}/reports", report)["report_id"] for _ in range(16)]
        drafts = f"{path}/submissions"
        for key in ids[:2]:
            draft = alice.post(drafts, {"report_id": key, "authority": "ICO"})
        active = f"{drafts}/{draft['submission_id']}"
        alice.request("PUT", f"{active}/status", {"status": "draft", "notes": LARGE}, status=422)
        assert alice.get(active)["notes"] == ""
        alice.post(f"{path}/reports", {**report, "title": LARGE}, status=422)
        assert alice.get(f"{path}/reports/{ids[0]}")["title"] == "Quarter"
        alice.post(f"{path}/schedules/{sid}/run")
        alice.get(f"{path}/reports/{ids[0]}", status=404)
        assert [d["report_id"] for d in alice.get(drafts)["submissions"]] == [ids[1]]
        assert alice.get(f"{path}/status")["total_reports"] == 16
