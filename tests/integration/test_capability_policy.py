# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Versioned capability policy API tests
"""Caller-derived policy decisions must preserve existing paid and granted rights."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import billing
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Resolve membership through isolated real billing persistence."""
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.delenv("FLUCTARA_CAPABILITY_POLICY_MODE", raising=False)
    monkeypatch.delenv("FLUCTARA_CAPABILITY_POLICY_EFFECTIVE_AT", raising=False)
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
    with TestClient(create_app()) as value:
        value.headers["Authorization"] = f"Bearer {create_token('policy-free', _AUTH_SECRET)}"
        yield value


def test_unknown_capability_denies_and_legacy_alias_shares_caller_decision(
    client: TestClient,
) -> None:
    """New capability lookup cannot accept a client-supplied Enterprise tier."""
    base = "/api/v1/membership/capabilities/"
    unknown = client.get(base + "does-not-exist?tier=ENTERPRISE")
    assert unknown.status_code == 200
    assert unknown.json()["effect"] == "deny"
    assert unknown.json()["reason"] == "unknown_capability"
    canonical = client.get(base + "catalogue.device-integration?tier=ENTERPRISE")
    legacy = client.get(base + "device_integration?tier=ENTERPRISE")
    assert canonical.status_code == legacy.status_code == 200
    assert canonical.json() == legacy.json()
    assert canonical.json()["effect"] == "deny"
    assert canonical.json()["minimum_tier"] == "PREMIUM"


def test_registered_geometry_policy_preserves_actual_operation_admission(
    client: TestClient,
) -> None:
    """The actual projection registers the workbench without promising native availability."""
    result = client.get("/api/v1/membership/capabilities/practice.ssgf.workspace")
    assert result.status_code == 200
    decision = result.json()
    assert decision["effect"] == "allow"
    assert decision["minimum_tier"] is None
    assert decision["requirements"] == [
        "account-authentication",
        "compiled-geometry-availability",
        "geometry-work-budget",
    ]


@pytest.mark.parametrize("tier", ["FREE", "PREMIUM", "PRO"])
def test_projection_matches_real_checkout_and_existing_access(
    client: TestClient, tier: str
) -> None:
    """The full policy reads existing paid rows and ignores supplied tier values."""
    engine = billing._engine
    assert engine is not None
    if tier != "FREE":
        checkout = engine.create_checkout_session("policy-free", tier)
        assert engine.complete_checkout(checkout.session_id) is not None
    result = client.get("/api/v1/membership/capabilities?tier=ENTERPRISE")
    assert result.status_code == 200
    assert result.headers["cache-control"] == "no-store"
    value = result.json()
    assert value["schema_version"] == "capability-projection.v1"
    assert value["user_id"] == "policy-free"
    assert value["listening"]["tier"] == tier
    existing = client.get("/api/v1/membership/access").json()
    from fluctara.platform.capability_policy import CATALOGUE_ALIASES

    for legacy, canonical in CATALOGUE_ALIASES.items():
        decision = value["decisions"][canonical]
        assert (decision["effect"] == "allow") == existing["features"][legacy]["eligible"]
    assert (
        client.get("/api/v1/membership/capabilities/device_integration").json()
        == value["decisions"]["catalogue.device-integration"]
    )
    client.headers["Authorization"] = f"Bearer {create_token('different-account', _AUTH_SECRET)}"
    assert client.get("/api/v1/membership/capabilities").json()["listening"]["tier"] == "FREE"


