# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Natural Language Compat Routes Tests
"""Integration tests for the 7 /api/v2/natural-language/* compat routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.naturallanguagecompat as nl_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    nl_module._conversations.clear()


class TestStatus:
    def test_status(self, client: TestClient) -> None:
        r = client.get("/api/v2/natural-language/status")
        body = r.json()
        assert body["status"] == "operational"
        assert "en" in body["supported_languages"]


class TestProcess:
    def test_process_start_session(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "Start a relaxation session", "session_id": "s1"},
        )
        body = r.json()
        assert body["intent"] == "start_session"
        assert body["detected_goal"] == "relaxation"

    def test_process_stop_session(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "Stop the session", "session_id": "s1"},
        )
        assert r.json()["intent"] == "stop_session"

    def test_process_get_recommendation(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "What should I do for sleep?", "session_id": "s1"},
        )
        body = r.json()
        assert body["intent"] == "get_recommendation"
        assert body["detected_goal"] == "sleep"

    def test_process_show_progress(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "Show my progress", "session_id": "s1"},
        )
        assert r.json()["intent"] == "show_progress"

    def test_process_adjust_intensity(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "increase the volume", "session_id": "s1"},
        )
        assert r.json()["intent"] == "adjust_intensity"

    def test_process_help(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "help me", "session_id": "s1"},
        )
        assert r.json()["intent"] == "help"

    def test_process_unknown(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "xyzzy foobar", "session_id": "s1"},
        )
        body = r.json()
        assert body["intent"] == "unknown"
        assert body["confidence"] == 0.35

    def test_process_detects_focus_goal(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "start a focus work session"},
        )
        assert r.json()["detected_goal"] == "focus"

    def test_process_detects_meditation_goal(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "start a mindful meditate session"},
        )
        assert r.json()["detected_goal"] == "meditation"

    def test_process_detects_energy_goal(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "start an energy boost session"},
        )
        assert r.json()["detected_goal"] == "energy"

    def test_process_detects_creativity_goal(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "start a creative flow session"},
        )
        assert r.json()["detected_goal"] == "creativity"

    def test_process_validation_empty(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "", "session_id": "s1"},
        )
        assert r.status_code == 422


class TestSuggestions:
    def test_suggestions(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/natural-language/suggestions",
            json={"partial_text": "start"},
        )
        suggestions = r.json()["suggestions"]
        assert len(suggestions) >= 1

    def test_suggestions_no_match(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/natural-language/suggestions",
            json={"partial_text": "xyzzy"},
        )
        assert r.json()["suggestions"] == []


class TestProtocolFromStructured:
    def test_structured_relaxation(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/natural-language/protocol",
            json={
                "goal": "relaxation",
                "duration": 25,
                "intensity": 0.6,
                "modality": "audio",
            },
        )
        body = r.json()
        assert body["protocol"]["frequency_hz"] == 10.0

    def test_structured_every_goal(self, client: TestClient) -> None:
        for goal in ("relaxation", "focus", "sleep", "meditation", "energy", "creativity"):
            r = client.post(
                "/api/v2/natural-language/protocol",
                json={"goal": goal, "duration": 20},
            )
            assert r.status_code == 200

    def test_structured_unknown_goal(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/natural-language/protocol",
            json={"goal": "BOGUS", "duration": 20},
        )
        assert r.status_code == 400

    def test_structured_duration_out_of_range(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/natural-language/protocol",
            json={"goal": "relaxation", "duration": 999},
        )
        assert r.status_code == 422


class TestConversation:
    def test_get_conversation_empty(self, client: TestClient) -> None:
        r = client.get("/api/v2/natural-language/conversation/ghost")
        assert r.json()["message_count"] == 0

    def test_conversation_after_processing(self, client: TestClient) -> None:
        client.post(
            "/api/v2/natural-language/process",
            json={"text": "start a session", "session_id": "alice"},
        )
        r = client.get("/api/v2/natural-language/conversation/alice")
        # 1 user + 1 assistant
        assert r.json()["message_count"] == 2

    def test_clear_conversation(self, client: TestClient) -> None:
        client.post(
            "/api/v2/natural-language/process",
            json={"text": "start session", "session_id": "bob"},
        )
        r = client.delete("/api/v2/natural-language/conversation/bob")
        body = r.json()
        assert body["cleared"] is True
        assert body["messages_removed"] == 2

    def test_clear_unknown(self, client: TestClient) -> None:
        r = client.delete("/api/v2/natural-language/conversation/ghost")
        assert r.json()["cleared"] is False


class TestIntents:
    def test_intents_catalogue(self, client: TestClient) -> None:
        r = client.get("/api/v2/natural-language/intents")
        intents = r.json()["intents"]
        ids = {i["id"] for i in intents}
        assert "start_session" in ids
        assert "stop_session" in ids
