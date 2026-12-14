# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Learn Routes
"""Learn library and knowledge-base HTTP routes: index, entries, search,
categories, readings, validation and the disclaimer."""

from __future__ import annotations

from typing import get_args

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import knowledgebase
from fluctara.api.v1.learn import ReadableAspect, ReadableBody
from fluctara.learn.catalogue import DISCLAIMER, ENTRIES
from fluctara.learn.readings import READABLE_ASPECTS, READABLE_BODIES
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Return an authenticated TestClient bound to a freshly created FastAPI app."""
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return client


def test_route_literals_match_the_library() -> None:
    """Route Literal annotations stay aligned with the readable bodies and aspects."""
    assert set(get_args(ReadableBody)) == {body.value for body in READABLE_BODIES}
    assert set(get_args(ReadableAspect)) == set(READABLE_ASPECTS)


def test_routes_require_authentication() -> None:
    """Unauthenticated callers are rejected with 401 on the Learn index route."""
    assert TestClient(create_app()).get("/api/v1/learn").status_code == 401


def test_index(client: TestClient) -> None:
    """The Learn index returns topic counts, evidence classes, paths, gaps and disclaimer."""
    response = client.get("/api/v1/learn")
    assert response.status_code == 200
    body = response.json()
    assert sum(topic["count"] for topic in body["topics"]) == len(ENTRIES)
    assert {row["evidence"] for row in body["evidence"]} >= {"cultural_tradition", "astronomy"}
    assert body["paths"][0]["steps"][0] == {"topic": "planet", "key": None}
    assert {gap["key"] for gap in body["gaps"]} == {"north_node", "chiron", "semisextile"}
    assert body["disclaimer"] == DISCLAIMER


def test_entries_by_topic_and_query(client: TestClient) -> None:
    """Entries filter accurately by topic and keyword query, or return the full catalogue."""
    signs = client.get("/api/v1/learn/entries", params={"topic": "sign"}).json()
    assert signs["topic"] == "sign" and signs["query"] is None
    assert [entry["key"] for entry in signs["entries"]][:2] == ["aries", "taurus"]
    assert signs["entries"][0]["evidence"] == [
        "astronomy",
        "established_science",
        "cultural_tradition",
    ]
    found = client.get("/api/v1/learn/entries", params={"q": "golden"}).json()
    assert found["entries"][0]["id"] == "sacred_geometry:golden_ratio"
    assert len(client.get("/api/v1/learn/entries").json()["entries"]) == len(ENTRIES)


@pytest.mark.parametrize("params", [{"q": "a"}, {"q": "x" * 101}, {"topic": "comet"}])
def test_entries_validation(client: TestClient, params: dict[str, str]) -> None:
    """Invalid query lengths and unknown topics return 422."""
    assert client.get("/api/v1/learn/entries", params=params).status_code == 422


def test_entry_in_full(client: TestClient) -> None:
    """Fetching one entry returns normalised identifiers, facts, cited sources and disclaimer."""
    response = client.get("/api/v1/learn/entries/lunar_phase/Full-Moon")
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == "lunar_phase:full_moon"
    assert body["summary_evidence"] == "cultural_tradition"
    assert body["facts"][0] == {
        "label": "Elongation in the Moon view",
        "value": "157.5°–202.5°",
        "evidence": "astronomy",
        "sources": [],
    }
    cited = {source["key"] for source in body["sources"]}
    assert all(set(section["sources"]) <= cited for section in body["sections"])
    assert body["related"] == ["planet:moon"]
    carlson = next(source for source in body["sources"] if source["key"] == "carlson_1985")
    assert carlson["url"] == "https://doi.org/10.1038/318419a0"
    assert body["disclaimer"] == DISCLAIMER


def test_missing_entry(client: TestClient) -> None:
    """Unknown entry keys return 404 while unknown topics fail validation with 422."""
    response = client.get("/api/v1/learn/entries/planet/chiron")
    assert response.status_code == 404
    assert response.json()["detail"] == "no planet entry 'chiron'"
    assert client.get("/api/v1/learn/entries/comet/halley").status_code == 422


def test_placement_reading(client: TestClient) -> None:
    """Placement readings return traditional prose with and without an optional house."""
    body = client.get(
        "/api/v1/learn/readings/placement", params={"body": "moon", "sign": "cancer", "house": 4}
    ).json()
    assert body["title"] == "Moon in Cancer, house 4"
    assert body["evidence"] == "cultural_tradition"
    assert body["related"] == ["planet:moon", "sign:cancer", "house:4"]
    assert (
        client.get(
            "/api/v1/learn/readings/placement", params={"body": "moon", "sign": "cancer"}
        ).json()["title"]
        == "Moon in Cancer"
    )


@pytest.mark.parametrize(
    "params",
    [
        {"body": "chiron", "sign": "leo"},
        {"body": "sun", "sign": "ophiuchus"},
        {"body": "sun", "sign": "leo", "house": 13},
        {"sign": "leo"},
    ],
)
def test_placement_validation(client: TestClient, params: dict[str, str | int]) -> None:
    """Invalid placement bodies, signs, houses and missing fields return 422."""
    assert client.get("/api/v1/learn/readings/placement", params=params).status_code == 422


def test_aspect_reading(client: TestClient) -> None:
    """Aspect readings accept valid distinct bodies and reject identical or unknown inputs."""
    body = client.get(
        "/api/v1/learn/readings/aspect",
        params={"body1": "mars", "body2": "venus", "aspect": "conjunction"},
    ).json()
    assert body["title"] == "Mars conjunction Venus"
    assert len(body["paragraphs"]) == 4
    same = client.get(
        "/api/v1/learn/readings/aspect", params={"body1": "sun", "body2": "sun", "aspect": "trine"}
    )
    assert same.status_code == 422
    assert same.json()["detail"] == "body1 and body2 must differ"
    unknown = client.get(
        "/api/v1/learn/readings/aspect",
        params={"body1": "sun", "body2": "moon", "aspect": "semisextile"},
    )
    assert unknown.status_code == 422


def test_correlation_reading(client: TestClient) -> None:
    """Correlation readings report strength, direction, lag wording and related entries."""
    body = client.get(
        "/api/v1/learn/readings/correlation",
        params={"signal_a": "breathing", "signal_b": "HRV", "r": -0.5, "lag": 3, "unit": "minutes"},
    ).json()
    assert body["strength"] == "moderate" and body["direction"] == "negative"
    assert body["lag_text"] == "Changes in breathing come first; HRV follows about 3 minutes later."
    assert body["evidence"] == "mathematics"
    assert body["related"] == ["statistics:correlation", "statistics:lag"]


@pytest.mark.parametrize(
    "params",
    [
        {"signal_a": "a", "signal_b": "b", "r": 1.01},
        {"signal_a": "a", "signal_b": "b", "r": "nan"},
        {"signal_a": "a", "signal_b": "b", "r": 0.1, "lag": 2e6},
        {"signal_a": "", "signal_b": "b", "r": 0.1},
        {"signal_a": "a", "signal_b": "b", "r": 0.1, "unit": "weeks"},
    ],
)
def test_correlation_validation(client: TestClient, params: dict[str, str | float]) -> None:
    """Out-of-range correlation coefficients, non-finite numbers and invalid units return 422."""
    assert client.get("/api/v1/learn/readings/correlation", params=params).status_code == 422


def test_knowledge_routes_require_authentication() -> None:
    """Unauthenticated callers are rejected with 401 across all knowledge-base endpoints."""
    anon = TestClient(create_app())
    assert anon.get("/api/v1/knowledge/categories").status_code == 401
    assert anon.get("/api/v1/knowledge/search", params={"q": "tones"}).status_code == 401
    assert anon.post("/api/v1/knowledge/search", json={"query": "tones"}).status_code == 401
    assert anon.get("/api/v1/knowledge/k_binaural").status_code == 401


def test_knowledge_lazy_store_categories_search_and_entry_lookup(client: TestClient) -> None:
    """Cold and cached knowledge-base routes serve categories, filtered search and lookups."""
    knowledgebase._kb = None

    categories = client.get("/api/v1/knowledge/categories")
    assert categories.status_code == 200
    category_list = categories.json()
    assert category_list == sorted(set(category_list))
    assert "entrainment" in category_list and "safety" in category_list

    empty_get = client.get("/api/v1/knowledge/search", params={"q": ""})
    assert empty_get.status_code == 200
    assert isinstance(empty_get.json(), list)

    body_match = client.get("/api/v1/knowledge/search", params={"q": "difference frequency"})
    assert body_match.status_code == 200
    assert any(item["entry_id"] == "k_binaural" for item in body_match.json())

    filtered_get = client.get(
        "/api/v1/knowledge/search",
        params={"q": "tones", "category": "entrainment", "limit": 2},
    )
    assert filtered_get.status_code == 200
    filtered_post = client.post(
        "/api/v1/knowledge/search",
        json={"query": "tones", "category": "entrainment", "limit": 2},
    )
    assert filtered_post.status_code == 200
    assert filtered_get.json() == filtered_post.json()
    assert all(item["category"] == "entrainment" for item in filtered_post.json())

    tag_post = client.post("/api/v1/knowledge/search", json={"query": "alzheimers"})
    assert tag_post.status_code == 200
    assert any(item["entry_id"] == "k_gamma40" for item in tag_post.json())

    found = client.get("/api/v1/knowledge/k_binaural")
    assert found.status_code == 200
    assert found.json()["entry_id"] == "k_binaural"
    assert found.json()["category"] == "entrainment"

    missing = client.get("/api/v1/knowledge/unknown_entry")
    assert missing.status_code == 200
    assert missing.json() == {"error": "Not found"}


def test_knowledge_search_and_entry_validation_fail_closed(client: TestClient) -> None:
    """Unknown keys, wrong types, oversized values, blank tokens and control bytes return 422."""
    bad_bodies: tuple[dict[str, object], ...] = (
        {"query": "tones", "unexpected": 1},
        {"query": 123},
        {"query": "tones", "category": 7},
        {"query": "x" * 201},
        {"query": "tones", "category": "c" * 65},
        {"query": "tones", "category": "   "},
        {"query": "tones\x00"},
        {"query": "tones\x7f"},
        {"query": "tones", "category": "safety\x00"},
        {"query": "tones", "category": "safety\x7f"},
    )
    for payload in bad_bodies:
        response = client.post("/api/v1/knowledge/search", json=payload)
        assert response.status_code == 422, payload

    bad_queries: tuple[dict[str, str], ...] = (
        {"q": "x" * 201},
        {"q": "tones", "category": "c" * 65},
        {"q": "tones", "category": "   "},
        {"q": "tones\x00"},
        {"q": "tones\x7f"},
        {"q": "tones", "category": "safety\x00"},
        {"q": "tones", "category": "safety\x7f"},
    )
    for params in bad_queries:
        response = client.get("/api/v1/knowledge/search", params=params)
        assert response.status_code == 422, params

    for bad_path in (
        "/api/v1/knowledge/%20%20",
        "/api/v1/knowledge/k_binaural%7f",
        f"/api/v1/knowledge/{'e' * 65}",
    ):
        response = client.get(bad_path)
        assert response.status_code == 422, bad_path
