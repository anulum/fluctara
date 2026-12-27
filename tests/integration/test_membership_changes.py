# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests: cancelling, refunding and changing a paid membership
"""How a paid membership changes: cancelled, refunded, or moved to another plan.

A local HTTP server keeps the state that Polar would keep and refuses a second cancellation
as Polar does. The routes, the account store and the mail outbox are the real ones.
"""

from __future__ import annotations

import base64
import os
import sqlite3
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

from fluctara.api.v1 import billing
from fluctara.api.v1.commerce_unavailable import MEMBERSHIP_EXISTS, MEMBERSHIP_UNAVAILABLE
from fluctara.billing.provider_contracts import BillingProviderError
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.config import app_base_url
from fluctara.mail.provider import reset_mail_provider
from fluctara.platform.auth import create_token
from fluctara.platform.user_store_provider import get_user_store, reset_user_store
from fluctara.server import _AUTH_SECRET, create_app
from tests.integration.test_billing_routes import _polar_signed_post
from tests.membership_provider import (
    CHECKOUT,
    PERIOD_END,
    PORTAL,
    PolarState,
    membership_provider,
)

WEBHOOK_SECRET = "whsec_" + base64.b64encode(b"membership-cancellation-secret!!").decode()
EMAIL = "period-end@test.io"


@dataclass
class Member:
    """One signed-in account, its provider and its outbox."""

    client: TestClient
    user_id: str
    polar: PolarState
    outbox: Path

    def notices(self) -> list[tuple[str, str]]:
        """Return the template and the text of each queued mail."""
        if not self.outbox.exists():
            return []
        with closing(sqlite3.connect(self.outbox)) as connection:
            return connection.execute(
                "SELECT template_key, text_body FROM mail_outbox WHERE to_email = ? ORDER BY rowid",
                (EMAIL,),
            ).fetchall()


@pytest.fixture
def member(tmp_path: Path) -> Iterator[Member]:
    """Serve the provider and the application on files of their own."""
    polar = PolarState()
    customers: dict[str, PolarState] = {}
    before = dict(os.environ)
    engine = billing._engine
    with membership_provider(customers) as address:
        os.environ.update(
            POLAR_ACCESS_TOKEN="local-provider-test",
            POLAR_API_BASE=address,
            POLAR_PRODUCT_PREMIUM_MONTHLY="test-premium",
            POLAR_WEBHOOK_SECRET=WEBHOOK_SECRET,
            FLUCTARA_DB_PATH=str(tmp_path / "app.db"),
            FLUCTARA_AUTH_DB_PATH=str(tmp_path / "auth.db"),
            FLUCTARA_BILLING_DB_PATH=str(tmp_path / "billing.db"),
            FLUCTARA_MAIL_DB_PATH=str(tmp_path / "mail.db"),
            FLUCTARA_MAIL_TRANSPORT="sink",
        )
        billing._engine = None
        reset_user_store()
        reset_mail_provider(close_store=True)
        try:
            user = get_user_store().create_user(EMAIL, "Member", "supersecret1")
            customers[user.id] = polar
            client = TestClient(create_app(), base_url="https://testserver")
            client.headers["Authorization"] = f"Bearer {create_token(user.id, _AUTH_SECRET)}"
            yield Member(client, user.id, polar, tmp_path / "mail.db")
        finally:
            os.environ.clear()
            os.environ.update(before)
            billing._engine = engine
            reset_user_store()
            reset_mail_provider(close_store=True)


