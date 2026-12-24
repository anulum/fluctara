# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Monitor + Coach Session Owner-Scoping Tests
"""Cross-tenant authorisation for the two in-memory session-state compat
surfaces whose by-id routes bound ownership only on create (R81).

`/api/v2/monitor/session/{id}/*` (continuous biometric monitor) and
`/api/v1/coach/{id}/*` (brain coach) both stored the owner on `start` but
resolved by-id routes on the raw client-supplied `session_id` with no owner
check — a valid foreign token could read/drive/read another tenant's live
biometric session or coaching conversation. A foreign id must now be
indistinguishable from a missing one (404 / no data, no existence oracle),
while the owner keeps full access; anonymous callers get 401 from the global
auth middleware.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import cast

import pytest
from starlette.testclient import TestClient

from fluctara.api.v1 import braincoach
from fluctara.intelligence import continuous_monitor_compat
from fluctara.intelligence.coach import BrainCoach, CoachingStyle
from fluctara.intelligence.continuous_monitor_compat import (
    ContinuousMonitorCompatibilityService,
)
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_ALICE = {"Authorization": f"Bearer {create_token('alice', _AUTH_SECRET)}"}
_BOB = {"Authorization": f"Bearer {create_token('bob', _AUTH_SECRET)}"}


@pytest.fixture(scope="module")
def api() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def _reset_services() -> Iterator[None]:
    """Force fresh process-global singletons for every test."""
    continuous_monitor_compat._service = None
    braincoach._coach = None
    yield
    continuous_monitor_compat._service = None
    braincoach._coach = None


def _start_monitor(api: TestClient, headers: dict[str, str]) -> str:
    r = api.post("/api/v2/monitor/session/start", json={"sources": ["manual"]}, headers=headers)
    assert r.status_code == 200, r.text
    return cast("str", r.json()["session_id"])


def _critical_sample(api: TestClient, sid: str, headers: dict[str, str]) -> str:
    """Push a threshold-crossing sample and return the first alert id."""
    r = api.post(
        f"/api/v2/monitor/session/{sid}/sample",
        json={"heart_rate": 200.0, "hrv_sdnn": 5.0, "stress_level": 95.0},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    alerts = r.json()["alerts"]
    assert alerts, "expected a critical alert from heart_rate=200"
    return cast("str", alerts[0]["alert_id"])


class TestMonitorOwnerScoping:
    def test_foreign_cannot_read_or_drive_session(
        self, api: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice")
        sid = _start_monitor(api, _ALICE)
        alert_id = _critical_sample(api, sid, _ALICE)

        path = f"/api/v2/monitor/session/{sid}"
        before = api.get(path + "/state", headers=_ALICE).json()
        assert before["session"]["sample_count"] == 1
        assert any(
            alert["alert_id"] == alert_id and not alert["acknowledged"]
            for alert in before["recent_alerts"]
        )
        refused = api.post(path + "/sample", json={"heart_rate": 60.0}, headers=_BOB)
        assert refused.status_code == 403
        assert refused.json()["detail"]["reason"] == "missing_grant"

        grant_biometrics("bob")
        foreign = api.get(f"/api/v2/monitor/session/{sid}/state", headers=_BOB)
        assert (foreign.status_code, foreign.json()) == (
            404,
            {"detail": f"Session not found: {sid}"},
        )
        assert (
            api.post(
                f"/api/v2/monitor/session/{sid}/sample",
                json={"heart_rate": 60.0},
                headers=_BOB,
            ).status_code
            == 404
        )
        assert (
            api.post(
                f"/api/v2/monitor/session/{sid}/alert/{alert_id}/acknowledge",
                headers=_BOB,
            ).status_code
            == 404
        )
        assert api.post(f"/api/v2/monitor/session/{sid}/stop", headers=_BOB).status_code == 404

        after = api.get(path + "/state", headers=_ALICE)
        assert after.status_code == 200
        state = after.json()
        assert state["session"]["sample_count"] == 1
        assert state["session"]["state"] == before["session"]["state"]
        assert state["recent_alerts"] == before["recent_alerts"]

    def test_owner_retains_full_access(
        self, api: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice")
        sid = _start_monitor(api, _ALICE)
        alert_id = _critical_sample(api, sid, _ALICE)
        assert api.get(f"/api/v2/monitor/session/{sid}/state", headers=_ALICE).status_code == 200
        ack = api.post(
            f"/api/v2/monitor/session/{sid}/alert/{alert_id}/acknowledge", headers=_ALICE
        )
        assert ack.status_code == 200
        assert ack.json()["acknowledged"] is True
        assert api.post(f"/api/v2/monitor/session/{sid}/stop", headers=_ALICE).status_code == 200

    def test_two_owners_isolated(
        self, api: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice")
        alice_sid = _start_monitor(api, _ALICE)
        refused = api.post(
            "/api/v2/monitor/session/start", json={"sources": ["manual"]}, headers=_BOB
        )
        assert refused.status_code == 403
        assert refused.json()["detail"]["reason"] == "missing_grant"
        grant_biometrics("bob")
        bob_sid = _start_monitor(api, _BOB)
        assert alice_sid != bob_sid

        def state(sid: str, headers: dict[str, str]) -> int:
            return api.get(f"/api/v2/monitor/session/{sid}/state", headers=headers).status_code

        # each reads own, neither the other's
        assert state(alice_sid, _ALICE) == 200
        assert state(bob_sid, _BOB) == 200
        assert state(alice_sid, _BOB) == 404
        assert state(bob_sid, _ALICE) == 404

    def test_invalid_source_is_422_not_404(self, api: TestClient) -> None:
        """An unknown data source is refused by validation, distinct from the 404 path."""
        r = api.post(
            "/api/v2/monitor/session/start", json={"sources": ["bogus_wearable"]}, headers=_ALICE
        )
        assert r.status_code == 422


class TestMonitorServiceOwnerScoping:
    """Service-level owner semantics: owner=None stays unscoped (legacy/unit)."""

    def test_owner_gates_by_id_methods(self) -> None:
        svc = ContinuousMonitorCompatibilityService()
        sid = svc.start_session("alice", ["manual"])["session_id"]
        svc.add_sample(sid, {"heart_rate": 70.0}, owner="alice")
        # foreign owner cannot resolve the session on any by-id method
        calls: tuple[Callable[[], object], ...] = (
            lambda: svc.add_sample(sid, {"heart_rate": 70.0}, owner="bob"),
            lambda: svc.get_session_state(sid, owner="bob"),
            lambda: svc.acknowledge_alert(sid, "whatever", owner="bob"),
            lambda: svc.stop_session(sid, owner="bob"),
        )
        for call in calls:
            with pytest.raises(ValueError, match="Session not found"):
                call()
        # owner resolves fine
        assert svc.get_session_state(sid, owner="alice")["session"]["user_id"] == "alice"

    def test_unscoped_legacy_path_unchanged(self) -> None:
        svc = ContinuousMonitorCompatibilityService()
        sid = svc.start_session("alice", ["manual"])["session_id"]
        # owner=None (default) resolves regardless of owner — byte-unchanged legacy
        assert svc.get_session_state(sid)["session"]["session_id"] == sid
        assert svc.stop_session(sid)["state"] == "completed"


class TestCoachOwnerScoping:
    def test_foreign_cannot_message_or_read_debrief(self, api: TestClient) -> None:
        r = api.post("/api/v1/coach/start", json={"style": "supportive"}, headers=_ALICE)
        csid = r.json()["session_id"]

        foreign_msg = api.post(f"/api/v1/coach/{csid}/message", json={"text": "leak"}, headers=_BOB)
        assert foreign_msg.status_code == 200
        assert foreign_msg.json() == {"error": "Session not found"}
        assert api.get(f"/api/v1/coach/{csid}/debrief", headers=_BOB).status_code == 404

        # owner still drives + reads its own session
        own_msg = api.post(
            f"/api/v1/coach/{csid}/message", json={"text": "how is my HRV?"}, headers=_ALICE
        )
        assert own_msg.status_code == 200
        assert "response" in own_msg.json()
        own_debrief = api.get(f"/api/v1/coach/{csid}/debrief", headers=_ALICE)
        assert own_debrief.status_code == 200
        assert own_debrief.json()["session_id"] == csid

    def test_service_owner_gates_message_and_get(self) -> None:
        coach = BrainCoach()
        session = coach.start_session("alice", CoachingStyle.SUPPORTIVE)
        sid = session.session_id
        # foreign owner: no message appended, get returns None
        before = len(session.messages)
        assert coach.process_message(sid, "leak", owner="bob") is None
        assert len(session.messages) == before
        assert coach.get_session(sid, owner="bob") is None
        # owner works
        assert coach.process_message(sid, "hi", owner="alice") is not None
        assert coach.get_session(sid, owner="alice") is session
        # unscoped legacy path unchanged
        assert coach.get_session(sid) is session


class TestUnauthenticated:
    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("post", "/api/v2/monitor/session/x/sample"),
            ("get", "/api/v2/monitor/session/x/state"),
            ("post", "/api/v2/monitor/session/x/stop"),
            ("post", "/api/v2/monitor/session/x/alert/y/acknowledge"),
            ("post", "/api/v1/coach/x/message"),
            ("post", "/api/v1/coach/x/debrief"),
            ("get", "/api/v1/coach/x/debrief"),
        ],
    )
    def test_anonymous_rejected(self, api: TestClient, method: str, path: str) -> None:
        resp = api.post(path, json={}) if method == "post" else api.get(path)
        assert resp.status_code == 401
