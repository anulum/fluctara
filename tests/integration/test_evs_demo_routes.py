# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The EVS demonstration scores a signal the server makes
"""``/api/v1/evs/demo/*`` take generator settings, never a reading.

A demonstration session starts on a synthetic resting baseline, scores one synthetic second per
step and ends with a summary. It needs no biometric choice, never touches the caller's own
scorer or another account's demonstration, refuses any extra field and answers 503 without the
native engine.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.evs as evs_module
from fluctara.api.v1.evs import EvsAccount
from fluctara.api.v1.privacy import reset_rights_store
from fluctara.evs.scorer import EVSScorer
from fluctara.platform.account_state import AccountState
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

START, STEP, STOP = "/api/v1/evs/demo/start", "/api/v1/evs/demo/step", "/api/v1/evs/demo/stop"


def _fresh_account() -> EvsAccount:
    """A new account state with a real scorer, as the server builds one."""
    return EvsAccount(EVSScorer())


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A private rights store (no choices given) and fresh EVS account states."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    monkeypatch.setattr(evs_module, "accounts", AccountState(_fresh_account))
    monkeypatch.setattr(evs_module, "demo_accounts", AccountState(_fresh_account))
    yield
    reset_rights_store()


def _as(user_id: str) -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _post(client: TestClient, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    """Post to a demonstration route and return its answer."""
    response = client.post(path, json=body)
    assert response.status_code == 200, response.text
    answer: dict[str, Any] = response.json()
    return answer


def _scores(client: TestClient, actual_hz: float, steps: int) -> list[float]:
    """Run ``steps`` demonstration seconds at ``actual_hz`` and return the scores."""
    snapshots = [
        _post(client, STEP, {"actual_hz": actual_hz, "step": n})["snapshot"]
        for n in range(1, steps + 1)
    ]
    return [snapshot["evs_score"] for snapshot in snapshots if snapshot is not None]


def test_a_session_without_any_choice_starts_steps_and_stops() -> None:
    """No choice is given; the session runs on a synthetic baseline and ends with a summary.

    The scorer's window is five seconds, so the first four steps only fill it; a later step is
    scored once the window is full and the scorer's update interval has passed.
    """
    client = _as("evs-demo-owner")
    started = _post(client, START, {"target_hz": 10.0})
    assert (started["source"], started["status"], started["target_hz"]) == (
        "synthetic",
        "running",
        10.0,
    )
    assert started["baseline"] is not None
    answers = [_post(client, STEP, {"actual_hz": 10.0, "step": n}) for n in range(1, 9)]
    assert {answer["source"] for answer in answers} == {"synthetic"}
    assert all(answer["snapshot"] is None for answer in answers[:4])
    assert any(answer["snapshot"] is not None for answer in answers[4:])
    stopped = _post(client, STOP)
    assert stopped["source"] == "synthetic"
    assert stopped["summary"]["total_snapshots"] >= 1


def test_on_target_rhythm_scores_above_an_off_target_one() -> None:
    """The real engine scores the synthetic rhythm: on target it rises above off target."""
    on, off = _as("evs-demo-on"), _as("evs-demo-off")
    _post(on, START, {"target_hz": 10.0})
    _post(off, START, {"target_hz": 10.0})
    on_scores, off_scores = _scores(on, 10.0, 8), _scores(off, 23.0, 8)
    assert on_scores and off_scores
    assert min(on_scores) > max(off_scores)


def test_the_demonstration_leaves_the_own_scorer_and_other_accounts_alone() -> None:
    """Demonstration windows never reach the caller's own scorer or another account's demo."""
    alice, bob = _as("evs-demo-alice"), _as("evs-demo-bob")
    _post(alice, START, {"target_hz": 10.0})
    _scores(alice, 10.0, 6)
    assert evs_module.accounts.pop("evs-demo-alice") is None  # no own scorer was made
    bob_summary = _post(bob, STOP)["summary"]
    alice_summary = _post(alice, STOP)["summary"]
    assert bob_summary != alice_summary


@pytest.mark.parametrize(
    ("path", "body"),
    [
        (START, {"target_hz": 10.0, "voltages": [0.1] * 4}),
        (STEP, {"actual_hz": 10.0, "step": 1, "voltages": [0.1] * 4}),
        (STEP, {"actual_hz": 10.0, "step": 1, "voltage": 0.1}),
    ],
    ids=["start-voltages", "step-voltages", "step-voltage"],
)
def test_a_reading_cannot_ride_along(path: str, body: dict[str, Any]) -> None:
    """Any field beyond the generator settings is refused before a scorer is made."""
    assert _as("evs-demo-extra").post(path, json=body).status_code == 422
    assert evs_module.demo_accounts.pop("evs-demo-extra") is None


@pytest.mark.parametrize(
    ("path", "body"),
    [
        (START, {"target_hz": 0.0}),
        (START, {"target_hz": 150.0}),
        (STEP, {"actual_hz": 10.0, "step": 0}),
        (STEP, {"actual_hz": -1.0, "step": 1}),
    ],
    ids=["target-zero", "target-high", "step-zero", "rhythm-negative"],
)
def test_settings_outside_their_ranges_are_refused(path: str, body: dict[str, Any]) -> None:
    """Rhythms above 0 and at most 100 Hz, steps from 1."""
    assert _as("evs-demo-range").post(path, json=body).status_code == 422


def test_without_the_engine_every_demonstration_route_answers_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When no scorer can be built, the demonstration says the engine is unavailable."""

    def unavailable() -> EvsAccount:
        raise RuntimeError("EVSScorer requires the compiled Rust extension")

    monkeypatch.setattr(evs_module, "demo_accounts", AccountState(unavailable))
    client = _as("evs-demo-no-engine")
    for path, body in (
        (START, {"target_hz": 10.0}),
        (STEP, {"actual_hz": 10.0, "step": 1}),
        (STOP, None),
    ):
        response = client.post(path, json=body)
        assert response.status_code == 503, path
        assert response.json()["detail"] == "Rust engine not available"
