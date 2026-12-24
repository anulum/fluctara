# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Gamma/EEG/Effectiveness Compat Authorisation Tests
"""Cross-tenant authorisation contract for the gamma, EEG, and effectiveness
compatibility surfaces (``/api/v2/gamma``, ``/api/v2/eeg``,
``/api/v2/effectiveness``).

These three routers share a compatibility service layer that held a user's
biometric session state in process-global singletons. The tests below prove
that one tenant can neither read, drive, nor overwrite another's gamma or EEG
session, nor read/overwrite another's effectiveness score, and that every
stateful route rejects an anonymous caller with 401.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from starlette.testclient import TestClient

from fluctara.api.v1 import eeg_compat, effectiveness_compat, gamma_compat
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_ALICE = {"Authorization": f"Bearer {create_token('alice', _AUTH_SECRET)}"}
_BOB = {"Authorization": f"Bearer {create_token('bob', _AUTH_SECRET)}"}


def _calc_payload(session_id: str, *, stressed: bool) -> dict[str, object]:
    m = (
        {
            "hrv_rmssd": 10.0,
            "hrv_sdnn": 12.0,
            "stress_index": 95.0,
            "coherence_ratio": 0.05,
            "alpha_power": 1.0,
            "theta_power": 1.0,
            "entrainment_ratio": 0.05,
            "is_entrained": False,
        }
        if stressed
        else {
            "hrv_rmssd": 45.0,
            "hrv_sdnn": 56.0,
            "stress_index": 45.0,
            "coherence_ratio": 0.45,
            "alpha_power": 16.0,
            "theta_power": 10.0,
            "entrainment_ratio": 0.72,
            "is_entrained": True,
        }
    )
    return {
        "session_id": session_id,
        "user_id": "ignored-body-id",
        "goal": "relaxation",
        "measurements": [m, m],
        "session_data": {"duration_s": 600, "target_duration_s": 600, "completed": True},
    }


@pytest.fixture(scope="module")
def api() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def _reset_services() -> Iterator[None]:
    """Each test starts from empty per-owner service maps and a fresh
    effectiveness store so state cannot leak between tests."""
    eeg_compat._eeg_services.clear()
    gamma_compat._gamma_services.clear()
    effectiveness_compat._effectiveness_service = None
    yield
    eeg_compat._eeg_services.clear()
    gamma_compat._gamma_services.clear()
    effectiveness_compat._effectiveness_service = None


class TestGammaOwnerScoping:
    def test_foreign_cannot_read_running_session(self, api: TestClient) -> None:
        started = api.post(
            "/api/v2/gamma/session/start", json={"preset_id": "genus_40hz"}, headers=_ALICE
        )
        assert started.status_code == 200
        state = api.get("/api/v2/gamma/session/state", headers=_BOB)
        assert state.status_code == 200
        assert state.json()["active_session"] is False
        assert state.json()["state"] is None

    def test_foreign_cannot_stop_or_pause_session(self, api: TestClient) -> None:
        api.post("/api/v2/gamma/session/start", json={"preset_id": "genus_40hz"}, headers=_ALICE)
        assert api.post("/api/v2/gamma/session/pause", headers=_BOB).status_code == 400
        assert api.post("/api/v2/gamma/session/stop", headers=_BOB).status_code == 400
        # Alice's session is untouched.
        alice_state = api.get("/api/v2/gamma/session/state", headers=_ALICE)
        assert alice_state.json()["active_session"] is True
        assert alice_state.json()["state"]["status"] == "active"

    def test_history_is_owner_scoped(self, api: TestClient) -> None:
        api.post("/api/v2/gamma/session/start", json={"preset_id": "genus_40hz"}, headers=_ALICE)
        api.post("/api/v2/gamma/session/stop", headers=_ALICE)
        assert api.get("/api/v2/gamma/history", headers=_BOB).json()["sessions"] == []
        assert api.get("/api/v2/gamma/history", headers=_ALICE).json()["sessions"]

    def test_owner_drives_own_lifecycle(self, api: TestClient) -> None:
        start = api.post(
            "/api/v2/gamma/session/start", json={"preset_id": "genus_40hz"}, headers=_ALICE
        )
        assert start.json()["session_id"]
        assert (
            api.get("/api/v2/gamma/session/state", headers=_ALICE).json()["active_session"] is True
        )
        assert (
            api.get("/api/v2/gamma/session/audio-params", headers=_ALICE).json()["active"] is True
        )
        assert api.post("/api/v2/gamma/session/pause", headers=_ALICE).json()["status"] == "paused"
        assert api.post("/api/v2/gamma/session/resume", headers=_ALICE).json()["status"] == "active"
        assert api.post("/api/v2/gamma/session/stop", headers=_ALICE).json()["success"] is True

    def test_two_owners_hold_independent_sessions(self, api: TestClient) -> None:
        a = api.post(
            "/api/v2/gamma/session/start", json={"preset_id": "genus_40hz"}, headers=_ALICE
        )
        b = api.post(
            "/api/v2/gamma/session/start", json={"preset_id": "genus_audio_only"}, headers=_BOB
        )
        assert a.json()["session_id"] != b.json()["session_id"]
        assert (
            api.get("/api/v2/gamma/session/state", headers=_ALICE).json()["state"]["preset_id"]
            == "genus_40hz"
        )
        assert (
            api.get("/api/v2/gamma/session/state", headers=_BOB).json()["state"]["preset_id"]
            == "genus_audio_only"
        )


class TestEegOwnerScoping:
    def _connect_and_start(self, api: TestClient, headers: dict[str, str]) -> str:
        assert (
            api.post(
                "/api/v2/eeg/connect", json={"device_type": "simulated"}, headers=headers
            ).status_code
            == 200
        )
        started = api.post(
            "/api/v2/eeg/session/start", json={"target_frequency": 10.0}, headers=headers
        )
        assert started.status_code == 200
        return str(started.json()["session_id"])

    def test_foreign_cannot_read_recording(self, api: TestClient) -> None:
        self._connect_and_start(api, _ALICE)
        state = api.get("/api/v2/eeg/session/state", headers=_BOB)
        assert state.status_code == 200
        assert state.json()["recording"] is False
        assert state.json()["state"] is None

    def test_foreign_cannot_stop_recording(self, api: TestClient) -> None:
        self._connect_and_start(api, _ALICE)
        assert api.post("/api/v2/eeg/session/stop", headers=_BOB).status_code == 400
        assert api.get("/api/v2/eeg/session/state", headers=_ALICE).json()["recording"] is True

    def test_device_connection_is_owner_scoped(self, api: TestClient) -> None:
        api.post("/api/v2/eeg/connect", json={"device_type": "simulated"}, headers=_ALICE)
        assert api.get("/api/v2/eeg/devices", headers=_BOB).json()["connected"] is False
        assert api.get("/api/v2/eeg/devices", headers=_ALICE).json()["connected"] is True

    def test_owner_drives_own_recording(self, api: TestClient) -> None:
        session_id = self._connect_and_start(api, _ALICE)
        state = api.get("/api/v2/eeg/session/state", headers=_ALICE)
        assert state.json()["recording"] is True
        assert "dominant_band" in state.json()["state"]
        stop = api.post("/api/v2/eeg/session/stop", headers=_ALICE)
        assert stop.json()["session_id"] == session_id


class TestEffectivenessOwnerScoping:
    def test_foreign_cannot_read_score(
        self, api: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice")
        assert (
            api.post(
                "/api/v2/effectiveness/calculate",
                json=_calc_payload("s1", stressed=False),
                headers=_ALICE,
            ).status_code
            == 200
        )
        assert api.get("/api/v2/effectiveness/session/s1", headers=_BOB).status_code == 404

    def test_foreign_calculate_does_not_overwrite(
        self, api: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice")
        alice = api.post(
            "/api/v2/effectiveness/calculate",
            json=_calc_payload("s1", stressed=False),
            headers=_ALICE,
        )
        assert alice.status_code == 200
        alice_score = alice.json()["overall_score"]
        calculate = "/api/v2/effectiveness/calculate"
        session = "/api/v2/effectiveness/session/s1"
        payload = _calc_payload("s1", stressed=True)
        denied = api.post(calculate, json=payload, headers=_BOB)
        assert denied.status_code == 403
        assert denied.json()["detail"]["reason"] == "missing_grant"
        assert api.get(session, headers=_BOB).status_code == 404

        grant_biometrics("bob")
        bob = api.post(calculate, json=payload, headers=_BOB)
        assert bob.status_code == 200
        assert bob.json()["overall_score"] != alice_score
        stored = api.get(session, headers=_BOB)
        assert stored.status_code == 200
        assert stored.json() == bob.json()
        after = api.get(session, headers=_ALICE)
        assert after.status_code == 200
        assert after.json() == alice.json()
        assert after.json()["overall_score"] == alice_score

    def test_owner_reads_own_score(
        self, api: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice")
        api.post(
            "/api/v2/effectiveness/calculate",
            json=_calc_payload("s1", stressed=False),
            headers=_ALICE,
        )
        got = api.get("/api/v2/effectiveness/session/s1", headers=_ALICE)
        assert got.status_code == 200
        assert got.json()["session_id"] == "s1"

    def test_statistics_are_owner_scoped(
        self, api: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice")
        grant_biometrics("bob")
        api.post(
            "/api/v2/effectiveness/calculate",
            json=_calc_payload("s1", stressed=False),
            headers=_ALICE,
        )
        api.post(
            "/api/v2/effectiveness/calculate",
            json=_calc_payload("s2", stressed=False),
            headers=_ALICE,
        )
        api.post(
            "/api/v2/effectiveness/calculate", json=_calc_payload("s3", stressed=True), headers=_BOB
        )
        assert (
            api.get("/api/v2/effectiveness/statistics/alice", headers=_ALICE).json()[
                "session_count"
            ]
            == 2
        )
        assert (
            api.get("/api/v2/effectiveness/statistics/bob", headers=_BOB).json()["session_count"]
            == 1
        )

    def test_service_session_scores_keyed_by_owner(
        self, api: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("bob")
        # A body user_id cannot smuggle a score under another owner's key: the
        # route derives the owner from the token, not the request body.
        api.post(
            "/api/v2/effectiveness/calculate", json=_calc_payload("s1", stressed=True), headers=_BOB
        )
        service = effectiveness_compat._get_effectiveness_service()
        assert ("bob", "s1") in service._session_scores
        assert ("ignored-body-id", "s1") not in service._session_scores


_STATEFUL_ROUTES = [
    ("get", "/api/v2/gamma/session/state"),
    ("post", "/api/v2/gamma/session/start"),
    ("post", "/api/v2/gamma/session/update"),
    ("post", "/api/v2/gamma/session/pause"),
    ("post", "/api/v2/gamma/session/resume"),
    ("post", "/api/v2/gamma/session/stop"),
    ("get", "/api/v2/gamma/session/visual-frame"),
    ("get", "/api/v2/gamma/session/audio-params"),
    ("get", "/api/v2/gamma/history"),
    ("get", "/api/v2/eeg/devices"),
    ("post", "/api/v2/eeg/connect"),
    ("post", "/api/v2/eeg/disconnect"),
    ("post", "/api/v2/eeg/session/start"),
    ("post", "/api/v2/eeg/session/stop"),
    ("get", "/api/v2/eeg/session/state"),
    ("get", "/api/v2/eeg/session/summary"),
    ("get", "/api/v2/effectiveness/session/whatever"),
]


class TestUnauthenticated:
    @pytest.mark.parametrize(("method", "path"), _STATEFUL_ROUTES)
    def test_anon_rejected(self, api: TestClient, method: str, path: str) -> None:
        resp = api.post(path, json={}) if method == "post" else api.get(path)
        assert resp.status_code == 401
