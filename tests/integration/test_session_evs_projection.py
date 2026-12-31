# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Optional score projections on protocol recommendations
"""Request a projection using actual sessions, consent decisions and account clocks."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1 import clinical, intelligence
from fluctara.clinical.outcomes import OutcomeTracker
from fluctara.db.sessions import SessionStore
from fluctara.intelligence.optimizer import PARAM_RANGES
from fluctara.platform.auth import create_token, get_auth_secret
from tests.account_clock import create_clock_account, set_local_hour
from tests.recording_store_support import recording_files

_RECOMMEND = "/api/v1/intelligence/recommend"
_SESSIONS = "/api/v1/sessions"
_CONSENT = "/api/v1/privacy/consent"
_BOTH = ("PUR-BIOMETRIC", "PUR-PERSONALISE")


@pytest.fixture(autouse=True)
def _files(tmp_path: Path, orm_tenant_storage: object) -> Iterator[None]:
    """Run both outcome readers and the session routes against real private files."""
    previous = clinical._tracker, intelligence._tracker
    with (
        closing(SessionStore(tmp_path / "sessions.db")) as sessions,
        recording_files(tmp_path, sessions),
        closing(OutcomeTracker(str(tmp_path / "outcomes.db"))) as tracker,
    ):
        clinical._tracker = intelligence._tracker = tracker
        try:
            yield
        finally:
            clinical._tracker, intelligence._tracker = previous


def _account(app: FastAPI, *purposes: str) -> TestClient:
    """Give an authenticated account its own clock and only the requested choices."""
    owner = create_clock_account()
    set_local_hour(owner, datetime.now(UTC).hour, 14)
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(owner, get_auth_secret())}"
    for purpose in purposes:
        _grant(client, purpose)
    return client


def _grant(client: TestClient, purpose: str) -> None:
    """Grant one processing purpose through the public route."""
    reply = client.post(_CONSENT, json={"purpose": purpose, "granted": True})
    assert reply.status_code == 200, reply.text


def _complete(client: TestClient, score: float, grade: str = "A") -> str:
    """Complete an attributed session without a recording or a device claim."""
    opened = client.post(_SESSIONS, json={"protocol_id": "gamma"})
    assert opened.status_code == 200
    path = f"{_SESSIONS}/{opened.json()['id']}"
    result = client.patch(path, json={"evs_avg": score, "duration_s": 900, "evs_grade": grade})
    assert result.status_code == 200, result.text
    return path


def _recommend(client: TestClient, minutes: int = 15, limit: int = 5) -> list[dict[str, Any]]:
    """Read the same ranked list with the requested projection horizon."""
    reply = client.get(_RECOMMEND, params={"projection_minutes": minutes, "limit": limit})
    assert reply.status_code == 200, reply.text
    rows: list[dict[str, Any]] = reply.json()["recommendations"]
    return rows


def test_projection_requires_both_choices_but_the_original_response_does_not(app: FastAPI) -> None:
    """The explicit option alone needs permission to derive a personal score."""
    anonymous = TestClient(app)
    params = {"projection_minutes": 15}
    assert anonymous.get(_RECOMMEND, params=params).status_code == 401
    user = _account(app)
    ordinary = user.get(_RECOMMEND)
    assert ordinary.status_code == 200
    assert ordinary.json() == {
        "recommendations": [
            {"protocol_id": "instant_calm", "reason": "First session default", "confidence": 0.9}
        ]
    }
    for purpose in _BOTH:
        refused = user.get(_RECOMMEND, params=params)
        assert refused.status_code == 403
        detail = refused.json()["detail"]
        assert detail["code"] == "privacy_choice_required"
        assert detail["purpose"] == purpose
        assert detail["reason"] == "missing_grant"
        _grant(user, purpose)
    assert _recommend(user)[0]["evs_projection"] is None


def test_advertised_duration_matches_the_protocol_optimiser() -> None:
    """The optional query and the training window share the supported duration range."""
    schema_app = FastAPI()
    schema_app.include_router(intelligence.router)
    endpoint = schema_app.openapi()["paths"][_RECOMMEND]["get"]
    query = {p["name"]: p for p in endpoint["parameters"] if p["in"] == "query"}
    assert "projection_minutes" in query
    minutes = query["projection_minutes"]
    assert minutes["required"] is False
    options = minutes["schema"]["anyOf"]
    numeric = next(option for option in options if option["type"] == "number")
    assert (numeric["minimum"], numeric["maximum"]) == PARAM_RANGES["session_duration_min"]


@pytest.mark.parametrize("minutes", ["0", "4.99", "60.01", "nan", "inf"])
def test_unsupported_projection_minutes_are_refused(app: FastAPI, minutes: str) -> None:
    """Invalid horizons cannot enter the model."""
    result = _account(app, *_BOTH).get(_RECOMMEND, params={"projection_minutes": minutes})
    assert result.status_code == 422


def test_unknown_and_reported_zero_remain_distinct(app: FastAPI) -> None:
    """Unscored sessions and a clinical default zero are not observed session scores."""
    client = _account(app, *_BOTH)
    plain = client.post("/api/v1/clinical/record", json={"protocol_id": "gamma", "duration_s": 900})
    assert plain.status_code == 200 and plain.json()["evs_avg"] == 0.0
    assert client.post(_SESSIONS, json={"protocol_id": "gamma"}).json()["evs_avg"] is None
    assert _recommend(client)[0]["evs_projection"] is None
    path = _complete(client, 0.0, "F")
    assert client.get(path).json()["evs_avg"] == 0
    projection = _recommend(client, minutes=5)[0]["evs_projection"]
    assert projection["history_count"] == 1
    assert projection["duration_min"] == 5
    assert projection["kind"] == "uncalibrated_session_evs"
    assert 0 <= projection["predicted_evs"] <= 100
    assert client.delete(path).json() == {"status": "deleted"}
    assert _recommend(client)[0]["evs_projection"] is None


def test_invalid_calendar_date_cannot_evict_the_last_score(app: FastAPI, tmp_path: Path) -> None:
    """A malformed stored date must leave the latest valid score available through HTTP."""
    client = _account(app, *_BOTH)
    first = _complete(client, 75)
    second = _complete(client, 80)
    with closing(sqlite3.connect(tmp_path / "sessions.db")) as connection, connection:
        connection.executemany(
            "UPDATE sessions SET created_at=? WHERE id=?",
            [
                ("2024-02-28T14:00:00+00:00", first.rsplit("/", 1)[1]),
                ("2024-02-30T14:00:00+00:00", second.rsplit("/", 1)[1]),
            ],
        )
    projection = _recommend(client, limit=1)[0]["evs_projection"]
    assert projection is not None and projection["history_count"] == 1
    assert client.delete(first).json() == {"status": "deleted"}
    assert _recommend(client, limit=1)[0]["evs_projection"] is None


def test_replay_is_account_local_and_keeps_the_original_rank(app: FastAPI) -> None:
    """Only the signed-in owner's scored sessions affect the optional estimate."""
    alice = _account(app, *_BOTH)
    bob = _account(app, *_BOTH)
    for evs in (82.0, 86.0, 89.0):
        _complete(alice, evs)
    assert _recommend(bob)[0]["evs_projection"] is None
    ranked = alice.get(_RECOMMEND).json()["recommendations"]
    assert [r["protocol_id"] for r in ranked] == ["deep_focus", "gamma_boost"]
    with_scores = _recommend(alice, minutes=60)
    assert [{k: v for k, v in r.items() if k != "evs_projection"} for r in with_scores] == ranked
    for row in with_scores:
        projection = row["evs_projection"]
        assert set(projection) == {"kind", "duration_min", "history_count", "predicted_evs"}
        assert projection["history_count"] == 3
        assert projection["duration_min"] == 60
        assert 0 < projection["predicted_evs"] < 100
    _complete(bob, 0.0, "F")
    assert _recommend(alice, minutes=60) == with_scores
    assert _recommend(alice, limit=1)[0]["evs_projection"]["history_count"] == 1
    assert alice.get(_RECOMMEND).json()["recommendations"] == ranked


