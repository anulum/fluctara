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
import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

from fluctara.api.v1 import billing
from fluctara.api.v1.commerce_unavailable import MEMBERSHIP_EXISTS, MEMBERSHIP_UNAVAILABLE
from fluctara.config import app_base_url
from fluctara.mail.provider import reset_mail_provider
from fluctara.platform.auth import create_token
from fluctara.platform.user_store_provider import get_user_store, reset_user_store
from fluctara.server import _AUTH_SECRET, create_app
from tests.integration.test_billing_routes import _polar_signed_post

WEBHOOK_SECRET = "whsec_" + base64.b64encode(b"membership-cancellation-secret!!").decode()
EMAIL = "period-end@test.io"
PORTAL = "https://polar.sh/fluctara/portal?customer_session_token=polar_cst_1"
PERIOD_END = (datetime.now(UTC) + timedelta(days=20)).replace(microsecond=0)


@dataclass
class PolarState:
    """What the provider holds: one premium subscription and the requests it received."""

    known: bool = True
    scheduled: bool = False
    ended: bool = False
    outage: bool = False
    changes: list[dict[str, object]] = field(default_factory=list)

    def subscription(self) -> dict[str, object]:
        """Return the subscription as the provider shows it."""
        return {
            "id": "sub-1",
            "product_id": "test-premium",
            "status": "active",
            "current_period_start": "2026-12-01T00:00:00Z",
            "current_period_end": PERIOD_END.isoformat(),
            "cancel_at_period_end": self.scheduled,
            "canceled_at": "2026-12-20T09:00:00Z" if self.scheduled else None,
            "ends_at": PERIOD_END.isoformat() if self.scheduled else None,
        }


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

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            active = polar.known and not polar.ended
            subscriptions = [polar.subscription()] if active else []
            self._answer(200, {"id": "customer-1", "active_subscriptions": subscriptions})

        def do_PATCH(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            polar.changes.append({"path": self.path, **body})
            if polar.outage:
                self._answer(500, {"error": "ServerError"})
            elif polar.scheduled:
                self._answer(403, {"error": "AlreadyCanceledSubscription"})
            else:
                polar.scheduled = True
                self._answer(200, polar.subscription())

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            polar.changes.append({"path": self.path, **body})
            if polar.outage:
                self._answer(500, {"error": "ServerError"})
            elif self.path == "/v1/checkouts/":
                price = {"amount": 999, "currency": "chf"}
                self._answer(201, {"url": "https://polar.sh/checkout/polar_c_1", **price})
            elif polar.known:
                self._answer(201, {"customer_portal_url": PORTAL})
            else:
                fault = {"loc": ["body", "external_customer_id"], "type": "value_error"}
                self._answer(422, {"detail": [fault]})

        def do_DELETE(self) -> None:
            polar.changes.append({"path": self.path, "ended": True})
            if polar.outage:
                self._answer(500, {"error": "ServerError"})
            elif polar.ended:
                self._answer(403, {"error": "AlreadyCanceledSubscription"})
            else:
                polar.ended = True
                self._answer(200, polar.subscription())

        def _answer(self, status: int, body: dict[str, object]) -> None:
            payload = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    before = dict(os.environ)
    engine = billing._engine
    os.environ.update(
        POLAR_ACCESS_TOKEN="local-provider-test",
        POLAR_API_BASE=f"http://127.0.0.1:{server.server_port}",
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
        client = TestClient(create_app(), base_url="https://testserver")
        client.headers["Authorization"] = f"Bearer {create_token(user.id, _AUTH_SECRET)}"
        yield Member(client, user.id, polar, tmp_path / "mail.db")
    finally:
        os.environ.clear()
        os.environ.update(before)
        billing._engine = engine
        reset_user_store()
        reset_mail_provider(close_store=True)
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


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
        {"billing_reason": "subscription_update"},
        {"billing_reason": "purchase", "subscription_id": None},
        {"created_at": "2026-11-01T00:00:00Z"},
    ],
    ids=["partial", "upgrade", "no membership", "earlier period"],
)
def test_every_other_refund_keeps_the_membership(
    member: Member, changes: dict[str, object]
) -> None:
    """The running period is still paid."""
    assert _refund(member, changes).json()["action"] == "refund_kept_access"
    assert member.polar.changes == []
    assert member.client.get("/api/v1/billing/tier").json() == {"tier": "PREMIUM"}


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
    assert session["url"] == "https://polar.sh/checkout/polar_c_1"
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
