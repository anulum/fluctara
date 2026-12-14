# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Stripe event ordering for a persisted pending session
"""Signed Stripe events in every order through the real routes, billing store and mail outbox.

Only the Stripe SDK module is replaced, to capture cancellation calls;
signatures, event handling, SQLite state, rights resolution and notices are real.
Event payloads use the installed SDK's field names (see ``tests/unit/stripe_event_support``);
they are not Stripe test-mode receipts.

New Stripe checkout remains disabled. A persisted pending session seeds only the
event-ordering setup; the route must still refuse creating one.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import sys
import time
from collections.abc import Iterator
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import billing as billing_mod
from fluctara.api.v1.commerce_unavailable import CHECKOUT_UNAVAILABLE
from fluctara.billing.subscriptions import CheckoutSession, SubscriptionBilling
from fluctara.mail.provider import reset_mail_provider
from fluctara.platform.auth import create_token
from fluctara.platform.user_store_provider import get_user_store, reset_user_store
from fluctara.server import _AUTH_SECRET, create_app
from tests.unit.stripe_event_support import (
    NEXT_PERIOD_END,
    PERIOD_END,
    checkout_session_object,
    event,
    subscription_object,
)

WEBHOOK_SECRET = "whsec_stripe_ordered_state"


class StripeRefusal(Exception):
    """Stands in for ``stripe.StripeError``."""


@dataclass
class StripeAccount:
    """A signed-in account in Stripe mode with the SDK calls it made."""

    client: TestClient
    user_id: str
    stripe: MagicMock
    mail_db: Path
    billing_db: Path

    def checkout(self) -> str:
        """Refuse a new Stripe checkout, then seed a pending persisted session."""
        response = self.client.post("/api/v1/billing/checkout/session", json={"tier": "PREMIUM"})
        assert response.status_code == 503, response.text
        assert response.json()["detail"] == CHECKOUT_UNAVAILABLE
        self.stripe.checkout.Session.create.assert_not_called()
        session_id = uuid4().hex[:16]
        persisted = CheckoutSession(
            session_id=session_id,
            user_id=self.user_id,
            tier="PREMIUM",
            interval="monthly",
            amount_cents=999,
            currency="usd",
            status="pending",
            created_at=datetime.now(UTC).isoformat(),
        )
        engine = billing_mod._engine
        assert engine is not None
        engine._store.upsert_checkout_session(asdict(persisted))
        return session_id

    def deliver(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Send one event with a valid Stripe signature."""
        body = json.dumps(payload).encode()
        timestamp = str(int(time.time()))
        digest = hmac.new(
            WEBHOOK_SECRET.encode(), timestamp.encode() + b"." + body, hashlib.sha256
        ).hexdigest()
        response = self.client.post(
            "/api/v1/billing/webhook",
            content=body,
            headers={"Stripe-Signature": f"t={timestamp},v1={digest}"},
        )
        assert response.status_code == 200, response.text
        result: dict[str, Any] = response.json()
        return result

    def subscription_event(self, event_type: str, created: int, **fields: Any) -> dict[str, Any]:
        """Deliver one subscription event for this account."""
        data = subscription_object(user_id=self.user_id, **fields)
        return self.deliver(event(event_type, data, created=created, event_id=f"evt_{created}"))

    def complete(self, session_id: str, created: int) -> dict[str, Any]:
        """Deliver ``checkout.session.completed`` for a checkout."""
        data = checkout_session_object(session_id, user_id=self.user_id)
        return self.deliver(
            event("checkout.session.completed", data, created=created, event_id=f"evt_{created}")
        )

    def tier(self) -> str:
        """Effective tier through the real route."""
        return str(self.client.get("/api/v1/billing/tier").json()["tier"])

    def notices(self) -> list[str]:
        """Billing notices queued for the account, oldest first."""
        if not self.mail_db.exists():
            return []
        with closing(sqlite3.connect(self.mail_db)) as db, db:
            rows = db.execute(
                "SELECT template_key FROM mail_outbox WHERE user_id = ? ORDER BY rowid",
                (self.user_id,),
            ).fetchall()
        return [str(row[0]) for row in rows]

    def stored_subscription(self) -> dict[str, Any]:
        """The local subscription row bound to the Stripe subscription."""
        with closing(sqlite3.connect(self.billing_db)) as db, db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT * FROM subscriptions WHERE stripe_subscription_id = 'sub_ordered'"
            ).fetchone()
        assert row is not None
        return dict(row)


@pytest.fixture
def account(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[StripeAccount]:
    """Stripe mode with isolated account, billing and mail databases."""
    for key in ("POLAR_ACCESS_TOKEN", "POLAR_PRODUCT_PREMIUM_MONTHLY", "POLAR_PRODUCT_PRO_MONTHLY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_ordered")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", WEBHOOK_SECRET)
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(tmp_path / "mail.db"))
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")
    stripe = MagicMock()
    stripe.StripeError = StripeRefusal
    stripe.checkout.Session.create.return_value.url = "https://checkout.stripe.com/c/pay/cs_test"
    # Replace only the ``stripe`` entry: patching the whole module table would drop every
    # module the app imports lazily during the test and break later imports.
    monkeypatch.setitem(sys.modules, "stripe", stripe)
    reset_user_store()
    reset_mail_provider(close_store=True)
    billing_mod._engine = SubscriptionBilling()
    assert billing_mod._engine.provider == "stripe"
    user = get_user_store().create_user("stripe-ordered@test.io", "Stripe User", "supersecret1")
    client = TestClient(create_app(), base_url="https://testserver")
    client.headers["Authorization"] = f"Bearer {create_token(user.id, _AUTH_SECRET)}"
    yield StripeAccount(client, user.id, stripe, tmp_path / "mail.db", tmp_path / "billing.db")
    billing_mod._engine = None
    reset_user_store()
    reset_mail_provider(close_store=True)


