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

import asyncio
import logging
import warnings
from pathlib import Path

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from fluctara import __version__
from fluctara import server as server_module
from fluctara.billing.listening_store import ListeningStore
from fluctara.devices.provider_integration import ProviderIntegrationUnavailable
from fluctara.middleware.shared_counters import create_shared_counter_store
from fluctara.platform.auth import create_token
from fluctara.server import create_app
from tests.unit._module_copy import fresh_copy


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


def test_no_duplicate_operation_ids(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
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

    # Legacy _AUTH_SECRET proxy operations and configured-secret silent import.
    secret = server_module._AUTH_SECRET
    secret_str = str(secret)
    assert repr(secret) == repr(secret_str)
    assert bool(secret) is True
    assert len(secret) == len(secret_str)
    assert secret == secret_str
    assert secret.encode() == secret_str.encode()

    with monkeypatch.context() as ctx:
        ctx.setenv("FLUCTARA_AUTH_SECRET", "configured-unit-secret")
        with warnings.catch_warnings(record=True) as import_warnings:
            warnings.simplefilter("always")
            fresh_copy(server_module, ctx)
        assert not [w for w in import_warnings if "ephemeral secret" in str(w.message)]

    # Env integer/float parsing edge cases.
    with monkeypatch.context() as ctx:
        ctx.delenv("FLUCTARA_TEST_INT", raising=False)
        assert server_module._int_env("FLUCTARA_TEST_INT", 7) == 7
        ctx.setenv("FLUCTARA_TEST_INT", "bad")
        assert server_module._int_env("FLUCTARA_TEST_INT", 7) == 7
        ctx.setenv("FLUCTARA_TEST_INT", "0")
        assert server_module._int_env("FLUCTARA_TEST_INT", 7) == 7
        ctx.setenv("FLUCTARA_TEST_INT", "12")
        assert server_module._int_env("FLUCTARA_TEST_INT", 7) == 12

        ctx.delenv("FLUCTARA_TEST_FLOAT", raising=False)
        assert server_module._float_env("FLUCTARA_TEST_FLOAT", 3.5) == 3.5
        ctx.setenv("FLUCTARA_TEST_FLOAT", "bad")
        assert server_module._float_env("FLUCTARA_TEST_FLOAT", 3.5) == 3.5
        ctx.setenv("FLUCTARA_TEST_FLOAT", "-1.0")
        assert server_module._float_env("FLUCTARA_TEST_FLOAT", 3.5) == 3.5
        ctx.setenv("FLUCTARA_TEST_FLOAT", "2.5")
        assert server_module._float_env("FLUCTARA_TEST_FLOAT", 3.5) == 2.5

    # Database startup failures log only the exception class, never credentials.
    with monkeypatch.context() as ctx:

        def _boom() -> object:
            raise RuntimeError("postgresql://super-secret-pw@db.internal/fluctara")

        ctx.setattr("fluctara.db.engine.get_engine", _boom)
        with caplog.at_level(logging.WARNING, logger="fluctara.server"):
            server_module._open_process_database()
        assert "process database open failed: RuntimeError" in caplog.text
        assert "super-secret-pw" not in caplog.text

    # Lifespan with and without Redis/stores, including one passkey-recovery drain cycle.
    async def _run_lifespans() -> None:
        bare_app = FastAPI()
        async with server_module._compose_lifespan(None)(bare_app) as state:
            assert "security_notice_ready" in state

        rich_app = FastAPI()
        rich_app.state.listening_store = ListeningStore(":memory:")
        rich_app.state.shared_counters = create_shared_counter_store(
            db_path=str(tmp_path / "lifespan_counters.db"), redis_url=None
        )
        async with server_module._compose_lifespan("redis://127.0.0.1:6379/0")(rich_app):
            await asyncio.sleep(1.05)
        assert not hasattr(rich_app.state, "listening_store")
        assert not hasattr(rich_app.state, "shared_counters")

    with monkeypatch.context() as ctx:
        ctx.setattr("fluctara.ws.backplane.HAS_REDIS", False)
        ctx.setenv("FLUCTARA_PASSKEY_RECOVERY_DRAIN_INTERVAL_SECONDS", "0.1")
        asyncio.run(_run_lifespans())

    # Optional telemetry/tracing/counter wiring, missing static dir, and exception handlers.
    with monkeypatch.context() as ctx:
        ctx.setattr(server_module, "ROUTERS", ())
        ctx.setattr(server_module, "WS_ROUTERS", ())
        ctx.setenv("FLUCTARA_SENTRY_DSN", "https://key@example.test/1")
        ctx.setenv("FLUCTARA_OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:4318")
        ctx.setenv("FLUCTARA_SHARED_COUNTERS_DB_PATH", str(tmp_path / "app_counters.db"))
        ctx.setenv("FLUCTARA_METRICS_ENABLED", "1")
        ctx.setattr("fluctara.telemetry.init_error_tracking", lambda *_a, **_kw: False)
        ctx.setattr("fluctara.telemetry.init_tracing", lambda _ep: True)
        ctx.setattr("fluctara.telemetry.metrics.HAS_PROMETHEUS", False)
        ctx.setattr(server_module, "_STATIC_DIR", tmp_path / "missing_static")

        minimal = create_app()
        probe = APIRouter()

        @probe.get("/probe-unavailable")
        async def _unavailable() -> dict[str, str]:
            raise ProviderIntegrationUnavailable(
                "garmin", "OAuth exchange", "Configure Garmin credentials."
            )

        @probe.get("/probe-typed")
        async def _typed(n: int) -> dict[str, int]:
            return {"n": n}

        minimal.include_router(probe)
        client = TestClient(minimal)
        client.headers["Authorization"] = (
            f"Bearer {create_token('probe', server_module._AUTH_SECRET)}"
        )
        refused = client.get("/probe-unavailable")
        assert refused.status_code == 501
        assert refused.json()["provider"] == "garmin"
        assert client.get("/probe-typed?n=not-an-int").status_code == 422
        assert client.get("/probe-does-not-exist").status_code == 404
        assert minimal.state.shared_counters is not None
        minimal.state.shared_counters.close()

    with monkeypatch.context() as ctx:
        ctx.setattr(server_module, "ROUTERS", ())
        ctx.setattr(server_module, "WS_ROUTERS", ())
        with_static = create_app()
        redirect = TestClient(with_static).get("/", follow_redirects=False)
        assert redirect.status_code in (302, 307)
        assert redirect.headers["location"] == "/static/index.html"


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
        "/api/v1/catalogue/anatomy/{pack}",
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
