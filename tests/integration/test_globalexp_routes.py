# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Global Expansion Route Contract Tests
"""End-to-end contract tests for the ``/api/v1/globalexp`` route module.

Drives the real global-expansion HTTP surface through ``TestClient`` against the
live in-memory ``GlobalExpansionSuite`` (no mocks): the region and compliance-
framework catalogues (found + 404), the residency-policy / partner / regulatory-
document / regional-deployment create-list-get lifecycles with their region
filters, partner certification, deployment activation (pending -> active), every
404 branch, and the auth contract (no exempt prefix -> 401 anonymous). Engine
logic (region metadata, framework requirements) lives in
``tests/unit/test_globalexp.py``; this file pins the HTTP route contract.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app: FastAPI = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(scope="module")
def app() -> FastAPI:
    return _app


@pytest.fixture(autouse=True)
def reset_engine(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Each test starts from an empty global-expansion store (isolated StaticPool database).

    ``gx-user`` (the default caller) holds the operator role so the
    operational-record routes (residency/partners/documents/deployments) are
    reachable; the static region/framework catalogues need no operator role.
    """
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "gx-user")
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _as(app: FastAPI, uid: str = "gx-user") -> TestClient:
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return c


class TestRegionsAndFrameworks:
    def test_regions_catalogue(self, app: FastAPI) -> None:
        regions = _as(app).get("/api/v1/globalexp/regions").json()["regions"]
        ids = {r["region"] for r in regions}
        assert {"na_east", "eu_west", "uk", "asia_east"} <= ids
        assert len(regions) == 12
        eu = next(r for r in regions if r["region"] == "eu_west")
        assert "gdpr" in eu["frameworks"]

    def test_get_region_found_and_missing(self, app: FastAPI) -> None:
        cm = _as(app)
        r = cm.get("/api/v1/globalexp/regions/uk")
        assert r.status_code == 200
        assert r.json()["region"] == "uk"
        assert cm.get("/api/v1/globalexp/regions/atlantis").status_code == 404

    def test_region_frameworks_list(self, app: FastAPI) -> None:
        cm = _as(app)
        r = cm.get("/api/v1/globalexp/regions/eu_west/frameworks")
        assert r.status_code == 200
        assert isinstance(r.json()["frameworks"], list)
        missing = cm.get("/api/v1/globalexp/regions/atlantis/frameworks")
        assert missing.status_code == 404
        assert missing.json()["detail"] == "Region not found"

    def test_frameworks_catalogue(self, app: FastAPI) -> None:
        frameworks = _as(app).get("/api/v1/globalexp/frameworks").json()["frameworks"]
        ids = {f["framework"] for f in frameworks}
        assert {"gdpr", "hipaa", "pipeda", "lgpd", "pipa", "pdpa"} == ids

    def test_get_framework_found_and_missing(self, app: FastAPI) -> None:
        cm = _as(app)
        r = cm.get("/api/v1/globalexp/frameworks/gdpr")
        assert r.status_code == 200
        assert r.json()["framework"] == "gdpr"
        assert cm.get("/api/v1/globalexp/frameworks/nope").status_code == 404


