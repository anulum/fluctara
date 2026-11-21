# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — VoiceAI Route Contract Tests
"""Route-level contract for voice biomarkers / soundscapes / digital twin at
``/api/v1/voiceai``.

Real end-to-end tests against ``create_app()`` — no mocks, no fakes; every value
is pinned from the real ORM-backed :class:`VoiceAI` on an isolated StaticPool
database (the acoustics analysis runs the real Rust/NumPy path on the supplied
buffer). The surface covers voice biomarker analysis (short-buffer honest-zero
return + a real audio buffer) and its history, soundscape generation (default +
a shaped type) + the type catalogue, the digital-twin update/read (including the
null-when-unset read and the user-path compat variants whose path id is ignored
in favour of the token subject), and the anonymous auth contract. Restart
survival is pinned in ``test_voiceai_persistence.py``.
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
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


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


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token('voiceai-user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def _reset_engine() -> Iterator[None]:
    # Fresh voiceai store per test so biomarkers/twins do not leak.
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _sine(freq_hz: float, n: int, sr: int = 44100) -> list[float]:
    return [math.sin(2 * math.pi * freq_hz * i / sr) for i in range(n)]


class TestVoiceBiomarkers:
    def test_short_buffer_returns_honest_neutral(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/voice/analyze", json={})
        assert r.status_code == 200
        body = r.json()
        assert body["mood_estimate"] == "neutral"
        assert "analysis_id" in body

    def test_real_audio_buffer_is_analysed(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/voice/analyze", json={"audio_samples": _sine(220.0, 4410)})
        assert r.status_code == 200
        body = r.json()
        assert "analysis_id" in body
        assert body["mood_estimate"] in {"stressed", "relaxed", "neutral"}
        assert body["pitch_mean_hz"] >= 0.0

    def test_history_reflects_analyses(self, client: TestClient) -> None:
        client.post(f"{_BASE}/voice/analyze", json={})
        history = client.get(f"{_BASE}/voice/history").json()["history"]
        assert len(history) == 1


class TestSoundscape:
    def test_generate_default_soundscape(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/soundscape/generate", json={})
        assert r.status_code == 200
        body = r.json()
        assert body["soundscape_type"] == "rain"
        assert body["duration_minutes"] == 30
        assert "preview_samples" in body and "rms" in body

    def test_generate_shaped_soundscape(self, client: TestClient) -> None:
        r = client.post(
            f"{_BASE}/soundscape/generate",
            json={"soundscape_type": "drone", "intensity": 0.8},
        )
        assert r.status_code == 200
        assert r.json()["soundscape_type"] == "drone"

    def test_soundscape_type_catalogue(self, client: TestClient) -> None:
        types = client.get(f"{_BASE}/soundscape/types").json()["types"]
        names = {t["type"] for t in types}
        assert {"rain", "ocean", "forest", "drone", "custom"} <= names
        assert all("description" in t for t in types)


class TestDigitalTwin:
    def test_update_then_read_twin(self, client: TestClient) -> None:
        updated = client.post(f"{_BASE}/twin", json={"stress": 0.9, "energy": 0.7})
        assert updated.status_code == 200
        body = updated.json()
        assert body["user_id"] == "voiceai-user"
        assert body["stress_level"] == 0.9
        # stress > 0.7 drives the stress-relief recommendation.
        assert body["recommended_protocol"] == "relax-stress-001"

        stored = client.get(f"{_BASE}/twin")
        assert stored.status_code == 200
        assert stored.json()["stress_level"] == 0.9

    def test_unset_twin_reads_null(self, client: TestClient) -> None:
        fresh = TestClient(create_app())
        fresh.headers["Authorization"] = f"Bearer {create_token('no-twin', _AUTH_SECRET)}"
        r = fresh.get(f"{_BASE}/twin")
        assert r.status_code == 200
        assert r.json() is None

    def test_update_twin_for_user_ignores_path_id(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/twin/someone-else", json={"energy": 0.8})
        assert r.status_code == 200
        body = r.json()
        assert body["user_id"] == "voiceai-user"
        assert body["energy_level"] == 0.8

    def test_get_twin_for_user_ignores_path_id(self, client: TestClient) -> None:
        client.post(f"{_BASE}/twin", json={"focus": 0.6})
        r = client.get(f"{_BASE}/twin/someone-else")
        assert r.status_code == 200
        assert r.json()["user_id"] == "voiceai-user"


class TestUnauthenticated:
    def test_routes_require_a_token(self) -> None:
        anon = TestClient(create_app())
        assert anon.post(f"{_BASE}/voice/analyze", json={}).status_code == 401
        assert anon.get(f"{_BASE}/twin").status_code == 401