def test_a_subscription_deleted_before_its_checkout_completes_never_grants_access(
    account: StripeAccount,
) -> None:
    """The probe's first defect: a late completion used to activate an ended subscription."""
    session_id = account.checkout()
    account.subscription_event("customer.subscription.created", 100)
    deleted = account.subscription_event(
        "customer.subscription.deleted", 200, status="canceled", ended_at=int(time.time()) - 60
    )
    assert deleted["transition"] == "ended"

    completed = account.complete(session_id, 150)

    assert (completed["action"], completed["ok"], completed["status"]) == (
        "subscription_created",
        True,
        "ended",
    )
    assert account.tier() == "FREE"
    assert account.notices() == ["billing.subscription_ended"]


def test_deletion_ends_access_at_once_and_nothing_older_or_later_revives_it(
    account: StripeAccount,
) -> None:
    """The probe's second defect: deletion used to keep rights until the local period end."""
    session_id = account.checkout()
    account.subscription_event("customer.subscription.created", 100)
    assert account.complete(session_id, 150)["status"] == "active"
    assert account.tier() == "PREMIUM"

    ended_at = int(time.time()) - 5
    for _ in range(2):
        account.subscription_event(
            "customer.subscription.deleted", 300, status="canceled", ended_at=ended_at
        )
    stale = account.subscription_event("customer.subscription.updated", 250)
    later = account.subscription_event("customer.subscription.updated", 900)

    assert (stale["action"], later["action"]) == ("ignored_stale", "ignored_stale")
    assert account.tier() == "FREE"
    assert account.stored_subscription()["status"] == "ended"
    assert account.notices() == [
        "billing.subscription_active",
        "billing.subscription_ended",
    ]


def test_cancellation_is_scheduled_at_stripe_and_the_provider_drives_every_notice(
    account: StripeAccount,
) -> None:
    """Scheduled, withdrawn, renewed and stale states follow the provider's own sequence."""
    session_id = account.checkout()
    account.complete(session_id, 150)
    account.subscription_event("customer.subscription.created", 160)

    assert account.client.post("/api/v1/billing/subscription/cancel").json() == {"ok": True}
    account.stripe.Subscription.modify.assert_called_once_with(
        "sub_ordered", cancel_at_period_end=True
    )
    assert account.notices() == ["billing.subscription_active"]

    scheduled = account.subscription_event(
        "customer.subscription.updated", 200, cancel_at_period_end=True, canceled_at=190
    )
    assert scheduled["transition"] == "scheduled"
    assert account.tier() == "PREMIUM"
    stale = account.subscription_event(
        "customer.subscription.updated", 180, cancel_at_period_end=False
    )
    assert stale["action"] == "ignored_stale"
    resumed = account.subscription_event("customer.subscription.updated", 300)
    assert resumed["transition"] == "resumed"
    renewed = account.subscription_event(
        "customer.subscription.updated", 400, period_end=NEXT_PERIOD_END
    )
    assert renewed["transition"] is None

    stored = account.stored_subscription()
    assert stored["status"] == "active"
    assert stored["current_period_end"] > subscription_period_iso(PERIOD_END)
    assert account.tier() == "PREMIUM"
    assert account.notices() == [
        "billing.subscription_active",
        "billing.subscription_cancelled",
        "billing.subscription_resumed",
    ]


def test_a_refused_stripe_cancellation_changes_nothing(account: StripeAccount) -> None:
    """When Stripe refuses cancellation the route answers 503 and access is unchanged."""
    session_id = account.checkout()
    account.complete(session_id, 150)
    account.stripe.Subscription.modify.side_effect = StripeRefusal("No such subscription")

    response = account.client.post("/api/v1/billing/subscription/cancel")

    assert response.status_code == 503
    assert account.stored_subscription()["status"] == "active"
    assert account.tier() == "PREMIUM"


def test_an_event_without_a_subscription_id_is_recorded_as_not_applied(
    account: StripeAccount,
) -> None:
    """A subscription event without an id is acknowledged but applies nothing."""
    result = account.deliver(
        event(
            "customer.subscription.deleted", {"object": "subscription"}, created=1, event_id="evt_1"
        )
    )
    assert (result["action"], result["ok"]) == ("ignored_no_subscription", False)


def subscription_period_iso(timestamp: int) -> str:
    """ISO rendering used by the billing store for a Stripe period end."""
    from fluctara.billing.stripe_lifecycle import iso_timestamp

    return iso_timestamp(timestamp)