class TestResidency:
    def test_create_list_get_with_region_filter(self, app: FastAPI) -> None:
        cm = _as(app)
        eu = cm.post(
            "/api/v1/globalexp/residency", json={"region": "eu_west", "tier": "regional"}
        ).json()
        assert eu["region"] == "eu_west"
        assert eu["tier"] == "regional"
        assert eu["storage_location"] == "eu_west-primary"
        cm.post("/api/v1/globalexp/residency", json={"region": "uk"})
        assert len(cm.get("/api/v1/globalexp/residency").json()["policies"]) == 2
        filtered = cm.get("/api/v1/globalexp/residency", params={"region": "eu_west"}).json()[
            "policies"
        ]
        assert [p["policy_id"] for p in filtered] == [eu["policy_id"]]
        got = cm.get(f"/api/v1/globalexp/residency/{eu['policy_id']}")
        assert got.status_code == 200
        assert got.json()["policy_id"] == eu["policy_id"]

        dedup = cm.post(
            "/api/v1/globalexp/residency",
            json={
                "region": "eu_west",
                "tier": "regional",
                "allowed_transfer_regions": ["uk", "eu_central", "uk"],
            },
        )
        assert dedup.status_code == 200
        assert dedup.json()["allowed_transfer_regions"] == ["uk", "eu_central"]

        bad_region = cm.post("/api/v1/globalexp/residency", json={"region": "atlantis"})
        assert bad_region.status_code == 400
        assert bad_region.json()["detail"] == "Invalid region"

        bad_tier = cm.post(
            "/api/v1/globalexp/residency", json={"region": "eu_west", "tier": "intergalactic"}
        )
        assert bad_tier.status_code == 400
        assert bad_tier.json()["detail"] == "Invalid residency tier"

        bad_transfer = cm.post(
            "/api/v1/globalexp/residency",
            json={"region": "eu_west", "allowed_transfer_regions": ["atlantis"]},
        )
        assert bad_transfer.status_code == 400
        assert bad_transfer.json()["detail"] == "Invalid transfer region"

        bad_filter = cm.get("/api/v1/globalexp/residency", params={"region": "atlantis"})
        assert bad_filter.status_code == 400
        assert bad_filter.json()["detail"] == "Invalid region"

    def test_get_missing_policy_is_404(self, app: FastAPI) -> None:
        assert _as(app).get("/api/v1/globalexp/residency/nope").status_code == 404


class TestPartners:
    def test_add_list_certify_and_get(self, app: FastAPI) -> None:
        cm = _as(app)
        p = cm.post(
            "/api/v1/globalexp/partners", json={"region": "na_east", "name": "PartnerCo"}
        ).json()
        assert p["region"] == "na_east"
        assert p["certified"] is False
        assert p["certification_date"] is None
        pid = p["partner_id"]
        assert [
            x["partner_id"] for x in cm.get("/api/v1/globalexp/partners").json()["partners"]
        ] == [pid]
        cert = cm.post(f"/api/v1/globalexp/partners/{pid}/certify")
        assert cert.status_code == 200
        assert cert.json()["certified"] is True
        first_cert_date = cert.json()["certification_date"]
        assert first_cert_date is not None
        assert cm.get(f"/api/v1/globalexp/partners/{pid}").json()["certified"] is True

        recert = cm.post(f"/api/v1/globalexp/partners/{pid}/certify")
        assert recert.status_code == 200
        assert recert.json()["certification_date"] == first_cert_date

        bad_partner = cm.post(
            "/api/v1/globalexp/partners", json={"region": "atlantis", "name": "BadCo"}
        )
        assert bad_partner.status_code == 400
        assert bad_partner.json()["detail"] == "Invalid region"

        bad_partner_filter = cm.get("/api/v1/globalexp/partners", params={"region": ""})
        assert bad_partner_filter.status_code == 400
        assert bad_partner_filter.json()["detail"] == "Invalid region"

    def test_missing_partner_get_and_certify_are_404(self, app: FastAPI) -> None:
        cm = _as(app)
        assert cm.get("/api/v1/globalexp/partners/nope").status_code == 404
        assert cm.post("/api/v1/globalexp/partners/nope/certify").status_code == 404


class TestDocuments:
    def test_create_list_filter_and_get(self, app: FastAPI) -> None:
        cm = _as(app)
        d = cm.post(
            "/api/v1/globalexp/documents",
            json={"region": "uk", "doc_type": "privacy_notice", "title": "PN v1"},
        ).json()
        assert d["region"] == "uk"
        assert d["doc_type"] == "privacy_notice"
        assert d["version"] == "1.0"
        assert d["effective_date"]  # defaulted to today
        did = d["doc_id"]
        by_type = cm.get(
            "/api/v1/globalexp/documents", params={"doc_type": "privacy_notice"}
        ).json()["documents"]
        assert [x["doc_id"] for x in by_type] == [did]
        assert cm.get(f"/api/v1/globalexp/documents/{did}").json()["doc_id"] == did

        bad_doc = cm.post(
            "/api/v1/globalexp/documents",
            json={"region": "atlantis", "doc_type": "dpa", "title": "Bad"},
        )
        assert bad_doc.status_code == 400
        assert bad_doc.json()["detail"] == "Invalid region"

    @pytest.mark.parametrize("doc_type", ["privacy_policy", "DPA", "", "consent_form"])
    def test_an_unknown_document_type_is_refused(self, app: FastAPI, doc_type: str) -> None:
        """Create and the type filter refuse a type outside ``DocumentType`` with a fixed 400."""
        cm = _as(app)
        created = cm.post(
            "/api/v1/globalexp/documents",
            json={"region": "uk", "doc_type": doc_type, "title": "T"},
        )
        assert (created.status_code, created.json()["detail"]) == (400, "Invalid document type")
        listed = cm.get("/api/v1/globalexp/documents", params={"doc_type": doc_type})
        assert (listed.status_code, listed.json()["detail"]) == (400, "Invalid document type")
        assert cm.get("/api/v1/globalexp/documents").json()["documents"] == []

    def test_missing_document_is_404(self, app: FastAPI) -> None:
        assert _as(app).get("/api/v1/globalexp/documents/nope").status_code == 404