def test_a_cancelled_membership_lasts_until_the_paid_period_ends(member: Member) -> None:
    """The provider schedules the end, access stays, and one notice names the last day."""
    assert member.client.post("/api/v1/billing/subscription/cancel").json() == {"ok": True}

    assert member.polar.changes == [
        {"path": "/v1/subscriptions/sub-1", "cancel_at_period_end": True}
    ]
    assert member.client.get("/api/v1/billing/tier").json() == {"tier": "PREMIUM"}
    shown = member.client.get("/api/v1/billing/subscription").json()
    assert (shown["status"], shown["canceled_at"]) == ("active", "2026-12-20T09:00:00Z")
    assert member.notices() == []

    event = {
        "type": "subscription.canceled",
        "data": {
            **member.polar.subscription(),
            "metadata": {"user_id": member.user_id, "tier": "PREMIUM", "interval": "monthly"},
        },
    }
    for _ in range(2):
        answer = _polar_signed_post(member.client, WEBHOOK_SECRET, event, f"msg-{uuid4().hex}")
        assert answer.json()["action"] == "subscription_cancelled_notified"
    ((template, text),) = member.notices()
    assert template == "billing.subscription_cancelled"
    assert f"{PERIOD_END:%Y-%m-%d}" in text


def test_a_second_cancellation_changes_nothing(member: Member) -> None:
    """The provider refuses to schedule the end twice; the member reads success both times."""
    for _ in range(2):
        assert member.client.post("/api/v1/billing/subscription/cancel").json() == {"ok": True}
    assert len(member.polar.changes) == 2
    assert member.client.get("/api/v1/billing/tier").json() == {"tier": "PREMIUM"}


def test_a_refused_cancellation_is_not_reported_as_done(member: Member) -> None:
    """A fault at the provider is a 503 and leaves the membership as it was."""
    member.polar.outage = True
    assert member.client.post("/api/v1/billing/subscription/cancel").status_code == 503
    assert not member.polar.scheduled
    assert member.client.get("/api/v1/billing/tier").json() == {"tier": "PREMIUM"}
    assert member.notices() == []


def test_an_account_without_a_membership_has_nothing_to_cancel(member: Member) -> None:
    """Without a subscription the provider is not asked to change anything."""
    member.polar.known = False
    assert member.client.post("/api/v1/billing/subscription/cancel").json() == {"ok": False}
    assert member.polar.changes == []


def _refund(
    member: Member, changes: dict[str, object] | None = None, message: str = ""
) -> Response:
    """Send the signed event of a refund; the order paid for the period that runs now.

    Every message has a number of its own, because the route answers a repeated one from memory.
    """
    order = {
        "id": "order-1",
        "status": "refunded",
        "billing_reason": "subscription_cycle",
        "subscription_id": "sub-1",
        "created_at": "2026-11-30T23:58:00Z",
        "subscription": {"current_period_start": "2026-12-01T00:00:00Z"},
        "metadata": {"user_id": member.user_id},
        **(changes or {}),
    }
    return _polar_signed_post(
        member.client,
        WEBHOOK_SECRET,
        {"type": "order.refunded", "data": order},
        message or f"msg-{uuid4().hex}",
    )


@pytest.mark.parametrize("scheduled", [False, True])
def test_a_full_refund_of_the_running_period_ends_the_membership(
    member: Member, scheduled: bool
) -> None:
    """The money went back, so the access goes, also when only its end was scheduled."""
    member.polar.scheduled = scheduled
    assert member.client.get("/api/v1/billing/tier").json() == {"tier": "PREMIUM"}

    assert _refund(member).json()["action"] == "refunded_membership_ended"

    assert member.polar.changes == [{"path": "/v1/subscriptions/sub-1", "ended": True}]
    assert member.client.get("/api/v1/billing/tier").json() == {"tier": "FREE"}
    # A second event about the same end asks again and is told that it has ended.
    assert _refund(member).json()["action"] == "refunded_membership_ended"


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "partially_refunded"},
        {"billing_reason": "subscription_update", "created_at": "2026-12-10T08:00:00Z"},
        {"billing_reason": "subscription_update", "created_at": None},
        {"billing_reason": "purchase", "subscription_id": None},
        {"billing_reason": "purchase"},
        {"created_at": "2026-11-01T00:00:00Z"},
        {"billing_reason": "subscription_create", "created_at": "2026-11-30T19:00:00Z"},
        {
            "billing_reason": "subscription_create",
            "product": {"recurring_interval": "month"},
            "subscription": {
                "current_period_start": "2026-12-01T00:00:00Z",
                "recurring_interval": "year",
            },
        },
    ],
    ids=[
        "partial",
        "upgrade",
        "change without a time",
        "no membership",
        "purchase beside a membership",
        "earlier period",
        "monthly order of the day of a change to yearly payment",
        "monthly order two minutes before a change to yearly payment",
    ],
)
def test_every_other_refund_keeps_the_membership(
    member: Member, changes: dict[str, object]
) -> None:
    """The running period is still paid."""
    assert _refund(member, changes).json()["action"] == "refund_kept_access"
    assert member.polar.changes == []
    assert member.client.get("/api/v1/billing/tier").json() == {"tier": "PREMIUM"}


