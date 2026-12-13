# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Typed request catalogue and history tests
"""Check translated requests, catalogue round trips and account-local history."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from unicodedata import normalize
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app

_ROOT = "/api/v2/natural-language"


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    """Keep a signed session on the full application during concurrent calls."""
    with TestClient(create_app()) as session:
        session.headers["Authorization"] = f"Bearer {create_token(uuid4().hex, get_auth_secret())}"
        yield session


@pytest.mark.parametrize(
    ("language", "prompt", "stem", "reply"),
    [
        ("en", "Recommend a protocol for sleep", "recom", "sleep"),
        ("sk", "Odporuč mi niečo na spánok", "odpor", "spánok"),
        ("de", "Empfehle ein Protokoll für Schlaf", "empf", "Schlaf"),
        ("fr", "Recommande un protocole pour le sommeil", "recom", "sommeil"),
        ("es", "Recomienda un protocolo para dormir", "recom", "sueño"),
    ],
)
def test_recommendations(
    client: TestClient, language: str, prompt: str, stem: str, reply: str
) -> None:
    """Round-trip uppercase, decomposed accents, suggestions and the public vocabulary."""
    catalog = client.get(f"{_ROOT}/intents", params={"language": language}).json()["intents"]
    intents = {row["id"]: row["keywords"] for row in catalog}
    assert prompt.split()[0].casefold() in intents["get_recommendation"]
    suggestions = client.post(
        f"{_ROOT}/suggestions", json={"language": language, "partial_text": stem}
    ).json()["suggestions"]
    assert suggestions
    for text in (normalize("NFD", prompt.upper()), *suggestions):
        result = client.post(
            f"{_ROOT}/process", json={"text": text, "language": language, "session_id": language}
        ).json()
        assert result["intent"] == "get_recommendation"
        assert result["detected_goal"] == "sleep" and reply in result["response"]
        assert result["matched"] and result["confidence"] == 1 and not result["performed"]
    messages = client.get(f"{_ROOT}/conversation/{language}").json()["messages"]
    assert messages[0]["text"] == normalize("NFD", prompt.upper())
    assert messages[-1]["text"] == result["response"]


@pytest.mark.parametrize(
    ("text", "intent", "goal"),
    [
        ("weekend in the forest", "unknown", None),
        ("showcase and network", "unknown", None),
        ("unstoppable track", "unknown", None),
        ("HOW do I begin?", "help", None),
        ("what   should I do for meditation?", "get_recommendation", "meditation"),
        ("stop before starting", "stop_session", None),
        ("start relaxation", "start_session", "relaxation"),
    ],
)
def test_whole_words(client: TestClient, text: str, intent: str, goal: str | None) -> None:
    """Match the first complete catalogue phrase and avoid embedded English words."""
    result = client.post(f"{_ROOT}/process", json={"text": text}).json()
    assert (result["intent"], result["detected_goal"]) == (intent, goal)


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        ("process", {"text": "   "}),
        ("process", {"text": "help", "language": "xx"}),
        ("process", {"text": "help", "session_id": " "}),
        ("process", {"text": "help", "session_id": "a/b"}),
        ("process", {"text": "help", "session_id": ".."}),
        ("suggestions", {"partial_text": " "}),
        ("suggestions", {"partial_text": "go", "language": "xx"}),
        ("protocol", {"goal": "focus", "duration": True}),
        ("protocol", {"goal": "focus", "duration": "10"}),
        ("protocol", {"goal": "focus", "duration": 10, "intensity": True}),
        ("protocol", {"goal": "focus", "duration": 10, "modality": " "}),
    ],
)
def test_invalid_request(client: TestClient, path: str, payload: dict[str, object]) -> None:
    """Refuse invalid text, unreachable histories and coercion before saving anything."""
    before = client.get(f"{_ROOT}/status").json()
    assert client.post(f"{_ROOT}/{path}", json=payload).status_code == 422
    assert client.get(f"{_ROOT}/status").json() == before


def test_parallel_turns(client: TestClient) -> None:
    """A burst of distinct requests must preserve adjacent user and assistant messages."""
    prompts = [
        "Spusti sústredenie",
        "Zastav reláciu",
        "Ukáž pokrok",
        "Zvýš intenzitu",
        "Pomoc",
        "Odporuč spánok",
    ]
    expected = [
        "start_session",
        "stop_session",
        "show_progress",
        "adjust_intensity",
        "help",
        "get_recommendation",
    ]

    def ask(text: str) -> tuple[str, str]:
        """Send a Slovak request and return its interpretation and response."""
        body = client.post(
            f"{_ROOT}/process", json={"text": text, "language": "sk", "session_id": "shared"}
        ).json()
        return body["intent"], body["response"]

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(ask, prompts))
    assert [i for i, _ in results] == expected
    messages = client.get(f"{_ROOT}/conversation/shared").json()["messages"]
    assert len(messages) == 12
    pairs = {u["text"]: a["text"] for u, a in zip(messages[::2], messages[1::2], strict=True)}
    assert pairs == dict(zip(prompts, [answer for _, answer in results], strict=True))
