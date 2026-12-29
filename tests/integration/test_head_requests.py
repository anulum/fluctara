# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — HEAD requests on the served application
"""A HEAD request runs no route that does not declare it, whatever FastAPI would do."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.platform.paid_routes import PAID_ROUTES
from fluctara.server import create_app

_AUTH_SECRET = os.environ["FLUCTARA_AUTH_SECRET"]


@pytest.fixture
def client() -> Iterator[TestClient]:
    """Serve the complete application."""
    with TestClient(create_app()) as served:
        yield served


def _account(name: str) -> dict[str, str]:
    """Return the headers of a signed-in account without a plan."""
    return {"Authorization": f"Bearer {create_token(name, _AUTH_SECRET)}"}


def test_paid_reading_routes_refuse_head(client: TestClient) -> None:
    """HEAD never passes the plan check of a paid route by carrying another method."""
    paths = sorted(path for method, path in PAID_ROUTES if method == "GET")
    assert paths
    for number, path in enumerate(paths):
        address = re.sub(r"\{[^}]+\}", "1", path)
        # An account of its own for each request keeps the daily quota out of the answer.
        reply = client.head(address, headers=_account(f"head-{number}"))
        assert (reply.status_code, reply.content) == (405, b""), address
        assert "GET" in reply.headers["allow"].split(", "), address


def test_unknown_address_stays_unknown(client: TestClient) -> None:
    """HEAD on an address without a route is not found, as before."""
    reply = client.head("/api/v1/no-such-address", headers=_account("head-unknown"))
    assert reply.status_code == 404


def test_declared_head_and_pages_answer(client: TestClient) -> None:
    """A route that declares HEAD and the static pages keep their answers."""
    assert client.head("/api/v1/health-data/withings/webhook").status_code == 200
    assert client.head("/static/index.html").status_code == 200