def test_a_full_refund_of_a_change_to_yearly_payment_ends_the_membership(member: Member) -> None:
    """Another billing interval starts a new period, and its order pays for all of it."""
    change: dict[str, object] = {
        "billing_reason": "subscription_update",
        "created_at": "2026-12-01T00:00:20Z",
    }
    assert _refund(member, change).json()["action"] == "refunded_membership_ended"
    assert member.client.get("/api/v1/billing/tier").json() == {"tier": "FREE"}


@pytest.mark.parametrize(("ordered", "running"), [("month", "month"), ("year", "month")])
def test_a_refund_of_the_same_or_a_longer_interval_ends_the_membership(
    member: Member, ordered: str, running: str
) -> None:
    """A yearly order also paid for the months that a change to monthly payment left."""
    change: dict[str, object] = {
        "product": {"recurring_interval": ordered},
        "subscription": {
            "current_period_start": "2026-12-01T00:00:00Z",
            "recurring_interval": running,
        },
    }
    assert _refund(member, change).json()["action"] == "refunded_membership_ended"
    assert member.client.get("/api/v1/billing/tier").json() == {"tier": "FREE"}


@pytest.mark.parametrize("changes", [{"created_at": None}, {"subscription": None}])
def test_a_refund_without_a_period_counts_as_the_running_one(
    member: Member, changes: dict[str, object]
) -> None:
    """Money that went back is not answered with access because a time is missing."""
    assert _refund(member, changes).json()["action"] == "refunded_membership_ended"


def test_a_refund_that_cannot_be_applied_is_sent_again(member: Member) -> None:
    """During an outage the event is refused, and the same event succeeds afterwards."""
    message = f"msg-{uuid4().hex}"
    member.polar.outage = True
    assert _refund(member, message=message).status_code == 503
    assert member.client.get("/api/v1/billing/tier").json() == {"tier": "PREMIUM"}
    member.polar.outage = False
    assert _refund(member, message=message).json()["action"] == "refunded_membership_ended"
    assert member.client.get("/api/v1/billing/tier").json() == {"tier": "FREE"}


def test_a_slow_provider_does_not_stop_the_other_requests(member: Member) -> None:
    """While Polar takes its time over a refund, the server goes on answering everybody."""
    member.polar.answers.clear()
    with member.client, ThreadPoolExecutor(max_workers=1) as pool:
        refund = pool.submit(_refund, member)
        assert member.polar.asked.wait(timeout=120)
        assert member.client.get("/api/v1/billing/mode").status_code == 200
        assert not refund.done(), "the other request had to wait for the provider"
        member.polar.answers.set()
        assert refund.result(timeout=120).json()["action"] == "refunded_membership_ended"


