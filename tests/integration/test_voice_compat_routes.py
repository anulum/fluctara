# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Voice Compat Routes Tests
"""Contract for the ``/api/v3/voice`` compatibility routes.

The routes run against the real parser and a private in-memory database. Beyond
the shapes, the tests hold the rules: a command belongs to the account that sent
it, no caller reads or counts another account's commands, and ``/execute``
reports that it carried nothing out.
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

_BASE = "/api/v3/voice"

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    """Yield a session on the module's in-memory database."""
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    """Start every test from an empty database."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _client(user_id: str = "test_user") -> TestClient:
    """Return a client signed in as ``user_id``."""
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


class TestVoiceCompat:
    """Parsing, catalogues and the caller's own history."""

    def test_status_counts_the_callers_own_history(self) -> None:
        """Catalogue sizes are shared; the history size is the caller's own."""
        client = _client()
        client.post(f"{_BASE}/parse", json={"text": "start a session"})
        _client("other_user").post(f"{_BASE}/parse", json={"text": "pause"})
        body = client.get(f"{_BASE}/status").json()
        assert body["available"] is True
        assert body["intents"] > 0
        assert body["categories"] > 0
        assert body["history_size"] == 1

    def test_parse_reports_intent_parameters_and_match(self) -> None:
        """A matched pattern yields its intent, parameters and a confidence of 1."""
        body = _client().post(f"{_BASE}/parse", json={"text": "set volume to 7"}).json()
        assert (body["intent"], body["category"]) == ("set_volume", "playback")
        assert body["parameters"] == {"level": "7"}
        assert body["confidence"] == 1.0
        assert body["command_id"]

    def test_unmatched_text_scores_zero(self) -> None:
        """Nothing in the catalogue matches, so the confidence is 0."""
        body = _client().post(f"{_BASE}/parse", json={"text": "xyzzy gibberish"}).json()
        assert (body["intent"], body["confidence"]) == ("unknown", 0.0)

    def test_execute_performs_nothing_and_says_so(self) -> None:
        """No route here runs a session, so the answer never claims it did."""
        body = _client().post(f"{_BASE}/execute", json={"text": "stop session"}).json()
        assert body["executed"] is False
        assert body["reason"] == "parsed_only_no_action_performed"
        assert body["intent"] == "stop_session"
        assert body["result"]["response"] == "Session stopped."

    def test_suggestions_are_served(self) -> None:
        """The suggestion catalogue is public to any signed-in caller."""
        suggestions = _client().get(f"{_BASE}/suggestions").json()["suggestions"]
        assert suggestions
        assert all("text" in item and "intent" in item for item in suggestions)

    def test_history_is_the_callers_own(self) -> None:
        """Commands parsed or executed by one account never reach another."""
        client = _client()
        client.post(f"{_BASE}/parse", json={"text": "start a sleep session"})
        client.post(f"{_BASE}/execute", json={"text": "pause"})
        history = client.get(f"{_BASE}/history").json()["history"]
        assert [item["raw_text"] for item in history] == ["start a sleep session", "pause"]
        assert _client("other_user").get(f"{_BASE}/history").json()["history"] == []

    def test_history_limit_is_bounded(self) -> None:
        """The limit stays inside the published range."""
        client = _client()
        assert client.get(f"{_BASE}/history", params={"limit": 0}).status_code == 422
        assert client.get(f"{_BASE}/history", params={"limit": 201}).status_code == 422

    def test_command_text_is_bounded(self) -> None:
        """An over-long command is refused before it is recorded."""
        client = _client()
        assert client.post(f"{_BASE}/parse", json={"text": "x" * 1001}).status_code == 422
        assert client.get(f"{_BASE}/history").json()["history"] == []

    def test_anonymous_callers_are_refused(self) -> None:
        """Every route is bearer-guarded by the global auth middleware."""
        anon = TestClient(_app)
        assert anon.get(f"{_BASE}/status").status_code == 401
        assert anon.post(f"{_BASE}/parse", json={"text": "pause"}).status_code == 401
