# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SDK Partner Program Compat Authorisation Tests
"""Two-token authorisation tests for the /api/v3/sdk-core/* partner programme.

These reproduce the cross-tenant BOLA/IDOR defect and prove its closure: the
module-global partner / api-key / usage / invoice stores had no owner concept,
so any authenticated caller could — by id — approve, upgrade, re-brand, mint
keys against, revoke, pollute usage on, read stats/invoices for, and enumerate
the keys of another tenant's partner. The partner is now the tenant root (its
owner is the registering account); every child resource is owned transitively
through its ``partner_id``, and every route returns an indistinguishable 404 for
a resource the caller does not own. ``apikey/validate`` stays a pure capability
check (the raw ``sk_`` secret is the credential).
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.sdkcorecompat as sdk_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    # Header-less: every request carries its own bearer so we can wield two
    # distinct tenant identities against the surface.
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def reset_state() -> None:
    sdk_module._partners.clear()
    sdk_module._api_keys.clear()
    sdk_module._key_secret_index.clear()
    sdk_module._usage_records.clear()
    sdk_module._invoices.clear()


def _auth(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(user_id, _AUTH_SECRET)}"}


ALICE = _auth("alice-real-id")
MALLORY = _auth("mallory-real-id")


def _build_partner(
    client: TestClient, headers: dict[str, str], *, tier: str = "growth"
) -> dict[str, Any]:
    """Register a partner + one API key under ``headers``."""
    partner = client.post(
        "/api/v3/sdk-core/partner/register",
        json={
            "company_name": "Acme Health",
            "contact_email": "ops@acme.test",
            "website": "https://acme.test",
            "use_case": "wellness",
            "tier": tier,
        },
        headers=headers,
    ).json()
    pid = partner["partner_id"]
    key = client.post(
        "/api/v3/sdk-core/apikey/create",
        json={"partner_id": pid, "name": "primary"},
        headers=headers,
    ).json()
    return {"partner_id": pid, "key_id": key["key_id"], "api_key": key["api_key"]}


class TestPartnerMutationIsolation:
    def test_foreign_cannot_approve(self, client: TestClient) -> None:
        t = _build_partner(client, ALICE)
        r = client.post(f"/api/v3/sdk-core/partner/{t['partner_id']}/approve", headers=MALLORY)
        assert r.status_code == 404
        assert sdk_module._partners[t["partner_id"]]["is_approved"] is False

    def test_foreign_cannot_upgrade(self, client: TestClient) -> None:
        t = _build_partner(client, ALICE, tier="starter")
        r = client.post(
            f"/api/v3/sdk-core/partner/{t['partner_id']}/upgrade",
            json={"tier": "enterprise"},
            headers=MALLORY,
        )
        assert r.status_code == 404
        assert sdk_module._partners[t["partner_id"]]["tier"] == "starter"

    def test_foreign_cannot_rebrand(self, client: TestClient) -> None:
        t = _build_partner(client, ALICE)
        r = client.post(
            f"/api/v3/sdk-core/partner/{t['partner_id']}/branding",
            json={"branding": {"logo_url": "https://evil.test/x.png"}},
            headers=MALLORY,
        )
        assert r.status_code == 404
        assert sdk_module._partners[t["partner_id"]]["branding"] == {}


class TestKeyIsolation:
    def test_foreign_cannot_mint_key_under_partner(self, client: TestClient) -> None:
        t = _build_partner(client, ALICE)
        r = client.post(
            "/api/v3/sdk-core/apikey/create",
            json={"partner_id": t["partner_id"], "name": "mallory-minted"},
            headers=MALLORY,
        )
        assert r.status_code == 404
        # Only Alice's own key exists; no key was minted for Mallory.
        assert len(sdk_module._api_keys) == 1

    def test_foreign_cannot_revoke_key(self, client: TestClient) -> None:
        t = _build_partner(client, ALICE)
        r = client.post(f"/api/v3/sdk-core/apikey/{t['key_id']}/revoke", headers=MALLORY)
        assert r.status_code == 404
        assert sdk_module._api_keys[t["key_id"]]["revoked"] is False

    def test_foreign_cannot_list_partner_keys(self, client: TestClient) -> None:
        t = _build_partner(client, ALICE)
        r = client.get(f"/api/v3/sdk-core/partner/{t['partner_id']}/keys", headers=MALLORY)
        assert r.status_code == 404

    def test_owner_can_revoke_own_key(self, client: TestClient) -> None:
        t = _build_partner(client, ALICE)
        r = client.post(f"/api/v3/sdk-core/apikey/{t['key_id']}/revoke", headers=ALICE)
        assert r.status_code == 200
        assert sdk_module._api_keys[t["key_id"]]["revoked"] is True


class TestUsageBillingIsolation:
    def test_foreign_cannot_record_usage(self, client: TestClient) -> None:
        t = _build_partner(client, ALICE)
        r = client.post(
            "/api/v3/sdk-core/usage/record",
            json={
                "partner_id": t["partner_id"],
                "api_key_id": t["key_id"],
                "endpoint": "/x",
                "session_id": "s1",
            },
            headers=MALLORY,
        )
        assert r.status_code == 404
        assert sdk_module._usage_records == []

    def test_foreign_cannot_read_usage_stats(self, client: TestClient) -> None:
        t = _build_partner(client, ALICE)
        r = client.get(f"/api/v3/sdk-core/usage/{t['partner_id']}/stats", headers=MALLORY)
        assert r.status_code == 404

    def test_foreign_cannot_generate_invoice(self, client: TestClient) -> None:
        t = _build_partner(client, ALICE)
        r = client.post(
            f"/api/v3/sdk-core/billing/{t['partner_id']}/invoice",
            json={
                "period_start": "2020-01-01T00:00:00+00:00",
                "period_end": "2030-12-31T23:59:59+00:00",
            },
            headers=MALLORY,
        )
        assert r.status_code == 404
        assert sdk_module._invoices == {}


class TestStatusScopedToOwner:
    def test_status_counts_only_own_partners_and_keys(self, client: TestClient) -> None:
        # Alice: one approved partner with a key + one unapproved partner with no
        # key. Mallory: one partner with a key. Alice's /status must see only her
        # own (owner filter), count exactly one approved (is_approved True + False
        # arcs), and one key (own-key True + foreign-key False arcs).
        approved = _build_partner(client, ALICE)
        client.post(f"/api/v3/sdk-core/partner/{approved['partner_id']}/approve", headers=ALICE)
        client.post(
            "/api/v3/sdk-core/partner/register",
            json={
                "company_name": "Beta",
                "contact_email": "b@acme.test",
                "website": "https://beta.test",
                "use_case": "wellness",
                "tier": "starter",
            },
            headers=ALICE,
        )
        _build_partner(client, MALLORY)

        body = client.get("/api/v3/sdk-core/status", headers=ALICE).json()
        assert body["total_partners"] == 2
        assert body["approved_partners"] == 1
        assert body["total_api_keys"] == 1

        # And Mallory sees only her own single tenant.
        mbody = client.get("/api/v3/sdk-core/status", headers=MALLORY).json()
        assert mbody["total_partners"] == 1
        assert mbody["total_api_keys"] == 1


class TestValidateIsCapabilityNotOwnership:
    def test_validate_is_capability_for_any_holder(self, client: TestClient) -> None:
        # The raw sk_ secret is the capability, so a different caller who
        # legitimately holds it can validate and learn the bound partner_id.
        t = _build_partner(client, ALICE)
        r = client.post(
            "/api/v3/sdk-core/apikey/validate",
            json={"api_key": t["api_key"]},
            headers=MALLORY,
        )
        assert r.status_code == 200
        body = r.json()
        assert body["valid"] is True
        assert body["partner_id"] == t["partner_id"]
