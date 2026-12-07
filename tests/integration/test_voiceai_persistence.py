# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — VoiceAI Persistence Round-Trip Tests
"""Restart-survival round-trip for the ORM-backed ``/api/v1/voiceai`` surface.

The point of Tier 4.1 wiring: voice biomarker analyses and the digital twin
written through the HTTP routes must land in the ORM ``GenericStore`` (engine
``"voiceai"``) and be served back by a *different* ``VoiceAI`` suite instance on
a *different* session bound to the same database — the situation after a process
restart. The former module-global in-memory suite lost everything. Also pins
that the biomarker history keeps append order across the round-trip and that
each user's history and twin live under their own owner-keyed entities.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base, GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.voiceai.suite import VoiceAI, forget_voice_biomarkers


@pytest.fixture(autouse=True)
def _biometric_choice_given(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests exercise the calculations; the biometric choice has its own tests."""
    monkeypatch.setattr("fluctara.api.v1.voiceai.require_biometric_choice", lambda user_id: None)


_BASE = "/api/v1/voiceai"

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _as(user_id: str) -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


def _sine(freq_hz: float, n: int, sr: int = 44100) -> list[float]:
    return [math.sin(2 * math.pi * freq_hz * i / sr) for i in range(n)]


class TestRestartSurvival:
    def test_biomarker_history_is_served_by_a_fresh_suite(self) -> None:
        alice = _as("alice-v")
        alice.post(f"{_BASE}/voice/analyze", json={})  # short buffer -> honest neutral
        alice.post(f"{_BASE}/voice/analyze", json={"audio_samples": _sine(180.0, 2000)})

        # "Restart": a brand-new suite on a brand-new session, same database.
        with _TestSession() as fresh_db:
            history = VoiceAI(db=fresh_db).get_biomarker_history("alice-v")
        assert len(history) == 2
        # Append order survives: the neutral short-buffer analysis came first.
        assert history[0]["mood_estimate"] == "neutral"

    def test_twin_update_persists_across_instances(self) -> None:
        alice = _as("alice-v")
        created = alice.post(f"{_BASE}/twin", json={"stress": 0.8, "focus": 0.3})
        assert created.status_code == 200
        assert abs(created.json()["stress_level"] - 0.8) < 1e-9

        with _TestSession() as fresh_db:
            revived = VoiceAI(db=fresh_db).get_twin("alice-v")
        assert revived is not None
        assert abs(revived["stress_level"] - 0.8) < 1e-9
        # High stress drives the recommendation, and it persisted.
        assert revived["recommended_protocol"] == "relax-stress-001"

    def test_twin_and_history_use_owner_keyed_entities(self) -> None:
        alice = _as("alice-v")
        alice.post(f"{_BASE}/voice/analyze", json={})
        alice.post(f"{_BASE}/twin", json={"energy": 0.6})

        with _TestSession() as db:
            rows = {
                (r.entity_type, r.entity_id, r.user_id)
                for r in db.query(GenericStore).filter(GenericStore.engine == "voiceai").all()
            }
        assert ("biomarkers", "alice-v", "alice-v") in rows
        assert ("twin", "alice-v", "alice-v") in rows

    def test_two_users_do_not_mix(self) -> None:
        _as("alice-v").post(f"{_BASE}/twin", json={"stress": 0.9})
        _as("bob-v").post(f"{_BASE}/twin", json={"stress": 0.1})
        _as("alice-v").post(f"{_BASE}/voice/analyze", json={})
        _as("bob-v").post(f"{_BASE}/voice/analyze", json={})

        with _TestSession() as fresh_db:
            suite = VoiceAI(db=fresh_db)
            alice_twin = suite.get_twin("alice-v")
            bob_twin = suite.get_twin("bob-v")
            assert alice_twin is not None and bob_twin is not None
            assert abs(alice_twin["stress_level"] - 0.9) < 1e-9
            assert abs(bob_twin["stress_level"] - 0.1) < 1e-9
            assert forget_voice_biomarkers("bob-v", fresh_db) == 1
            assert forget_voice_biomarkers("bob-v", fresh_db) == 0
            assert suite.get_biomarker_history("bob-v") == []
            assert len(suite.get_biomarker_history("alice-v")) == 1

    def test_history_over_http_reflects_the_persisted_series(self) -> None:
        alice = _as("alice-v")
        alice.post(f"{_BASE}/voice/analyze", json={})
        alice.post(f"{_BASE}/voice/analyze", json={})
        history = alice.get(f"{_BASE}/voice/history").json()["history"]
        assert len(history) == 2
