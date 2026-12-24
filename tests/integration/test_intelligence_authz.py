# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Intelligence authorisation tests
"""Two-token BOLA coverage for /api/v1/intelligence.

The recommender's outcome history and every continuous-monitoring session are
per-user state. A monitoring session is reachable only by the user who started
it, and a recorded outcome (its insights, its influence on recommendations) is
read only for its owner. A foreign caller is refused byte-identically to a
missing resource — no cross-user read or write, no existence oracle — and an
unauthenticated caller is rejected outright.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.clinical as clinical
import fluctara.api.v1.intelligence as intel
from fluctara.clinical.outcomes import OutcomeTracker
from fluctara.intelligence.monitor import ContinuousMonitor
from fluctara.intelligence.recommender import ProtocolRecommender
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET

_ALICE = {"Authorization": f"Bearer {create_token('alice', _AUTH_SECRET)}"}
_BOB = {"Authorization": f"Bearer {create_token('bob', _AUTH_SECRET)}"}


@pytest.fixture(autouse=True)
def _accounts(client: TestClient, grant_biometrics: Callable[[str], None]) -> Iterator[None]:
    """Give Alice a real grant and share her isolated outcomes across both routers."""
    grant_biometrics("alice")
    # Each request supplies its own token. Unauthenticated requests must remain anonymous.
    client.headers.pop("Authorization")
    prior = clinical._tracker, intel._tracker, intel._monitor, intel._recommender
    tracker = OutcomeTracker(":memory:")
    clinical._tracker = intel._tracker = tracker
    intel._monitor = ContinuousMonitor()
    intel._recommender = ProtocolRecommender()
    try:
        yield
    finally:
        clinical._tracker, intel._tracker, intel._monitor, intel._recommender = prior
        tracker.close()


def _start_monitor(client: TestClient, headers: dict[str, str]) -> str:
    r = client.post("/api/v1/intelligence/monitor/start", headers=headers)
    assert r.status_code == 200
    return str(r.json()["session_id"])


def _record_outcome(client: TestClient) -> str:
    response = client.post(
        "/api/v1/clinical/record",
        headers=_ALICE,
        json={
            "protocol_id": "deep_focus",
            "duration_s": 1300.0,
            "evs_grade": "A",
            "evs_avg": 85.0,
            "evs_peak": 92.0,
            "hrv_metrics": {"rmssd": 55.0},
        },
    )
    assert response.status_code == 200
    return str(response.json()["session_id"])


class TestMonitorSessionScoping:
    def test_foreign_cannot_read_state_or_trends(self, client: TestClient) -> None:
        sid = _start_monitor(client, _ALICE)
        for i in range(6):
            client.post(
                "/api/v1/intelligence/monitor/sample",
                json={"session_id": sid, "heart_rate": 60 + i, "hrv_sdnn": 40 + i},
                headers=_ALICE,
            )
        # Bob sees a missing session, not alice's data.
        assert client.get(f"/api/v1/intelligence/monitor/state/{sid}", headers=_BOB).json() == {
            "error": "not found"
        }
        assert (
            client.get(f"/api/v1/intelligence/monitor/trends/{sid}", headers=_BOB).json()["trends"]
            == []
        )
        # The owner reads her own session.
        owner_state = client.get(f"/api/v1/intelligence/monitor/state/{sid}", headers=_ALICE).json()
        assert owner_state["sample_count"] == 6
        assert (
            len(
                client.get(f"/api/v1/intelligence/monitor/trends/{sid}", headers=_ALICE).json()[
                    "trends"
                ]
            )
            > 0
        )

    def test_foreign_stop_is_refused_and_session_survives(self, client: TestClient) -> None:
        sid = _start_monitor(client, _ALICE)
        client.post(
            "/api/v1/intelligence/monitor/sample",
            json={"session_id": sid, "heart_rate": 70, "hrv_sdnn": 45},
            headers=_ALICE,
        )
        assert client.post(f"/api/v1/intelligence/monitor/stop/{sid}", headers=_BOB).json() == {
            "error": "not found"
        }
        # Alice's session is still active — her next sample lands.
        client.post(
            "/api/v1/intelligence/monitor/sample",
            json={"session_id": sid, "heart_rate": 72, "hrv_sdnn": 46},
            headers=_ALICE,
        )
        assert (
            client.get(f"/api/v1/intelligence/monitor/state/{sid}", headers=_ALICE).json()[
                "sample_count"
            ]
            == 2
        )

    def test_foreign_sample_is_dropped(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        sid = _start_monitor(client, _ALICE)
        path = "/api/v1/intelligence/monitor/sample"
        sample = {"session_id": sid, "heart_rate": 200, "hrv_sdnn": 5, "stress_level": 99}
        denied = client.post(path, json=sample, headers=_BOB)
        assert denied.status_code == 403
        assert denied.json()["detail"]["reason"] == "missing_grant"
        grant_biometrics("bob")
        r = client.post(path, json=sample, headers=_BOB)
        assert r.status_code == 200
        assert r.json()["alerts"] == []
        # Bob's injection never reached alice's session.
        assert (
            client.get(f"/api/v1/intelligence/monitor/state/{sid}", headers=_ALICE).json()[
                "sample_count"
            ]
            == 0
        )


class TestOutcomeReadScoping:
    def test_insights_are_owner_scoped(self, client: TestClient) -> None:
        sid = _record_outcome(client)
        # Bob is refused byte-identically to a missing session.
        foreign = client.get(f"/api/v1/intelligence/insights/{sid}", headers=_BOB)
        missing = client.get("/api/v1/intelligence/insights/does-not-exist", headers=_BOB)
        assert foreign.status_code == missing.status_code == 404
        assert foreign.content == missing.content
        assert foreign.json() == missing.json()
        # The owner reads her own insights.
        owner = client.get(f"/api/v1/intelligence/insights/{sid}", headers=_ALICE)
        assert owner.status_code == 200
        assert owner.json()["strengths"]

    def test_recommend_is_not_influenced_by_other_users(self, client: TestClient) -> None:
        for _ in range(3):
            _record_outcome(client)
        # Bob has no history of his own → the first-session default, untouched by alice.
        bob_recs = client.get("/api/v1/intelligence/recommend", headers=_BOB).json()[
            "recommendations"
        ]
        assert bob_recs == [
            {"protocol_id": "instant_calm", "reason": "First session default", "confidence": 0.9}
        ]
        # Alice's own strong history drives a progression recommendation.
        alice_recs = client.get("/api/v1/intelligence/recommend", headers=_ALICE).json()[
            "recommendations"
        ]
        assert any(r["protocol_id"] in ("deep_focus", "gamma_boost") for r in alice_recs)


class TestLazySingletons:
    def test_recommender_and_monitor_initialise_from_cold(self, client: TestClient) -> None:
        # The recommender and the monitor build themselves on first use.
        intel._recommender = None
        intel._monitor = None
        assert client.get("/api/v1/intelligence/recommend", headers=_ALICE).status_code == 200
        assert intel._recommender is not None
        assert client.post("/api/v1/intelligence/monitor/start", headers=_ALICE).status_code == 200
        assert intel._monitor is not None


class TestUnauthenticated:
    def test_all_scoped_routes_reject_anon(self, client: TestClient) -> None:
        sid = _start_monitor(client, _ALICE)
        osid = _record_outcome(client)
        assert client.get(f"/api/v1/intelligence/monitor/state/{sid}").status_code == 401
        assert client.get(f"/api/v1/intelligence/monitor/trends/{sid}").status_code == 401
        assert client.post(f"/api/v1/intelligence/monitor/stop/{sid}").status_code == 401
        assert (
            client.post("/api/v1/intelligence/monitor/sample", json={"session_id": sid}).status_code
            == 401
        )
        assert client.get(f"/api/v1/intelligence/insights/{osid}").status_code == 401
        assert client.get("/api/v1/intelligence/recommend").status_code == 401
