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

The surface is operator-shaped (any authenticated caller registers partners
and reads every partner record including its API key); the architectural BFLA
finding is queued with the operator-surface role layer (partners/global/
federated/monitoring, E2E ledger) and pinned here by a ``strict`` xfail that
fires the moment a role model lands. Engine-level hub logic (sandbox calls,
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
def _fresh_db() -> Iterator[None]:
    """Each test starts from an empty hub store."""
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
        assert body["api_key"].startswith("fluc_") and len(body["api_key"]) == 37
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

    @pytest.mark.xfail(
        strict=True,
        reason="operator-surface BFLA (E2E ledger queue: partners/global/federated/monitoring): "
        "any authenticated caller may list every partner record including its API key "
        "until a role/membership model lands; this pin fires the moment it does",
    )
    def test_foreign_caller_should_not_read_partner_api_keys(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hub")
        _partner(alice)
        mallory = _as(app, "mallory-hub")
        r = mallory.get("/api/v1/hub/partners")
        assert r.status_code in (403, 404) or all("api_key" not in p for p in r.json()["partners"])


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
