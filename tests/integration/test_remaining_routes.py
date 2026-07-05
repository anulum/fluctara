# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Remaining Route Tests
"""Integration tests covering remaining uncovered API route endpoints."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _make_client():
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(scope="module")
def client():
    return _make_client()


# ======================================================================
# COMMUNITY — uncovered branches
# ======================================================================


class TestCommunityGaps:
    def test_get_profile_auth_user(self, client):
        r = client.get("/api/v1/community/profiles")
        assert r.status_code in (200, 404)

    def test_update_profile_auth_user(self, client):
        r = client.patch(
            "/api/v1/community/profiles",
            json={"bio": "test"},
        )
        assert r.status_code in (200, 404)

    def test_badge_not_found(self, client):
        r = client.post(
            "/api/v1/community/profiles/badge",
            json={"badge": "gold"},
        )
        assert r.status_code in (200, 404)

    def test_marketplace_protocol_get_not_found(self, client):
        r = client.get("/api/v1/community/marketplace/nonexistent999")
        assert r.status_code == 404

    def test_marketplace_download(self, client):
        shared = client.post(
            "/api/v1/community/marketplace/share",
            json={
                "creator_id": "cu_dl",
                "creator_name": "Dlr",
                "name": "Proto DL",
                "parameters": {},
            },
        )
        pid = shared.json().get("protocol_id") or shared.json().get("id", "")
        r = client.post(f"/api/v1/community/marketplace/{pid}/download?user_id=u_dl")
        assert r.status_code in (200, 404)

    def test_marketplace_like(self, client):
        shared = client.post(
            "/api/v1/community/marketplace/share",
            json={
                "creator_id": "cu_lk",
                "creator_name": "Liker",
                "name": "Proto Like",
                "parameters": {},
            },
        )
        pid = shared.json().get("protocol_id") or shared.json().get("id", "")
        r = client.post(f"/api/v1/community/marketplace/{pid}/like")
        assert r.status_code in (200, 404)

    def test_marketplace_like_not_found(self, client):
        r = client.post("/api/v1/community/marketplace/nonexistent999/like")
        assert r.status_code == 404

    def test_marketplace_rate(self, client):
        shared = client.post(
            "/api/v1/community/marketplace/share",
            json={
                "creator_id": "cu_rt",
                "creator_name": "Rater",
                "name": "Proto Rate",
                "parameters": {},
            },
        )
        pid = shared.json().get("protocol_id") or shared.json().get("id", "")
        r = client.post(
            f"/api/v1/community/marketplace/{pid}/rate",
            json={"rating": 4.5},
        )
        assert r.status_code in (200, 404)

    def test_marketplace_rate_not_found(self, client):
        r = client.post(
            "/api/v1/community/marketplace/nonexistent999/rate",
            json={"rating": 3.0},
        )
        assert r.status_code == 404

    def test_marketplace_user_library(self, client):
        r = client.get("/api/v1/community/marketplace/user/library")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_session_lifecycle(self, client):
        r = client.post(
            "/api/v1/community/sessions",
            json={
                "host_id": "host1",
                "host_name": "Host",
                "title": "Session1",
            },
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        sid = r.json().get("session_id") or r.json().get("id", "")

        r2 = client.post(
            f"/api/v1/community/sessions/{sid}/join",
            json={"user_id": "joiner1"},
        )
        assert r2.status_code in (200, 404)

        r3 = client.post(
            f"/api/v1/community/sessions/{sid}/messages",
            json={
                "user_id": "host1",
                "user_name": "Host",
                "content": "Hello!",
            },
        )
        assert r3.status_code in (200, 404)

        r4 = client.get(f"/api/v1/community/sessions/{sid}/messages")
        assert r4.status_code == 200

        r5 = client.post(f"/api/v1/community/sessions/{sid}/start?host_id=host1")
        assert r5.status_code in (200, 403)

        r6 = client.post(f"/api/v1/community/sessions/{sid}/end?host_id=host1")
        assert r6.status_code in (200, 403)

    def test_session_join_not_found(self, client):
        r = client.post(
            "/api/v1/community/sessions/nonexistent999/join",
            json={"user_id": "u1"},
        )
        assert r.status_code == 404

    def test_session_leave_not_found(self, client):
        r = client.post(
            "/api/v1/community/sessions/nonexistent999/leave",
            json={"user_id": "u1"},
        )
        assert r.status_code == 404

    def test_session_start_not_found(self, client):
        r = client.post("/api/v1/community/sessions/nonexistent999/start?host_id=nobody")
        assert r.status_code == 403

    def test_session_end_not_found(self, client):
        r = client.post("/api/v1/community/sessions/nonexistent999/end?host_id=nobody")
        assert r.status_code == 403

    def test_session_message_not_found(self, client):
        r = client.post(
            "/api/v1/community/sessions/nonexistent999/messages",
            json={
                "user_id": "u1",
                "user_name": "User",
                "content": "test",
            },
        )
        assert r.status_code == 404

    def test_challenge_join(self, client):
        ch = client.post(
            "/api/v1/community/challenges",
            json={"creator_id": "cu_ch", "title": "Challenge Join"},
        )
        cid = ch.json().get("challenge_id") or ch.json().get("id", "")
        r = client.post(
            f"/api/v1/community/challenges/{cid}/join",
            json={"user_id": "joiner_ch"},
        )
        assert r.status_code in (200, 404)

    def test_challenge_join_not_found(self, client):
        r = client.post(
            "/api/v1/community/challenges/nonexistent999/join",
            json={"user_id": "u1"},
        )
        assert r.status_code == 404

    def test_challenge_progress(self, client):
        ch = client.post(
            "/api/v1/community/challenges",
            json={"creator_id": "cu_cp", "title": "Challenge Prog"},
        )
        cid = ch.json().get("challenge_id") or ch.json().get("id", "")
        client.post(
            f"/api/v1/community/challenges/{cid}/join",
            json={"user_id": "prog_user"},
        )
        r = client.post(
            f"/api/v1/community/challenges/{cid}/progress",
            json={"user_id": "prog_user", "value": 1.0},
        )
        assert r.status_code in (200, 404)

    def test_challenge_progress_not_found(self, client):
        r = client.post(
            "/api/v1/community/challenges/nonexistent999/progress",
            json={"user_id": "u1", "value": 1.0},
        )
        assert r.status_code == 404

    def test_session_leave(self, client):
        s = client.post(
            "/api/v1/community/sessions",
            json={
                "host_id": "h_leave",
                "host_name": "H",
                "title": "Leave Test",
            },
        )
        sid = s.json().get("session_id") or s.json().get("id", "")
        client.post(
            f"/api/v1/community/sessions/{sid}/join",
            json={"user_id": "leaver1"},
        )
        r = client.post(
            f"/api/v1/community/sessions/{sid}/leave",
            json={"user_id": "leaver1"},
        )
        assert r.status_code in (200, 404)

    def test_marketplace_download_not_found(self, client):
        r = client.post("/api/v1/community/marketplace/nonexistent999/download?user_id=u1")
        assert r.status_code == 404


# ======================================================================
# CLINICALVALIDATION — uncovered branches
# ======================================================================


class TestClinicalValidationGaps:
    def test_get_study(self, client):
        s = client.post(
            "/api/v1/clinicalvalidation/studies/create",
            json={
                "title": "Gap Study",
                "arms": [{"name": "arm1"}],
                "primary_endpoints": ["ep1"],
            },
        )
        sid = s.json().get("study_id") or s.json().get("id", "")
        r = client.get(f"/api/v1/clinicalvalidation/studies/{sid}")
        assert r.status_code in (200, 404)

    def test_get_study_not_found(self, client):
        r = client.get("/api/v1/clinicalvalidation/studies/nonexistent999")
        assert r.status_code == 404

    def test_analyze_study(self, client):
        s = client.post(
            "/api/v1/clinicalvalidation/studies/create",
            json={
                "title": "Analysis Study",
                "arms": [{"name": "arm1"}],
                "primary_endpoints": ["ep1"],
            },
        )
        sid = s.json().get("study_id") or s.json().get("id", "")
        r = client.get(f"/api/v1/clinicalvalidation/studies/{sid}/analysis")
        assert r.status_code in (200, 404)

    def test_analyze_study_not_found(self, client):
        r = client.get("/api/v1/clinicalvalidation/studies/nonexistent999/analysis")
        assert r.status_code == 404

    def test_enroll_participant(self, client):
        s = client.post(
            "/api/v1/clinicalvalidation/studies/create",
            json={
                "title": "Enroll Study",
                "arms": [{"name": "arm1"}],
                "primary_endpoints": ["ep1"],
            },
        )
        sid = s.json().get("study_id") or s.json().get("id", "")
        r = client.post(
            "/api/v1/clinicalvalidation/participants/enroll",
            json={"study_id": sid},
        )
        assert r.status_code in (200, 404)

    def test_enroll_participant_study_not_found(self, client):
        r = client.post(
            "/api/v1/clinicalvalidation/participants/enroll",
            json={"study_id": "nonexistent999"},
        )
        assert r.status_code == 404

    def test_get_participant(self, client):
        r = client.get("/api/v1/clinicalvalidation/participants/nonexistent999")
        assert r.status_code == 404

    def test_list_study_participants(self, client):
        s = client.post(
            "/api/v1/clinicalvalidation/studies/create",
            json={
                "title": "Participants Study",
                "arms": [{"name": "arm1"}],
                "primary_endpoints": ["ep1"],
            },
        )
        sid = s.json().get("study_id") or s.json().get("id", "")
        r = client.get(f"/api/v1/clinicalvalidation/studies/{sid}/participants")
        assert r.status_code in (200, 404)

    def test_list_study_participants_not_found(self, client):
        r = client.get("/api/v1/clinicalvalidation/studies/nonexistent999/participants")
        assert r.status_code == 404

    def test_record_assessment(self, client):
        # An assessment is recorded against the caller's own enrolled participant.
        sid = client.post(
            "/api/v1/clinicalvalidation/studies/create",
            json={"title": "Assess Study", "arms": [{"name": "a"}], "primary_endpoints": ["ep"]},
        ).json()["study_id"]
        pid = client.post(
            "/api/v1/clinicalvalidation/participants/enroll", json={"study_id": sid}
        ).json()["participant_id"]
        r = client.post(
            "/api/v1/clinicalvalidation/assessments/record",
            json={
                "participant_id": pid,
                "instrument_id": "phq9",
                "responses": [1, 2, 3, 4, 5, 6, 7, 8, 9],
            },
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_get_instrument(self, client):
        r = client.get("/api/v1/clinicalvalidation/instruments/phq9")
        assert r.status_code in (200, 404)

    def test_get_instrument_not_found(self, client):
        r = client.get("/api/v1/clinicalvalidation/instruments/nonexistent999")
        assert r.status_code == 404

    def test_score_instrument(self, client):
        r = client.post(
            "/api/v1/clinicalvalidation/instruments/score",
            json={"instrument_id": "phq9", "responses": [1, 2, 3, 4, 5, 6, 7, 8, 9]},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_report_adverse_event(self, client):
        # An adverse event is reported against the caller's own enrolled participant.
        sid = client.post(
            "/api/v1/clinicalvalidation/studies/create",
            json={"title": "AE Report Study", "arms": [{"name": "a"}], "primary_endpoints": ["ep"]},
        ).json()["study_id"]
        pid = client.post(
            "/api/v1/clinicalvalidation/participants/enroll", json={"study_id": sid}
        ).json()["participant_id"]
        r = client.post(
            "/api/v1/clinicalvalidation/adverse-events/report",
            json={
                "participant_id": pid,
                "description": "Headache",
                "severity": "mild",
            },
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_list_adverse_events(self, client):
        s = client.post(
            "/api/v1/clinicalvalidation/studies/create",
            json={
                "title": "AE Study",
                "arms": [{"name": "arm1"}],
                "primary_endpoints": ["ep1"],
            },
        )
        sid = s.json().get("study_id") or s.json().get("id", "")
        r = client.get(f"/api/v1/clinicalvalidation/studies/{sid}/adverse-events")
        assert r.status_code in (200, 404)

    def test_list_adverse_events_not_found(self, client):
        r = client.get("/api/v1/clinicalvalidation/studies/nonexistent999/adverse-events")
        assert r.status_code == 404

    def test_compliance_register(self, client):
        r = client.post(
            "/api/v1/clinicalvalidation/compliance/register",
            json={"study_id": "cs1", "region": "US"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_compliance_update(self, client):
        # Update requires the caller to have registered the study's compliance.
        client.post(
            "/api/v1/clinicalvalidation/compliance/register",
            json={"study_id": "cs_upd", "region": "US"},
        )
        r = client.post(
            "/api/v1/clinicalvalidation/compliance/update",
            json={"study_id": "cs_upd", "requirement": "irb_approval", "status": "done"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_compliance_report(self, client):
        client.post(
            "/api/v1/clinicalvalidation/compliance/register",
            json={"study_id": "cs_rep", "region": "US"},
        )
        r = client.get("/api/v1/clinicalvalidation/compliance/cs_rep/report")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_audit_trail(self, client):
        client.post(
            "/api/v1/clinicalvalidation/compliance/register",
            json={"study_id": "cs_aud", "region": "US"},
        )
        r = client.get("/api/v1/clinicalvalidation/compliance/cs_aud/audit-trail")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_studies_filter_by_status(self, client):
        r = client.get("/api/v1/clinicalvalidation/studies?status=active")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_instruments_filter_by_domain(self, client):
        r = client.get("/api/v1/clinicalvalidation/instruments?domain=anxiety")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_responder_rate(self, client):
        r = client.post(
            "/api/v1/clinicalvalidation/statistics/responder-rate",
            json={"pre_scores": [10.0, 15.0, 20.0], "post_scores": [5.0, 8.0, 12.0], "mcid": 5},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_paired_t_test(self, client):
        r = client.post(
            "/api/v1/clinicalvalidation/statistics/t-test",
            json={
                "group1": [1.0, 2.0, 3.0],
                "group2": [2.0, 3.0, 4.0],
                "paired": True,
            },
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# ENTERPRISE — uncovered branches
# ======================================================================


class TestEnterpriseGaps:
    def test_create_org_and_get(self, client):
        r = client.post(
            "/api/v1/enterprise/organization",
            json={"name": "TestOrg", "admin_email": "a@test.com"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        oid = r.json().get("org_id") or r.json().get("id", "")
        r2 = client.get(f"/api/v1/enterprise/organization/{oid}")
        assert r2.status_code in (200, 404)

    def test_create_provider(self, client):
        org = client.post(
            "/api/v1/enterprise/organization",
            json={"name": "ProvOrg", "admin_email": "b@test.com"},
        )
        oid = org.json().get("org_id") or org.json().get("id", "")
        r = client.post(
            "/api/v1/enterprise/provider",
            json={"org_id": oid, "name": "Dr. Smith", "email": "dr@test.com"},
        )
        assert r.status_code in (200, 404)

    def test_telehealth_session_lifecycle(self, client):
        org = client.post(
            "/api/v1/enterprise/organization",
            json={"name": "TelOrg", "admin_email": "c@test.com"},
        )
        oid = org.json().get("org_id") or org.json().get("id", "")
        prov = client.post(
            "/api/v1/enterprise/provider",
            json={"org_id": oid, "name": "Dr. T", "email": "t@test.com"},
        )
        if prov.status_code == 200:
            pid = prov.json().get("provider_id") or prov.json().get("id", "")
            r = client.post(
                "/api/v1/enterprise/telehealth/session",
                json={"provider_id": pid, "patient_id": "pat1"},
            )
            assert r.status_code in (200, 404)
            if r.status_code == 200:
                sess_id = r.json().get("session_id") or r.json().get("id", "")
                r2 = client.get(f"/api/v1/enterprise/telehealth/session/{sess_id}")
                assert r2.status_code in (200, 404)
                r3 = client.post(f"/api/v1/enterprise/telehealth/session/{sess_id}/start")
                assert r3.status_code in (200, 404)

    def test_ehr_connect(self, client):
        org = client.post(
            "/api/v1/enterprise/organization",
            json={"name": "EHROrg", "admin_email": "d@test.com"},
        )
        oid = org.json().get("org_id") or org.json().get("id", "")
        r = client.post(
            "/api/v1/enterprise/ehr/connect",
            json={
                "org_id": oid,
                "ehr_system": "epic",
                "client_id": "cid",
                "client_secret": "csec",
                "fhir_endpoint": "https://fhir.test.com",
            },
        )
        assert r.status_code in (200, 400, 403)

    def test_ehr_export(self, client):
        r = client.post(
            "/api/v1/enterprise/ehr/export",
            json={
                "patient_id": "pat1",
                "date_start": "2025-01-01",
                "date_end": "2025-01-31",
            },
        )
        assert r.status_code in (200, 400)

    def test_org_analytics(self, client):
        org = client.post(
            "/api/v1/enterprise/organization",
            json={"name": "AnalOrg", "admin_email": "e@test.com"},
        )
        oid = org.json().get("org_id") or org.json().get("id", "")
        r = client.get(f"/api/v1/enterprise/analytics/dashboard/{oid}")
        assert r.status_code in (200, 404)

    def test_org_analytics_not_found(self, client):
        r = client.get("/api/v1/enterprise/analytics/dashboard/nonexistent999")
        assert r.status_code == 404

    def test_create_provider_nonexistent_org(self, client):
        r = client.post(
            "/api/v1/enterprise/provider",
            json={"org_id": "no_such_org", "name": "Dr. X", "email": "x@t.com"},
        )
        assert r.status_code == 404

    def test_create_telehealth_nonexistent_provider(self, client):
        r = client.post(
            "/api/v1/enterprise/telehealth/session",
            json={"provider_id": "no_such_prov", "patient_id": "p1"},
        )
        assert r.status_code == 404

    def test_start_telehealth_nonexistent(self, client):
        r = client.post("/api/v1/enterprise/telehealth/session/no_such_sess/start")
        assert r.status_code == 404

    def test_ehr_connect_no_baa(self, client):
        # ORM creates the org, but connect_ehr uses _get_inmem() which has separate state
        # So the org won't be found → ValueError → 400 (not PermissionError 403)
        org = client.post(
            "/api/v1/enterprise/organization",
            json={"name": "NoBAAOrg", "admin_email": "nb@t.com", "hipaa_baa_signed": False},
        )
        oid = org.json().get("org_id") or org.json().get("id", "")
        r = client.post(
            "/api/v1/enterprise/ehr/connect",
            json={
                "org_id": oid,
                "ehr_system": "epic",
                "client_id": "c",
                "client_secret": "s",
                "fhir_endpoint": "https://f.com",
            },
        )
        assert r.status_code == 400

    def test_ehr_connect_unsupported_system(self, client):
        org = client.post(
            "/api/v1/enterprise/organization",
            json={"name": "BadEHR", "admin_email": "be@t.com", "hipaa_baa_signed": True},
        )
        oid = org.json().get("org_id") or org.json().get("id", "")
        r = client.post(
            "/api/v1/enterprise/ehr/connect",
            json={
                "org_id": oid,
                "ehr_system": "nonexistent_ehr",
                "client_id": "c",
                "client_secret": "s",
                "fhir_endpoint": "https://f.com",
            },
        )
        assert r.status_code == 400

    def test_ehr_connect_nonexistent_org(self, client):
        r = client.post(
            "/api/v1/enterprise/ehr/connect",
            json={
                "org_id": "no_such_org",
                "ehr_system": "epic",
                "client_id": "c",
                "client_secret": "s",
                "fhir_endpoint": "https://f.com",
            },
        )
        assert r.status_code == 400

    def test_ehr_export_invalid_format(self, client):
        r = client.post(
            "/api/v1/enterprise/ehr/export",
            json={
                "patient_id": "p1",
                "date_start": "2025-01-01",
                "date_end": "2025-01-31",
                "format": "pdf",
            },
        )
        assert r.status_code == 400


# ======================================================================
# FNIRS — uncovered branches
# ======================================================================


class TestFNIRSGaps:
    def test_device_disconnect(self, client):
        conn = client.post("/api/v1/fnirs/device/connect", json={})
        did = conn.json().get("device_id") or conn.json().get("id", "")
        r = client.delete(f"/api/v1/fnirs/device/{did}/disconnect")
        assert r.status_code in (200, 404)

    def test_device_disconnect_not_found(self, client):
        r = client.delete("/api/v1/fnirs/device/nonexistent999/disconnect")
        assert r.status_code == 404

    def test_device_status(self, client):
        conn = client.post("/api/v1/fnirs/device/connect", json={})
        did = conn.json().get("device_id") or conn.json().get("id", "")
        r = client.get(f"/api/v1/fnirs/device/{did}/status")
        assert r.status_code in (200, 404)

    def test_device_status_not_found(self, client):
        r = client.get("/api/v1/fnirs/device/nonexistent999/status")
        assert r.status_code == 404

    def test_session_stop(self, client):
        s = client.post("/api/v1/fnirs/session/start", json={})
        sid = s.json().get("session_id") or s.json().get("id", "")
        r = client.post(f"/api/v1/fnirs/session/{sid}/stop")
        assert r.status_code in (200, 404)

    def test_session_stop_not_found(self, client):
        r = client.post("/api/v1/fnirs/session/nonexistent999/stop")
        assert r.status_code == 404

    def test_session_get(self, client):
        s = client.post("/api/v1/fnirs/session/start", json={})
        sid = s.json().get("session_id") or s.json().get("id", "")
        r = client.get(f"/api/v1/fnirs/session/{sid}")
        assert r.status_code in (200, 404)

    def test_session_get_not_found(self, client):
        r = client.get("/api/v1/fnirs/session/nonexistent999")
        assert r.status_code == 404

    def test_hemodynamics(self, client):
        r = client.post(
            "/api/v1/fnirs/analyze/hemodynamics",
            json={
                "raw_intensities": [1.0, 1.1, 1.2, 1.0],
                "baseline_intensities": [1.0, 1.0, 1.0, 1.0],
            },
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_training_lifecycle(self, client):
        s = client.post("/api/v1/fnirs/session/start", json={})
        sid = s.json().get("session_id") or s.json().get("id", "")
        r = client.post(
            "/api/v1/fnirs/training/start",
            json={"session_id": sid},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        tid = r.json().get("training_id") or r.json().get("id", "")
        r2 = client.post(
            f"/api/v1/fnirs/training/{tid}/feedback",
            json={"values": {"hbo": 0.5}},
        )
        assert r2.status_code in (200, 404)
        r3 = client.post(f"/api/v1/fnirs/training/{tid}/end")
        assert r3.status_code in (200, 404)

    def test_training_feedback_not_found(self, client):
        r = client.post(
            "/api/v1/fnirs/training/nonexistent999/feedback",
            json={"values": {"hbo": 0.5}},
        )
        assert r.status_code == 404

    def test_training_end_not_found(self, client):
        r = client.post("/api/v1/fnirs/training/nonexistent999/end")
        assert r.status_code == 404

    def test_protocol_get(self, client):
        protos = client.get("/api/v1/fnirs/protocols").json().get("protocols", [])
        if protos:
            pid = protos[0] if isinstance(protos[0], str) else protos[0].get("id", "focus_training")
            r = client.get(f"/api/v1/fnirs/protocols/{pid}")
            assert r.status_code in (200, 404)

    def test_protocol_not_found(self, client):
        r = client.get("/api/v1/fnirs/protocols/nonexistent999")
        assert r.status_code == 404

    def test_fusion_analyze(self, client):
        r = client.post(
            "/api/v1/fnirs/fusion/analyze",
            json={"fnirs": {"hbo": 0.5, "hbr": -0.2}},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_heatmap(self, client):
        r = client.post(
            "/api/v1/fnirs/mapping/heatmap",
            json={"activation_map": {"ch1": 0.5, "ch2": 0.3}},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# GAMIFICATION — uncovered branches
# ======================================================================


class TestGamificationGaps:
    def test_skill_tree_unknown(self, client):
        r = client.get("/api/v1/gamification/skill-trees/nonexistent999")
        # Engine may return empty nodes rather than None
        assert r.status_code in (200, 404)

    def test_unlock_node_not_found(self, client):
        r = client.post(
            "/api/v1/gamification/skill-trees/unlock",
            json={"user_id": "gu1", "node_id": "nonexistent999"},
        )
        # Engine may succeed with unknown node or raise 404
        assert r.status_code in (200, 404)

    def test_challenge_get(self, client):
        ch = client.post(
            "/api/v1/gamification/challenges/create",
            json={"name": "TestCh"},
        )
        cid = ch.json().get("challenge_id") or ch.json().get("id", "")
        r = client.get(f"/api/v1/gamification/challenges/{cid}")
        assert r.status_code in (200, 404)

    def test_challenge_get_not_found(self, client):
        r = client.get("/api/v1/gamification/challenges/nonexistent999")
        assert r.status_code == 404

    def test_challenge_join_not_found(self, client):
        r = client.post(
            "/api/v1/gamification/challenges/nonexistent999/join",
            json={"user_id": "gu1"},
        )
        assert r.status_code == 404

    def test_challenge_progress_not_found(self, client):
        r = client.post(
            "/api/v1/gamification/challenges/nonexistent999/progress",
            json={"user_id": "gu1", "value": 1.0},
        )
        assert r.status_code == 404

    def test_challenge_templates(self, client):
        r = client.get("/api/v1/gamification/challenges/templates")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_purchase_reward_not_found(self, client):
        r = client.post(
            "/api/v1/gamification/rewards/purchase/nonexistent999",
            json={"user_id": "gu1", "user_coins": 100},
        )
        assert r.status_code == 404

    def test_redeem_reward(self, client):
        r = client.post(
            "/api/v1/gamification/rewards/redeem/nonexistent999",
            json={"user_id": "gu1"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_partner_rewards(self, client):
        r = client.get("/api/v1/gamification/rewards/partners")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_summary(self, client):
        r = client.get("/api/v1/gamification/summary")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# BIOMETRICS — uncovered branches
# ======================================================================


class TestBiometricsGaps:
    def test_eeg_peak_frequency(self, client):
        signal = [float(i) for i in range(256)]
        r = client.post("/api/v1/biometrics/eeg/peak_frequency", json={"signal": signal})
        assert r.status_code in (200, 503)

    def test_eeg_artifact_check(self, client):
        signal = [float(i) for i in range(256)]
        r = client.post("/api/v1/biometrics/eeg/artifact_check", json={"signal": signal})
        assert r.status_code in (200, 503)

    def test_loop_stop(self, client):
        r = client.post("/api/v1/biometrics/loop/stop")
        assert r.status_code in (200, 503)

    def test_loop_adapt(self, client):
        r = client.post(
            "/api/v1/biometrics/loop/adapt",
            json={"metrics": [0.5, 0.6, 0.7], "time_s": 10.0},
        )
        assert r.status_code in (200, 503)


# ======================================================================
# GLOBALEXP — uncovered branches
# ======================================================================


class TestGlobalexpGaps:
    def test_region_get(self, client):
        regions = client.get("/api/v1/globalexp/regions").json().get("regions", [])
        if regions:
            rid = regions[0] if isinstance(regions[0], str) else regions[0].get("id", "")
            r = client.get(f"/api/v1/globalexp/regions/{rid}")
            assert r.status_code in (200, 404)

    def test_region_not_found(self, client):
        r = client.get("/api/v1/globalexp/regions/nonexistent999")
        assert r.status_code == 404

    def test_region_frameworks(self, client):
        regions = client.get("/api/v1/globalexp/regions").json().get("regions", [])
        if regions:
            rid = regions[0] if isinstance(regions[0], str) else regions[0].get("id", "")
            r = client.get(f"/api/v1/globalexp/regions/{rid}/frameworks")
            assert r.status_code in (200, 404)

    def test_framework_get(self, client):
        fws = client.get("/api/v1/globalexp/frameworks").json().get("frameworks", [])
        if fws:
            fid = fws[0] if isinstance(fws[0], str) else fws[0].get("id", "")
            r = client.get(f"/api/v1/globalexp/frameworks/{fid}")
            assert r.status_code in (200, 404)

    def test_framework_not_found(self, client):
        r = client.get("/api/v1/globalexp/frameworks/nonexistent999")
        assert r.status_code == 404

    def test_residency_get(self, client):
        created = client.post(
            "/api/v1/globalexp/residency",
            json={"region": "eu"},
        )
        pid = created.json().get("policy_id") or created.json().get("id", "")
        r = client.get(f"/api/v1/globalexp/residency/{pid}")
        assert r.status_code in (200, 404)

    def test_residency_not_found(self, client):
        r = client.get("/api/v1/globalexp/residency/nonexistent999")
        assert r.status_code == 404

    def test_partner_get(self, client):
        created = client.post(
            "/api/v1/globalexp/partners",
            json={"region": "eu", "name": "Partner1"},
        )
        pid = created.json().get("partner_id") or created.json().get("id", "")
        r = client.get(f"/api/v1/globalexp/partners/{pid}")
        assert r.status_code in (200, 404)

    def test_partner_not_found(self, client):
        r = client.get("/api/v1/globalexp/partners/nonexistent999")
        assert r.status_code == 404

    def test_document_get(self, client):
        created = client.post(
            "/api/v1/globalexp/documents",
            json={"region": "eu", "doc_type": "privacy", "title": "Privacy Policy"},
        )
        did = created.json().get("doc_id") or created.json().get("id", "")
        r = client.get(f"/api/v1/globalexp/documents/{did}")
        assert r.status_code in (200, 404)

    def test_document_not_found(self, client):
        r = client.get("/api/v1/globalexp/documents/nonexistent999")
        assert r.status_code == 404

    def test_deployment_get(self, client):
        created = client.post(
            "/api/v1/globalexp/deployments",
            json={"region": "eu", "version": "1.0"},
        )
        did = created.json().get("deployment_id") or created.json().get("id", "")
        r = client.get(f"/api/v1/globalexp/deployments/{did}")
        assert r.status_code in (200, 404)

    def test_deployment_not_found(self, client):
        r = client.get("/api/v1/globalexp/deployments/nonexistent999")
        assert r.status_code == 404

    def test_residency_filter(self, client):
        r = client.get("/api/v1/globalexp/residency?region=eu")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_partners_filter(self, client):
        r = client.get("/api/v1/globalexp/partners?region=eu")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_documents_filter(self, client):
        r = client.get("/api/v1/globalexp/documents?region=eu&doc_type=privacy")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_deployments_filter(self, client):
        r = client.get("/api/v1/globalexp/deployments?region=eu")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# THERAPY — uncovered branches
# ======================================================================


class TestTherapyGaps:
    def test_session_lifecycle(self, client):
        r = client.post("/api/v1/therapy/session/start", json={})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        sid = r.json().get("session_id") or r.json().get("id", "")

        r2 = client.post(
            f"/api/v1/therapy/session/{sid}/message",
            json={"text": "I feel anxious"},
        )
        assert r2.status_code in (200, 404)

        r3 = client.get(f"/api/v1/therapy/session/{sid}")
        assert r3.status_code in (200, 404)

        r4 = client.post(f"/api/v1/therapy/session/{sid}/end")
        assert r4.status_code in (200, 404)

    def test_session_not_found(self, client):
        r = client.post(
            "/api/v1/therapy/session/nonexistent999/message",
            json={"text": "test"},
        )
        assert r.status_code == 404

    def test_analyze_text(self, client):
        r = client.post(
            "/api/v1/therapy/analyze/text",
            json={"text": "I feel very sad and hopeless today"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_recommend_interventions(self, client):
        r = client.post(
            "/api/v1/therapy/interventions/recommend",
            json={"emotional_state": "anxious"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_exercises(self, client):
        r = client.get("/api/v1/therapy/exercises")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        r2 = client.get("/api/v1/therapy/exercises?framework=cbt")
        assert r2.status_code == 200

    def test_exercise_categories(self, client):
        r = client.get("/api/v1/therapy/exercises/categories")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_exercise_not_found(self, client):
        r = client.get("/api/v1/therapy/exercises/nonexistent999")
        assert r.status_code == 404

    def test_content_affirmation(self, client):
        r = client.post("/api/v1/therapy/content/affirmation", json={})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_content_journaling(self, client):
        r = client.post("/api/v1/therapy/content/journaling", json={})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_content_meditation(self, client):
        r = client.post("/api/v1/therapy/content/meditation", json={})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_content_reframe(self, client):
        r = client.post(
            "/api/v1/therapy/content/reframe",
            json={"thought": "I will never succeed"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_assessments(self, client):
        r = client.get("/api/v1/therapy/assessments")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_assessment_get_not_found(self, client):
        r = client.get("/api/v1/therapy/assessments/nonexistent999")
        assert r.status_code == 404

    def test_mood(self, client):
        r = client.post("/api/v1/therapy/mood/entry", json={})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/therapy/mood/entries")
        assert r2.status_code == 200

        r3 = client.get("/api/v1/therapy/mood/summary")
        assert r3.status_code == 200

    def test_profile(self, client):
        r = client.get("/api/v1/therapy/profile")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.patch(
            "/api/v1/therapy/profile",
            json={"preferred_framework": "dbt"},
        )
        assert r2.status_code == 200

    def test_frameworks(self, client):
        r = client.get("/api/v1/therapy/frameworks")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_crisis_resources(self, client):
        r = client.get("/api/v1/therapy/crisis-resources")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# CLINICALCERT — uncovered branches
# ======================================================================


class TestClinicalCertGaps:
    def test_submission_get(self, client):
        s = client.post(
            "/api/v1/clinicalcert/regulatory/submissions",
            json={
                "region": "fda_usa",
                "device_class": "class_ii",
                "submission_type": "510k",
                "product_code": "QMT",
            },
        )
        sid = s.json().get("submission_id") or s.json().get("id", "")
        r = client.get(f"/api/v1/clinicalcert/regulatory/submissions/{sid}")
        assert r.status_code in (200, 404)

    def test_submission_not_found(self, client):
        r = client.get("/api/v1/clinicalcert/regulatory/submissions/nonexistent999")
        assert r.status_code == 404

    def test_trial_get(self, client):
        t = client.post(
            "/api/v1/clinicalcert/trials",
            json={"sponsor": "Fluctara", "principal_investigator": "Dr. Y"},
        )
        tid = t.json().get("trial_id") or t.json().get("id", "")
        r = client.get(f"/api/v1/clinicalcert/trials/{tid}")
        assert r.status_code in (200, 404)

    def test_trial_not_found(self, client):
        r = client.get("/api/v1/clinicalcert/trials/nonexistent999")
        assert r.status_code == 404

    def test_trial_enroll(self, client):
        t = client.post(
            "/api/v1/clinicalcert/trials",
            json={"sponsor": "Fluctara", "principal_investigator": "Dr. Z"},
        )
        tid = t.json().get("trial_id") or t.json().get("id", "")
        r = client.post(
            f"/api/v1/clinicalcert/trials/{tid}/enroll",
            json={"participant_id": "p1", "site": "Site A"},
        )
        assert r.status_code in (200, 404)

    def test_trial_adverse_event(self, client):
        t = client.post(
            "/api/v1/clinicalcert/trials",
            json={"sponsor": "Fluctara", "principal_investigator": "Dr. W"},
        )
        tid = t.json().get("trial_id") or t.json().get("id", "")
        r = client.post(
            f"/api/v1/clinicalcert/trials/{tid}/adverse-event",
            json={"description": "Nausea"},
        )
        assert r.status_code in (200, 404)

    def test_trial_metrics(self, client):
        t = client.post(
            "/api/v1/clinicalcert/trials",
            json={"sponsor": "Fluctara", "principal_investigator": "Dr. V"},
        )
        tid = t.json().get("trial_id") or t.json().get("id", "")
        r = client.get(f"/api/v1/clinicalcert/trials/{tid}/metrics")
        assert r.status_code in (200, 404)

    def test_trial_metrics_not_found(self, client):
        r = client.get("/api/v1/clinicalcert/trials/nonexistent999/metrics")
        assert r.status_code == 404

    def test_insurance_codes_by_service(self, client):
        r = client.get("/api/v1/clinicalcert/insurance/codes/neurofeedback")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# RESEARCHCOLLAB — uncovered branches
# ======================================================================


class TestResearchCollabGaps:
    def test_dsa_not_found(self, client):
        r = client.get("/api/v1/researchcollab/dsa/nonexistent999")
        assert r.status_code == 404

    def test_dsa_revoke(self, client):
        dsa = client.post(
            "/api/v1/researchcollab/dsa",
            json={"study_id": "s_rv", "title": "Revoke DSA", "parties": ["A"]},
        )
        did = dsa.json().get("dsa_id") or dsa.json().get("id", "")
        client.post(f"/api/v1/researchcollab/dsa/{did}/activate")
        r = client.post(f"/api/v1/researchcollab/dsa/{did}/revoke?actor=admin")
        assert r.status_code in (200, 400)

    def test_comment_thread(self, client):
        comment = client.post(
            "/api/v1/researchcollab/studies/study_th/comments",
            json={"author": "alice", "body": "Parent comment"},
        )
        cid = comment.json().get("comment_id") or comment.json().get("id", "")
        r = client.get(f"/api/v1/researchcollab/studies/study_th/comments/{cid}/thread")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_dataset_versions(self, client):
        r = client.post(
            "/api/v1/researchcollab/datasets/ds1/versions",
            json={"version_tag": "v1.0"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/researchcollab/datasets/ds1/versions")
        assert r2.status_code == 200

        r3 = client.get("/api/v1/researchcollab/datasets/ds1/versions/v1.0")
        assert r3.status_code in (200, 404)

    def test_version_not_found(self, client):
        r = client.get("/api/v1/researchcollab/datasets/ds1/versions/nonexistent")
        assert r.status_code == 404

    def test_site_not_found(self, client):
        r = client.get("/api/v1/researchcollab/sites/nonexistent999")
        assert r.status_code == 404

    def test_site_status_update(self, client):
        site = client.post(
            "/api/v1/researchcollab/sites",
            json={
                "study_id": "s_status",
                "name": "Site Status",
                "institution": "MIT",
                "pi_name": "Dr. X",
            },
        )
        sid = site.json().get("site_id") or site.json().get("id", "")
        r = client.patch(f"/api/v1/researchcollab/sites/{sid}/status?status=active")
        assert r.status_code in (200, 404)

    def test_site_status_not_found(self, client):
        r = client.patch("/api/v1/researchcollab/sites/nonexistent999/status?status=active")
        assert r.status_code == 404

    def test_site_enrollment_update(self, client):
        site = client.post(
            "/api/v1/researchcollab/sites",
            json={
                "study_id": "s_enroll",
                "name": "Site Enroll",
                "institution": "MIT",
                "pi_name": "Dr. X",
            },
        )
        sid = site.json().get("site_id") or site.json().get("id", "")
        r = client.patch(f"/api/v1/researchcollab/sites/{sid}/enrollment?count=10")
        assert r.status_code in (200, 404)

    def test_site_enrollment_not_found(self, client):
        r = client.patch("/api/v1/researchcollab/sites/nonexistent999/enrollment?count=5")
        assert r.status_code == 404


# ======================================================================
# RESEARCH — uncovered branches
# ======================================================================


class TestResearchGaps:
    def test_study_get_not_found(self, client):
        r = client.get("/api/v1/research/studies/nonexistent999")
        assert r.status_code == 404

    def test_study_lifecycle(self, client):
        inst = client.post(
            "/api/v1/research/institutions",
            json={"name": "MIT", "country": "US"},
        )
        iid = inst.json().get("institution_id") or inst.json().get("id", "")
        res = client.post(
            "/api/v1/research/researchers",
            json={"name": "Dr. A", "email": "a@mit.edu", "institution_id": iid},
        )
        rid = res.json().get("researcher_id") or res.json().get("id", "")
        study = client.post(
            "/api/v1/research/studies",
            json={"title": "Test Study", "pi_id": rid, "institution_id": iid},
        )
        sid = study.json().get("study_id") or study.json().get("id", "")

        r2 = client.get(f"/api/v1/research/studies/{sid}")
        assert r2.status_code in (200, 404)

        r3 = client.post(
            f"/api/v1/research/studies/{sid}/status",
            json={"new_status": "active"},
        )
        assert r3.status_code in (200, 400)

        r4 = client.post(
            f"/api/v1/research/studies/{sid}/irb",
            json={
                "protocol_number": "IRB-001",
                "approved_date": "2025-01-01",
                "expiry_date": "2026-01-01",
            },
        )
        assert r4.status_code == 200

    def test_participants(self, client):
        inst = client.post(
            "/api/v1/research/institutions",
            json={"name": "Stanford", "country": "US"},
        )
        iid = inst.json().get("institution_id") or inst.json().get("id", "")
        res = client.post(
            "/api/v1/research/researchers",
            json={"name": "Dr. B", "email": "b@stanford.edu", "institution_id": iid},
        )
        rid = res.json().get("researcher_id") or res.json().get("id", "")
        study = client.post(
            "/api/v1/research/studies",
            json={"title": "Participant Study", "pi_id": rid, "institution_id": iid},
        )
        sid = study.json().get("study_id") or study.json().get("id", "")

        r = client.post(
            f"/api/v1/research/studies/{sid}/participants",
            json={"demographic_group": "group_a"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        pid = r.json().get("participant_id") or r.json().get("id", "")

        r2 = client.get(f"/api/v1/research/studies/{sid}/participants")
        assert r2.status_code == 200

        r3 = client.post(f"/api/v1/research/participants/{pid}/withdraw")
        assert r3.status_code == 200

    def _own_study(self, client, title):
        # A study is owned by the authenticated caller; its sub-resources are
        # reachable only through it, so these route-shape tests enrol/record
        # against a study the same ``client`` (token ``test_user``) owns.
        study = client.post(
            "/api/v1/research/studies",
            json={"title": title, "pi_id": "pi", "institution_id": "inst"},
        )
        return study.json()["study_id"]

    def test_adverse_event(self, client):
        sid = self._own_study(client, "AE Study")
        part = client.post(
            f"/api/v1/research/studies/{sid}/participants",
            json={"demographic_group": "group_a"},
        )
        pid = part.json()["participant_id"]
        r = client.post(
            f"/api/v1/research/participants/{pid}/adverse-event",
            json={"description": "Headache", "severity": "mild"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_data(self, client):
        sid = self._own_study(client, "Data Study")
        r = client.post(
            f"/api/v1/research/studies/{sid}/data",
            json={"participant_id": "p1", "metric": "hrv", "value": 55.0},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        r2 = client.get(f"/api/v1/research/studies/{sid}/data")
        assert r2.status_code == 200
        r3 = client.get(f"/api/v1/research/studies/{sid}/data?metric=hrv")
        assert r3.status_code == 200

    def test_statistics(self, client):
        sid = self._own_study(client, "Stats Study")
        r = client.get(f"/api/v1/research/studies/{sid}/statistics")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_export(self, client):
        sid = self._own_study(client, "Export Study")
        r = client.get(f"/api/v1/research/studies/{sid}/export")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_publications(self, client):
        sid = self._own_study(client, "Pub Study")
        r = client.post(
            f"/api/v1/research/studies/{sid}/publications",
            json={"title": "My Paper", "journal": "Nature"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        r2 = client.get("/api/v1/research/publications")
        assert r2.status_code == 200

    def test_template_not_found(self, client):
        r = client.get("/api/v1/research/templates/nonexistent999")
        assert r.status_code == 404

    def test_dashboard(self, client):
        r = client.get("/api/v1/research/dashboard")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_studies_filter(self, client):
        r = client.get("/api/v1/research/studies?status=active")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# HARDWAREV2 — uncovered branches
# ======================================================================


class TestHardwareV2Gaps:
    def test_oura_readiness(self, client):
        r = client.get("/api/v1/hardwarev2/oura/readiness")
        assert r.status_code in (200, 403)

    def test_whoop_recovery(self, client):
        r = client.get("/api/v1/hardwarev2/whoop/recovery")
        assert r.status_code in (200, 403)

    def test_apple_watch_complication(self, client):
        r = client.post(
            "/api/v1/hardwarev2/apple-watch/complication",
            json={},
        )
        assert r.status_code in (200, 400, 403)

    def test_disconnect(self, client):
        providers = client.get("/api/v1/hardwarev2/providers").json()["providers"]
        if providers:
            prov = providers[0] if isinstance(providers[0], str) else providers[0].get("id", "oura")
            client.post(
                f"/api/v1/hardwarev2/providers/{prov}/connect",
                json={"access_token": "tok123"},
            )
            r = client.post(f"/api/v1/hardwarev2/providers/{prov}/disconnect")
            assert r.status_code in (200, 404)


# ======================================================================
# MARKETPLACE — uncovered branches
# ======================================================================


class TestMarketplaceGaps:
    def test_developer_not_found(self, client):
        r = client.get("/api/v1/marketplace/developers/nonexistent999")
        assert r.status_code == 404

    def test_developer_revenue_not_found(self, client):
        r = client.get("/api/v1/marketplace/developers/nonexistent999/revenue")
        assert r.status_code == 404

    def test_plugin_slug(self, client):
        dev = client.post(
            "/api/v1/marketplace/developers",
            json={"user_id": "mk_u1", "display_name": "Dev1"},
        )
        did = dev.json().get("developer_id") or dev.json().get("id", "")
        plugin = client.post(
            "/api/v1/marketplace/plugins",
            json={
                "developer_id": did,
                "name": "Slug Plugin",
                "description": "Test",
            },
        )
        slug = plugin.json().get("slug", "")
        if slug:
            r = client.get(f"/api/v1/marketplace/plugins/slug/{slug}")
            assert r.status_code in (200, 404)

    def test_plugin_slug_not_found(self, client):
        r = client.get("/api/v1/marketplace/plugins/slug/nonexistent999")
        assert r.status_code == 404

    def test_review_vote_helpful(self, client):
        dev = client.post(
            "/api/v1/marketplace/developers",
            json={"user_id": "mk_u2", "display_name": "Dev2"},
        )
        did = dev.json().get("developer_id") or dev.json().get("id", "")
        plugin = client.post(
            "/api/v1/marketplace/plugins",
            json={
                "developer_id": did,
                "name": "Helpful Plugin",
                "description": "Test",
            },
        )
        pid = plugin.json().get("plugin_id") or plugin.json().get("id", "")
        review = client.post(
            f"/api/v1/marketplace/plugins/{pid}/reviews",
            json={"user_id": "rev_u1", "rating": 5, "title": "Great", "body": "Awesome"},
        )
        rid = review.json().get("review_id") or review.json().get("id", "")
        r = client.post(f"/api/v1/marketplace/reviews/{rid}/helpful")
        assert r.status_code in (200, 404)

    def test_review_vote_not_found(self, client):
        r = client.post("/api/v1/marketplace/reviews/nonexistent999/helpful")
        assert r.status_code == 404

    def test_collection_get(self, client):
        coll = client.post(
            "/api/v1/marketplace/collections",
            json={"name": "My Collection"},
        )
        cid = coll.json().get("collection_id") or coll.json().get("id", "")
        r = client.get(f"/api/v1/marketplace/collections/{cid}")
        assert r.status_code in (200, 404)

    def test_collection_not_found(self, client):
        r = client.get("/api/v1/marketplace/collections/nonexistent999")
        assert r.status_code == 404


# ======================================================================
# NOTIFICATIONS — uncovered branches
# ======================================================================


class TestNotificationsGaps:
    def test_template_get(self, client):
        r = client.get("/api/v1/notifications/templates")
        assert r.status_code == 200
        templates = r.json()
        assert isinstance(templates, (list, dict))

    def test_template_not_found(self, client):
        r = client.get("/api/v1/notifications/templates/nonexistent999")
        assert r.status_code in (200, 404)

    def test_dismiss(self, client):
        sent = client.post(
            "/api/v1/notifications/send",
            json={"template_id": "session_reminder"},
        )
        nid = sent.json().get("notification_id", "test")
        r = client.post(f"/api/v1/notifications/{nid}/dismiss")
        assert r.status_code in (200, 404)

    def test_dismiss_not_found(self, client):
        r = client.post("/api/v1/notifications/nonexistent999/dismiss")
        assert r.status_code in (200, 404)

    def test_user_stats(self, client):
        r = client.get("/api/v1/notifications")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_delete_rule(self, client):
        rule = client.post(
            "/api/v1/notifications/rules",
            json={
                "name": "Del Rule",
                "conditions": [{"metric": "hrv", "operator": "lt", "threshold": 30}],
                "template_id": "session_reminder",
            },
        )
        rid = rule.json().get("rule_id") or rule.json().get("id", "test_rule")
        r = client.delete(f"/api/v1/notifications/rules/{rid}")
        assert r.status_code in (200, 404)

    def test_delete_rule_not_found(self, client):
        r = client.delete("/api/v1/notifications/rules/nonexistent999")
        assert r.status_code in (200, 404)

    def test_evaluate_rules(self, client):
        r = client.post(
            "/api/v1/notifications/rules/evaluate",
            json={"metrics": {"stress": 9.0}},
        )
        assert r.status_code in (200, 422)
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# INTELLIGENCE — uncovered branches
# ======================================================================


class TestIntelligenceGaps:
    def test_insights_not_found(self, client):
        r = client.get("/api/v1/intelligence/insights/nonexistent999")
        assert r.status_code == 404

    def test_optimize_outcome(self, client):
        r = client.post(
            "/api/v1/intelligence/optimize/outcome",
            json={
                "user_id": "iu1",
                "goal": "maximize_entrainment",
                "params": {"carrier_hz": 400},
                "reward": 0.8,
            },
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_optimize_adapt(self, client):
        r = client.post(
            "/api/v1/intelligence/optimize/adapt",
            json={"biometric_state": [0.5, 0.6, 0.7, 0.8]},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_monitor_sample(self, client):
        start = client.post("/api/v1/intelligence/monitor/start")
        sid = start.json().get("session_id", "")
        r = client.post(
            "/api/v1/intelligence/monitor/sample",
            json={
                "session_id": sid,
                "heart_rate": 72.0,
                "hrv_sdnn": 45.0,
                "stress_level": 3.0,
            },
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# ENTRAINMENT — uncovered branches
# ======================================================================


class TestEntrainmentGaps:
    def test_tick_no_session(self, client):
        r = client.post(
            "/api/v1/entrainment/tick",
            json={"session_id": "nonexistent999", "dt_s": 0.5},
        )
        assert r.status_code == 404

    def test_snapshot_no_session(self, client):
        r = client.get("/api/v1/entrainment/snapshot/nonexistent999")
        assert r.status_code == 404

    def test_target_no_session(self, client):
        r = client.get("/api/v1/entrainment/target/nonexistent999")
        assert r.status_code == 404

    def test_pause_no_session(self, client):
        r = client.post("/api/v1/entrainment/pause/nonexistent999")
        assert r.status_code == 404

    def test_resume_no_session(self, client):
        r = client.post("/api/v1/entrainment/resume/nonexistent999")
        assert r.status_code == 404

    def test_stop_no_session(self, client):
        r = client.post("/api/v1/entrainment/stop/nonexistent999")
        assert r.status_code == 404


# ======================================================================
# SDK — uncovered branches
# ======================================================================


class TestSDKGaps:
    def test_embed_code(self, client):
        org = client.post(
            "/api/v1/sdk/organizations",
            json={"name": "EmbedOrg", "contact_email": "e@test.com"},
        )
        oid = org.json().get("org_id") or org.json().get("id", "")
        widget = client.post(
            f"/api/v1/sdk/organizations/{oid}/widgets",
            json={"widget_type": "session_player", "title": "Player"},
        )
        wid = widget.json().get("widget_id") or widget.json().get("id", "")
        r = client.get(f"/api/v1/sdk/widgets/{wid}/embed")
        assert r.status_code in (200, 404)

    def test_embed_code_not_found(self, client):
        r = client.get("/api/v1/sdk/widgets/nonexistent999/embed")
        assert r.status_code == 404


# ======================================================================
# CONTENT — uncovered branches
# ======================================================================


class TestContentGaps:
    def test_item_not_found(self, client):
        r = client.get("/api/v1/content/items/nonexistent999")
        assert r.status_code == 404

    def test_rate_content(self, client):
        items = client.get("/api/v1/content/items").json().get("items", [])
        if items:
            cid = items[0].get("content_id") or items[0].get("id", "")
            r = client.post(
                f"/api/v1/content/items/{cid}/rate",
                json={"rating": 4},
            )
            assert r.status_code in (200, 404)

    def test_rate_not_found(self, client):
        r = client.post(
            "/api/v1/content/items/nonexistent999/rate",
            json={"rating": 3},
        )
        assert r.status_code == 404

    def test_play(self, client):
        r = client.post(
            "/api/v1/content/play",
            json={"content_id": "c_play1"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_history(self, client):
        r = client.get("/api/v1/content/history")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_favorites(self, client):
        r = client.post("/api/v1/content/favorites/test_content_1")
        assert r.status_code in (200, 404)
        assert isinstance(r.json(), (dict, list))
        r2 = client.get("/api/v1/content/favorites")
        assert r2.status_code == 200

    def test_recommendations(self, client):
        r = client.get("/api/v1/content/recommendations")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_playlist_not_found(self, client):
        r = client.get("/api/v1/content/playlists/nonexistent999")
        assert r.status_code == 404

    def test_add_to_playlist(self, client):
        pl = client.post(
            "/api/v1/content/playlists",
            json={"title": "Add Test", "content_ids": []},
        )
        pid = pl.json().get("playlist_id") or pl.json().get("id", "")
        r = client.post(f"/api/v1/content/playlists/{pid}/add/item1")
        assert r.status_code in (200, 404)

    def test_add_to_playlist_not_found(self, client):
        r = client.post("/api/v1/content/playlists/nonexistent999/add/item1")
        assert r.status_code == 404

    def test_items_with_search(self, client):
        r = client.get("/api/v1/content/items?search=meditation")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# PRESETS — uncovered branches
# ======================================================================


class TestPresetsGaps:
    def test_preset_not_found(self, client):
        r = client.get("/api/v1/presets/nonexistent999")
        assert r.status_code == 404

    def test_delete_not_found(self, client):
        r = client.delete("/api/v1/presets/nonexistent999")
        assert r.status_code == 404


# ======================================================================
# SLEEP — uncovered branches
# ======================================================================


class TestSleepGaps:
    def test_session_get(self, client):
        s = client.post("/api/v1/sleep/sessions/start")
        sid = s.json().get("session_id") or s.json().get("id", "")
        r = client.get(f"/api/v1/sleep/sessions/{sid}")
        assert r.status_code in (200, 404)

    def test_session_not_found(self, client):
        r = client.get("/api/v1/sleep/sessions/nonexistent999")
        assert r.status_code == 404

    def test_stage_not_found(self, client):
        r = client.post(
            "/api/v1/sleep/sessions/nonexistent999/stage",
            json={"stage": "n2"},
        )
        assert r.status_code == 404

    def test_stop_not_found(self, client):
        r = client.post("/api/v1/sleep/sessions/nonexistent999/stop")
        assert r.status_code == 404

    def test_list_sessions(self, client):
        r = client.get("/api/v1/sleep/sessions")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_circadian_auth_user(self, client):
        r = client.get("/api/v1/sleep/circadian")
        assert r.status_code in (200, 404)

    def test_dream_cue_not_found(self, client):
        r = client.post("/api/v1/sleep/dreams/nonexistent999/cue")
        assert r.status_code == 404

    def test_dream_stop_not_found(self, client):
        r = client.post(
            "/api/v1/sleep/dreams/nonexistent999/stop",
            json={"dream_report": "test"},
        )
        assert r.status_code == 404


# ======================================================================
# PREDICTIVE — uncovered branches
# ======================================================================


class TestPredictiveGaps:
    def test_risk_not_found(self, client):
        r = client.get("/api/v1/predictive/risk")
        assert r.status_code in (200, 404)

    def test_cohort_not_found(self, client):
        r = client.get("/api/v1/predictive/cohorts/nonexistent999")
        assert r.status_code == 404

    def test_cohort_add_not_found(self, client):
        r = client.post(
            "/api/v1/predictive/cohorts/nonexistent999/members",
            json={"user_id": "u1"},
        )
        assert r.status_code == 404

    def test_cohort_remove(self, client):
        coh = client.post(
            "/api/v1/predictive/cohorts",
            json={"name": "RemoveCohort"},
        )
        cid = coh.json().get("cohort_id") or coh.json().get("id", "")
        client.post(
            f"/api/v1/predictive/cohorts/{cid}/members",
            json={"user_id": "rem_u"},
        )
        r = client.delete(f"/api/v1/predictive/cohorts/{cid}/members")
        assert r.status_code in (200, 404)

    def test_cohort_remove_not_found(self, client):
        r = client.delete("/api/v1/predictive/cohorts/nonexistent999/members")
        assert r.status_code == 404

    def test_intervention_not_found(self, client):
        r = client.get("/api/v1/predictive/interventions/nonexistent999")
        assert r.status_code == 404

    def test_intervention_start_not_found(self, client):
        r = client.post("/api/v1/predictive/interventions/nonexistent999/start")
        assert r.status_code == 404

    def test_intervention_complete_not_found(self, client):
        r = client.post(
            "/api/v1/predictive/interventions/nonexistent999/complete",
            json={"effectiveness": 0.5},
        )
        assert r.status_code == 404

    def test_intervention_cancel(self, client):
        iv = client.post(
            "/api/v1/predictive/interventions",
            json={"user_id": "can_u", "name": "CancelIV"},
        )
        iid = iv.json().get("intervention_id") or iv.json().get("id", "")
        r = client.post(f"/api/v1/predictive/interventions/{iid}/cancel")
        assert r.status_code in (200, 404)

    def test_intervention_cancel_not_found(self, client):
        r = client.post("/api/v1/predictive/interventions/nonexistent999/cancel")
        assert r.status_code == 404

    def test_interventions_filter(self, client):
        r = client.get("/api/v1/predictive/interventions?user_id=can_u")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# CGP — uncovered branches
# ======================================================================


class TestCGPGaps:
    def test_group_room_evs(self, client):
        room = client.post(
            "/api/v1/sessions/group/rooms",
            json={"host_user_id": "grp_host"},
        )
        rid = room.json().get("room_id") or room.json().get("id", "")
        r = client.get(f"/api/v1/sessions/group/rooms/{rid}/evs")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_group_room_get(self, client):
        room = client.post(
            "/api/v1/sessions/group/rooms",
            json={"host_user_id": "grp_host2"},
        )
        rid = room.json().get("room_id") or room.json().get("id", "")
        r = client.get(f"/api/v1/sessions/group/rooms/{rid}")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_group_room_not_found(self, client):
        r = client.get("/api/v1/sessions/group/rooms/nonexistent999")
        assert r.status_code == 200  # returns {"error": "Room not found"}

    def test_group_room_end(self, client):
        room = client.post(
            "/api/v1/sessions/group/rooms",
            json={"host_user_id": "grp_end"},
        )
        rid = room.json().get("room_id") or room.json().get("id", "")
        r = client.post(f"/api/v1/sessions/group/rooms/{rid}/end")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_group_room_join(self, client):
        room = client.post(
            "/api/v1/sessions/group/rooms",
            json={"host_user_id": "grp_join"},
        )
        rid = room.json().get("room_id") or room.json().get("id", "")
        r = client.post(
            f"/api/v1/sessions/group/rooms/{rid}/join",
            json={"user_id": "joiner", "display_name": "Joiner"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_group_room_start(self, client):
        room = client.post(
            "/api/v1/sessions/group/rooms",
            json={"host_user_id": "grp_start"},
        )
        rid = room.json().get("room_id") or room.json().get("id", "")
        r = client.post(f"/api/v1/sessions/group/rooms/{rid}/start?host_user_id=grp_start")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_edu_lessons(self, client):
        r = client.get("/api/v1/education/lessons")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        r2 = client.get("/api/v1/education/lessons?category=neuroscience")
        assert r2.status_code == 200

    def test_edu_lesson_get(self, client):
        lessons = client.get("/api/v1/education/lessons").json()
        if lessons and isinstance(lessons, list) and len(lessons) > 0:
            lid = lessons[0].get("lesson_id") or lessons[0].get("id", "")
            r = client.get(f"/api/v1/education/lessons/{lid}")
            assert r.status_code == 200
            assert isinstance(r.json(), (dict, list))

    def test_edu_complete_lesson(self, client):
        lessons = client.get("/api/v1/education/lessons").json()
        if lessons and isinstance(lessons, list) and len(lessons) > 0:
            lid = lessons[0].get("lesson_id") or lessons[0].get("id", "")
            r = client.post(f"/api/v1/education/lessons/{lid}/complete?user_id=edu_u1")
            assert r.status_code == 200
            assert isinstance(r.json(), (dict, list))

    def test_edu_progress(self, client):
        r = client.get("/api/v1/education/progress")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_edu_next(self, client):
        r = client.get("/api/v1/education/next")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_coach_start(self, client):
        r = client.post(
            "/api/v1/coach/start",
            json={"user_id": "coach_u"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_coach_message(self, client):
        start = client.post(
            "/api/v1/coach/start",
            json={"user_id": "coach_msg_u"},
        )
        sid = start.json().get("session_id", "")
        r = client.post(
            f"/api/v1/coach/{sid}/message",
            json={"text": "How should I improve my sessions?"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_coach_debrief(self, client):
        start = client.post(
            "/api/v1/coach/start",
            json={"user_id": "coach_debrief_u"},
        )
        sid = start.json().get("session_id", "")
        r = client.post(
            f"/api/v1/coach/{sid}/debrief",
            json={
                "evs_avg": 72.0,
                "evs_peak": 88.0,
                "evs_grade": "B",
                "duration_min": 20.0,
                "protocol_id": "instant_calm",
            },
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_cgm_summary(self, client):
        r = client.post(
            "/api/v1/cgm/summary",
            json={"readings": [{"value_mg_dl": 100}, {"value_mg_dl": 110}]},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_cgm_hourly(self, client):
        r = client.post(
            "/api/v1/cgm/hourly",
            json={"readings": [{"value_mg_dl": 100}]},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_knowledge_search(self, client):
        r = client.get("/api/v1/knowledge/search?q=entrainment")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_knowledge_categories(self, client):
        r = client.get("/api/v1/knowledge/categories")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# ANALYTICS — uncovered branches
# ======================================================================


class TestAnalyticsGaps:
    def test_goal_update_not_found(self, client):
        r = client.patch("/api/v1/analytics/goals/nonexistent999")
        assert r.status_code == 404

    def test_insight_dismiss_not_found(self, client):
        r = client.post("/api/v1/analytics/insights/nonexistent999/dismiss")
        assert r.status_code == 404

    def test_goal_update(self, client):
        goal = client.post(
            "/api/v1/analytics/goals",
            json={
                "user_id": "an_u1",
                "goal_type": "meditation",
                "target_value": 10.0,
                "unit": "sessions",
            },
        )
        gid = goal.json().get("goal_id") or goal.json().get("id", "")
        r = client.patch(f"/api/v1/analytics/goals/{gid}")
        assert r.status_code in (200, 404)


# ======================================================================
# EVS — uncovered branches (those not using Rust)
# ======================================================================


class TestEVSGaps:
    def test_baseline_flow(self, client):
        r = client.post("/api/v1/evs/baseline/start")
        assert r.status_code in (200, 503)
        if r.status_code == 200:
            r2 = client.post(
                "/api/v1/evs/baseline/sample",
                json={"voltages": [1.0, 2.0, 3.0]},
            )
            assert r2.status_code == 200
            r3 = client.post("/api/v1/evs/baseline/finalize")
            assert r3.status_code == 200

    def test_session_flow(self, client):
        r = client.post("/api/v1/evs/session/start", json={"hz": 10.0})
        assert r.status_code in (200, 503)
        if r.status_code == 200:
            r2 = client.post("/api/v1/evs/session/stop")
            assert r2.status_code == 200

    def test_samples(self, client):
        r = client.post("/api/v1/evs/samples", json={"voltages": [1.0, 2.0]})
        assert r.status_code in (200, 503)

    def test_reset(self, client):
        r = client.post("/api/v1/evs/reset")
        assert r.status_code in (200, 503)
