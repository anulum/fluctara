# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Native immersive session contracts
"""Exercise cold catalogue access, authenticated sessions and audio calculations."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1.immersive import erase_user_data, list_journeys
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET

_ROOT = "/api/v1/immersive"


def _client(app: FastAPI, uid: str) -> TestClient:
    """Send requests under a distinct signed account."""
    return TestClient(app, headers={"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"})


def test_concurrent_catalogue_access() -> None:
    """Simultaneous requests must return journey IDs from the same suite."""
    barrier = Barrier(12, timeout=120)

    def fetch() -> tuple[str, ...]:
        """Synchronise at the public handler boundary before reading IDs."""
        barrier.wait()
        return tuple(j["journey_id"] for j in list_journeys()["journeys"])

    with ThreadPoolExecutor(max_workers=barrier.parties) as pool:
        futures = [pool.submit(fetch) for _ in range(barrier.parties)]
        results = [future.result() for future in futures]
    assert results[0] and len(set(results)) == 1


@pytest.mark.parametrize("field", ["noise", "spatial"])
@pytest.mark.parametrize("number", ["1e999", "-1e999", "NaN"])
def test_invalid_setting_cannot_poison_history(app: FastAPI, field: str, number: str) -> None:
    """Even an overflowing number inside a list is refused before storage."""
    uid = uuid4().hex
    client = _client(app, uid)
    try:
        before = client.post(f"{_ROOT}/sessions/start", json={}).json()
        body = '{"' + field + '":{"layers":[{"gain":' + number + "}]}}"
        response = client.post(
            f"{_ROOT}/sessions/start", content=body, headers={"Content-Type": "application/json"}
        )
        assert response.status_code == 422
        assert client.get(f"{_ROOT}/sessions").json() == {"sessions": [before]}
    finally:
        erase_user_data(uid)


def test_journey_session_lifecycle(app: FastAPI) -> None:
    """A caller can resume listing their own settings while another account is active."""
    alice, bob = uuid4().hex, uuid4().hex
    first, second = _client(app, alice), _client(app, bob)
    journeys = first.get(f"{_ROOT}/journeys").json()["journeys"]
    journey = journeys[0]["journey_id"]
    assert second.get(f"{_ROOT}/journeys/{journey}").json() == journeys[0]
    assert first.get(f"{_ROOT}/journeys/absent").status_code == 404
    spatial = {"waypoints": [[0, 45.5], [12, -5]], "enabled": True}
    noise = {"color": "brown", "layers": [None, {"gain": 0.25}]}
    settings = {"journey_id": journey, "noise": noise, "spatial": spatial}
    try:
        own = first.post(f"{_ROOT}/sessions/start", json=settings).json()
        assert own["journey_id"] == journey and own["ended_at"] is None
        assert own["noise_config"] == noise and own["spatial_config"] == spatial
        other = second.post(f"{_ROOT}/sessions/start", json={}).json()
        stop = f"{_ROOT}/sessions/{own['session_id']}/stop"
        assert second.post(stop).status_code == 404
        assert first.get(f"{_ROOT}/sessions?limit=1").json() == {"sessions": [own]}
        ended = first.post(stop).json()
        assert ended["ended_at"] >= own["started_at"]
        assert first.get(f"{_ROOT}/sessions").json() == {"sessions": [ended]}
        assert erase_user_data(alice) == 1
        assert erase_user_data(alice) == 0
        assert first.post(stop).status_code == 404
        assert first.get(f"{_ROOT}/sessions").json() == {"sessions": []}
        assert second.get(f"{_ROOT}/sessions").json() == {"sessions": [other]}
    finally:
        erase_user_data(alice)
        erase_user_data(bob)


def test_noise_and_spatial_preview(client: TestClient) -> None:
    """Check noise preview statistics and the direction of binaural attenuation."""
    types = client.get(f"{_ROOT}/noise/types").json()["types"]
    assert {row["color"] for row in types} == {"white", "pink", "brown", "blue", "violet", "grey"}
    for row in types:
        payload = {"color": row["color"], "duration_s": 0.1, "amplitude": 0.5}
        stats = client.post(f"{_ROOT}/noise/generate", json=payload).json()
        assert stats["color"] == row["color"] and stats["samples"] == 4410
        assert 0 < stats["rms"] <= stats["peak"] == pytest.approx(0.5)
    gains = client.post(f"{_ROOT}/spatial/compute", json={"azimuth": 90, "distance": 2}).json()
    assert gains["gain_l"] < gains["gain_r"] == 0.5
    assert gains["itd_us"] == 650 and gains["ild_db"] == 10
