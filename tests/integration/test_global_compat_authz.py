# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Global Expansion Compat Authorisation Tests
"""Authentication tests for /api/v3/global/*.

The global-expansion surface holds tenant-global OPERATOR configuration —
regions, compliance requirements and evidence, data-residency policies,
regional partners and their certifications, regulatory documents, and
deployment records. Ported from the single-user CCW standalone, the whole
surface answered any caller with no bearer token, so an anonymous caller
could register regions, rewrite compliance evidence, certify partners, or
plant regulatory documents (E2E general-hardening finding). These tests pin
that every route now requires identity — an explicitly token-less client is
refused with 401 on all 19 routes, writes and reads alike.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture
def anon() -> TestClient:
    # An explicitly token-less client — the shared conftest ``client`` fixture
    # injects a bearer token, so it would never exercise the missing-identity path.
    return TestClient(create_app())


@pytest.fixture
def non_operator(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    # Authenticated but NOT on the operator allowlist — the caller who must be
    # refused (403) on this tenant-global operator-config surface.
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "someone_else")
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('civilian', _AUTH_SECRET)}"
    return c


# (method, path) for every global-expansion route. POST/PUT bodies are sent
# empty: the identity gate refuses before any body validation runs.
ROUTES = [
    ("get", "/api/v3/global/status"),
    ("post", "/api/v3/global/regions"),
    ("get", "/api/v3/global/regions"),
    ("get", "/api/v3/global/regions/reg_x"),
    ("put", "/api/v3/global/regions/reg_x"),
    ("post", "/api/v3/global/compliance"),
    ("get", "/api/v3/global/compliance"),
    ("post", "/api/v3/global/compliance/cmp_x/satisfy"),
    ("get", "/api/v3/global/compliance/reg_x/check"),
    ("post", "/api/v3/global/residency"),
    ("get", "/api/v3/global/residency"),
    ("post", "/api/v3/global/partners/regional"),
    ("get", "/api/v3/global/partners/regional"),
    ("post", "/api/v3/global/partners/prt_x/certify"),
    ("post", "/api/v3/global/documents"),
    ("get", "/api/v3/global/documents"),
    ("get", "/api/v3/global/documents/doc_x"),
    ("post", "/api/v3/global/deployments"),
    ("get", "/api/v3/global/deployments"),
]


class TestGlobalExpansionRequiresIdentity:
    @pytest.mark.parametrize(("method", "path"), ROUTES)
    def test_anonymous_is_401(self, anon: TestClient, method: str, path: str) -> None:
        kwargs: dict[str, Any] = {"json": {}} if method in ("post", "put") else {}
        assert anon.request(method.upper(), path, **kwargs).status_code == 401


class TestGlobalExpansionRequiresOperator:
    @pytest.mark.parametrize(("method", "path"), ROUTES)
    def test_authenticated_non_operator_is_403(
        self, non_operator: TestClient, method: str, path: str
    ) -> None:
        # The operator gate refuses before any body validation runs, so empty
        # POST/PUT bodies still surface the 403 (not a 422).
        kwargs: dict[str, Any] = {"json": {}} if method in ("post", "put") else {}
        resp = non_operator.request(method.upper(), path, **kwargs)
        assert resp.status_code == 403
        assert resp.json()["detail"] == "Operator role required"
