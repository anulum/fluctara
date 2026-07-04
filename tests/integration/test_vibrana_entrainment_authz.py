# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — VIBRANA-Entrainment Cross-User Authorisation Tests
"""Two-token authorisation tests for /api/v2/vibrana-entrainment/*.

The VIBRANA-entrainment bridge keeps sync-bridge state (sync mode, harmonic
divisor, phase offset, biometric override, last visual params) behind the global
``AuthMiddleware``. Before the owner-namespacing fix it lived in a single
process-global ``_state`` dict, so one account's ``/configure`` bled into every
other account's ``/status`` (a confidentiality leak of the configured sync
profile) and drove every other account's ``/sync/audio`` computation (an
integrity defect — the configured phase offset and mode leaked into another
caller's visual output). These tests pin the boundary: each account keeps its
own sync bridge state, and the catalogue/feedback routes stay stateless.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.vibranaentrainmentcompat as ve
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_E = "/api/v2/vibrana-entrainment"


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def reset_state() -> None:
    ve._states.clear()


def _auth(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


def _configure(client: TestClient, uid: str, **overrides: object) -> None:
    body: dict[str, object] = {
        "sync_mode": "direct",
        "phase_offset": 0.9,
        "biometric_override": True,
        "harmonic_divisor": 1,
    }
    body.update(overrides)
    r = client.post(f"{_E}/configure", json=body, headers=_auth(uid))
    assert r.status_code == 200


class TestStatusConfinement:
    def test_foreign_configure_does_not_appear_in_another_users_status(
        self, app_client: TestClient
    ) -> None:
        _configure(app_client, "alice")
        st = app_client.get(f"{_E}/status", headers=_auth("bob")).json()["state"]
        # Bob, who configured nothing, sees only his own defaults.
        assert st["sync_mode"] == "harmonic"
        assert st["harmonic_divisor"] == 2
        assert st["biometric_override"] is False

    def test_owner_sees_own_configuration(self, app_client: TestClient) -> None:
        _configure(app_client, "alice", sync_mode="sub_harmonic", harmonic_divisor=4)
        st = app_client.get(f"{_E}/status", headers=_auth("alice")).json()["state"]
        assert st["sync_mode"] == "sub_harmonic"
        assert st["harmonic_divisor"] == 4

    def test_each_new_account_starts_from_defaults(self, app_client: TestClient) -> None:
        _configure(app_client, "alice")
        st = app_client.get(f"{_E}/status", headers=_auth("carol")).json()["state"]
        assert st["sync_mode"] == "harmonic"


class TestSyncComputationConfinement:
    def test_foreign_configure_does_not_drive_another_users_sync(
        self, app_client: TestClient
    ) -> None:
        # Alice picks direct/divisor-1/phase-0.9; bob keeps his defaults.
        _configure(app_client, "alice")
        body = app_client.post(
            f"{_E}/sync/audio",
            json={"audio_freq": 12.0, "coherence": 0.5, "amplitude": 0.5},
            headers=_auth("bob"),
        ).json()
        # Bob's own defaults (harmonic, divisor 2) → 12/2 = 6.0, phase 0.0.
        assert body["visual_freq_hz"] == 6.0
        assert body["sync_mode"] == "harmonic"
        assert body["phase_offset"] == 0.0

    def test_owner_sync_uses_own_configuration(self, app_client: TestClient) -> None:
        _configure(app_client, "alice")
        body = app_client.post(
            f"{_E}/sync/audio",
            json={"audio_freq": 12.0, "coherence": 0.5, "amplitude": 0.5},
            headers=_auth("alice"),
        ).json()
        # Alice's direct/divisor-1 → 12.0, and her phase_offset comes through.
        assert body["visual_freq_hz"] == 12.0
        assert body["sync_mode"] == "direct"
        assert body["phase_offset"] == 0.9

    def test_biometric_sync_is_owner_scoped(self, app_client: TestClient) -> None:
        _configure(app_client, "alice", sync_mode="biometric_adaptive", harmonic_divisor=2)
        # Bob, unconfigured, runs the biometric endpoint under his own harmonic
        # default → 8/2 = 4.0, no biometric modifier applied.
        body = app_client.post(
            f"{_E}/sync/audio-biometric",
            json={
                "audio": {"audio_freq": 8.0, "coherence": 0.5, "amplitude": 0.5},
                "biometrics": {"hrv_rmssd": 20.0},
            },
            headers=_auth("bob"),
        ).json()
        assert body["sync_mode"] == "harmonic"
        assert body["visual_freq_hz"] == 4.0


class TestConfigureIsolation:
    def test_two_accounts_keep_independent_profiles(self, app_client: TestClient) -> None:
        _configure(app_client, "alice", sync_mode="direct", harmonic_divisor=1)
        _configure(app_client, "bob", sync_mode="phase_locked", harmonic_divisor=3)
        alice = app_client.get(f"{_E}/status", headers=_auth("alice")).json()["state"]
        bob = app_client.get(f"{_E}/status", headers=_auth("bob")).json()["state"]
        assert alice["sync_mode"] == "direct" and alice["harmonic_divisor"] == 1
        assert bob["sync_mode"] == "phase_locked" and bob["harmonic_divisor"] == 3

    def test_invalid_mode_leaves_owner_state_untouched(self, app_client: TestClient) -> None:
        _configure(app_client, "alice", sync_mode="direct", harmonic_divisor=1)
        r = app_client.post(
            f"{_E}/configure",
            json={
                "sync_mode": "BOGUS",
                "phase_offset": 0.0,
                "biometric_override": False,
                "harmonic_divisor": 2,
            },
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        assert "error" in r.json()
        st = app_client.get(f"{_E}/status", headers=_auth("alice")).json()["state"]
        assert st["sync_mode"] == "direct"
        assert st["harmonic_divisor"] == 1


class TestStatelessRoutesUnaffected:
    def test_frequency_bands_and_feedback_do_not_require_owner_state(
        self, app_client: TestClient
    ) -> None:
        assert app_client.get(f"{_E}/frequency-bands", headers=_auth("dave")).status_code == 200
        r = app_client.post(
            f"{_E}/feedback",
            json={"visual_clarity": 0.8, "perceived_intensity": 0.7, "comfort": 0.9},
            headers=_auth("dave"),
        )
        assert r.status_code == 200
        assert "feedback_score" in r.json()


class TestUnauthenticated:
    def test_status_requires_authentication(self, app_client: TestClient) -> None:
        assert app_client.get(f"{_E}/status").status_code == 401

    def test_configure_requires_authentication(self, app_client: TestClient) -> None:
        r = app_client.post(
            f"{_E}/configure",
            json={
                "sync_mode": "direct",
                "phase_offset": 0.0,
                "biometric_override": False,
                "harmonic_divisor": 2,
            },
        )
        assert r.status_code == 401

    def test_sync_audio_requires_authentication(self, app_client: TestClient) -> None:
        r = app_client.post(
            f"{_E}/sync/audio",
            json={"audio_freq": 10.0, "coherence": 0.5, "amplitude": 0.5},
        )
        assert r.status_code == 401
