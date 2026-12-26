# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research Compat Routes Tests
"""Integration tests for 25 /api/v3/research/* compat routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.researchcompat as rc_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    rc_module._studies.clear()
    rc_module._researchers.clear()
    rc_module._institutions.clear()
    rc_module._participants.clear()
    rc_module._data_points.clear()
    rc_module._publications.clear()
    rc_module._irbs.clear()
    rc_module._study_owner.clear()
    rc_module._researcher_owner.clear()
    rc_module._institution_owner.clear()


class TestStatus:
    def test_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/research/status")
        assert r.json()["service"] == "research-platform"


class TestStudies:
    def _create(self, client: TestClient, pi: str = "Dr Smith", inst: str = "Oxford") -> str:
        r = client.post(
            "/api/v3/research/studies",
            json={
                "title": "Alpha Study",
                "principal_investigator": pi,
                "lead_institution": inst,
                "protocol_type": "rct_parallel",
            },
        )
        sid: str = r.json()["study_id"]
        return sid

    def test_create_study(self, client: TestClient) -> None:
        sid = self._create(client)
        assert sid.startswith("std_")

    def test_create_invalid_protocol(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/research/studies",
            json={
                "title": "X",
                "principal_investigator": "A",
                "lead_institution": "B",
                "protocol_type": "BOGUS",
            },
        )
        assert r.status_code == 400

    def test_list_studies_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/research/studies")
        assert r.json()["count"] == 0

    def test_list_studies_filters(self, client: TestClient) -> None:
        self._create(client, pi="Dr A", inst="InstA")
        self._create(client, pi="Dr B", inst="InstB")
        r = client.get("/api/v3/research/studies?pi=Dr A")
        assert r.json()["count"] == 1
        r2 = client.get("/api/v3/research/studies?institution=InstB")
        assert r2.json()["count"] == 1
        r3 = client.get("/api/v3/research/studies?status=planning")
        assert r3.json()["count"] == 2

    def test_list_studies_invalid_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/research/studies?status=BOGUS")
        assert r.status_code == 400

    def test_get_study(self, client: TestClient) -> None:
        sid = self._create(client)
        r = client.get(f"/api/v3/research/studies/{sid}")
        assert r.json()["id"] == sid

    def test_get_study_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/research/studies/nonexistent")
        assert r.status_code == 404

    def test_update_status(self, client: TestClient) -> None:
        sid = self._create(client)
        r = client.patch(
            f"/api/v3/research/studies/{sid}/status",
            json={"status": "enrolling"},
        )
        assert r.json()["new_status"] == "enrolling"

    def test_update_status_unknown_study(self, client: TestClient) -> None:
        r = client.patch(
            "/api/v3/research/studies/nonexistent/status",
            json={"status": "enrolling"},
        )
        assert r.status_code == 404

    def test_statistics(self, client: TestClient) -> None:
        sid = self._create(client)
        r = client.get(f"/api/v3/research/studies/{sid}/statistics")
        assert r.json()["participant_count"] == 0

    def test_statistics_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/research/studies/nonexistent/statistics")
        assert r.status_code == 404


class TestCollaboratorsAndShare:
    def _create_study(self, client: TestClient) -> str:
        r = client.post(
            "/api/v3/research/studies",
            json={
                "title": "X",
                "principal_investigator": "A",
                "lead_institution": "B",
                "protocol_type": "rct_parallel",
            },
        )
        return str(r.json()["study_id"])

    def _create_researcher(self, client: TestClient) -> str:
        r = client.post(
            "/api/v3/research/researchers",
            json={
                "name": "Dr R",
                "email": "r@example.org",
                "institution": "Oxford",
                "specializations": ["eeg", "hrv"],
            },
        )
        return str(r.json()["researcher_id"])

    def test_add_collaborator(self, client: TestClient) -> None:
        sid = self._create_study(client)
        r = client.post(f"/api/v3/research/studies/{sid}/collaborators?researcher_id=X")
        assert r.json()["status"] == "added"

    def test_add_collaborator_idempotent(self, client: TestClient) -> None:
        sid = self._create_study(client)
        client.post(f"/api/v3/research/studies/{sid}/collaborators?researcher_id=X")
        r = client.post(f"/api/v3/research/studies/{sid}/collaborators?researcher_id=X")
        assert r.status_code == 200

    def test_add_collaborator_unknown_study(self, client: TestClient) -> None:
        r = client.post("/api/v3/research/studies/nonexistent/collaborators?researcher_id=X")
        assert r.status_code == 404

    def test_share_study(self, client: TestClient) -> None:
        sid = self._create_study(client)
        rid = self._create_researcher(client)
        r = client.post(
            f"/api/v3/research/studies/{sid}/share",
            json={"researcher_id": rid, "access_level": "collaborators"},
        )
        assert r.json()["status"] == "shared"

    def test_share_unknown_study(self, client: TestClient) -> None:
        rid = self._create_researcher(client)
        r = client.post(
            "/api/v3/research/studies/nonexistent/share",
            json={"researcher_id": rid, "access_level": "public"},
        )
        assert r.status_code == 404

    def test_share_invalid_level(self, client: TestClient) -> None:
        sid = self._create_study(client)
        r = client.post(
            f"/api/v3/research/studies/{sid}/share",
            json={"researcher_id": "X", "access_level": "BOGUS"},
        )
        assert r.status_code == 400

    def test_share_owned_study_unknown_researcher(self, client: TestClient) -> None:
        # The caller owns the study but names a researcher that does not exist.
        sid = self._create_study(client)
        r = client.post(
            f"/api/v3/research/studies/{sid}/share",
            json={"researcher_id": "res_absent", "access_level": "collaborators"},
        )
        assert r.status_code == 404


class TestResearchers:
    def test_register(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/research/researchers",
            json={"name": "A", "email": "a@b", "institution": "I"},
        )
        assert r.status_code == 200

    def test_get_researcher(self, client: TestClient) -> None:
        create = client.post(
            "/api/v3/research/researchers",
            json={"name": "A", "email": "a@b", "institution": "I"},
        )
        rid = create.json()["researcher_id"]
        r = client.get(f"/api/v3/research/researchers/{rid}")
        assert r.json()["id"] == rid

    def test_get_researcher_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/research/researchers/nonexistent")
        assert r.status_code == 404

    def test_dashboard(self, client: TestClient) -> None:
        create = client.post(
            "/api/v3/research/researchers",
            json={"name": "Dr Smith", "email": "a@b", "institution": "I"},
        )
        rid = create.json()["researcher_id"]
        # Create a study with this researcher as PI
        client.post(
            "/api/v3/research/studies",
            json={
                "title": "X",
                "principal_investigator": "Dr Smith",
                "lead_institution": "I",
                "protocol_type": "rct_parallel",
            },
        )
        r = client.get(f"/api/v3/research/researchers/{rid}/dashboard")
        assert r.json()["pi_study_count"] == 1

    def test_dashboard_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/research/researchers/nonexistent/dashboard")
        assert r.status_code == 404

    def test_search(self, client: TestClient) -> None:
        client.post(
            "/api/v3/research/researchers",
            json={
                "name": "A",
                "email": "a@b",
                "institution": "I",
                "specializations": ["eeg"],
            },
        )
        r = client.get("/api/v3/research/researchers/search?specialization=eeg")
        assert r.json()["count"] == 1

    def test_search_no_match(self, client: TestClient) -> None:
        r = client.get("/api/v3/research/researchers/search?specialization=quantum")
        assert r.json()["count"] == 0


class TestInstitutions:
    def test_register(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/research/institutions",
            json={
                "name": "Oxford",
                "country": "UK",
                "irb_name": "Oxford IRB",
            },
        )
        assert r.json()["status"] == "registered"


class TestIRB:
    def _create_study(self, client: TestClient) -> str:
        r = client.post(
            "/api/v3/research/studies",
            json={
                "title": "X",
                "principal_investigator": "A",
                "lead_institution": "B",
                "protocol_type": "rct_parallel",
            },
        )
        return str(r.json()["study_id"])

    def test_submit_irb(self, client: TestClient) -> None:
        sid = self._create_study(client)
        r = client.post(
            f"/api/v3/research/studies/{sid}/irb",
            json={"institution": "Oxford IRB", "irb_number": "IRB001"},
        )
        assert r.json()["status"] == "submitted"

    def test_submit_unknown_study(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/research/studies/nonexistent/irb",
            json={"institution": "X", "irb_number": "Y"},
        )
        assert r.status_code == 404

    def test_update_irb(self, client: TestClient) -> None:
        sid = self._create_study(client)
        client.post(
            f"/api/v3/research/studies/{sid}/irb",
            json={"institution": "Oxford IRB", "irb_number": "IRB001"},
        )
        r = client.patch(
            f"/api/v3/research/studies/{sid}/irb",
            json={"irb_number": "IRB001", "status": "approved"},
        )
        assert r.json()["irb_status"] == "approved"

    def test_update_irb_unknown(self, client: TestClient) -> None:
        r = client.patch(
            "/api/v3/research/studies/nonexistent/irb",
            json={"irb_number": "X", "status": "approved"},
        )
        assert r.status_code == 404

    def test_update_irb_owned_study_unknown_number(self, client: TestClient) -> None:
        # The caller owns the study but names an IRB number never submitted.
        sid = self._create_study(client)
        r = client.patch(
            f"/api/v3/research/studies/{sid}/irb",
            json={"irb_number": "IRB_absent", "status": "approved"},
        )
        assert r.status_code == 404

    def test_update_irb_invalid_status(self, client: TestClient) -> None:
        sid = self._create_study(client)
        client.post(
            f"/api/v3/research/studies/{sid}/irb",
            json={"institution": "X", "irb_number": "Y"},
        )
        r = client.patch(
            f"/api/v3/research/studies/{sid}/irb",
            json={"irb_number": "Y", "status": "BOGUS"},
        )
        assert r.status_code == 400


class TestParticipants:
    def _create_study(self, client: TestClient) -> str:
        r = client.post(
            "/api/v3/research/studies",
            json={
                "title": "X",
                "principal_investigator": "A",
                "lead_institution": "B",
                "protocol_type": "rct_parallel",
            },
        )
        return str(r.json()["study_id"])

    def test_enroll(self, client: TestClient) -> None:
        sid = self._create_study(client)
        r = client.post(
            f"/api/v3/research/studies/{sid}/participants",
            json={"demographics": {"age": 30}},
        )
        assert r.json()["status"] == "enrolled"

    def test_enroll_unknown_study(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/research/studies/nonexistent/participants",
            json={"demographics": {}},
        )
        assert r.status_code == 404

    def test_list_participants(self, client: TestClient) -> None:
        sid = self._create_study(client)
        for _ in range(3):
            client.post(
                f"/api/v3/research/studies/{sid}/participants",
                json={"demographics": {}},
            )
        r = client.get(f"/api/v3/research/studies/{sid}/participants")
        assert r.json()["count"] == 3

    def test_list_participants_filter(self, client: TestClient) -> None:
        sid = self._create_study(client)
        client.post(
            f"/api/v3/research/studies/{sid}/participants",
            json={"demographics": {}},
        )
        r = client.get(f"/api/v3/research/studies/{sid}/participants?status=enrolled")
        assert r.json()["count"] == 1

    def test_list_participants_invalid_filter(self, client: TestClient) -> None:
        sid = self._create_study(client)
        r = client.get(f"/api/v3/research/studies/{sid}/participants?status=BOGUS")
        assert r.status_code == 400

    def test_update_participant_status(self, client: TestClient) -> None:
        sid = self._create_study(client)
        create = client.post(
            f"/api/v3/research/studies/{sid}/participants",
            json={"demographics": {}},
        )
        pid = create.json()["participant_id"]
        r = client.patch(
            f"/api/v3/research/participants/{pid}/status",
            json={"status": "active"},
        )
        assert r.json()["participant_status"] == "active"

    def test_update_participant_unknown(self, client: TestClient) -> None:
        r = client.patch(
            "/api/v3/research/participants/nonexistent/status",
            json={"status": "active"},
        )
        assert r.status_code == 404

    def test_record_session(self, client: TestClient) -> None:
        sid = self._create_study(client)
        create = client.post(
            f"/api/v3/research/studies/{sid}/participants",
            json={"demographics": {}},
        )
        pid = create.json()["participant_id"]
        r = client.post(f"/api/v3/research/participants/{pid}/session")
        assert r.json()["sessions_completed"] == 1

    def test_record_session_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/research/participants/nonexistent/session")
        assert r.status_code == 404

    def test_adverse_event(self, client: TestClient) -> None:
        sid = self._create_study(client)
        create = client.post(
            f"/api/v3/research/studies/{sid}/participants",
            json={"demographics": {}},
        )
        pid = create.json()["participant_id"]
        r = client.post(
            f"/api/v3/research/participants/{pid}/adverse-event",
            json={"event_type": "headache", "description": "mild", "severity": "mild"},
        )
        assert r.json()["status"] == "reported"

    def test_adverse_event_severity_outside_the_vocabulary_is_refused(
        self, client: TestClient
    ) -> None:
        """An unknown or omitted severity answers 422 with the labels."""
        sid = self._create_study(client)
        create = client.post(
            f"/api/v3/research/studies/{sid}/participants", json={"demographics": {}}
        )
        url = f"/api/v3/research/participants/{create.json()['participant_id']}/adverse-event"
        unknown = client.post(url, json={"event_type": "x", "description": "y", "severity": "4"})
        assert unknown.status_code == 422
        assert all(
            label in unknown.text
            for label in ("mild", "moderate", "severe", "urgent_help_suggested")
        )
        assert client.post(url, json={"event_type": "x", "description": "y"}).status_code == 422
        urgent = client.post(
            url,
            json={"event_type": "x", "description": "y", "severity": "urgent_help_suggested"},
        )
        assert urgent.json() == {"status": "reported", "severity": "urgent_help_suggested"}

    def test_adverse_event_unknown(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/research/participants/nonexistent/adverse-event",
            json={"event_type": "x", "description": "y", "severity": "mild"},
        )
        assert r.status_code == 404


class TestDataPoints:
    def _create_participant(self, client: TestClient) -> str:
        sc = client.post(
            "/api/v3/research/studies",
            json={
                "title": "X",
                "principal_investigator": "A",
                "lead_institution": "B",
                "protocol_type": "rct_parallel",
            },
        )
        sid = sc.json()["study_id"]
        pc = client.post(
            f"/api/v3/research/studies/{sid}/participants",
            json={"demographics": {}},
        )
        return str(pc.json()["participant_id"])

    def test_record_data_point(self, client: TestClient) -> None:
        pid = self._create_participant(client)
        r = client.post(
            f"/api/v3/research/participants/{pid}/data",
            json={
                "session_id": "s1",
                "data_type": "hrv",
                "values": {"rmssd": 45.0},
            },
        )
        assert r.json()["status"] == "recorded"

    def test_record_unknown_participant(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/research/participants/nonexistent/data",
            json={"session_id": "s", "data_type": "x", "values": {}},
        )
        assert r.status_code == 404

    def test_get_data(self, client: TestClient) -> None:
        pid = self._create_participant(client)
        client.post(
            f"/api/v3/research/participants/{pid}/data",
            json={"session_id": "s1", "data_type": "hrv", "values": {"v": 1.0}},
        )
        r = client.get(f"/api/v3/research/participants/{pid}/data")
        assert r.json()["count"] == 1

    def test_get_data_filter(self, client: TestClient) -> None:
        pid = self._create_participant(client)
        client.post(
            f"/api/v3/research/participants/{pid}/data",
            json={"session_id": "s", "data_type": "hrv", "values": {"v": 1.0}},
        )
        client.post(
            f"/api/v3/research/participants/{pid}/data",
            json={"session_id": "s", "data_type": "eeg", "values": {"v": 1.0}},
        )
        r = client.get(f"/api/v3/research/participants/{pid}/data?data_type=hrv")
        assert r.json()["count"] == 1

    def test_export_study(self, client: TestClient) -> None:
        sc = client.post(
            "/api/v3/research/studies",
            json={
                "title": "X",
                "principal_investigator": "A",
                "lead_institution": "B",
                "protocol_type": "rct_parallel",
            },
        )
        sid = sc.json()["study_id"]
        r = client.get(f"/api/v3/research/studies/{sid}/export")
        assert r.status_code == 200

    def test_export_unknown_study(self, client: TestClient) -> None:
        r = client.get("/api/v3/research/studies/nonexistent/export")
        assert r.status_code == 404

    def test_export_invalid_format_defaults(self, client: TestClient) -> None:
        sc = client.post(
            "/api/v3/research/studies",
            json={
                "title": "X",
                "principal_investigator": "A",
                "lead_institution": "B",
                "protocol_type": "rct_parallel",
            },
        )
        sid = sc.json()["study_id"]
        r = client.get(f"/api/v3/research/studies/{sid}/export?format=BOGUS")
        assert r.json()["format"] == "csv"


class TestPublications:
    def _create_study(self, client: TestClient) -> str:
        r = client.post(
            "/api/v3/research/studies",
            json={
                "title": "X",
                "principal_investigator": "A",
                "lead_institution": "B",
                "protocol_type": "rct_parallel",
            },
        )
        return str(r.json()["study_id"])

    def test_create_publication(self, client: TestClient) -> None:
        sid = self._create_study(client)
        r = client.post(
            f"/api/v3/research/studies/{sid}/publications",
            json={
                "title": "Alpha Effects",
                "authors": ["Dr Smith", "Dr Jones"],
                "abstract": "We show...",
                "keywords": ["alpha", "eeg"],
            },
        )
        assert r.json()["status"] == "created"

    def test_create_publication_unknown_study(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/research/studies/nonexistent/publications",
            json={"title": "X", "authors": ["A"]},
        )
        assert r.status_code == 404

    def test_update_publication(self, client: TestClient) -> None:
        sid = self._create_study(client)
        create = client.post(
            f"/api/v3/research/studies/{sid}/publications",
            json={"title": "X", "authors": ["A"]},
        )
        pid = create.json()["publication_id"]
        r = client.patch(
            f"/api/v3/research/publications/{pid}",
            json={"status": "submitted"},
        )
        assert r.json()["new_status"] == "submitted"

    def test_update_publication_unknown(self, client: TestClient) -> None:
        r = client.patch(
            "/api/v3/research/publications/nonexistent",
            json={"status": "submitted"},
        )
        assert r.status_code == 404
