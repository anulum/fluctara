# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The theta–gamma demonstration measures a signal the server makes
"""``POST /api/v1/protocols/theta-gamma/demo/pac`` takes generator settings, never a reading.

It needs a signed-in caller but no biometric choice, measures with the same estimator as the
reading route (the same signal gives the same result there), shows more coupling when the
settings ask for more, and refuses any extra field.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import reset_rights_store
from fluctara.biometrics.demo_signals import coupled_theta_gamma
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

DEMO = "/api/v1/protocols/theta-gamma/demo/pac"


@pytest.fixture(autouse=True)
def _no_choices(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A private rights store in which the caller has given no choice."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    yield
    reset_rights_store()


@pytest.fixture
def client() -> TestClient:
    """A client signed in as an account without choices."""
    signed_in = TestClient(create_app())
    token = create_token("pac-demo-owner", _AUTH_SECRET)
    signed_in.headers["Authorization"] = f"Bearer {token}"
    return signed_in


def _measure(client: TestClient, coupling: float) -> dict[str, Any]:
    """Measure the demonstration at 6/40 Hz with ``coupling``."""
    response = client.post(DEMO, json={"theta_hz": 6.0, "gamma_hz": 40.0, "coupling": coupling})
    assert response.status_code == 200, response.text
    answer: dict[str, Any] = response.json()
    return answer


def test_the_demonstration_answers_without_a_choice_and_marks_itself(client: TestClient) -> None:
    """A signed-in caller with no choice gets a synthetic measurement."""
    answer = _measure(client, 0.7)
    assert answer["source"] == "synthetic"
    assert {"modulation_index", "preferred_phase", "coupling_strength"} <= set(answer)


def test_more_coupling_in_the_settings_measures_as_more_coupling(client: TestClient) -> None:
    """The estimator sees the generator's coupling: full coupling beats none."""
    assert _measure(client, 1.0)["modulation_index"] > _measure(client, 0.0)["modulation_index"]


def test_the_same_signal_measures_the_same_on_the_reading_route(client: TestClient) -> None:
    """The demonstration is the reading route's estimator on the server-made signal.

    The reading route needs the biometric choice, so the caller gives it first.
    """
    given = client.post(
        "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": True}
    )
    assert given.status_code == 200, given.text
    demo = _measure(client, 0.6)
    signal = coupled_theta_gamma(6.0, 40.0, 0.6, 256.0, 1024)
    reading = client.post(
        "/api/v1/protocols/theta-gamma/pac",
        json={
            "signal": signal,
            "sample_rate": 256.0,
            "theta_hz": 6.0,
            "gamma_hz": 40.0,
            "bandwidth": 10.0,
        },
    )
    assert reading.status_code == 200, reading.text
    assert {key: demo[key] for key in reading.json()} == pytest.approx(reading.json())


def test_a_reading_cannot_ride_along(client: TestClient) -> None:
    """A signal or any other field beyond the settings is refused."""
    body = {"theta_hz": 6.0, "gamma_hz": 40.0, "coupling": 0.5, "signal": [0.0] * 64}
    assert client.post(DEMO, json=body).status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {"theta_hz": 0.0, "gamma_hz": 40.0, "coupling": 0.5},
        {"theta_hz": 13.0, "gamma_hz": 40.0, "coupling": 0.5},
        {"theta_hz": 6.0, "gamma_hz": 101.0, "coupling": 0.5},
        {"theta_hz": 6.0, "gamma_hz": 40.0, "coupling": 1.5},
    ],
    ids=["theta-zero", "theta-high", "gamma-high", "coupling-high"],
)
def test_settings_outside_their_ranges_are_refused(
    client: TestClient, body: dict[str, Any]
) -> None:
    """Theta up to 12 Hz, gamma up to 100 Hz, coupling 0–1."""
    assert client.post(DEMO, json=body).status_code == 422


def test_the_demonstration_needs_a_signed_in_caller() -> None:
    """Without a token the route answers 401."""
    anonymous = TestClient(create_app())
    response = anonymous.post(DEMO, json={"theta_hz": 6.0, "gamma_hz": 40.0, "coupling": 0.5})
    assert response.status_code == 401