@pytest.mark.parametrize("purpose", _BOTH)
def test_withdrawal_stops_projection_without_retaining_a_model(app: FastAPI, purpose: str) -> None:
    """A fresh grant can only use scores that the chosen withdrawal leaves in storage."""
    alice = _account(app, *_BOTH)
    bob = _account(app, *_BOTH)
    path = _complete(alice, 88.0)
    _complete(bob, 56.0)
    before = _recommend(alice)[0]["evs_projection"]
    assert before["history_count"] == 1
    assert alice.post(f"{_CONSENT}/withdraw/{purpose}").json() == {"withdrawn": True}
    refused = alice.get(_RECOMMEND, params={"projection_minutes": 15})
    assert refused.status_code == 403
    assert refused.json()["detail"]["purpose"] == purpose
    assert _recommend(bob)[0]["evs_projection"]["history_count"] == 1
    _grant(alice, purpose)
    remaining = alice.get(path).json()["evs_avg"]
    if purpose == "PUR-BIOMETRIC":
        assert remaining is None
        assert _recommend(alice)[0]["evs_projection"] is None
    else:
        assert remaining == 88.0
        assert _recommend(alice)[0]["evs_projection"] == before


def test_first_utc_date_can_be_replayed_west_of_greenwich(app: FastAPI, tmp_path: Path) -> None:
    """A valid UTC start may precede the first representable account date."""
    client = _account(app, *_BOTH)
    preference = client.patch(
        "/api/v1/auth/preferences", json={"preferences": {"time_zone": "America/New_York"}}
    )
    assert preference.status_code == 200
    assert preference.json()["preferences"]["time_zone"] == "America/New_York"
    path = _complete(client, 75)
    with closing(sqlite3.connect(tmp_path / "sessions.db")) as connection, connection:
        connection.execute(
            "UPDATE sessions SET created_at=? WHERE id=?",
            ("0001-01-01T00:00:00+00:00", path.rsplit("/", 1)[1]),
        )
    projection = _recommend(client, limit=1)[0]["evs_projection"]
    assert projection is not None and projection["history_count"] == 1
    assert 0 <= projection["predicted_evs"] <= 100
