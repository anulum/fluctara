# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The biometrics demonstration lab analyses a signal the server makes
"""``POST /api/v1/biometrics/demo/step`` takes generator settings, never a reading.

It needs no biometric choice, keeps its intervals apart from the caller's own HRV buffer and
from other accounts, refuses any extra field (so a reading cannot ride along), and answers 503
without the native engine like the reading routes.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import fluctara.api.v1.biometrics as biometrics_module
from fluctara.api.v1.privacy import reset_rights_store
from fluctara.biometrics.demo_signals import simulated_rr_interval
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET

# Give every case a private rights store. Opening it records no choice.
pytestmark = pytest.mark.usefixtures("grant_biometrics")

DEMO = "/api/v1/biometrics/demo/step"


type LabClient = Callable[[str], TestClient]


@pytest.fixture
def lab_client(app: FastAPI) -> Iterator[LabClient]:
    """Start without grants and release only the accounts created by this case."""
    reset_rights_store()
    clients: dict[str, TestClient] = {}

    def as_user(user_id: str) -> TestClient:
        """Sign in as a lab user on the same application as the other accounts."""
        client = TestClient(app)
        clients[user_id] = client
        client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
        return client

    try:
        yield as_user
    finally:
        with Session() as db:
            for user, client in clients.items():
                client.close()
                biometrics_module.demo_analyzers.discard(user)
                biometrics_module.forget_biometric_buffers(user, db)


def _step(client: TestClient, step: int, **fields: Any) -> dict[str, Any]:
    """Run one lab step and return its answer."""
    body = {"coherence": 0.8, "step": step, "brain_hz": 10.0, **fields}
    response = client.post(DEMO, json=body)
    assert response.status_code == 200, response.text
    answer: dict[str, Any] = response.json()
    return answer


def test_a_step_without_any_choice_analyses_the_synthetic_signal(lab_client: LabClient) -> None:
    """No choice is given, yet the lab answers, marked synthetic, with the generated interval."""
    client = lab_client("demo-lab-owner")
    first = _step(client, 1, restart=True)
    assert first["source"] == "synthetic"
    assert first["rr_ms"] == pytest.approx(simulated_rr_interval(0.8, 1))
    assert first["buffer_len"] == 1
    assert first["hrv"] is None
    assert set(first["band_powers"]) >= {"delta", "theta", "alpha", "beta", "gamma"}
    assert first["peak_hz"] == pytest.approx(10.0, abs=1.5)
    assert isinstance(first["has_artifact"], bool)


def test_steps_fill_the_demo_buffer_and_restart_empties_it(lab_client: LabClient) -> None:
    """Thirty steps give HRV metrics; a restart starts a new buffer."""
    client = lab_client("demo-lab-buffer")
    answers = [_step(client, step, restart=step == 1) for step in range(1, 31)]
    assert [a["buffer_len"] for a in answers] == list(range(1, 31))
    assert answers[-1]["hrv"] is not None
    assert answers[-1]["hrv"]["psd_scale"] == "parseval_one_sided_hann_v2"
    assert _step(client, 1, restart=True)["buffer_len"] == 1


def test_the_lab_leaves_the_own_buffer_and_other_accounts_alone(lab_client: LabClient) -> None:
    """Demo intervals never reach the caller's HRV buffer or another account's lab."""
    alice, bob = lab_client("demo-lab-alice"), lab_client("demo-lab-bob")
    for step in range(1, 6):
        _step(alice, step, restart=step == 1)
    assert (
        bob.post(DEMO, json={"coherence": 0.2, "step": 1, "brain_hz": 6.0}).json()["buffer_len"]
        == 1
    )
    assert biometrics_module._windows.pop("demo-lab-alice") is None  # no own buffer was made


@pytest.mark.parametrize(
    "extra",
    [{"rr_ms": 812.0}, {"signal": [0.0] * 64}, {"hrv_signal": [800.0] * 4}],
    ids=["interval", "eeg", "hrv-series"],
)
def test_a_reading_cannot_ride_along(lab_client: LabClient, extra: dict[str, Any]) -> None:
    """Any field beyond the generator settings is refused before anything is analysed."""
    client = lab_client("demo-lab-extra")
    body = {"coherence": 0.5, "step": 1, "brain_hz": 10.0, **extra}
    assert client.post(DEMO, json=body).status_code == 422
    assert biometrics_module.demo_analyzers.pop("demo-lab-extra") is None


@pytest.mark.parametrize(
    "body",
    [
        {"coherence": 1.5, "step": 1, "brain_hz": 10.0},
        {"coherence": 0.5, "step": 0, "brain_hz": 10.0},
        {"coherence": 0.5, "step": 1, "brain_hz": 0.0},
    ],
    ids=["coherence", "step", "brain-hz"],
)
def test_settings_outside_their_ranges_are_refused(
    lab_client: LabClient, body: dict[str, Any]
) -> None:
    """Coherence 0–1, steps from 1 and a positive rhythm."""
    assert lab_client("demo-lab-range").post(DEMO, json=body).status_code == 422


def test_lab_restart_keeps_live_readings(
    lab_client: LabClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Demo use cannot grant access to live inputs, and a lab restart cannot erase them."""
    client = lab_client("demo-lab-live")
    assert _step(client, 1)["buffer_len"] == 1
    add = "/api/v1/biometrics/hrv/add"
    denied = client.post(add, json={"rr_ms": 810.0})
    assert denied.status_code == 403
    assert denied.json()["detail"]["reason"] == "missing_grant"
    grant_biometrics("demo-lab-live")
    for count, rr in enumerate((810.0, 820.0), 1):
        response = client.post(add, json={"rr_ms": rr})
        assert response.status_code == 200
        assert response.json() == {"buffer_len": count}
    assert _step(client, 2)["buffer_len"] == 2
    assert _step(client, 1, restart=True)["buffer_len"] == 1
    live = client.get("/api/v1/biometrics/hrv/analyze")
    assert live.status_code == 200
    assert live.json() == {"status": "insufficient_data", "buffer_len": 2}
