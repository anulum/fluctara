# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Integration Hub Route Contract Tests
"""End-to-end contract tests for the ``/api/v1/hub`` route module.

Drives the real integration-hub HTTP surface through ``TestClient`` against
the live ORM-backed ``IntegrationHub`` on an isolated StaticPool database
(real SQLite relational isolation): partner registration with the exact record
shape (``fluc_``-prefixed API key, tier-derived rate limit incl. the
unknown-tier 100 default), tier upgrades re-deriving the limit, webhook
creation/listing/deletion maintaining the partner's webhook roster, the
four-template catalogue with its category filter, strict payload/parameter
validation, OpenAPI schema publication, every 404 branch, and the auth
contract (no exempt prefix -> 401 anonymous). The current missing-partner
``GET /webhooks/{partner_id}`` -> empty-list behaviour is pinned as-is.
Restart survival is pinned in ``test_hub_persistence.py``.

Shared deployment state now requires the existing verified-JWT operator role.
The foreign-account regression is a mandatory passing authorisation test.
Engine-level hub logic (sandbox calls, key validation) lives in the
integration hub's unit surface; this file pins the HTTP route contract.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.api.v1 import hub as hub_routes
from fluctara.db.deps import get_db
from fluctara.db.models import Base, GenericStore
from fluctara.hub.integrations import IntegrationHub
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_OPERATOR_ENV_KEY = "FLUCTARA_OPERATOR_USERS"

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    """Yield an isolated SQLite session bound to the in-memory hub engine."""
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app: FastAPI = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(scope="module")
def app() -> FastAPI:
    """Return the shared FastAPI test application with isolated DB wiring."""
    return _app


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    """Reset the relational hub store and grant operator access to alice-hub."""
    present = {_OPERATOR_ENV_KEY} & os.environ.keys()
    saved_env = dict(zip(present, map(os.environ.__getitem__, present), strict=True))
    os.environ[_OPERATOR_ENV_KEY] = "alice-hub"
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    try:
        yield
    finally:
        os.environ.pop(_OPERATOR_ENV_KEY, None)
        os.environ.update(saved_env)


def _as(app: FastAPI, uid: str) -> TestClient:
    """Create a TestClient authenticated with a signed bearer token for ``uid``."""
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return c


def _partner(client: TestClient, name: str = "PartnerX", tier: str = "sandbox") -> dict[str, Any]:
    """Register a partner via HTTP and return its decoded JSON response."""
    r = client.post("/api/v1/hub/partners", json={"name": name, "tier": tier})
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


class TestPartnerRegistration:
    """Contract tests for partner registration, listing, retrieval, and validation."""

    def test_register_returns_full_record_with_derived_rate_limit(self, app: FastAPI) -> None:
        """Registering a sandbox partner returns its full shape and one-time API key."""
        alice = _as(app, "alice-hub")
        body = _partner(alice, "PartnerX", "sandbox")
        assert len(body["partner_id"]) == 12
        assert body["name"] == "PartnerX"
        assert body["tier"] == "sandbox"
        assert (
            body["api_key"].startswith(f"fluc_{body['api_key_id']}_") and len(body["api_key"]) == 61
        )
        assert body["api_key_issued_at"] == body["created_at"]
        assert body["rate_limit"] == 100
        assert body["active"] is True
        assert body["webhooks"] == []
        assert body["created_at"]

    def test_register_tier_drives_rate_limit(self, app: FastAPI) -> None:
        """Recognised partner tiers resolve to their declared hourly request limits."""
        alice = _as(app, "alice-hub")
        assert _partner(alice, "B", "basic")["rate_limit"] == 1000
        assert _partner(alice, "E", "enterprise")["rate_limit"] == 100000

    def test_register_unknown_tier_defaults_to_100(self, app: FastAPI) -> None:
        """An unrecognised non-blank tier token defaults its rate limit to 100."""
        alice = _as(app, "alice-hub")
        body = _partner(alice, "U", "no-such-tier")
        assert body["tier"] == "no-such-tier"
        assert body["rate_limit"] == 100

    def test_register_trims_name_and_tier_and_accepts_contact_email(self, app: FastAPI) -> None:
        """Outer whitespace on name and tier is trimmed and a valid contact email is stored."""
        alice = _as(app, "alice-hub")
        r = alice.post(
            "/api/v1/hub/partners",
            json={
                "name": "  Acme Lab  ",
                "tier": "  basic  ",
                "contact_email": "ops@acme.example",
            },
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["name"] == "Acme Lab"
        assert body["tier"] == "basic"
        assert body["contact_email"] == "ops@acme.example"
        assert body["rate_limit"] == 1000

    def test_register_rejects_unknown_fields_and_non_string_types(self, app: FastAPI) -> None:
        """Extra fields and non-string partner registration values return 422 without writes."""
        alice = _as(app, "alice-hub")
        bad_payloads: tuple[dict[str, Any], ...] = (
            {"name": "PartnerX", "extra": "unexpected"},
            {"name": 123},
            {"name": "PartnerX", "tier": True},
            {"name": "PartnerX", "contact_email": 99},
        )
        for payload in bad_payloads:
            assert alice.post("/api/v1/hub/partners", json=payload).status_code == 422
        assert alice.get("/api/v1/hub/partners").json()["partners"] == []

    def test_register_rejects_blank_control_or_malformed_contact_fields(self, app: FastAPI) -> None:
        """Blank names/tiers, control characters, and malformed contact emails return 422."""
        alice = _as(app, "alice-hub")
        bad_payloads: tuple[dict[str, Any], ...] = (
            {"name": ""},
            {"name": "   "},
            {"name": "Bad\nName"},
            {"name": "PartnerX", "tier": ""},
            {"name": "PartnerX", "tier": "   "},
            {"name": "PartnerX", "tier": "two words"},
            {"name": "PartnerX", "tier": "basic\x00"},
            {"name": "PartnerX", "contact_email": "   "},
            {"name": "PartnerX", "contact_email": "not-an-email"},
            {"name": "PartnerX", "contact_email": "a@b@c"},
            {"name": "PartnerX", "contact_email": "a b@acme.example"},
        )
        for payload in bad_payloads:
            assert alice.post("/api/v1/hub/partners", json=payload).status_code == 422
        assert alice.get("/api/v1/hub/partners").json()["partners"] == []

    def test_list_and_get_return_the_registered_record(self, app: FastAPI) -> None:
        """Listing and reading by partner ID return the identical redacted partner record."""
        alice = _as(app, "alice-hub")
        pid = _partner(alice)["partner_id"]
        listed = alice.get("/api/v1/hub/partners").json()["partners"]
        assert [p["partner_id"] for p in listed] == [pid]
        got = alice.get(f"/api/v1/hub/partners/{pid}")
        assert got.status_code == 200
        assert got.json() == listed[0]

    def test_get_missing_partner_is_404(self, app: FastAPI) -> None:
        """Reading an unknown partner identifier returns 404."""
        alice = _as(app, "alice-hub")
        assert alice.get("/api/v1/hub/partners/nope").status_code == 404

    def test_foreign_caller_should_not_read_partner_api_keys(self, app: FastAPI) -> None:
        """Non-operator callers receive 403 and no API key material on partner listings."""
        alice = _as(app, "alice-hub")
        _partner(alice)
        mallory = _as(app, "mallory-hub")
        r = mallory.get("/api/v1/hub/partners")
        assert r.status_code == 403
        assert "api_key" not in r.text


class TestPartnerApiKeys:
    """Contract tests for partner API-key hashing, rotation, revocation, and path validation."""

    def test_no_stored_row_contains_the_key_after_registration(self, app: FastAPI) -> None:
        """Persisted store rows and read endpoints never expose the plaintext API key."""
        alice = _as(app, "alice-hub")
        body = _partner(alice)
        key = body["api_key"]
        secret = key[18:]
        with _TestSession() as db:
            rows = db.query(GenericStore).filter(GenericStore.engine == "hub").all()
            assert rows
            for row in rows:
                assert key not in row.entity_id and secret not in row.entity_id
                assert key not in row.data_json and secret not in row.data_json
        listed = alice.get("/api/v1/hub/partners").text
        got = alice.get(f"/api/v1/hub/partners/{body['partner_id']}").text
        assert key not in listed and key not in got
        assert '"api_key"' not in listed and '"api_key"' not in got

    def test_the_key_validates_once_issued(self, app: FastAPI) -> None:
        """An issued partner key resolves back to its partner via ``IntegrationHub``."""
        alice = _as(app, "alice-hub")
        body = _partner(alice)
        with _TestSession() as db:
            found = IntegrationHub(db=db).validate_api_key(body["api_key"])
        assert found is not None and found.partner_id == body["partner_id"]

    def test_a_rotated_key_invalidates_the_old_one(self, app: FastAPI) -> None:
        """Rotating a partner key returns a new key and immediately invalidates the old one."""
        alice = _as(app, "alice-hub")
        body = _partner(alice)
        r = alice.post(f"/api/v1/hub/partners/{body['partner_id']}/api-key/rotate")
        assert r.status_code == 200, r.text
        rotated = r.json()
        assert rotated["partner_id"] == body["partner_id"]
        assert rotated["api_key"].startswith(f"fluc_{rotated['api_key_id']}_")
        assert rotated["api_key_id"] != body["api_key_id"]
        with _TestSession() as db:
            hub = IntegrationHub(db=db)
            assert hub.validate_api_key(body["api_key"]) is None
            assert hub.validate_api_key(rotated["api_key"]) is not None
        got = alice.get(f"/api/v1/hub/partners/{body['partner_id']}").json()
        assert got["api_key_id"] == rotated["api_key_id"]

    def test_a_revoked_key_no_longer_validates(self, app: FastAPI) -> None:
        """Revoking a partner key disables validation without issuing a replacement."""
        alice = _as(app, "alice-hub")
        body = _partner(alice)
        r = alice.delete(f"/api/v1/hub/partners/{body['partner_id']}/api-key")
        assert r.status_code == 200
        assert r.json() == {"partner_id": body["partner_id"], "revoked": True}
        with _TestSession() as db:
            assert IntegrationHub(db=db).validate_api_key(body["api_key"]) is None

    def test_rotate_and_revoke_an_unknown_partner_are_404(self, app: FastAPI) -> None:
        """Rotating or revoking an unknown partner identifier returns 404."""
        alice = _as(app, "alice-hub")
        assert alice.post("/api/v1/hub/partners/nope/api-key/rotate").status_code == 404
        assert alice.delete("/api/v1/hub/partners/nope/api-key").status_code == 404

    def test_key_routes_require_the_operator_role(self, app: FastAPI) -> None:
        """Ordinary authenticated users receive 403 on key rotation and revocation."""
        alice = _as(app, "alice-hub")
        pid = _partner(alice)["partner_id"]
        mallory = _as(app, "mallory-hub")
        assert mallory.post(f"/api/v1/hub/partners/{pid}/api-key/rotate").status_code == 403
        assert mallory.delete(f"/api/v1/hub/partners/{pid}/api-key").status_code == 403

    def test_partner_routes_reject_blank_or_whitespace_partner_ids(self, app: FastAPI) -> None:
        """Blank or interior-whitespace partner path segments return 422."""
        alice = _as(app, "alice-hub")
        assert alice.get("/api/v1/hub/partners/%20%20").status_code == 422
        assert alice.get("/api/v1/hub/partners/bad%20id").status_code == 422
        assert alice.post("/api/v1/hub/partners/%20%20/api-key/rotate").status_code == 422
        assert alice.delete("/api/v1/hub/partners/%20%20/api-key").status_code == 422


class TestTierUpdate:
    """Contract tests for partner tier updates and query/path parameter validation."""

    def test_update_rederives_rate_limit(self, app: FastAPI) -> None:
        """Updating a partner tier persists both the new tier and its derived rate limit."""
        alice = _as(app, "alice-hub")
        pid = _partner(alice, "P", "sandbox")["partner_id"]
        r = alice.patch(f"/api/v1/hub/partners/{pid}/tier?tier=professional")
        assert r.status_code == 200
        body = r.json()
        assert body["tier"] == "professional"
        assert body["rate_limit"] == 10000
        assert alice.get(f"/api/v1/hub/partners/{pid}").json()["rate_limit"] == 10000

    def test_update_to_unknown_tier_defaults_to_100(self, app: FastAPI) -> None:
        """Updating to an unrecognised non-blank tier sets the default 100 limit."""
        alice = _as(app, "alice-hub")
        pid = _partner(alice, "P", "basic")["partner_id"]
        assert (
            alice.patch(f"/api/v1/hub/partners/{pid}/tier?tier=bogus").json()["rate_limit"] == 100
        )

    def test_update_missing_partner_is_404(self, app: FastAPI) -> None:
        """Updating the tier of an unknown partner returns 404."""
        alice = _as(app, "alice-hub")
        assert alice.patch("/api/v1/hub/partners/nope/tier?tier=basic").status_code == 404

    def test_update_rejects_invalid_tier_or_partner_id_without_mutation(self, app: FastAPI) -> None:
        """Blank, spaced, or control-char tier parameters return 422 without changing state."""
        alice = _as(app, "alice-hub")
        pid = _partner(alice, "P", "basic")["partner_id"]
        bad_urls = (
            f"/api/v1/hub/partners/{pid}/tier?tier=",
            f"/api/v1/hub/partners/{pid}/tier?tier=%20%20",
            f"/api/v1/hub/partners/{pid}/tier?tier=basic%20plus",
            f"/api/v1/hub/partners/{pid}/tier?tier=basic%00",
            "/api/v1/hub/partners/%20%20/tier?tier=enterprise",
        )
        for url in bad_urls:
            assert alice.patch(url).status_code == 422
        stored = alice.get(f"/api/v1/hub/partners/{pid}").json()
        assert stored["tier"] == "basic"
        assert stored["rate_limit"] == 1000


class TestWebhooks:
    """Contract tests for webhook registration, listing, deletion, and strict validation."""

    def test_create_returns_secret_and_registers_on_partner(self, app: FastAPI) -> None:
        """Creating a webhook returns a 32-char signing secret and updates the partner roster."""
        alice = _as(app, "alice-hub")
        pid = _partner(alice)["partner_id"]
        r = alice.post(
            "/api/v1/hub/webhooks",
            json={
                "partner_id": pid,
                "url": "https://example.com/hook",
                "events": ["session.start"],
            },
        )
        assert r.status_code == 200
        wh = r.json()
        assert len(wh["webhook_id"]) == 12
        assert wh["partner_id"] == pid
        assert wh["url"] == "https://example.com/hook"
        assert wh["events"] == ["session.start"]
        assert len(wh["secret"]) == 32
        assert wh["active"] is True
        assert wh["failure_count"] == 0
        assert alice.get(f"/api/v1/hub/partners/{pid}").json()["webhooks"] == [wh["webhook_id"]]

    def test_create_for_missing_partner_is_404(self, app: FastAPI) -> None:
        """Creating a webhook for an unknown partner returns 404."""
        alice = _as(app, "alice-hub")
        r = alice.post(
            "/api/v1/hub/webhooks",
            json={"partner_id": "nope", "url": "https://x.example", "events": []},
        )
        assert r.status_code == 404

    def test_create_rejects_unknown_fields_and_non_string_types(self, app: FastAPI) -> None:
        """Extra fields and non-string webhook registration fields return 422 without writes."""
        alice = _as(app, "alice-hub")
        pid = _partner(alice)["partner_id"]
        bad_payloads: tuple[dict[str, Any], ...] = (
            {
                "partner_id": pid,
                "url": "https://example.com/hook",
                "events": [],
                "secret": "injected",
            },
            {"partner_id": 42, "url": "https://example.com/hook", "events": []},
            {"partner_id": pid, "url": True, "events": []},
            {"partner_id": pid, "url": "https://example.com/hook", "events": "session.start"},
            {"partner_id": pid, "url": "https://example.com/hook", "events": [1]},
        )
        for payload in bad_payloads:
            assert alice.post("/api/v1/hub/webhooks", json=payload).status_code == 422
        assert alice.get(f"/api/v1/hub/partners/{pid}").json()["webhooks"] == []

    def test_create_rejects_invalid_urls_partner_ids_and_event_tokens(self, app: FastAPI) -> None:
        """Malformed URLs, non-HTTP schemes, and invalid IDs or events return 422."""
        alice = _as(app, "alice-hub")
        pid = _partner(alice)["partner_id"]
        bad_payloads: tuple[dict[str, Any], ...] = (
            {"partner_id": "   ", "url": "https://example.com/hook", "events": []},
            {"partner_id": "bad id", "url": "https://example.com/hook", "events": []},
            {"partner_id": pid, "url": "", "events": []},
            {"partner_id": pid, "url": "   ", "events": []},
            {"partner_id": pid, "url": "ftp://example.com/hook", "events": []},
            {"partner_id": pid, "url": "javascript:alert(1)", "events": []},
            {"partner_id": pid, "url": "https:///missing-host", "events": []},
            {"partner_id": pid, "url": "http://:8080/hook", "events": []},
            {"partner_id": pid, "url": "https://example.com/bad path", "events": []},
            {"partner_id": pid, "url": "https://example.com/hook", "events": [""]},
            {"partner_id": pid, "url": "https://example.com/hook", "events": ["   "]},
            {"partner_id": pid, "url": "https://example.com/hook", "events": ["session start"]},
            {"partner_id": pid, "url": "https://example.com/hook", "events": ["session.\nstart"]},
            {"partner_id": pid, "url": "https://example.com/hook", "events": ["session.start\x00"]},
        )
        for payload in bad_payloads:
            assert alice.post("/api/v1/hub/webhooks", json=payload).status_code == 422
        assert alice.get(f"/api/v1/hub/partners/{pid}").json()["webhooks"] == []

        ok = alice.post(
            "/api/v1/hub/webhooks",
            json={"partner_id": pid, "url": "HTTPS://example.com/hook", "events": []},
        )
        assert ok.status_code == 200
        assert ok.json()["url"] == "HTTPS://example.com/hook"

    def test_listing_is_scoped_to_the_partner(self, app: FastAPI) -> None:
        """Listing webhooks returns only the requested partner's hooks and [] when unknown."""
        alice = _as(app, "alice-hub")
        pid_a = _partner(alice, "A")["partner_id"]
        pid_b = _partner(alice, "B")["partner_id"]
        wid = alice.post(
            "/api/v1/hub/webhooks",
            json={"partner_id": pid_a, "url": "https://a.example", "events": []},
        ).json()["webhook_id"]
        assert [
            w["webhook_id"] for w in alice.get(f"/api/v1/hub/webhooks/{pid_a}").json()["webhooks"]
        ] == [wid]
        assert alice.get(f"/api/v1/hub/webhooks/{pid_b}").json()["webhooks"] == []
        # Current contract: a missing partner id folds to an empty list, not 404.
        assert alice.get("/api/v1/hub/webhooks/nope").json()["webhooks"] == []

    def test_delete_removes_from_partner_roster(self, app: FastAPI) -> None:
        """Deleting a webhook removes the subscription and clears its partner roster entry."""
        alice = _as(app, "alice-hub")
        pid = _partner(alice)["partner_id"]
        wid = alice.post(
            "/api/v1/hub/webhooks",
            json={"partner_id": pid, "url": "https://x.example", "events": []},
        ).json()["webhook_id"]
        r = alice.delete(f"/api/v1/hub/webhooks/{wid}")
        assert r.status_code == 200
        assert r.json() == {"deleted": True}
        assert alice.get(f"/api/v1/hub/webhooks/{pid}").json()["webhooks"] == []
        assert alice.get(f"/api/v1/hub/partners/{pid}").json()["webhooks"] == []

    def test_delete_missing_webhook_is_404(self, app: FastAPI) -> None:
        """Deleting an unknown webhook identifier returns 404."""
        alice = _as(app, "alice-hub")
        assert alice.delete("/api/v1/hub/webhooks/nope").status_code == 404

    def test_list_and_delete_reject_blank_or_whitespace_identifiers(self, app: FastAPI) -> None:
        """Blank or interior-whitespace partner/webhook path identifiers return 422."""
        alice = _as(app, "alice-hub")
        assert alice.get("/api/v1/hub/webhooks/%20%20").status_code == 422
        assert alice.get("/api/v1/hub/webhooks/bad%20id").status_code == 422
        assert alice.delete("/api/v1/hub/webhooks/%20%20").status_code == 422
        assert alice.delete("/api/v1/hub/webhooks/bad%20id").status_code == 422


