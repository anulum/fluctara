# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SSGF compatibility request integrity
"""Exercise rejected edits and phase resolution through the authenticated V3 API."""

from __future__ import annotations

import math
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")

_URL = "/api/v3/ssgf"


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    """Keep a signed account on one ASGI lifespan across requests."""
    with TestClient(create_app(), raise_server_exceptions=False) as session:
        token = create_token("ssgf-inputs", _AUTH_SECRET)
        session.headers["Authorization"] = f"Bearer {token}"
        yield session


@pytest.mark.parametrize(
    ("route", "payload"),
    [
        ("init", {"seed": 10**350}),
        ("init", {"seed": 2**64}),
        ("init", {"seed": -1}),
        ("init", {"seed": True}),
        ("init", {"N": "12"}),
        ("init", {"n_micro": True}),
        ("init", {"lr_z": True}),
        ("init", {"sigma_g": "0.2"}),
        ("init", {"pgbo_enabled": 1}),
        ("init", {"tcbo_enabled": "false"}),
        ("init", {"decoder": "   "}),
        ("init", {"decoder": "a" * 65}),
        ("init", {"n": 32}),
        ("step", {"n_steps": True}),
        ("step", {"n_steps": "3"}),
        ("step", {"steps": 3}),
    ],
)
def test_rejection_preserves_session(
    client: TestClient, route: str, payload: dict[str, object]
) -> None:
    """A refused command must leave the last successful snapshot usable."""
    assert (
        client.post(f"{_URL}/init", json={"seed": 9, "N": 6, "pgbo_enabled": False}).status_code
        == 200
    )
    before = client.post(f"{_URL}/step", json={"n_steps": 3}).json()
    reply = client.post(f"{_URL}/{route}", json=payload)
    state = client.get(f"{_URL}/state")
    assert (reply.status_code, state.status_code) == (422, 200)
    assert state.json() == before
    assert client.get(f"{_URL}/costs").json() == before["costs"]
    assert client.post(f"{_URL}/step", json={"n_steps": 1}).json()["step"] == 4


@pytest.mark.parametrize("seed", [0, 42, 2**64 - 1])
def test_single_step_advances_even_at_seed_limit(client: TestClient, seed: int) -> None:
    """Compare consecutive samples with an independent angle addition identity."""
    body = client.post(f"{_URL}/init", json={"seed": seed, "N": 2}).json()["state"]
    after = client.post(f"{_URL}/step", json={"n_steps": 1}).json()
    # The multiple of 2**32 and remaining integer both fit binary64 exactly.
    high, low = divmod(seed, 10 * 2**32)
    a = float(high * 2**32)
    for index, snapshot in enumerate((body, after)):
        b = (low + index) / 10
        expected = math.pi * (math.sin(a) * math.cos(b) + math.cos(a) * math.sin(b))
        assert snapshot["theta"][0] == pytest.approx(expected, abs=1e-6, rel=0)
    assert body["theta"] != after["theta"]


def test_parallel_steps_match_one_batch(client: TestClient) -> None:
    """Each successful write owns one position in the account trajectory."""
    assert client.post(f"{_URL}/init", json={}).status_code == 200

    def advance(_: int) -> int:
        """Submit one real request on the shared authenticated connection pool."""
        return int(client.post(f"{_URL}/step", json={"n_steps": 1}).json()["step"])

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sorted(pool.map(advance, range(8))) == list(range(1, 9))
    final = client.get(f"{_URL}/state").json()
    assert client.post(f"{_URL}/init", json={}).status_code == 200
    assert final == client.post(f"{_URL}/step", json={"n_steps": 8}).json()