def test_projection_rollout_and_bad_configuration(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Activate and roll back without changing a real paid subscription."""
    from datetime import datetime

    engine = billing._engine
    assert engine is not None
    checkout = engine.create_checkout_session("policy-free", "PRO")
    assert engine.complete_checkout(checkout.session_id) is not None
    base = "/api/v1/membership/capabilities"
    monkeypatch.setenv("FLUCTARA_CAPABILITY_POLICY_MODE", "current")
    monkeypatch.setenv("FLUCTARA_CAPABILITY_POLICY_EFFECTIVE_AT", "2026-01-01T00:00:00Z")
    current = client.get(base).json()
    assert current["rollout"]["policy_version"] == "current-rights.v1"
    span = datetime.fromisoformat(current["refresh_after"]) - datetime.fromisoformat(
        current["verified_at"]
    )
    assert 0 < span.total_seconds() <= 60
    monkeypatch.setenv("FLUCTARA_CAPABILITY_POLICY_MODE", "baseline")
    rollback = client.get(base).json()
    assert rollback["rollout"]["policy_version"] == "legacy-rights.v1"
    assert current["rollout"]["rights_version"] == rollback["rollout"]["rights_version"]
    assert current["listening"] == rollback["listening"]
    assert current["decisions"] == rollback["decisions"]
    monkeypatch.setenv("FLUCTARA_CAPABILITY_POLICY_MODE", "invalid")
    response = client.get(base)
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
    for capability in ("device_integration", "studio.generator.render"):
        decision = client.get(base + "/" + capability)
        assert decision.json()["effect"] == "unavailable"
        assert decision.json()["reason"] == "policy_unavailable"
    assert client.get(base + "/unregistered").json()["effect"] == "deny"


def test_guests_and_asset_independent_rights(client: TestClient) -> None:
    """Catalogue allowance never manufactures an asset entitlement or guest session."""
    response = client.get("/api/v1/membership/capabilities/purchase.programme.download")
    assert response.json()["reason"] == "asset_context_required"
    client.headers.pop("Authorization")
    assert client.get("/api/v1/membership/capabilities").status_code == 401
    assert (
        client.get("/api/v1/membership/capabilities/catalogue.device-integration").status_code
        == 401
    )


@pytest.mark.parametrize(
    "expiry,expected", [("2000-01-01T00:00:00Z", "deny"), ("invalid", "unavailable")]
)
def test_expired_and_unresolved_membership_are_distinct(
    client: TestClient, expiry: str, expected: str
) -> None:
    """Existing persisted subscription boundaries control the new policy as well."""
    from dataclasses import asdict

    from fluctara.billing.sqlite_store import SQLiteBillingStore
    from fluctara.billing.subscriptions import Invoice, Subscription
    from fluctara.config import billing_db_path

    engine = billing._engine
    assert engine is not None
    checkout = engine.create_checkout_session("policy-free", "PRO")
    store = SQLiteBillingStore(billing_db_path())
    try:
        assert store.complete_checkout(
            checkout.session_id,
            asdict(Subscription("s", "policy-free", "PRO", current_period_end=expiry)),
            asdict(Invoice("i", "policy-free", "s", 1999)),
        )
    finally:
        store.close()
    base = "/api/v1/membership/capabilities"
    result = client.get(base + "/device_integration")
    assert result.json()["effect"] == expected
    assert result.headers["cache-control"] == "no-store"
    projection = client.get(base)
    if expected == "unavailable":
        assert projection.status_code == 503
    else:
        assert projection.json()["listening"]["tier"] == "FREE"


def test_lifetime_grant_and_enterprise_are_not_asset_authority(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Resolve a real independent grant while asset-specific checks remain required."""
    from fluctara.platform import user_store_provider

    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "users.db"))
    monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", "grant@example.test")
    monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_TIER", "ENTERPRISE")
    user_store_provider.reset_user_store()
    try:
        user = user_store_provider.get_user_store().create_user(
            "grant@example.test", "Grant", "test"
        )
        monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
        client.headers["Authorization"] = f"Bearer {create_token(user.id, _AUTH_SECRET)}"
        response = client.get("/api/v1/membership/capabilities")
        assert response.status_code == 200
        result = response.json()
        assert result["listening"]["tier"] == "ENTERPRISE"
        assert result["decisions"]["catalogue.research-export"]["effect"] == "allow"
        assert result["decisions"]["purchase.programme.download"]["effect"] == "unavailable"
        assert result["decisions"]["studio.generator.render"]["requirements"]
    finally:
        user_store_provider.reset_user_store()


def test_scheduled_activation_shortens_projection_freshness(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A displayed baseline cannot remain cached across a known activation boundary."""
    from datetime import UTC, datetime, timedelta

    effective = datetime.now(UTC) + timedelta(seconds=30)
    monkeypatch.setenv("FLUCTARA_CAPABILITY_POLICY_MODE", "current")
    monkeypatch.setenv("FLUCTARA_CAPABILITY_POLICY_EFFECTIVE_AT", effective.isoformat())
    result = client.get("/api/v1/membership/capabilities").json()
    assert result["rollout"]["policy_version"] == "legacy-rights.v1"
    assert datetime.fromisoformat(result["refresh_after"]) == effective
