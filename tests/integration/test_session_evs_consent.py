# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session score consent and withdrawal
"""Verify owner-scoped session scores through the real session and privacy APIs."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from fluctara.api.v1.sessions import get_store
from fluctara.db.engine import get_engine
from fluctara.db.models import GenericStore
from fluctara.intelligence.arsis import ARSISService, reset_arsis_service
from fluctara.intelligence.arsis_observations import ScoreSource
from fluctara.intelligence.persistence import OptimizerOutcomeStore
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.platform.user_store_provider import service_auth_cleanup


@pytest.fixture(autouse=True)
def retire_test_stores(request: pytest.FixtureRequest) -> None:
    """Close account stores opened by this test while preserving existing providers."""
    request.addfinalizer(service_auth_cleanup())


def _auth(user: str) -> dict[str, str]:
    """Authenticate a disposable session owner."""
    return {"Authorization": f"Bearer {create_token(user, get_auth_secret())}"}


def test_session_score_choice(client: TestClient, grant_biometrics: Callable[[str], None]) -> None:
    """Keep ordinary progress independent and reject the entire score update without consent."""
    owner = _auth("evs-owner")
    created = client.post("/api/v1/sessions", headers=owner, json={"protocol_id": "alpha"})
    path = "/api/v1/sessions/" + created.json()["id"]
    assert client.patch(path, headers=owner, json={"duration_s": 60}).status_code == 200
    for field, value in (("evs_grade", "F"), ("evs_peak", 0.0), ("evs_avg", 0.0)):
        response = client.patch(path, headers=owner, json={"duration_s": 91, field: value})
        assert response.status_code == 403
        assert response.json()["detail"]["code"] == "privacy_choice_required"
    assert client.get(path, headers=owner).json()["duration_s"] == 60
    grant_biometrics("evs-owner")
    assert client.patch(path, headers=owner, json={"evs_peak": 88}).status_code == 200
    denied = client.post(
        "/api/v1/privacy/consent",
        headers=owner,
        json={"purpose": "PUR-BIOMETRIC", "granted": False},
    )
    assert denied.status_code == 200
    kept = client.get(path, headers=owner).json()
    assert kept["evs_peak"] is None
    assert kept["duration_s"] == 60
    assert kept["protocol_id"] == "alpha"
    assert client.patch(path, headers=owner, json={"evs_peak": 88}).status_code == 403


@pytest.fixture
def durable_arsis(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Exercise a real profile restart even when the default sibling stores use memory."""
    reset_arsis_service()
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "main.sqlite"))
    try:
        yield
    finally:
        reset_arsis_service()