class TestTemplates:
    """Contract tests for built-in integration templates, filters, and OpenAPI schemas."""

    def test_catalogue_lists_all_four_templates(self, app: FastAPI) -> None:
        """Unfiltered template listing returns all four built-in integration templates."""
        alice = _as(app, "alice-hub")
        tpls = alice.get("/api/v1/hub/templates").json()["templates"]
        assert {t["template_id"] for t in tpls} == {
            "tpl-sleep-tracker",
            "tpl-ehr-bridge",
            "tpl-research-export",
            "tpl-webhook-alerts",
        }

    def test_category_filter(self, app: FastAPI) -> None:
        """Filtering templates by category returns exact matches or an empty list."""
        alice = _as(app, "alice-hub")
        clinical = alice.get("/api/v1/hub/templates?category=clinical").json()["templates"]
        assert [t["template_id"] for t in clinical] == ["tpl-ehr-bridge"]
        assert alice.get("/api/v1/hub/templates?category=nope").json()["templates"] == []

    def test_get_template_found_and_missing(self, app: FastAPI) -> None:
        """Fetching a known template returns its metadata and an unknown ID returns 404."""
        alice = _as(app, "alice-hub")
        r = alice.get("/api/v1/hub/templates/tpl-ehr-bridge")
        assert r.status_code == 200
        body = r.json()
        assert body["name"] == "EHR/FHIR Bridge"
        assert body["category"] == "clinical"
        assert body["example_code"] == "GET /api/v1/clinical/fhir/{session_id}"
        assert alice.get("/api/v1/hub/templates/nope").status_code == 404

    def test_templates_trim_valid_category_and_reject_invalid_parameters(
        self, app: FastAPI
    ) -> None:
        """Valid trimmed category filters work while blank or spaced parameters return 422."""
        alice = _as(app, "alice-hub")
        trimmed = alice.get("/api/v1/hub/templates?category=%20clinical%20")
        assert trimmed.status_code == 200
        assert [t["template_id"] for t in trimmed.json()["templates"]] == ["tpl-ehr-bridge"]
        bad_urls = (
            "/api/v1/hub/templates?category=",
            "/api/v1/hub/templates?category=%20%20",
            "/api/v1/hub/templates?category=health%20care",
            "/api/v1/hub/templates?category=clinical%00",
            "/api/v1/hub/templates/%20%20",
            "/api/v1/hub/templates/tpl%20bad",
        )
        for url in bad_urls:
            assert alice.get(url).status_code == 422

    def test_openapi_publishes_strict_partner_and_webhook_schemas(self) -> None:
        """The hub router OpenAPI schema forbids extra fields and publishes string constraints."""
        schema_app = FastAPI()
        schema_app.include_router(hub_routes.router)
        schemas = schema_app.openapi()["components"]["schemas"]
        partner_schema = schemas["RegisterPartnerRequest"]
        webhook_schema = schemas["WebhookRequest"]
        assert partner_schema["additionalProperties"] is False
        assert partner_schema["properties"]["name"]["minLength"] == 1
        assert "pattern" in partner_schema["properties"]["contact_email"]
        assert webhook_schema["additionalProperties"] is False
        assert webhook_schema["properties"]["url"]["minLength"] == 1


class TestAuthContract:
    """Contract tests ensuring all integration hub routes require authentication."""

    def test_routes_require_a_token(self, app: FastAPI) -> None:
        """Anonymous requests to partner and template routes receive 401."""
        anon = TestClient(app)
        assert anon.get("/api/v1/hub/partners").status_code == 401
        assert anon.post("/api/v1/hub/partners", json={"name": "X"}).status_code == 401
        assert anon.get("/api/v1/hub/templates").status_code == 401
