# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Listening policy tests
"""Resolve real demo subscriptions, cancellation and expiration."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from fluctara.billing.listening_policy import listening_policy
from fluctara.billing.subscriptions import SubscriptionBilling


@pytest.fixture
def engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SubscriptionBilling:
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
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


def test_provider_failure_preserves_only_independent_grant(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    from fluctara.billing.subscriptions import BillingProviderError
    from fluctara.platform import user_store_provider

    class Unavailable(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(503)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Unavailable)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "granted.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "users.db"))
    monkeypatch.setenv("POLAR_ACCESS_TOKEN", "local-fixture")
    monkeypatch.setenv("POLAR_PRODUCT_PREMIUM_MONTHLY", "fixture-product")
    monkeypatch.setenv("POLAR_API_BASE", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", "grant@example.test")
    user_store_provider.reset_user_store()
    try:
        user = user_store_provider.get_user_store().create_user(
            "grant@example.test", "Grant", "test"
        )
        billing = SubscriptionBilling()
        with pytest.raises(BillingProviderError):
            listening_policy(billing, "ungranted")
        with pytest.raises(BillingProviderError):
            billing.user_tier("ungranted")
        assert billing.user_tier(user.id) == "ENTERPRISE"
        assert listening_policy(billing, user.id).tier == "ENTERPRISE"
        assert listening_policy(billing, user.id).valid_until is None
    finally:
        user_store_provider.reset_user_store()
        server.shutdown()
        server.server_close()
        thread.join(timeout=120)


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
    end: str,
) -> None:
    from dataclasses import asdict

    from fluctara.billing.sqlite_store import SQLiteBillingStore
    from fluctara.billing.subscriptions import BillingProviderError, Invoice, Subscription
    from fluctara.config import billing_db_path

    checkout = engine.create_checkout_session("legacy", "PREMIUM")
    store = SQLiteBillingStore(billing_db_path())
    try:
        assert store.complete_checkout(
            checkout.session_id,
            asdict(Subscription("s", "legacy", tier, current_period_end=end)),
            asdict(Invoice("i", "legacy", "s", 999)),
        )
        with pytest.raises(BillingProviderError):
            listening_policy(engine, "legacy")
    finally:
        store.close()
