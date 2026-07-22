# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Protocols Compat Authorisation Tests
"""Authentication tests for the open /api/v3/clinical-protocols/* routes.

The GENUS consistency / recommendation routes already key their trackers by the
bearer subject, but the protocol audio generators (gamma, vagus, HRV coherence,
tinnitus), the status route and the GENUS prevention info/assess/start routes
answered any caller with no bearer token, while every sibling clinical / audio
compat router gates each route on identity. These tests pin that each of those
now requires identity — an explicitly token-less client is refused with 401.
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


# (method, path) for every route that was previously reachable without a token.
ROUTES = [
    ("get", "/api/v3/clinical-protocols/status"),
    ("post", "/api/v3/clinical-protocols/gamma"),
    ("post", "/api/v3/clinical-protocols/vagus"),
    ("post", "/api/v3/clinical-protocols/hrv-coherence"),
    ("post", "/api/v3/clinical-protocols/tinnitus"),
    ("get", "/api/v3/clinical-protocols/genus/prevention/info"),
    ("post", "/api/v3/clinical-protocols/genus/prevention/assess"),
    ("post", "/api/v3/clinical-protocols/genus/prevention/start"),
]


class TestClinicalProtocolsRequireIdentity:
    @pytest.mark.parametrize(("method", "path"), ROUTES)
    def test_anonymous_is_401(self, anon: TestClient, method: str, path: str) -> None:
        kwargs: dict[str, Any] = {"json": {}} if method == "post" else {}
        assert anon.request(method.upper(), path, **kwargs).status_code == 401
