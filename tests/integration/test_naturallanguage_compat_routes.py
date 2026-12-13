# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Natural Language Compat Routes Tests
"""Integration tests for the 7 /api/v2/natural-language/* compat routes."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def application() -> TestClient:
    """Share one real application for all the V2 route checks."""
    return TestClient(create_app())


@pytest.fixture
def client(application: TestClient) -> TestClient:
    """Keep histories independent by signing each test into a fresh account."""
    application.headers["Authorization"] = f"Bearer {create_token(uuid4().hex, _AUTH_SECRET)}"
    return application


class TestStatus:
    """Inspect advertised interpreter capabilities."""

    def test_status(self, client: TestClient) -> None:
        """Check that the English default catalogue is available."""
        r = client.get("/api/v2/natural-language/status")
        body = r.json()
        assert body["status"] == "operational"
        assert "en" in body["supported_languages"]


class TestProcess:
    """Interpret English requests without executing them."""

    def test_process_start_session(self, client: TestClient) -> None:
        """Recognise the start command and its relaxation goal."""
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "Start a relaxation session", "session_id": "s1"},
        )
        body = r.json()
        assert body["intent"] == "start_session"
        assert body["detected_goal"] == "relaxation"

    def test_process_stop_session(self, client: TestClient) -> None:
        """Distinguish a stop request from a new session."""
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "Stop the session", "session_id": "s1"},
        )
        assert r.json()["intent"] == "stop_session"

    def test_process_get_recommendation(self, client: TestClient) -> None:
        """Recognise a multiword recommendation request."""
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "What should I do for sleep?", "session_id": "s1"},
        )
        body = r.json()
        assert body["intent"] == "get_recommendation"
        assert body["detected_goal"] == "sleep"

    def test_process_show_progress(self, client: TestClient) -> None:
        """Map a progress query to the read intent."""
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "Show my progress", "session_id": "s1"},
        )
        assert r.json()["intent"] == "show_progress"

    def test_process_adjust_intensity(self, client: TestClient) -> None:
        """Recognise a volume change."""
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "increase the volume", "session_id": "s1"},
        )
        assert r.json()["intent"] == "adjust_intensity"

    def test_process_help(self, client: TestClient) -> None:
        """Recognise an explicit request for help."""
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "help me", "session_id": "s1"},
        )
        assert r.json()["intent"] == "help"

    def test_process_unknown(self, client: TestClient) -> None:
        """Nothing in the catalogue matches, so the reply scores zero and performs nothing."""
        body = client.post(
            "/api/v2/natural-language/process",
            json={"text": "xyzzy gibberish", "session_id": "s1"},
        ).json()
        assert body["intent"] == "unknown"
        assert (body["matched"], body["confidence"]) == (False, 0.0)
        assert body["performed"] is False

    def test_process_detects_focus_goal(self, client: TestClient) -> None:
        """Keep focus and work in one goal category."""
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "start a focus work session"},
        )
        assert r.json()["detected_goal"] == "focus"

    def test_process_detects_meditation_goal(self, client: TestClient) -> None:
        """Recognise mindfulness vocabulary."""
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "start a mindful meditate session"},
        )
        assert r.json()["detected_goal"] == "meditation"

    def test_process_detects_energy_goal(self, client: TestClient) -> None:
        """Map a boost to the energy goal."""
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "start an energy boost session"},
        )
        assert r.json()["detected_goal"] == "energy"

    def test_process_detects_creativity_goal(self, client: TestClient) -> None:
        """Combine creative and flow synonyms."""
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "start a creative flow session"},
        )
        assert r.json()["detected_goal"] == "creativity"

    def test_process_validation_empty(self, client: TestClient) -> None:
        """Refuse empty prompts."""
        r = client.post(
            "/api/v2/natural-language/process",
            json={"text": "", "session_id": "s1"},
        )
        assert r.status_code == 422


class TestSuggestions:
    """Complete a fragment against the English examples."""

    def test_suggestions(self, client: TestClient) -> None:
        """Find completions for a start command."""
        r = client.post(
            "/api/v2/natural-language/suggestions",
            json={"partial_text": "start"},
        )
        suggestions = r.json()["suggestions"]
        assert len(suggestions) >= 1

    def test_suggestions_no_match(self, client: TestClient) -> None:
        """Return no completions for unrelated text."""
        r = client.post(
            "/api/v2/natural-language/suggestions",
            json={"partial_text": "xyzzy"},
        )
        assert r.json()["suggestions"] == []


class TestProtocolFromStructured:
    """Preview a structured protocol."""

    def test_structured_relaxation(self, client: TestClient) -> None:
        """Return the catalogue frequency for relaxation."""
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
        """Resolve all six canonical goal identifiers."""
        for goal in ("relaxation", "focus", "sleep", "meditation", "energy", "creativity"):
            r = client.post(
                "/api/v2/natural-language/protocol",
                json={"goal": goal, "duration": 20},
            )
            assert r.status_code == 200

    def test_structured_unknown_goal(self, client: TestClient) -> None:
        """Preserve the domain error for unknown goals."""
        r = client.post(
            "/api/v2/natural-language/protocol",
            json={"goal": "BOGUS", "duration": 20},
        )
        assert r.status_code == 400

    def test_structured_duration_out_of_range(self, client: TestClient) -> None:
        """Reject durations over the published maximum."""
        r = client.post(
            "/api/v2/natural-language/protocol",
            json={"goal": "relaxation", "duration": 999},
        )
        assert r.status_code == 422


class TestConversation:
    """Read and clear account-local turns."""

    def test_get_conversation_empty(self, client: TestClient) -> None:
        """An unknown session has no messages."""
        r = client.get("/api/v2/natural-language/conversation/ghost")
        assert r.json()["message_count"] == 0

    def test_conversation_after_processing(self, client: TestClient) -> None:
        """Each completed turn adds a user prompt and a reply."""
        client.post(
            "/api/v2/natural-language/process",
            json={"text": "start a session", "session_id": "alice"},
        )
        r = client.get("/api/v2/natural-language/conversation/alice")
        # 1 user + 1 assistant
        assert r.json()["message_count"] == 2

    def test_clear_conversation(self, client: TestClient) -> None:
        """Report the number of messages deleted."""
        client.post(
            "/api/v2/natural-language/process",
            json={"text": "start session", "session_id": "bob"},
        )
        r = client.delete("/api/v2/natural-language/conversation/bob")
        body = r.json()
        assert body["cleared"] is True
        assert body["messages_removed"] == 2

    def test_clear_unknown(self, client: TestClient) -> None:
        """Clearing an absent session is a no-op."""
        r = client.delete("/api/v2/natural-language/conversation/ghost")
        assert r.json()["cleared"] is False


class TestIntents:
    """Inspect public intent identifiers."""

    def test_intents_catalogue(self, client: TestClient) -> None:
        """Expose both start and stop commands."""
        r = client.get("/api/v2/natural-language/intents")
        intents = r.json()["intents"]
        ids = {i["id"] for i in intents}
        assert "start_session" in ids
        assert "stop_session" in ids


class TestBounds:
    """Conversations are bounded in number and in length."""

    def test_conversations_are_bounded(self, client: TestClient) -> None:
        """Race for the final slot, reuse an existing conversation and reclaim capacity."""
        root = "/api/v2/natural-language"

        def send(session: str) -> int:
            """Request one complete turn on the same signed account."""
            return client.post(
                f"{root}/process", json={"text": "start a focus session", "session_id": session}
            ).status_code

        for i in range(49):
            assert send(str(i)) == 200
        with ThreadPoolExecutor(max_workers=4) as pool:
            assert sorted(pool.map(send, ["a", "b", "c", "d"])) == [200, 409, 409, 409]
        assert client.get(f"{root}/status").json()["active_conversations"] == 50
        assert send("another") == 409
        assert send("0") == 200
        assert client.delete(f"{root}/conversation/0").json()["messages_removed"] == 4
        assert send("another") == 200

    def test_a_conversation_keeps_the_newest_messages(self, client: TestClient) -> None:
        """Trim the oldest complete turn at the actual two-hundred-message cap."""
        root = "/api/v2/natural-language"
        for i in range(101):
            reply = client.post(
                f"{root}/process", json={"text": f"help me {i}", "session_id": "trim"}
            )
            assert reply.status_code == 200
        conversation = client.get(f"{root}/conversation/trim").json()
        assert conversation["message_count"] == 200
        messages = conversation["messages"]
        assert [m["text"] for m in messages[::2]] == [f"help me {i}" for i in range(1, 101)]
        assert all(m["role"] == "assistant" for m in messages[1::2])