def test_an_outage_brings_no_older_answer_back(member: Member) -> None:
    """One question is lost while another one learns that the membership has ended."""
    polar, engine = member.polar, SubscriptionBilling(subscription_cache_ttl_s=1e-6)
    held = engine.get_subscription(member.user_id)
    assert held is not None and held["subscription_id"] == polar.subscription_id
    polar.lost = polar.reads + 1
    polar.answers.clear()
    with ThreadPoolExecutor(max_workers=1) as pool:
        lost = pool.submit(engine.get_subscription, member.user_id)
        assert polar.asked.wait(timeout=120)
        polar.ended = True
        assert engine.get_subscription(member.user_id) is None
        polar.answers.set()
        with pytest.raises(BillingProviderError):
            lost.result(timeout=120)


def test_a_slow_answer_does_not_bring_an_ended_membership_back(member: Member) -> None:
    """The provider has said that there is no membership, so an outage serves none."""
    engine = SubscriptionBilling()
    polar = member.polar
    polar.slow = polar.reads + 1
    polar.answers.clear()
    with ThreadPoolExecutor(max_workers=1) as pool:
        earlier = pool.submit(engine.get_subscription, member.user_id)
        assert polar.asked.wait(timeout=120)
        polar.ended = True
        assert engine.get_subscription(member.user_id) is None
        polar.answers.set()
        assert earlier.result(timeout=120) is not None
    polar.unreadable = True
    with pytest.raises(BillingProviderError):
        engine.get_subscription(member.user_id)


@pytest.mark.parametrize(
    ("minutes_ago", "scheduled", "tier"),
    [(5, False, "PREMIUM"), (5, True, "FREE"), (120, False, "FREE")],
    ids=["renewal under way", "cancelled", "renewal never came"],
)
def test_a_renewal_does_not_interrupt_the_plan(
    member: Member, minutes_ago: int, scheduled: bool, tier: str
) -> None:
    """Polar names the next period after charging for it; until then the plan goes on."""
    member.polar.period_end = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    member.polar.scheduled = scheduled
    assert member.client.get("/api/v1/billing/tier").json() == {"tier": tier}


def test_a_paying_member_changes_the_plan_at_the_provider(member: Member) -> None:
    """A second checkout would charge twice, so the member is led to the provider's page."""
    second = member.client.post("/api/v1/billing/checkout/session", json={"tier": "PRO"})
    assert second.status_code == 409
    assert second.json()["detail"] == MEMBERSHIP_EXISTS
    assert member.polar.changes == [] and member.notices() == []

    page = member.client.post("/api/v1/billing/portal")
    assert page.json() == {"url": PORTAL}
    assert page.headers["cache-control"] == "private, no-store"
    assert member.polar.changes == [
        {
            "path": "/v1/customer-sessions/",
            "external_customer_id": member.user_id,
            "return_url": f"{app_base_url()}/membership",
        }
    ]


def test_an_account_without_a_membership_buys_one(member: Member) -> None:
    """The checkout opens, and there is no plan to change yet."""
    member.polar.known = False
    assert member.client.post("/api/v1/billing/portal").status_code == 404
    opened = member.client.post("/api/v1/billing/checkout/session", json={"tier": "PREMIUM"})
    session = opened.json()
    assert session["url"] == CHECKOUT
    assert (session["amount_cents"], session["currency"]) == (999, "chf")
    sent = member.polar.changes[-1]
    assert (sent["products"], sent["external_customer_id"]) == (["test-premium"], member.user_id)
    assert sent["metadata"] == {
        "fluctara_session_id": session["session_id"],
        "user_id": member.user_id,
        "tier": "PREMIUM",
        "interval": "monthly",
    }


def test_an_ended_membership_can_be_bought_again(member: Member) -> None:
    """The provider still knows the customer but holds no running membership."""
    member.polar.ended = True
    opened = member.client.post("/api/v1/billing/checkout/session", json={"tier": "PREMIUM"})
    assert opened.status_code == 200


def test_the_page_of_the_provider_can_be_out_of_reach(member: Member) -> None:
    """An outage is a 503 without the provider's own words."""
    member.polar.outage = True
    page = member.client.post("/api/v1/billing/portal")
    assert (page.status_code, page.json()["detail"]) == (503, MEMBERSHIP_UNAVAILABLE)