class TestDeployments:
    def test_create_list_get_activate(self, app: FastAPI) -> None:
        cm = _as(app)
        d = cm.post(
            "/api/v1/globalexp/deployments", json={"region": "eu_west", "version": "1.0.0"}
        ).json()
        assert d["region"] == "eu_west"
        assert d["status"] == "pending"
        assert d["endpoint"] == "https://eu_west.fluctara.io"
        did = d["deployment_id"]
        filtered = cm.get("/api/v1/globalexp/deployments", params={"region": "eu_west"}).json()[
            "deployments"
        ]
        assert [x["deployment_id"] for x in filtered] == [did]
        assert cm.get(f"/api/v1/globalexp/deployments/{did}").json()["status"] == "pending"
        act = cm.post(f"/api/v1/globalexp/deployments/{did}/activate")
        assert act.status_code == 200
        assert act.json()["status"] == "active"
        first_deployed_at = act.json()["deployed_at"]
        assert first_deployed_at is not None

        react = cm.post(f"/api/v1/globalexp/deployments/{did}/activate")
        assert react.status_code == 200
        assert react.json()["deployed_at"] == first_deployed_at

        custom_ep = cm.post(
            "/api/v1/globalexp/deployments",
            json={
                "region": "uk",
                "version": "1.0.1",
                "endpoint": "https://uk-edge.fluctara.io",
            },
        )
        assert custom_ep.status_code == 200
        assert custom_ep.json()["endpoint"] == "https://uk-edge.fluctara.io"

        bad_dep_region = cm.post(
            "/api/v1/globalexp/deployments",
            json={"region": "evil.example#", "version": "1.0.0"},
        )
        assert bad_dep_region.status_code == 400
        assert bad_dep_region.json()["detail"] == "Invalid region"

        for bad_url in [
            "http://169.254.169.254/latest/meta-data",
            "javascript:alert(1)",
            "https://uk.fluctara.io/bad space",
            "https://a\x7fb.com",
            "https://",
            "https://:443",
            "https://user@",
            "https://@/",
            "https://user:pass@uk.fluctara.io",
            "https://[::1",
            "https://[evil]/",
            "https://uk.fluctara.io:99999",
            "https://uk.fluctara.io:abc",
            "https://uk.fluctara.io:0",
        ]:
            bad_ep = cm.post(
                "/api/v1/globalexp/deployments",
                json={"region": "uk", "version": "1.0.0", "endpoint": bad_url},
            )
            assert bad_ep.status_code == 400
            assert bad_ep.json()["detail"] == "Invalid deployment endpoint"

    def test_missing_deployment_get_and_activate_are_404(self, app: FastAPI) -> None:
        cm = _as(app)
        assert cm.get("/api/v1/globalexp/deployments/nope").status_code == 404
        assert cm.post("/api/v1/globalexp/deployments/nope/activate").status_code == 404


class TestAuthContract:
    def test_no_token_is_rejected(self, app: FastAPI) -> None:
        anon = TestClient(app)
        assert anon.get("/api/v1/globalexp/regions").status_code == 401
        assert anon.get("/api/v1/globalexp/frameworks").status_code == 401
        assert anon.post("/api/v1/globalexp/residency", json={"region": "uk"}).status_code == 401