@pytest.mark.usefixtures("durable_arsis")
def test_session_learning_retention(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Erase only the supplied score even when a direct reward has the same value and arm."""
    user = "evs-retention"
    auth = _auth(user)
    grant_biometrics(user)
    base = "/api/v1/sessions"
    legacy = get_store().create(protocol_id="alpha")
    assert (
        client.patch(f"{base}/{legacy.id}", headers=auth, json={"evs_peak": 70}).status_code == 404
    )
    sid = client.post(base, headers=auth, json={"protocol_id": "alpha"}).json()["id"]
    path = f"{base}/{sid}"
    sample = {"t_s": 1.0, "target_hz": 10.0, "intensity": 0.6, "eeg_alpha": 0.55}
    assert client.post(path + "/recording", headers=auth, json={"samples": [sample]}).is_success
    score = {"duration_s": 600, "evs_avg": 82, "evs_peak": 90, "evs_grade": "B"}
    assert client.patch(path, headers=auth, json=score).is_success
    assert client.post(
        "/api/v1/arsis/effectiveness",
        headers=auth,
        json={"goal_or_protocol": "focus", "score": 0.0},
    ).is_success
    arm = {"beat_frequency": 10.0, "modulation_depth": 0.6}
    assert client.post(
        "/api/v1/intelligence/optimize/outcome",
        headers=auth,
        json={"params": arm, "reward": 0.82},
    ).is_success
    with Session(get_engine()) as db:
        rows = OptimizerOutcomeStore(db).history(user, "maximize_entrainment")
        assert {r["source"] for r in rows} == {"direct", "session_evs"}
        assert all(r["params"] == arm and r["reward"] == 0.82 for r in rows)
    optimize = "/api/v1/intelligence/optimize"
    assert client.post(optimize, headers=auth, json={}).json()["observed_sessions"] == 2
    assert client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC", headers=auth).is_success
    assert client.post(optimize, headers=auth, json={}).json()["observed_sessions"] == 1
    reset_arsis_service()
    grant_biometrics(user)
    saved = client.get(path, headers=auth).json()
    assert saved["duration_s"] == 600
    assert all(saved[key] is None for key in ("evs_avg", "evs_peak", "evs_grade"))
    assert "intelligence_fed" not in saved["state"]
    stats = client.get(f"/api/v1/arsis/user/{user}/stats", headers=auth).json()
    assert stats["score_summaries"]["session_evs"]["samples"] == 0
    assert stats["score_summaries"]["user_rating"] == {"samples": 1, "mean": 0.0}
    with Session(get_engine()) as db:
        (direct,) = OptimizerOutcomeStore(db).history(user, "maximize_entrainment")
        assert direct["source"] == "direct"


def test_historical_optimiser_rewards(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Remove only this owner's exact historical EVS format, including both bounds."""
    user = "evs-legacy"
    other = "evs-unrelated"
    grant_biometrics(user)
    auth = _auth(user)
    params = {"beat_frequency": 10.0, "modulation_depth": 0.7}
    goal = "maximize_entrainment"
    old = {"goal": goal, "user_id": user, "reward": 0.0, "params": params}
    examples = {
        "zero": old,
        # Pass a whole page with no removals after the first deletion. Offset
        # pagination would miss the final reward as earlier rows disappear.
        **{f"manual-{i}": {**old, "source": "direct"} for i in range(256)},
        "one": {**old, "reward": 1.0},
        "direct": {**old, "source": "direct"},
        "other": {**old, "user_id": other},
        "different": {**old, "goal": "deep_state"},
        "extra": {**old, "notes": "ordinary reward"},
        "custom": {**old, "params": {**params, "volume": 0.5}},
        "high": {**old, "reward": 1.01},
        "negative": {**old, "reward": -0.1},
        "integer": {**old, "params": {**params, "beat_frequency": 10}},
        "mismatched": {**old, "user_id": other},
    }
    with Session(get_engine()) as db:
        for name, value in examples.items():
            db.add(
                GenericStore(
                    engine="intelligence_optimizer",
                    entity_type="outcome",
                    entity_id=f"legacy-evs-{name}",
                    user_id=other if name == "other" else user,
                    data_json=json.dumps(value),
                )
            )
        db.commit()
    assert client.post(
        "/api/v1/intelligence/optimize", headers=auth, json={"goal": goal}
    ).is_success
    assert client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC", headers=auth).is_success
    with Session(get_engine()) as db:
        stored = db.query(GenericStore).filter(
            GenericStore.engine == "intelligence_optimizer",
            GenericStore.entity_id.startswith("legacy-evs-"),
        )
        assert {
            row.entity_id.removeprefix("legacy-evs-"): json.loads(row.data_json) for row in stored
        } == {k: v for k, v in examples.items() if k not in {"zero", "one"}}


def test_concurrent_preferences_preserve_withdrawal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two independent SQLite writers must keep preferences without reviving a score."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "main.sqlite"))
    first, second = ARSISService(), ARSISService()
    account = "evs-writers"
    ready = Barrier(2, timeout=120)

    def change_preferences() -> None:
        """Update scheduling preferences from a service holding an earlier profile."""
        ready.wait()
        first.update_preferences(account, preferred_goals=["focus"])

    try:
        first.record_effectiveness(
            account, "focus", 0.7, source=ScoreSource.SESSION_EVS, source_ref="night"
        )
        assert second.get_user_stats(account)["score_summaries"]["session_evs"]["samples"] == 1
        with ThreadPoolExecutor(max_workers=1) as pool:
            changed = pool.submit(change_preferences)
            ready.wait()
            assert second.forget_session_scores(account) == 1
            changed.result(timeout=120)
        assert first.forget_session_scores(account) == 0
        assert first.forget_session_scores("missing") == 0
        for service in (first, second):
            exported = service.export_user(account)
            assert exported is not None
            assert exported["score_observations"] == []
            assert exported["preferred_goals"] == ["focus"]
    finally:
        first.close()
        second.close()
