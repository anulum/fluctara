# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Notification & Alerting Compat Route Authorisation Tests
"""Authentication + per-owner authorisation for /api/v3/notifications/*.

Two closures are pinned here:

- **Identity gate** on the tenant-global operator surface (status aggregate,
  templates, escalation policies). Ported from the single-user CCW standalone,
  these answered any caller with no bearer token, so an anonymous caller could
  plant notification templates or escalation policies (E2E general-hardening,
  closed 2026-07-13). ``TestTenantGlobalRoutesRequireIdentity`` pins them 401.
- **Per-owner alert rules.** Rules record an ``owner_id`` (the token that
  created them), but the read/list/pause/resume/evaluate routes originally
  acted on any rule by id with no ownership check: an attacker could enumerate
  every rule, read a victim's conditions, pause a victim's alerting (a denial
  of service), or evaluate a victim's rule to inject alert notifications into
  their inbox. The owner/attacker tests confirm the attacker is refused on each
  rule route (a non-owned rule reads as missing: 404 for get/evaluate, the
  conflated 400 for pause/resume), while the owner's own operations are
  unaffected. The notification inbox itself is ORM-scoped by ``user_id`` and
  covered by the contract suite.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.notificationscompat as notif_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def app() -> TestClient:
    return TestClient(create_app())


@pytest.fixture
def anon() -> TestClient:
    # An explicitly token-less client — the routes-suite ``client`` fixture
    # injects a bearer token, so it would never exercise the 401 path.
    return TestClient(create_app())


# (method, path) for every tenant-global operator route. POST bodies are sent
# empty: the identity gate refuses before any body validation runs.
_TENANT_GLOBAL_ROUTES = [
    ("get", "/api/v3/notifications/status"),
    ("post", "/api/v3/notifications/templates"),
    ("get", "/api/v3/notifications/templates"),
    ("get", "/api/v3/notifications/templates/tpl_x"),
    ("post", "/api/v3/notifications/escalation"),
    ("get", "/api/v3/notifications/escalation"),
]


class TestTenantGlobalRoutesRequireIdentity:
    @pytest.mark.parametrize(("method", "path"), _TENANT_GLOBAL_ROUTES)
    def test_anonymous_is_401(self, anon: TestClient, method: str, path: str) -> None:
        kwargs: dict[str, Any] = {"json": {}} if method == "post" else {}
        assert anon.request(method.upper(), path, **kwargs).status_code == 401


def _as(app: TestClient, user_id: str) -> TestClient:
    c = TestClient(app.app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    notif_module._rules.clear()


def _create_rule(caller: TestClient, *, name: str = "HRV alert") -> str:
    r = caller.post(
        "/api/v3/notifications/rules",
        json={
            "name": name,
            "conditions": [{"metric": "load", "operator": "gt", "threshold": 80}],
            "channels": ["in_app"],
            "priority": "high",
            "cooldown_minutes": 0,
        },
    )
    assert r.status_code == 200, r.text
    rid: str = r.json()["id"]
    return rid


class TestListIsOwnerScoped:
    def test_a_caller_sees_only_its_own_rules(self, app: TestClient) -> None:
        owner, attacker = _as(app, "owner"), _as(app, "attacker")
        rid = _create_rule(owner)
        _create_rule(attacker, name="Attacker rule")
        owner_rules = owner.get("/api/v3/notifications/rules").json()["rules"]
        assert [r["id"] for r in owner_rules] == [rid]
        assert all(r["owner_id"] == "owner" for r in owner_rules)

    def test_owner_id_query_cannot_reach_another_owner(self, app: TestClient) -> None:
        owner, attacker = _as(app, "owner"), _as(app, "attacker")
        _create_rule(owner)
        # The attacker asks for the owner's rules by owner_id; the query is a
        # no-op and only the attacker's own (empty) set is returned.
        attacker_view = attacker.get(
            "/api/v3/notifications/rules", params={"owner_id": "owner"}
        ).json()["rules"]
        assert attacker_view == []


class TestRuleReadAndControlAreOwnerOnly:
    def test_attacker_cannot_read_a_victim_rule(self, app: TestClient) -> None:
        owner, attacker = _as(app, "owner"), _as(app, "attacker")
        rid = _create_rule(owner)
        # 404, identical to a missing rule — conditions and owner id do not leak.
        assert attacker.get(f"/api/v3/notifications/rules/{rid}").status_code == 404
        # The owner still reads its own rule.
        got: dict[str, Any] = owner.get(f"/api/v3/notifications/rules/{rid}").json()
        assert got["owner_id"] == "owner"

    def test_attacker_cannot_pause_a_victim_rule(self, app: TestClient) -> None:
        owner, attacker = _as(app, "owner"), _as(app, "attacker")
        rid = _create_rule(owner)
        assert attacker.post(f"/api/v3/notifications/rules/{rid}/pause").status_code == 400
        # The victim's alerting stays active.
        assert notif_module._rules[rid]["status"] == "active"
        # The owner can still pause its own.
        assert owner.post(f"/api/v3/notifications/rules/{rid}/pause").status_code == 200

    def test_attacker_cannot_resume_a_victim_rule(self, app: TestClient) -> None:
        owner, attacker = _as(app, "owner"), _as(app, "attacker")
        rid = _create_rule(owner)
        owner.post(f"/api/v3/notifications/rules/{rid}/pause")
        assert attacker.post(f"/api/v3/notifications/rules/{rid}/resume").status_code == 400
        assert notif_module._rules[rid]["status"] == "paused"
        assert owner.post(f"/api/v3/notifications/rules/{rid}/resume").status_code == 200

    def test_attacker_cannot_evaluate_a_victim_rule(self, app: TestClient) -> None:
        owner, attacker = _as(app, "owner"), _as(app, "attacker")
        rid = _create_rule(owner)
        # Evaluation would inject an alert into the owner's inbox — refused as 404.
        r = attacker.post(
            f"/api/v3/notifications/rules/{rid}/evaluate",
            json={"metric_values": {"load": 99}},
        )
        assert r.status_code == 404
        # The owner can still evaluate its own rule and trigger it.
        owned = owner.post(
            f"/api/v3/notifications/rules/{rid}/evaluate",
            json={"metric_values": {"load": 99}},
        ).json()
        assert owned["triggered"] is True
