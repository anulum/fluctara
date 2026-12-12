# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — AI-Voice Digital-Twin Authorisation Tests
"""Two-token BOLA regression for the /api/v3/ai-voice digital-twin routes.

The digital-twin store keys a wellness twin by a client-chosen twin_id. It must
be scoped to the authenticated owner: one user's recommendation request against
another user's twin_id resolves only within the caller's own namespace — it never
reads, influences, or mutates the other user's twin. Anonymous callers get 401.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import cast

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.voiceai import compat as vc

_ALICE = {"Authorization": f"Bearer {create_token('alice', _AUTH_SECRET)}"}
_BOB = {"Authorization": f"Bearer {create_token('bob', _AUTH_SECRET)}"}
_PROTS = {"available_protocols": ["binaural_relaxation", "gamma_40hz"]}


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def _biometric_choice_given(grant_biometrics: Callable[[str], None]) -> None:
    """Give the test accounts separate, explicit grants for the voice routes."""
    grant_biometrics("alice")
    grant_biometrics("bob")


@pytest.fixture(autouse=True)
def _reset_service() -> Iterator[None]:
    # The routes hold a module-level singleton service; reset it so each test
    # starts from an empty twin store.
    vc._service = None
    yield
    vc._service = None


def _create(client: TestClient, headers: dict[str, str], twin_id: str, **profile: object) -> None:
    r = client.post(
        "/api/v3/ai-voice/digital-twin/create",
        json={"user_id": twin_id, **profile},
        headers=headers,
    )
    assert r.status_code == 200
    assert r.json()["twin_id"] == twin_id


def _recommend(client: TestClient, headers: dict[str, str], twin_id: str) -> dict[str, object]:
    r = client.post(
        f"/api/v3/ai-voice/digital-twin/{twin_id}/recommend",
        json=_PROTS,
        headers=headers,
    )
    assert r.status_code == 200
    return cast("dict[str, object]", r.json())


class TestDigitalTwinOwnerScoping:
    def test_foreign_recommendation_does_not_see_owner_state(self, client: TestClient) -> None:
        # alice creates + pre-trains a high-stress twin: her own recommendation
        # confidence climbs above the cold-start baseline.
        _create(client, _ALICE, "shared-id", goal="relaxation", stress=0.95, energy=0.1)
        alice_conf = cast(float, _recommend(client, _ALICE, "shared-id")["confidence"])
        assert alice_conf > 0.5

        # bob's request against the SAME twin_id resolves to his own namespace —
        # a cold-start result identical to a brand-new id, not alice's trained one.
        bob_on_shared = _recommend(client, _BOB, "shared-id")
        bob_fresh = _recommend(client, _BOB, "bob-brand-new")
        assert bob_on_shared["confidence"] == bob_fresh["confidence"]
        assert bob_on_shared["confidence"] != alice_conf

    def test_foreign_recommendation_does_not_mutate_owner_twin(self, client: TestClient) -> None:
        _create(client, _ALICE, "mut-id", goal="relaxation", stress=0.9)
        _recommend(client, _ALICE, "mut-id")

        def alice_twin() -> vc.TwinProfile:
            svc = vc.get_ai_voice_compat_service()
            return next(
                p for p in svc._profiles.values() if p.twin_id == "mut-id" and p.owner == "alice"
            )

        before = dict(alice_twin().protocol_effectiveness)
        # bob hammers the same twin_id — alice's stored twin must be untouched.
        for _ in range(3):
            _recommend(client, _BOB, "mut-id")
        assert alice_twin().protocol_effectiveness == before

    def test_two_owners_hold_the_same_twin_id_independently(self, client: TestClient) -> None:
        _create(client, _ALICE, "dup", goal="relaxation", stress=0.95)
        _create(client, _BOB, "dup", goal="focus", energy=0.9)
        svc = vc.get_ai_voice_compat_service()
        owners = sorted(
            p.owner for p in svc._profiles.values() if p.twin_id == "dup" and p.owner is not None
        )
        assert owners == ["alice", "bob"]

    def test_owner_reads_own_twin(self, client: TestClient) -> None:
        _create(client, _ALICE, "mine", goal="relaxation", stress=0.9)
        rec = _recommend(client, _ALICE, "mine")
        assert rec["protocol"] == "binaural_relaxation"


class TestUnauthenticated:
    @pytest.mark.parametrize(
        "path",
        [
            "/api/v3/ai-voice/digital-twin/create",
            "/api/v3/ai-voice/digital-twin/some-id/recommend",
        ],
    )
    def test_anonymous_is_rejected(self, client: TestClient, path: str) -> None:
        r = client.post(path, json={"user_id": "x"})
        assert r.status_code == 401
