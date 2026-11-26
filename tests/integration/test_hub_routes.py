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
(no mocks): partner registration with the exact record shape
(``fluc_``-prefixed API key, tier-derived rate limit incl. the unknown-tier
100 default), tier upgrades re-deriving the limit, webhook
creation/listing/deletion maintaining the partner's webhook roster, the
four-template catalogue with its category filter, every 404 branch, and the
auth contract (no exempt prefix -> 401 anonymous). The current
missing-partner ``GET /webhooks/{partner_id}`` -> empty-list behaviour is
pinned as-is. Restart survival is pinned in ``test_hub_persistence.py``.

Shared deployment state now requires the existing verified-JWT operator role.
The foreign-account regression is a mandatory passing authorisation test.
Engine-level hub logic (sandbox calls,
key validation) lives in the integration hub's unit surface; this file pins the
HTTP route contract.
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
from fluctara.db.models import Base, GenericStore
from fluctara.hub.integrations import IntegrationHub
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
def _fresh_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Each test starts from an empty hub store."""
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "alice-hub")
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _as(app: FastAPI, uid: str) -> TestClient:
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return c


def _partner(client: TestClient, name: str = "PartnerX", tier: str = "sandbox") -> dict[str, Any]:
    r = client.post("/api/v1/hub/partners", json={"name": name, "tier": tier})
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


class TestPartnerRegistration:
    def test_register_returns_full_record_with_derived_rate_limit(self, app: FastAPI) -> None:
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
        alice = _as(app, "alice-hub")
        assert _partner(alice, "B", "basic")["rate_limit"] == 1000
        assert _partner(alice, "E", "enterprise")["rate_limit"] == 100000

    def test_register_unknown_tier_defaults_to_100(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hub")
        body = _partner(alice, "U", "no-such-tier")
        assert body["tier"] == "no-such-tier"
        assert body["rate_limit"] == 100

    def test_list_and_get_return_the_registered_record(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hub")
        pid = _partner(alice)["partner_id"]
        listed = alice.get("/api/v1/hub/partners").json()["partners"]
        assert [p["partner_id"] for p in listed] == [pid]
        got = alice.get(f"/api/v1/hub/partners/{pid}")
        assert got.status_code == 200
        assert got.json() == listed[0]

    def test_get_missing_partner_is_404(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hub")
        assert alice.get("/api/v1/hub/partners/nope").status_code == 404

    def test_foreign_caller_should_not_read_partner_api_keys(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hub")
        _partner(alice)
        mallory = _as(app, "mallory-hub")
        r = mallory.get("/api/v1/hub/partners")
        assert r.status_code in (403, 404) or all("api_key" not in p for p in r.json()["partners"])


class TestPartnerApiKeys:
    def test_no_stored_row_contains_the_key_after_registration(self, app: FastAPI) -> None:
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
        alice = _as(app, "alice-hub")
        body = _partner(alice)
        with _TestSession() as db:
            found = IntegrationHub(db=db).validate_api_key(body["api_key"])
        assert found is not None and found.partner_id == body["partner_id"]

    def test_a_rotated_key_invalidates_the_old_one(self, app: FastAPI) -> None:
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
        alice = _as(app, "alice-hub")
        body = _partner(alice)
        r = alice.delete(f"/api/v1/hub/partners/{body['partner_id']}/api-key")
        assert r.status_code == 200
        assert r.json() == {"partner_id": body["partner_id"], "revoked": True}
        with _TestSession() as db:
            assert IntegrationHub(db=db).validate_api_key(body["api_key"]) is None

    def test_rotate_and_revoke_an_unknown_partner_are_404(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hub")
        assert alice.post("/api/v1/hub/partners/nope/api-key/rotate").status_code == 404
        assert alice.delete("/api/v1/hub/partners/nope/api-key").status_code == 404

    def test_key_routes_require_the_operator_role(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hub")
        pid = _partner(alice)["partner_id"]
        mallory = _as(app, "mallory-hub")
        assert mallory.post(f"/api/v1/hub/partners/{pid}/api-key/rotate").status_code == 403
        assert mallory.delete(f"/api/v1/hub/partners/{pid}/api-key").status_code == 403


class TestTierUpdate:
    def test_update_rederives_rate_limit(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hub")
        pid = _partner(alice, "P", "sandbox")["partner_id"]
        r = alice.patch(f"/api/v1/hub/partners/{pid}/tier?tier=professional")
        assert r.status_code == 200
        body = r.json()
        assert body["tier"] == "professional"
        assert body["rate_limit"] == 10000
        # the stored record reflects the change
        assert alice.get(f"/api/v1/hub/partners/{pid}").json()["rate_limit"] == 10000

    def test_update_to_unknown_tier_defaults_to_100(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hub")
        pid = _partner(alice, "P", "basic")["partner_id"]
        assert (
            alice.patch(f"/api/v1/hub/partners/{pid}/tier?tier=bogus").json()["rate_limit"] == 100
        )

    def test_update_missing_partner_is_404(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hub")
        assert alice.patch("/api/v1/hub/partners/nope/tier?tier=basic").status_code == 404


class TestWebhooks:
    def test_create_returns_secret_and_registers_on_partner(self, app: FastAPI) -> None:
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
        alice = _as(app, "alice-hub")
        r = alice.post(
            "/api/v1/hub/webhooks",
            json={"partner_id": "nope", "url": "https://x.example", "events": []},
        )
        assert r.status_code == 404

    def test_listing_is_scoped_to_the_partner(self, app: FastAPI) -> None:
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
        alice = _as(app, "alice-hub")
        assert alice.delete("/api/v1/hub/webhooks/nope").status_code == 404


class TestTemplates:
    def test_catalogue_lists_all_four_templates(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hub")
        tpls = alice.get("/api/v1/hub/templates").json()["templates"]
        assert {t["template_id"] for t in tpls} == {
            "tpl-sleep-tracker",
            "tpl-ehr-bridge",
            "tpl-research-export",
            "tpl-webhook-alerts",
        }

    def test_category_filter(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hub")
        clinical = alice.get("/api/v1/hub/templates?category=clinical").json()["templates"]
        assert [t["template_id"] for t in clinical] == ["tpl-ehr-bridge"]
        assert alice.get("/api/v1/hub/templates?category=nope").json()["templates"] == []

    def test_get_template_found_and_missing(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hub")
        r = alice.get("/api/v1/hub/templates/tpl-ehr-bridge")
        assert r.status_code == 200
        body = r.json()
        assert body["name"] == "EHR/FHIR Bridge"
        assert body["category"] == "clinical"
        assert body["example_code"] == "GET /api/v1/clinical/fhir/{session_id}"
        assert alice.get("/api/v1/hub/templates/nope").status_code == 404


class TestAuthContract:
    def test_routes_require_a_token(self, app: FastAPI) -> None:
        anon = TestClient(app)
        assert anon.get("/api/v1/hub/partners").status_code == 401
        assert anon.post("/api/v1/hub/partners", json={"name": "X"}).status_code == 401
        assert anon.get("/api/v1/hub/templates").status_code == 401
