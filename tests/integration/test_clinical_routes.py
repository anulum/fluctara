# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Clinical Routes

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.clinical as clinical_mod
import fluctara.api.v1.intelligence as intelligence_mod
from fluctara.clinical.outcomes import OutcomeTracker
from fluctara.intelligence.recommender import ProtocolRecommender
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _fresh_client() -> TestClient:
    clinical_mod._tracker = OutcomeTracker(":memory:")
    intelligence_mod._tracker = clinical_mod._tracker
    intelligence_mod._recommender = ProtocolRecommender()
    c = TestClient(create_app())
    _tok = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_tok}"
    return c


@pytest.fixture(autouse=True)
def _undo_fresh_client_aliases() -> Iterator[None]:
    """Remove the shared in-memory tracker ``_fresh_client`` leaves behind.

    The helper points both singletons at one object. A later
    ``reset_outcome_tracker`` closes that object and clears only the clinical
    global, so the intelligence singleton kept a closed connection.
    """
    saved_clinical = clinical_mod._tracker
    saved_intelligence = intelligence_mod._tracker
    saved_recommender = intelligence_mod._recommender
    yield
    installed: list[OutcomeTracker] = []
    for tracker in (clinical_mod._tracker, intelligence_mod._tracker):
        if (
            tracker is not None
            and tracker is not saved_clinical
            and tracker is not saved_intelligence
            and tracker not in installed
        ):
            installed.append(tracker)
    for tracker in installed:
        if not tracker.is_closed():
            tracker.close()
    clinical_mod._tracker = saved_clinical
    intelligence_mod._tracker = saved_intelligence
    intelligence_mod._recommender = saved_recommender


@pytest.fixture(autouse=True)
def _biometric_choice_given(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests exercise outcomes; the biometric choice has its own tests."""
    monkeypatch.setattr("fluctara.api.v1.clinical.require_biometric_choice", lambda user_id: None)


def test_record_outcome() -> None:
    client = _fresh_client()
    r = client.post(
        "/api/v1/clinical/record",
        json={"protocol_id": "instant_calm", "duration_s": 600.0, "evs_grade": "B"},
    )
    assert r.status_code == 200
    assert r.json()["protocol_id"] == "instant_calm"


def test_list_outcomes() -> None:
    client = _fresh_client()
    client.post(
        "/api/v1/clinical/record",
        json={"protocol_id": "instant_calm", "duration_s": 300.0},
    )
    r = client.get("/api/v1/clinical/outcomes")
    assert r.status_code == 200
    assert len(r.json()["outcomes"]) == 1


def test_fhir_resource() -> None:
    client = _fresh_client()
    rec = client.post(
        "/api/v1/clinical/record",
        json={"protocol_id": "x", "duration_s": 100.0},
    ).json()
    r = client.get(f"/api/v1/clinical/fhir/{rec['session_id']}")
    assert r.status_code == 200
    assert r.json()["resourceType"] == "Observation"


def test_compliance() -> None:
    client = _fresh_client()
    r = client.get("/api/v1/clinical/compliance")
    assert r.status_code == 200
    assert r.json()["total_sessions"] == 0


def test_recommend_empty_history() -> None:
    client = _fresh_client()
    r = client.get("/api/v1/intelligence/recommend")
    assert r.status_code == 200
    assert len(r.json()["recommendations"]) >= 1


def test_insights_not_found() -> None:
    client = _fresh_client()
    r = client.get("/api/v1/intelligence/insights/nonexistent")
    assert r.status_code == 404


def test_recorded_outcomes_survive_a_restart_and_reach_intelligence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Outcomes live beside the ORM database: a restart keeps them, intelligence reads them."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setattr(clinical_mod, "_tracker", None)
    monkeypatch.setattr(intelligence_mod, "_tracker", None)
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token('durable', _AUTH_SECRET)}"
    recorded = client.post(
        "/api/v1/clinical/record", json={"protocol_id": "alpha_relax", "duration_s": 600}
    )
    assert recorded.status_code == 200, recorded.text
    session_id = recorded.json()["session_id"]

    assert clinical_mod._tracker is not None
    clinical_mod._tracker.close()
    monkeypatch.setattr(clinical_mod, "_tracker", None)
    listed = client.get("/api/v1/clinical/outcomes").json()["outcomes"]
    assert [outcome["session_id"] for outcome in listed] == [session_id]

    intelligence = intelligence_mod._lazy_tracker()
    assert intelligence.get(session_id, user_id="durable") is not None
    assert clinical_mod._tracker is not None
    clinical_mod._tracker.close()
    intelligence.close()
