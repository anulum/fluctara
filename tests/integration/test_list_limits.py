# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — List Route Limit Bound Tests
"""Every list route that takes ``limit`` (or ``n``) bounds it to 1–200.

These routes took a bare ``int`` and handed it to their engine, which slices with it or
passes it to SQL: ``0`` or a negative value returned every item or dropped some from the
wrong end, and SQLite reads ``LIMIT -1`` as no limit. Each route is driven through the real
application with a signed-in caller; outside 1–200 it answers 422 naming the parameter,
and both bounds are accepted.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.deps import MAX_LIST_LIMIT

pytestmark = pytest.mark.usefixtures("pro_members")

#: ``(path, parameter)`` of every list route bounded by ``ListLimit``.
LIST_ROUTES: tuple[tuple[str, str], ...] = (
    ("/api/v1/sessions", "limit"),
    ("/api/v1/knowledge/search", "limit"),
    ("/api/v1/analytics/history", "limit"),
    ("/api/v1/analytics/insights", "limit"),
    ("/api/v1/analytics/insights/test_user", "limit"),
    ("/api/v1/clinical/outcomes", "limit"),
    ("/api/v1/closedloop/history", "n"),
    ("/api/v2/closedloop/history/adaptations", "limit"),
    ("/api/v2/closedloop/history/signatures", "limit"),
    ("/api/v1/content/items", "limit"),
    ("/api/v1/content/history", "limit"),
    ("/api/v1/content/recommendations", "limit"),
    ("/api/v1/data/outcomes", "limit"),
    ("/api/v1/data/reports", "limit"),
    ("/api/v1/expansion/sessions", "limit"),
    ("/api/v1/immersive/sessions", "limit"),
    ("/api/v1/intelligence/recommend", "limit"),
    ("/api/v1/notifications", "limit"),
    ("/api/v1/orchestrator/telemetry", "n"),
    ("/api/v1/protocolgen/blueprints", "limit"),
    ("/api/v1/protocolgen/outcomes", "limit"),
    ("/api/v1/protocols/sessions", "limit"),
    ("/api/v1/researchcollab/activity", "limit"),
    ("/api/v1/voiceai/voice/history", "limit"),
)

#: Other query parameters a route needs to answer at all.
_REQUIRED: dict[str, dict[str, str]] = {"/api/v1/knowledge/search": {"q": "focus"}}


@pytest.fixture(autouse=True)
def _operator(monkeypatch: pytest.MonkeyPatch) -> None:
    """The client's account holds the operator role ``/researchcollab/activity`` needs."""
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "test_user")


def test_the_bound_is_200() -> None:
    """The shared bound is 200 items."""
    assert MAX_LIST_LIMIT == 200


@pytest.mark.parametrize(("path", "param"), LIST_ROUTES)
@pytest.mark.parametrize("value", [0, -1, MAX_LIST_LIMIT + 1])
def test_a_limit_off_1_to_200_is_422(client: TestClient, path: str, param: str, value: int) -> None:
    """``0``, a negative value or more than 200 is refused, naming the parameter."""
    r = client.get(path, params={**_REQUIRED.get(path, {}), param: value})
    assert r.status_code == 422, (path, r.status_code, r.text[:200])
    assert r.json()["detail"][0]["loc"] == ["query", param]


@pytest.mark.parametrize(("path", "param"), LIST_ROUTES)
def test_both_bounds_are_accepted(client: TestClient, path: str, param: str) -> None:
    """``1`` and ``200`` are answered as before."""
    for value in (1, MAX_LIST_LIMIT):
        r = client.get(path, params={**_REQUIRED.get(path, {}), param: value})
        assert r.status_code == 200, (path, value, r.status_code, r.text[:200])


@pytest.mark.parametrize("value", [0, -1, MAX_LIST_LIMIT + 1])
def test_the_knowledge_search_body_limit_is_bounded(client: TestClient, value: int) -> None:
    """``POST /api/v1/knowledge/search`` takes the same 1–200 ``limit`` in its body."""
    r = client.post("/api/v1/knowledge/search", json={"query": "focus", "limit": value})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "limit"]
    for ok in (1, MAX_LIST_LIMIT):
        body = {"query": "focus", "limit": ok}
        assert client.post("/api/v1/knowledge/search", json=body).status_code == 200


def test_the_knowledge_search_body_limit_refuses_a_boolean(client: TestClient) -> None:
    """``"limit": true`` in the search body is refused rather than read as 1."""
    r = client.post("/api/v1/knowledge/search", json={"query": "focus", "limit": True})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "limit"]
