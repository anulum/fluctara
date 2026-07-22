# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Expansion Compat Authorisation Tests
"""Authentication tests for /api/v3/clinical-expansion/*.

The clinical-expansion surface generates therapeutic audio (pain management,
endorphin release, psychedelic session/integration, addiction and PTSD support,
autism sensory, Parkinson gait, generic clinical session). Ported from the
single-user CCW standalone, its whole surface answered any caller with no
bearer token, while every sibling clinical / audio-generation compat router
gates each route on the caller's identity. These tests pin that every route now
requires identity — an explicitly token-less client is refused with 401.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.server import create_app


@pytest.fixture
def anon() -> TestClient:
    # An explicitly token-less client — the shared conftest ``client`` fixture
    # injects a bearer token, so it would never exercise the missing-identity path.
    return TestClient(create_app())


# (method, path) for every clinical-expansion route. POST bodies are sent empty:
# the identity gate is refused before any body validation runs.
ROUTES = [
    ("get", "/api/v3/clinical-expansion/status"),
    ("post", "/api/v3/clinical-expansion/pain-management"),
    ("post", "/api/v3/clinical-expansion/endorphin-release"),
    ("post", "/api/v3/clinical-expansion/psychedelic-session"),
    ("post", "/api/v3/clinical-expansion/psychedelic-integration"),
    ("post", "/api/v3/clinical-expansion/addiction-support"),
    ("post", "/api/v3/clinical-expansion/ptsd-support"),
    ("post", "/api/v3/clinical-expansion/autism-sensory"),
    ("post", "/api/v3/clinical-expansion/parkinson-gait"),
    ("post", "/api/v3/clinical-expansion/session"),
]


class TestClinicalExpansionRequiresIdentity:
    @pytest.mark.parametrize(("method", "path"), ROUTES)
    def test_anonymous_is_401(self, anon: TestClient, method: str, path: str) -> None:
        kwargs: dict[str, Any] = {"json": {}} if method == "post" else {}
        assert anon.request(method.upper(), path, **kwargs).status_code == 401
