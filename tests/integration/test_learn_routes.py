# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Learn Routes
"""Learn routes: index, entries, search, readings, validation and the disclaimer."""

from __future__ import annotations

from typing import get_args

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.learn import ReadableAspect, ReadableBody
from fluctara.learn.catalogue import DISCLAIMER, ENTRIES
from fluctara.learn.readings import READABLE_ASPECTS, READABLE_BODIES
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return client


def test_route_literals_match_the_library() -> None:
    assert set(get_args(ReadableBody)) == {body.value for body in READABLE_BODIES}
    assert set(get_args(ReadableAspect)) == set(READABLE_ASPECTS)


def test_routes_require_authentication() -> None:
    assert TestClient(create_app()).get("/api/v1/learn").status_code == 401


def test_index(client: TestClient) -> None:
    response = client.get("/api/v1/learn")
    assert response.status_code == 200
    body = response.json()
    assert sum(topic["count"] for topic in body["topics"]) == len(ENTRIES)
    assert {row["evidence"] for row in body["evidence"]} >= {"cultural_tradition", "astronomy"}
    assert body["paths"][0]["steps"][0] == {"topic": "planet", "key": None}
    assert {gap["key"] for gap in body["gaps"]} == {"north_node", "chiron", "semisextile"}
    assert body["disclaimer"] == DISCLAIMER


def test_entries_by_topic_and_query(client: TestClient) -> None:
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
    assert client.get("/api/v1/learn/entries", params=params).status_code == 422


def test_entry_in_full(client: TestClient) -> None:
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
    response = client.get("/api/v1/learn/entries/planet/chiron")
    assert response.status_code == 404
    assert response.json()["detail"] == "no planet entry 'chiron'"
    assert client.get("/api/v1/learn/entries/comet/halley").status_code == 422


def test_placement_reading(client: TestClient) -> None:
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
    assert client.get("/api/v1/learn/readings/placement", params=params).status_code == 422


def test_aspect_reading(client: TestClient) -> None:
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
    assert client.get("/api/v1/learn/readings/correlation", params=params).status_code == 422
