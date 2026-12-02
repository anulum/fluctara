# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test OpenAPI Metadata
"""The generated OpenAPI document advertises real contact and licence terms.

A blank ``info`` block makes the published spec, the Swagger/ReDoc UIs, and any
generated SDK omit who owns the API and under what terms it may be used. These
tests pin the contact, the dual AGPL/commercial licence (an OpenAPI 3.1 SPDX
``identifier``), a substantive description, and that the document version tracks
the package version.
"""

from __future__ import annotations

import warnings
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara import __version__
from fluctara.server import create_app


def test_openapi_info_carries_contact(app: FastAPI) -> None:
    contact = app.openapi()["info"]["contact"]
    # Pydantic's URL type normalises the host with a trailing slash.
    assert contact["url"].rstrip("/") == "https://www.anulum.li"
    assert contact["email"] == "protoscience@anulum.li"
    assert contact["name"]


def test_openapi_info_carries_dual_license(app: FastAPI) -> None:
    license_info = app.openapi()["info"]["license"]
    assert license_info["identifier"] == "AGPL-3.0-or-later"
    assert "commercial" in license_info["name"].lower()
    # SPDX identifier and a url are mutually exclusive in OpenAPI 3.1.
    assert "url" not in license_info


def test_openapi_description_is_substantive(app: FastAPI) -> None:
    description = app.openapi()["info"]["description"]
    assert "SCPN" in description
    # Longer than the previous one-line placeholder, and free of marketing labels.
    assert len(description) > 80
    assert "consciousness-grade" not in description.lower()
    assert "audio entrainment engine" not in description.lower()
    assert description.startswith("Rust-first SCPN audio engine with biometric feedback")


def test_openapi_version_tracks_package(app: FastAPI) -> None:
    assert app.openapi()["info"]["version"] == __version__


def test_openapi_document_is_version_3_1(app: FastAPI) -> None:
    # The SPDX licence identifier requires the OpenAPI 3.1 document model.
    assert app.openapi()["openapi"].startswith("3.1")


def _production_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # Production mode fails closed without explicit store paths and a PHI key
    # (config guards + field_seal.ensure_writable), so a production-mode app in
    # a test needs the full explicit environment a real deployment carries.
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(tmp_path / "mail.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setenv("FLUCTARA_DELIVERY_DB_PATH", str(tmp_path / "delivery.db"))
    monkeypatch.setenv(
        "FLUCTARA_EVIDENCE_GRAPH_DB_PATH",
        str(tmp_path / "evidence-graph.db"),
    )
    monkeypatch.setenv(
        "FLUCTARA_CLAIM_LIFECYCLE_DB_PATH",
        str(tmp_path / "claim-lifecycle.db"),
    )
    monkeypatch.delenv("FLUCTARA_DB_URL", raising=False)
    monkeypatch.setenv("FLUCTARA_ORM_DB_PATH", str(tmp_path / "orm.db"))
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", "unit-test-auth-secret")
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "unit-test-phi-key")
    monkeypatch.setenv("FLUCTARA_PRIVACY_HMAC_KEY", "p" * 32)
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_ID", "fluctara.test")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_ORIGIN", "https://fluctara.test")


class TestSchemaWithdrawnInProduction:
    """Production mounts no schema or interactive docs (public-surface withdrawal).

    The document is the complete API surface of an unreleased product; serving
    it anonymously leaks the full feature map. Production must not mount the
    endpoints at all, while development and the test suite keep them.
    """

    def test_production_mounts_no_schema_or_docs(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        _production_env(monkeypatch, tmp_path)
        app = create_app()
        assert app.openapi_url is None
        assert app.docs_url is None
        assert app.redoc_url is None
        anonymous = TestClient(app)
        for path in ("/openapi.json", "/docs", "/redoc"):
            assert anonymous.get(path).status_code == 404, path

    def test_development_default_keeps_schema_and_docs(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)
        app = create_app()
        assert app.openapi_url == "/openapi.json"
        anonymous = TestClient(app)
        assert anonymous.get("/openapi.json").status_code == 200
        assert anonymous.get("/docs").status_code == 200

    @pytest.mark.parametrize("value", ["0", "false", "no", ""])
    def test_falsy_production_values_keep_schema(
        self, monkeypatch: pytest.MonkeyPatch, value: str
    ) -> None:
        monkeypatch.setenv("FLUCTARA_PRODUCTION", value)
        app = create_app()
        assert app.openapi_url == "/openapi.json"
        assert app.docs_url == "/docs"
        assert app.redoc_url == "/redoc"


def test_no_duplicate_operation_ids() -> None:
    """Two routes must never share a path+method (it silently shadows a handler).

    FastAPI emits a ``Duplicate Operation ID`` warning when two routes generate
    the same operationId; the loser is dropped from the spec while the
    first-registered route still answers at runtime, so the document and the live
    behaviour diverge. Build a fresh app and assert the warning never fires.
    """
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        create_app().openapi()
    duplicates = [w for w in caught if "Duplicate Operation ID" in str(w.message)]
    assert not duplicates, [str(w.message) for w in duplicates]


def test_programme_catalogue_openapi_surface_is_explicit(app: FastAPI) -> None:
    """The generated document exposes the real owner/operator catalogue contract."""

    document = app.openapi()
    paths = document["paths"]
    assert "/api/v1/programmes" in paths
    assert "/api/v1/programmes/{programme_id}/versions" in paths
    assert "/api/v1/programmes/{programme_id}/versions/{version}/transitions" in paths
    assert "/api/v1/programmes/collections/{collection_id}/members" in paths
    assert "/api/v1/programmes/export" in paths
    schemas = document["components"]["schemas"]
    sku = schemas["ProgrammeSku"]
    assert sku["properties"]["local_only"]["const"] is True
    assert sku["properties"]["provider_product_created"]["const"] is False
    assert sku["properties"]["provider_price_created"]["const"] is False


def test_public_catalogue_openapi_surface_is_get_only_and_non_fielding(app: FastAPI) -> None:
    """The public projection cannot advertise mutation, approval, or Offer data."""

    document = app.openapi()
    paths = document["paths"]
    catalogue_paths = {
        path: operations
        for path, operations in paths.items()
        if path.startswith("/api/v1/catalogue")
    }
    assert set(catalogue_paths) == {
        "/api/v1/catalogue",
        "/api/v1/catalogue/products/{programme_id}/{version}",
        "/api/v1/catalogue/collections/{collection_id}",
    }
    assert all(set(operations) == {"get"} for operations in catalogue_paths.values())
    schemas = document["components"]["schemas"]
    projection = schemas["CatalogueProjection"]["properties"]
    assert projection["pricing_experiment_active"]["const"] is False
    assert projection["personalized_pricing"]["const"] is False
    assert projection["provider_mutation"]["const"] is False
    price = schemas["PublicPrice"]["properties"]
    assert price["owner_approved"]["const"] is False
    assert price["local_only"]["const"] is True
    assert price["provider_product_created"]["const"] is False
    assert price["provider_price_created"]["const"] is False
    structured = schemas["ProductStructuredData"]
    assert structured["additionalProperties"] is False
    assert "offers" not in structured["properties"]
