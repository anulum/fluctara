# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — GENUS Compat Routes Tests
"""Integration tests for 6 /api/v5/genus/* compat routes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.genuscompat as g_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    g_module._enrollments.clear()
    g_module._sessions.clear()
    g_module._compliance.clear()


class TestEnrollment:
    def _body(self, **overrides: object) -> dict[str, object]:
        body: dict[str, object] = {
            "user_id": "alice",
            "protocol_type": "combined_av",
            "age": 65,
        }
        body.update(overrides)
        return body

    def test_enroll(self, client: TestClient) -> None:
        r = client.post("/api/v5/genus/enroll", json=self._body())
        assert r.status_code == 200
        assert r.json()["status"] == "enrolled"

    def test_enroll_invalid_protocol(self, client: TestClient) -> None:
        r = client.post("/api/v5/genus/enroll", json=self._body(protocol_type="BOGUS"))
        assert r.status_code == 400

    def test_enroll_epilepsy_rejected(self, client: TestClient) -> None:
        r = client.post(
            "/api/v5/genus/enroll",
            json=self._body(has_epilepsy_history=True),
        )
        assert r.status_code == 400
        assert "epilepsy" in r.json()["detail"].lower()

    def test_enroll_pacemaker_rejected(self, client: TestClient) -> None:
        r = client.post("/api/v5/genus/enroll", json=self._body(has_pacemaker=True))
        assert r.status_code == 400
        assert "pacemaker" in r.json()["detail"].lower()


class TestSession:
    def _enroll(self, client: TestClient, user: str = "alice") -> None:
        client.post(
            "/api/v5/genus/enroll",
            json={"user_id": user, "protocol_type": "combined_av", "age": 65},
        )

    def test_start_session(self, client: TestClient) -> None:
        self._enroll(client)
        r = client.post("/api/v5/genus/session/start?user_id=alice")
        body = r.json()
        assert body["status"] == "started"
        assert body["frequency_hz"] == 40.0
        assert body["audio_parameters"] is not None
        assert body["visual_parameters"] is not None

    def test_start_session_audio_only(self, client: TestClient) -> None:
        client.post(
            "/api/v5/genus/enroll",
            json={"user_id": "ao", "protocol_type": "audio_only", "age": 65},
        )
        r = client.post("/api/v5/genus/session/start?user_id=ao&protocol_type=audio_only")
        body = r.json()
        assert body["audio_parameters"] is not None
        assert body["visual_parameters"] is None

    def test_start_session_visual_only(self, client: TestClient) -> None:
        client.post(
            "/api/v5/genus/enroll",
            json={"user_id": "vo", "protocol_type": "visual_only", "age": 65},
        )
        r = client.post("/api/v5/genus/session/start?user_id=vo&protocol_type=visual_only")
        body = r.json()
        assert body["visual_parameters"] is not None
        assert body["audio_parameters"] is None

    def test_start_session_override_invalid(self, client: TestClient) -> None:
        self._enroll(client)
        r = client.post("/api/v5/genus/session/start?user_id=alice&protocol_type=BOGUS")
        assert r.status_code == 400

    def test_start_session_no_enrollment(self, client: TestClient) -> None:
        r = client.post("/api/v5/genus/session/start?user_id=ghost")
        assert r.status_code == 404

    def test_complete_session(self, client: TestClient) -> None:
        self._enroll(client)
        start = client.post("/api/v5/genus/session/start?user_id=alice")
        sid = start.json()["session_id"]
        r = client.post(
            f"/api/v5/genus/session/{sid}/complete?duration_minutes=60&frequency_lock_percent=95"
        )
        body = r.json()
        assert body["status"] == "completed"
        assert body["compliance"]["completed_sessions"] == 1

    def test_complete_session_below_threshold(self, client: TestClient) -> None:
        """Duration < 45 min → does not count as completed."""
        self._enroll(client)
        start = client.post("/api/v5/genus/session/start?user_id=alice")
        sid = start.json()["session_id"]
        r = client.post(f"/api/v5/genus/session/{sid}/complete?duration_minutes=30")
        assert r.json()["compliance"]["completed_sessions"] == 0

    def test_complete_session_with_quality_override(self, client: TestClient) -> None:
        self._enroll(client)
        start = client.post("/api/v5/genus/session/start?user_id=alice")
        sid = start.json()["session_id"]
        r = client.post(
            f"/api/v5/genus/session/{sid}/complete?duration_minutes=55&entrainment_quality=0.85"
        )
        assert r.json()["session_quality"] == 0.85

    def test_complete_session_streak_tracking(self, client: TestClient) -> None:
        """Two completed sessions bump current_streak."""
        self._enroll(client)
        for _ in range(2):
            start = client.post("/api/v5/genus/session/start?user_id=alice")
            sid = start.json()["session_id"]
            client.post(f"/api/v5/genus/session/{sid}/complete?duration_minutes=60")
        compliance = client.get("/api/v5/genus/compliance/alice").json()
        assert compliance["current_streak_days"] >= 1
        assert compliance["longest_streak_days"] >= 1

    def test_complete_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v5/genus/session/nonexistent/complete?duration_minutes=60")
        assert r.status_code == 404

    def test_complete_later_session_in_own_list(self, client: TestClient) -> None:
        """Complete a session that is not first in the owner's session list.

        Identity comes from the bearer token, so the ``user_id`` query below is
        vestigial — both sessions belong to ``test_user``. The `_enroll(user=...)`
        calls simply re-initialise that one user's enrolment. This exercises the
        `_find_session` scan reaching a session past the first entry (and, with
        the ownership gate, confirms the owner completing their own later session
        still succeeds).
        """
        self._enroll(client, user="alice")
        self._enroll(client, user="bob")
        start_a = client.post("/api/v5/genus/session/start")
        start_b = client.post("/api/v5/genus/session/start")
        sid_a = start_a.json()["session_id"]
        sid_b = start_b.json()["session_id"]
        assert sid_a != sid_b
        # Both sessions are the token user's own; completing the second succeeds.
        r = client.post(f"/api/v5/genus/session/{sid_b}/complete?duration_minutes=60")
        assert r.status_code == 200


class TestCompliance:
    def test_compliance_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v5/genus/compliance/ghost")
        assert r.status_code == 404

    def test_compliance_after_enroll(self, client: TestClient) -> None:
        client.post(
            "/api/v5/genus/enroll",
            json={"user_id": "u", "protocol_type": "combined_av", "age": 65},
        )
        r = client.get("/api/v5/genus/compliance/u")
        assert r.json()["total_sessions"] == 0


class TestProgress:
    def test_progress_not_enrolled(self, client: TestClient) -> None:
        r = client.get("/api/v5/genus/progress/ghost")
        assert r.status_code == 404

    def test_progress_screening_phase(self, client: TestClient) -> None:
        client.post(
            "/api/v5/genus/enroll",
            json={"user_id": "u", "protocol_type": "combined_av", "age": 65},
        )
        r = client.get("/api/v5/genus/progress/u")
        assert r.json()["protocol_phase"] == "screening"

    def test_progress_baseline_phase(self, client: TestClient) -> None:
        """Manually age enrollment to 10 days → baseline."""
        client.post(
            "/api/v5/genus/enroll",
            json={"user_id": "u", "protocol_type": "combined_av", "age": 65},
        )
        g_module._enrollments["test_user"]["enrollment_date"] = (
            datetime.now(UTC) - timedelta(days=10)
        ).isoformat()
        r = client.get("/api/v5/genus/progress/u")
        assert r.json()["protocol_phase"] == "baseline"

    def test_progress_active_phase(self, client: TestClient) -> None:
        """30 days, <60 sessions → active."""
        client.post(
            "/api/v5/genus/enroll",
            json={"user_id": "u", "protocol_type": "combined_av", "age": 65},
        )
        g_module._enrollments["test_user"]["enrollment_date"] = (
            datetime.now(UTC) - timedelta(days=35)
        ).isoformat()
        r = client.get("/api/v5/genus/progress/u")
        assert r.json()["protocol_phase"] == "active"

    def test_progress_maintenance_phase(self, client: TestClient) -> None:
        """≥60 completed sessions, days < 180 → maintenance."""
        client.post(
            "/api/v5/genus/enroll",
            json={"user_id": "u", "protocol_type": "combined_av", "age": 65},
        )
        g_module._enrollments["test_user"]["enrollment_date"] = (
            datetime.now(UTC) - timedelta(days=90)
        ).isoformat()
        g_module._compliance["test_user"]["completed_sessions"] = 65
        r = client.get("/api/v5/genus/progress/u")
        assert r.json()["protocol_phase"] == "maintenance"

    def test_progress_completed_phase(self, client: TestClient) -> None:
        """≥60 sessions and ≥180 days → completed."""
        client.post(
            "/api/v5/genus/enroll",
            json={"user_id": "u", "protocol_type": "combined_av", "age": 65},
        )
        g_module._enrollments["test_user"]["enrollment_date"] = (
            datetime.now(UTC) - timedelta(days=200)
        ).isoformat()
        g_module._compliance["test_user"]["completed_sessions"] = 65
        r = client.get("/api/v5/genus/progress/u")
        assert r.json()["protocol_phase"] == "completed"


class TestResearchSummary:
    def test_research_summary(self, client: TestClient) -> None:
        r = client.get("/api/v5/genus/research-summary")
        body = r.json()
        assert "GENUS" in body["title"]
        assert body["trial_registration"] == "NCT04055376"
