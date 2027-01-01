# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Listening policy tests
"""Resolve real demo subscriptions, cancellation and expiration."""

import os
import socket
from collections.abc import Iterator
from contextlib import closing
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from fluctara.billing.listening_policy import listening_policy
from fluctara.billing.sqlite_store import SQLiteBillingStore
from fluctara.billing.subscriptions import (
    BillingProviderError,
    Invoice,
    Subscription,
    SubscriptionBilling,
)
from fluctara.config import billing_db_path
from fluctara.platform import user_store_provider
from tests.e2e.disposable_runtime import isolate_runtime_environment


@pytest.fixture(autouse=True)
def isolated_billing(tmp_path: Path) -> Iterator[None]:
    """Keep the real account and billing stores local, with no inherited provider settings."""
    prefixes = (
        "FLUCTARA_AUTH_DB_PATH",
        "FLUCTARA_BILLING_",
        "POLAR_",
        "STRIPE_",
        "NO_PROXY",
        "no_proxy",
    )
    saved = {k: v for k, v in os.environ.items() if k.startswith(prefixes)}
    settings = {
        "FLUCTARA_AUTH_DB_PATH": str(tmp_path / "users.db"),
        "FLUCTARA_BILLING_DB_PATH": str(tmp_path / "billing.db"),
        "NO_PROXY": "127.0.0.1",
    }
    try:
        isolate_runtime_environment(os.environ, settings, prefixes=prefixes)
        user_store_provider.reset_user_store()
        yield
    finally:
        isolate_runtime_environment(os.environ, saved, prefixes=prefixes)
        user_store_provider.reset_user_store()


@pytest.fixture
def engine() -> SubscriptionBilling:
    return SubscriptionBilling()


def test_free_paid_cancelled_and_expired(engine: SubscriptionBilling) -> None:
    assert listening_policy(engine, "u").tier == "FREE"
    checkout = engine.create_checkout_session("u", "PREMIUM")
    sub = engine.complete_checkout(checkout.session_id)
    assert sub is not None
    p = listening_policy(engine, "u")
    assert (p.tier, p.max_duration_s, p.offline_allowed) == ("PREMIUM", 3600, True)
    assert p.valid_until == sub.current_period_end
    assert engine.cancel_subscription("u")
    assert listening_policy(engine, "u").tier == "PREMIUM"
    later = datetime.now(UTC) + timedelta(days=40)
    assert listening_policy(engine, "u", now=later).tier == "FREE"
    assert listening_policy(engine, "u", enterprise_allowlisted=True).tier == "ENTERPRISE"


@pytest.fixture
def grant_account() -> str:
    user = user_store_provider.get_user_store().create_user("grant@example.test", "Grant", "test")
    return user.id


def test_provider_failure_preserves_only_independent_grant(grant_account: str) -> None:
    # Reserve a loopback port without listening. The real client gets a connection refusal.
    with socket.socket() as port:
        port.bind(("127.0.0.1", 0))
        os.environ.update(
            POLAR_API_BASE=f"http://127.0.0.1:{port.getsockname()[1]}",
            POLAR_ACCESS_TOKEN="local-fixture",
            POLAR_PRODUCT_PREMIUM_MONTHLY="fixture-product",
            FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS="grant@example.test",
        )
        billing = SubscriptionBilling()
        with pytest.raises(BillingProviderError):
            listening_policy(billing, "ungranted")
        with pytest.raises(BillingProviderError):
            billing.user_tier("ungranted")
        assert billing.user_tier(grant_account) == "ENTERPRISE"
        grant = listening_policy(billing, grant_account)
        assert grant.tier == "ENTERPRISE" and grant.valid_until is None


def persist_membership(
    engine: SubscriptionBilling, user: str, tier: str, status: str, end: str
) -> None:
    """Complete a real local checkout with the period recorded by billing."""
    checkout = engine.create_checkout_session(user, "PRO" if tier == "PRO" else "PREMIUM")
    subscription = Subscription("s", user, tier, status=status, current_period_end=end)
    invoice = Invoice("i", user, "s", 0 if status == "trialing" else checkout.amount_cents)
    with closing(SQLiteBillingStore(billing_db_path())) as store:
        assert store.complete_checkout(checkout.session_id, asdict(subscription), asdict(invoice))


