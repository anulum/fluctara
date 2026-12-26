# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research Compat Ownership Authorisation Tests
"""Two-real-token authorisation tests for the /api/v3/research/* routes.

The CCW standalone origin ran single-tenant; lifted behind bearer auth the
routes carried no owner concept at all, so any authenticated caller could
enumerate every study, read another account's confidential study design,
participant roster and biometric data points, tamper with study / participant
status, inject fabricated data points, and disconnect / mutate resources they
never created. These tests drive an owner (``owner_alice``) and a separate
attacker (``intruder_bob``) with two distinct bearer tokens and assert that
every cross-tenant read, enumeration and mutation is refused indistinguishably
from a missing resource, while the owner's own access is unaffected.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.researchcompat as rc_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")


def _as(user_id: str) -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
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


@pytest.fixture
def owner() -> TestClient:
    return _as("owner_alice")


@pytest.fixture
def attacker() -> TestClient:
    return _as("intruder_bob")


def _create_study(client: TestClient, hypothesis: str = "H") -> str:
    return str(
        client.post(
            "/api/v3/research/studies",
            json={
                "title": "Confidential Trial",
                "principal_investigator": "Dr Owner",
                "lead_institution": "Owner Clinic",
                "protocol_type": "rct_parallel",
                "hypothesis": hypothesis,
            },
        ).json()["study_id"]
    )


def _enrol(client: TestClient, study_id: str) -> str:
    return str(
        client.post(
            f"/api/v3/research/studies/{study_id}/participants",
            json={"demographics": {"age": 41}},
        ).json()["participant_id"]
    )


# -----------------------------------------------------------------------------
# Studies are confined to the account that created them
# -----------------------------------------------------------------------------


class TestStudyOwnership:
    def test_attacker_cannot_enumerate_foreign_studies(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        _create_study(owner)
        assert attacker.get("/api/v3/research/studies").json()["count"] == 0
        assert owner.get("/api/v3/research/studies").json()["count"] == 1

    def test_attacker_cannot_read_foreign_study_design(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid = _create_study(owner, hypothesis="SECRET-HYPOTHESIS")
        r = attacker.get(f"/api/v3/research/studies/{sid}")
        assert r.status_code == 404
        assert "SECRET-HYPOTHESIS" not in r.text

    def test_foreign_study_indistinguishable_from_missing(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid = _create_study(owner)
        foreign = attacker.get(f"/api/v3/research/studies/{sid}")
        missing = attacker.get("/api/v3/research/studies/std_absent")
        assert foreign.status_code == missing.status_code == 404

    def test_attacker_cannot_tamper_foreign_study_status(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid = _create_study(owner)
        assert (
            attacker.patch(
                f"/api/v3/research/studies/{sid}/status", json={"status": "closed"}
            ).status_code
            == 404
        )
        assert owner.get(f"/api/v3/research/studies/{sid}").json()["status"] == "planning"

    def test_attacker_cannot_read_foreign_statistics_or_export(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid = _create_study(owner)
        assert attacker.get(f"/api/v3/research/studies/{sid}/statistics").status_code == 404
        assert attacker.get(f"/api/v3/research/studies/{sid}/export").status_code == 404

    def test_attacker_cannot_add_collaborator_or_share_foreign_study(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid = _create_study(owner)
        assert (
            attacker.post(
                f"/api/v3/research/studies/{sid}/collaborators?researcher_id=x"
            ).status_code
            == 404
        )
        assert (
            attacker.post(
                f"/api/v3/research/studies/{sid}/share",
                json={"researcher_id": "x", "access_level": "public"},
            ).status_code
            == 404
        )
        # Sharing the attacker's own study with another account's researcher ID
        # must also return an indistinguishable 404 (no cross-tenant existence oracle).
        owner_rid = str(
            owner.post(
                "/api/v3/research/researchers",
                json={
                    "name": "Dr Confidential",
                    "email": "confidential@clinic.example",
                    "institution": "Owner Clinic",
                },
            ).json()["researcher_id"]
        )
        attacker_sid = _create_study(attacker)
        foreign_res = attacker.post(
            f"/api/v3/research/studies/{attacker_sid}/share",
            json={"researcher_id": owner_rid, "access_level": "collaborators"},
        )
        missing_res = attacker.post(
            f"/api/v3/research/studies/{attacker_sid}/share",
            json={"researcher_id": "res_absent", "access_level": "collaborators"},
        )
        assert foreign_res.status_code == missing_res.status_code == 404
        assert foreign_res.json() == missing_res.json()
        assert (
            attacker.get(f"/api/v3/research/studies/{attacker_sid}").json()["data_access_level"]
            == "private"
        )

    def test_attacker_cannot_touch_foreign_irb_or_publications(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid = _create_study(owner)
        owner.post(
            f"/api/v3/research/studies/{sid}/irb",
            json={"institution": "IRB", "irb_number": "IRB001"},
        )
        assert (
            attacker.post(
                f"/api/v3/research/studies/{sid}/irb",
                json={"institution": "Evil", "irb_number": "IRB666"},
            ).status_code
            == 404
        )
        assert (
            attacker.patch(
                f"/api/v3/research/studies/{sid}/irb",
                json={"irb_number": "IRB001", "status": "approved"},
            ).status_code
            == 404
        )
        assert (
            attacker.post(
                f"/api/v3/research/studies/{sid}/publications",
                json={"title": "Stolen", "authors": ["bob"]},
            ).status_code
            == 404
        )

    def test_owner_full_study_lifecycle_unaffected(self, owner: TestClient) -> None:
        sid = _create_study(owner)
        assert owner.get(f"/api/v3/research/studies/{sid}").json()["id"] == sid
        assert (
            owner.patch(
                f"/api/v3/research/studies/{sid}/status", json={"status": "enrolling"}
            ).json()["new_status"]
            == "enrolling"
        )
        assert owner.get(f"/api/v3/research/studies/{sid}/statistics").status_code == 200
        assert owner.get(f"/api/v3/research/studies/{sid}/export").status_code == 200


# -----------------------------------------------------------------------------
# Participants and their biometric data points inherit the study's owner
# -----------------------------------------------------------------------------


class TestParticipantDataOwnership:
    def test_attacker_cannot_enroll_into_foreign_study(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid = _create_study(owner)
        assert (
            attacker.post(
                f"/api/v3/research/studies/{sid}/participants",
                json={"demographics": {}},
            ).status_code
            == 404
        )

    def test_attacker_cannot_enumerate_foreign_participants(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid = _create_study(owner)
        _enrol(owner, sid)
        assert attacker.get(f"/api/v3/research/studies/{sid}/participants").status_code == 404

    def test_attacker_cannot_read_foreign_biometric_data(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid = _create_study(owner)
        pid = _enrol(owner, sid)
        owner.post(
            f"/api/v3/research/participants/{pid}/data",
            json={"session_id": "s1", "data_type": "hrv", "values": {"rmssd": 44.2}},
        )
        r = attacker.get(f"/api/v3/research/participants/{pid}/data")
        assert r.status_code == 404
        assert "rmssd" not in r.text

    def test_attacker_cannot_mutate_foreign_participant(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid = _create_study(owner)
        pid = _enrol(owner, sid)
        assert (
            attacker.patch(
                f"/api/v3/research/participants/{pid}/status",
                json={"status": "withdrawn"},
            ).status_code
            == 404
        )
        assert attacker.post(f"/api/v3/research/participants/{pid}/session").status_code == 404
        assert (
            attacker.post(
                f"/api/v3/research/participants/{pid}/adverse-event",
                json={"event_type": "x", "description": "y", "severity": "mild"},
            ).status_code
            == 404
        )
        # The owner's participant is untouched (still enrolled, no sessions).
        listing = owner.get(f"/api/v3/research/studies/{sid}/participants").json()["participants"]
        assert listing[0]["status"] == "enrolled"
        assert listing[0]["sessions_completed"] == 0

    def test_attacker_cannot_inject_data_into_foreign_participant(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid = _create_study(owner)
        pid = _enrol(owner, sid)
        assert (
            attacker.post(
                f"/api/v3/research/participants/{pid}/data",
                json={"session_id": "evil", "data_type": "hrv", "values": {"rmssd": 999.0}},
            ).status_code
            == 404
        )
        assert owner.get(f"/api/v3/research/participants/{pid}/data").json()["count"] == 0

    def test_foreign_participant_indistinguishable_from_missing(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid = _create_study(owner)
        pid = _enrol(owner, sid)
        foreign = attacker.get(f"/api/v3/research/participants/{pid}/data")
        missing = attacker.get("/api/v3/research/participants/p_absent/data")
        assert foreign.status_code == missing.status_code == 404


# -----------------------------------------------------------------------------
# Researchers and publications are confined to their owner
# -----------------------------------------------------------------------------


class TestResearcherAndPublicationOwnership:
    def _register_researcher(self, client: TestClient) -> str:
        return str(
            client.post(
                "/api/v3/research/researchers",
                json={
                    "name": "Dr Owner",
                    "email": "owner@clinic.example",
                    "institution": "Owner Clinic",
                    "specializations": ["eeg"],
                },
            ).json()["researcher_id"]
        )

    def test_attacker_cannot_read_foreign_researcher_pii(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        rid = self._register_researcher(owner)
        r = attacker.get(f"/api/v3/research/researchers/{rid}")
        assert r.status_code == 404
        assert "owner@clinic.example" not in r.text
        assert attacker.get(f"/api/v3/research/researchers/{rid}/dashboard").status_code == 404

    def test_attacker_search_does_not_surface_foreign_researchers(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        self._register_researcher(owner)
        assert (
            attacker.get("/api/v3/research/researchers/search?specialization=eeg").json()["count"]
            == 0
        )
        assert (
            owner.get("/api/v3/research/researchers/search?specialization=eeg").json()["count"] == 1
        )

    def test_attacker_cannot_update_foreign_publication(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid = _create_study(owner)
        pub_id = owner.post(
            f"/api/v3/research/studies/{sid}/publications",
            json={"title": "Owner Paper", "authors": ["Dr Owner"]},
        ).json()["publication_id"]
        r = attacker.patch(f"/api/v3/research/publications/{pub_id}", json={"status": "retracted"})
        assert r.status_code == 404

    def test_owner_researcher_dashboard_and_search_work(self, owner: TestClient) -> None:
        rid = self._register_researcher(owner)
        _create_study(owner)  # PI "Dr Owner" matches the researcher name
        dash = owner.get(f"/api/v3/research/researchers/{rid}/dashboard").json()
        assert dash["pi_study_count"] == 1
        assert owner.get(f"/api/v3/research/researchers/{rid}").json()["id"] == rid


# -----------------------------------------------------------------------------
# Platform status counts are scoped to the caller
# -----------------------------------------------------------------------------


class TestStatusScoping:
    def test_status_counts_are_per_caller(self, owner: TestClient, attacker: TestClient) -> None:
        sid = _create_study(owner)
        _enrol(owner, sid)
        owner_status = owner.get("/api/v3/research/status").json()
        assert owner_status["total_studies"] == 1
        assert owner_status["total_participants"] == 1
        attacker_status = attacker.get("/api/v3/research/status").json()
        assert attacker_status["total_studies"] == 0
        assert attacker_status["total_participants"] == 0
