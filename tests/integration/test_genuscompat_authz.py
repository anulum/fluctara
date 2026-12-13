# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — GENUS Protocol Compat Route Authorisation Tests
"""Per-owner authorisation for the /api/v5/genus/* clinical routes.

GENUS enrolment, sessions and compliance are private clinical data. Enrolment,
session start, compliance and progress already key off the bearer token, but
session *completion* originally located the session by id via a scan across
every user's list with no ownership check — so any authenticated caller could
complete another user's session, writing into their clinical session record
(duration, quality, notes) and mutating (and reading back) their compliance.
These tests use two distinct real tokens (owner + attacker) to confirm the
attacker is refused (404, as a missing session) with the victim's record left
untouched, while the owner completes their own session normally. The contract
suite exercises only a single token with vestigial `user_id` query params, so it
could not observe this cross-user path.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.genuscompat as g_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def app() -> TestClient:
    """Build the application shared by the signed clients."""
    return TestClient(create_app())


def _as(app: TestClient, user_id: str) -> TestClient:
    """Sign requests for one account."""
    c = TestClient(app.app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    """Isolate enrollment and session data between accounts under test."""
    g_module._enrollments.clear()
    g_module._sessions.clear()
    g_module._compliance.clear()


def _enrol_and_start(caller: TestClient) -> str:
    """Return the first session ID under a new enrollment."""
    r = caller.post("/api/v5/genus/enroll", json={"protocol_type": "combined_av", "age": 65})
    assert r.status_code == 200, r.text
    start = caller.post("/api/v5/genus/session/start")
    assert start.status_code == 200, start.text
    sid: str = start.json()["session_id"]
    return sid


class TestSessionCompletionIsOwnerOnly:
    """Verify owner isolation for terminal updates."""

    def test_attacker_cannot_complete_another_users_session(self, app: TestClient) -> None:
        """Reject foreign writes without saving notes or changing compliance."""
        owner, attacker = _as(app, "owner"), _as(app, "attacker")
        sid = _enrol_and_start(owner)
        r = attacker.post(
            f"/api/v5/genus/session/{sid}/complete?duration_minutes=60&notes=injected"
        )
        # Refused as a missing session — the id is not confirmed to the attacker.
        assert r.status_code == 404
        # The victim's clinical record is untouched: session not completed, no
        # note injected, compliance not bumped.
        assert g_module._sessions["owner"][sid]["completed_at"] is None
        assert g_module._sessions["owner"][sid]["notes"] is None
        assert g_module._compliance["owner"]["completed_sessions"] == 0

    def test_owner_can_complete_their_own_session(self, app: TestClient) -> None:
        """Credit a qualifying report to its owner."""
        owner = _as(app, "owner")
        sid = _enrol_and_start(owner)
        r = owner.post(f"/api/v5/genus/session/{sid}/complete?duration_minutes=60")
        assert r.status_code == 200
        assert r.json()["compliance"]["completed_sessions"] == 1

    def test_completing_an_unknown_session_is_404(self, app: TestClient) -> None:
        """Return the same status for absent and unowned sessions."""
        owner = _as(app, "owner")
        _enrol_and_start(owner)
        r = owner.post("/api/v5/genus/session/does-not-exist/complete?duration_minutes=60")
        assert r.status_code == 404


class TestComplianceAndProgressAreTokenBound:
    """Use only authenticated ownership for private reads."""

    def test_compliance_path_id_is_ignored_in_favour_of_token(self, app: TestClient) -> None:
        """Ignore a different account named in the compliance path."""
        owner, attacker = _as(app, "owner"), _as(app, "attacker")
        _enrol_and_start(owner)
        # The attacker asks for the owner's compliance by path id; the path id is
        # discarded and the attacker's own (absent) enrolment yields 404.
        assert attacker.get("/api/v5/genus/compliance/owner").status_code == 404
        # The owner reads their own compliance regardless of the path id used.
        assert owner.get("/api/v5/genus/compliance/somebody-else").status_code == 200

    def test_progress_path_id_is_ignored_in_favour_of_token(self, app: TestClient) -> None:
        """Resolve progress using the authenticated subject."""
        owner, attacker = _as(app, "owner"), _as(app, "attacker")
        _enrol_and_start(owner)
        assert attacker.get("/api/v5/genus/progress/owner").status_code == 404
        body = owner.get("/api/v5/genus/progress/somebody-else").json()
        assert body["user_id"] == "owner"