@pytest.mark.parametrize(
    "tier,limit,end,microsecond",
    [
        ("PREMIUM", 3600, "2041-03-01T10:00:00Z", 0),
        ("PRO", 7200, "2041-03-01T12:00:00+02:00", 0),
        ("PRO", 7200, "2041-03-01T04:30:00.123456-05:30", 123456),
        ("PREMIUM", 3600, "2041-03-01T15:45:00.5+0545", 500000),
    ],
)
def test_trial_has_its_plan_until_the_exact_end(
    engine: SubscriptionBilling, tier: str, limit: int, end: str, microsecond: int
) -> None:
    persist_membership(engine, "listener", tier, "trialing", end)
    boundary = datetime(2041, 3, 1, 10, microsecond=microsecond, tzinfo=UTC)
    trial = listening_policy(engine, "listener", now=boundary - timedelta(microseconds=1))
    assert (trial.tier, trial.max_duration_s, trial.sessions_per_week) == (tier, limit, None)
    assert trial.offline_allowed and trial.valid_until == end
    for when in (boundary, boundary + timedelta(seconds=1)):
        expired = listening_policy(engine, "listener", now=when)
        assert expired.tier == "FREE"
        assert not expired.offline_allowed and expired.valid_until is None


@pytest.mark.parametrize("status", ["trial_ended", "past_due"])
def test_inactive_status_does_not_unlock_a_plan(engine: SubscriptionBilling, status: str) -> None:
    persist_membership(engine, "listener", "PRO", status, "2041-03-01T10:00:00Z")
    assert engine.user_tier("listener") == "FREE"


INVALID_TRIAL_ENDS = (
    "2041-03-01T12:30:00+03:60",
    "2041-03-01T12:30:00-0460",
    "2041-03-01T24:00:00Z",
    "2041-02-29T10:00:00Z",
)


@pytest.mark.parametrize("end", INVALID_TRIAL_ENDS)
def test_invalid_trial_instant_cannot_grant_access(engine: SubscriptionBilling, end: str) -> None:
    persist_membership(engine, "listener", "PRO", "trialing", end)
    with pytest.raises(BillingProviderError):
        listening_policy(engine, "listener", now=datetime(2041, 2, 1, tzinfo=UTC))


@pytest.mark.parametrize(
    "end,during",
    [
        ("2041-03-01T10:00:00Z", "PRO"),
        ("invalid", "PREMIUM"),
        *((invalid, "PREMIUM") for invalid in INVALID_TRIAL_ENDS),
    ],
)
def test_trial_leaves_an_independent_grant_in_force(
    grant_account: str, end: str, during: str
) -> None:
    os.environ["FLUCTARA_BILLING_GRANTED_ACCESS"] = (
        '[{"email":"grant@example.test","tier":"PREMIUM","reason":"advisor"}]'
    )
    billing = SubscriptionBilling()
    persist_membership(billing, grant_account, "PRO", "trialing", end)
    before = listening_policy(billing, grant_account, now=datetime(2041, 2, 1, tzinfo=UTC))
    assert before.tier == during
    assert before.valid_until == (end if during == "PRO" else None)
    boundary = datetime(2041, 3, 1, 10, tzinfo=UTC)
    after = listening_policy(billing, grant_account, now=boundary)
    assert after.tier == "PREMIUM" and after.valid_until is None


@pytest.mark.parametrize("status", ["active", "trialing"])
@pytest.mark.parametrize(
    "tier,end",
    [
        ("PREMIUM", ""),
        ("PREMIUM", "invalid"),
        ("PREMIUM", "2999-01-01T00:00:00"),
        ("STARTER", "2999-01-01T00:00:00Z"),
    ],
)
def test_ambiguous_persisted_rights_are_not_guessed(
    engine: SubscriptionBilling,
    tier: str,
    status: str,
    end: str,
) -> None:
    persist_membership(engine, "legacy", tier, status, end)
    with pytest.raises(BillingProviderError):
        listening_policy(engine, "legacy")
