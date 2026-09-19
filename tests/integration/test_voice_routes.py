# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Voice Command Route Contract Tests
"""Route-level contract for the voice command surface at ``/api/v1/voice``.

Real end-to-end tests against ``create_app()`` — no mocks, no fakes; every value
is pinned from the real in-memory :class:`VoiceCommandParser`. The surface covers
command processing (matched intent + unknown fallback), wake-word detection,
command history (read + clear), the intent / category catalogues, the suggestion
list (GET and the frontend POST alias), and the anonymous auth contract.

``/api/v1/voice`` is not in ``EXEMPT_PREFIXES`` — every route is bearer-guarded
by the global auth middleware, and command history belongs to the account that
spoke it.
"""

from __future__ import annotations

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

_BASE = "/api/v1/voice"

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
    c.headers["Authorization"] = f"Bearer {create_token('voice-user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def _reset_engine() -> Iterator[None]:
    """Each test starts from an empty voice command history (isolated StaticPool database)."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


class TestCommandProcessing:
    def test_matched_command_reports_intent(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/command", json={"text": "start session"})
        assert r.status_code == 200
        body = r.json()
        assert body["intent"] == "start_session"
        assert body["category"] == "session"
        assert body["response"] == "Starting session."
        assert body["confidence"] == 1.0

    def test_unrecognised_command_falls_back_to_unknown(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/command", json={"text": "xyzzy gibberish"})
        assert r.status_code == 200
        body = r.json()
        assert body["intent"] == "unknown"
        assert body["confidence"] == 0.0

    def test_parametrised_command_extracts_params(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/command", json={"text": "set volume to 7"})
        assert r.status_code == 200
        body = r.json()
        assert body["intent"] == "set_volume"
        assert body["params"] == {"level": "7"}


class TestWakeWord:
    def test_wake_prefix_is_detected(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/detect-wake", json={"text": "hey fluctara start"})
        assert r.status_code == 200
        assert r.json() == {"detected": True}

    def test_non_wake_text_is_rejected(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/detect-wake", json={"text": "just talking"})
        assert r.status_code == 200
        assert r.json() == {"detected": False}


class TestHistory:
    def test_history_accumulates_then_clears(self, client: TestClient) -> None:
        client.post(f"{_BASE}/command", json={"text": "start session"})
        client.post(f"{_BASE}/command", json={"text": "pause"})
        history = client.get(f"{_BASE}/history").json()["history"]
        assert len(history) == 2

        cleared = client.delete(f"{_BASE}/history")
        assert cleared.status_code == 200
        assert cleared.json() == {"cleared": 2}
        assert client.get(f"{_BASE}/history").json()["history"] == []


class TestOwnership:
    def test_history_is_not_served_to_another_account(self, client: TestClient) -> None:
        """A second account reads none of the first account's commands."""
        client.post(f"{_BASE}/command", json={"text": "set frequency to 10 hz"})
        other = TestClient(_app)
        other.headers["Authorization"] = f"Bearer {create_token('other-user', _AUTH_SECRET)}"
        assert other.get(f"{_BASE}/history").json()["history"] == []

    def test_clearing_only_removes_the_callers_own_history(self, client: TestClient) -> None:
        """Another account's delete leaves the caller's history intact."""
        client.post(f"{_BASE}/command", json={"text": "pause"})
        other = TestClient(_app)
        other.headers["Authorization"] = f"Bearer {create_token('other-user', _AUTH_SECRET)}"
        assert other.delete(f"{_BASE}/history").json() == {"cleared": 0}
        assert len(client.get(f"{_BASE}/history").json()["history"]) == 1

    def test_command_text_is_bounded(self, client: TestClient) -> None:
        """An over-long command is refused before it reaches the history."""
        too_long = client.post(f"{_BASE}/command", json={"text": "x" * 1001})
        assert too_long.status_code == 422
        assert client.get(f"{_BASE}/history").json()["history"] == []

    def test_history_limit_is_bounded(self, client: TestClient) -> None:
        """The limit stays inside the published range."""
        assert client.get(f"{_BASE}/history", params={"limit": 0}).status_code == 422
        assert client.get(f"{_BASE}/history", params={"limit": 201}).status_code == 422


class TestCatalogues:
    def test_intents_are_deduplicated(self, client: TestClient) -> None:
        intents = client.get(f"{_BASE}/intents").json()["intents"]
        names = [i["intent"] for i in intents]
        assert len(names) == len(set(names))
        assert "start_session" in names

    def test_category_catalogue(self, client: TestClient) -> None:
        cats = client.get(f"{_BASE}/categories").json()["categories"]
        assert set(cats) == {
            "session",
            "playback",
            "settings",
            "navigation",
            "query",
            "preset",
            "biofeedback",
        }


class TestSuggestions:
    def test_get_suggestions(self, client: TestClient) -> None:
        suggestions = client.get(f"{_BASE}/suggest").json()["suggestions"]
        assert suggestions
        assert all("text" in s and "intent" in s for s in suggestions)

    def test_frontend_post_alias_matches_get(self, client: TestClient) -> None:
        via_get = client.get(f"{_BASE}/suggest").json()
        via_post = client.post(f"{_BASE}/suggest", json={"context": "ignored"})
        assert via_post.status_code == 200
        assert via_post.json() == via_get


class TestUnauthenticated:
    def test_routes_require_a_token(self, client: TestClient) -> None:
        anon = TestClient(create_app())
        assert anon.post(f"{_BASE}/command", json={"text": "start"}).status_code == 401
        assert anon.get(f"{_BASE}/intents").status_code == 401
