# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Advanced-Sleep Authorisation Tests
"""Anonymous-rejection regression for the /api/v3/advanced-sleep routes.

The advanced-sleep compat surface (sleep-induction / chronotype / dream / power-nap
/ session audio generation and sleep-debt calculation) must sit behind the same
per-request identity gate as its sibling compat routers: every route depends on
``get_current_user_id``, so a caller without a bearer token is rejected with 401
before any handler or service runs. Bodies/queries below are valid, so the only
possible failure is the missing identity — this pins the auth gate, not input
validation.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.server import create_app

_BASE = "/api/v3/advanced-sleep"

# (method, path, request-kwargs). Bodies use model defaults (all fields optional)
# and required query/body values are supplied, so a valid token is the only thing
# missing for these anonymous calls.
_ROUTES = [
    ("get", "/status", {}),
    ("post", "/induction", {"json": {}}),
    ("post", "/chronotype/assess", {"json": {}}),
    ("post", "/chronotype/protocol", {"params": {"chronotype": "wolf"}}),
    ("post", "/dream/rem-enhancement", {}),
    ("post", "/dream/lucid", {}),
    ("post", "/polyphasic/power-nap", {}),
    ("post", "/session", {"json": {}}),
    ("post", "/debt/calculate", {"json": []}),
]


@pytest.fixture(scope="module")
def anon() -> TestClient:
    """Return an unauthenticated TestClient with no Authorization header."""
    # A bare client with no Authorization header — unlike the shared ``client``
    # fixture, which injects a bearer token.
    return TestClient(create_app())


class TestUnauthenticated:
    """Anonymous rejection matrix for all /api/v3/advanced-sleep routes."""

    @pytest.mark.parametrize(("method", "path", "kwargs"), _ROUTES)
    def test_anonymous_is_rejected(
        self, anon: TestClient, method: str, path: str, kwargs: dict[str, Any]
    ) -> None:
        """Every advanced-sleep endpoint refuses unauthenticated requests with 401."""
        response = anon.request(method.upper(), f"{_BASE}{path}", **kwargs)
        assert response.status_code == 401, f"{method} {path} -> {response.status_code}"
