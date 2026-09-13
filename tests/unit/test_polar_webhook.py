# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Polar Webhook Tests
"""Real-path tests for Polar webhook verification and notification dispatch."""

from __future__ import annotations

import base64
from typing import Any

import pytest

from fluctara.billing.polar_webhook import (
    PolarWebhookError,
    PolarWebhookProcessor,
    verify_polar_event,
)
from fluctara.platform.models import User


class RecordingFlow:
    """Stand-in for BillingNotificationFlow that records the queued notice."""

    def __init__(self) -> None:
        """Start with no recorded notices."""
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def queue_subscription_active(self, **kwargs: Any) -> dict[str, Any]:
        """Record the active notice request."""
        self.calls.append(("active", kwargs))
        return {}

    def queue_subscription_cancelled(self, **kwargs: Any) -> dict[str, Any] | None:
        """Record the cancelled notice request."""
        self.calls.append(("cancelled", kwargs))
        return {}

    def queue_subscription_ended(self, **kwargs: Any) -> dict[str, Any]:
        """Record the ended notice request."""
        self.calls.append(("ended", kwargs))
        return {}

    def queue_subscription_resumed(self, **kwargs: Any) -> dict[str, Any] | None:
        """Record the resumed notice request."""
        self.calls.append(("resumed", kwargs))
        return {}

    def queue_invoice_available(self, **kwargs: Any) -> dict[str, Any]:
        """Record the invoice notice request."""
        self.calls.append(("invoice", kwargs))
        return {}

    def queue_payment_failed(self, **kwargs: Any) -> dict[str, Any]:
        """Record the payment failed notice request."""
        self.calls.append(("payment_failed", kwargs))
        return {}


class FakeUsers:
    """In-memory user lookup for the processor."""

    def __init__(self, users: dict[str, User]) -> None:
        """Serve exactly these accounts."""
        self._users = users

    def get_user(self, user_id: str) -> User | None:
        """Return the account or None when unknown."""
        return self._users.get(user_id)


def _user(user_id: str = "user-1") -> User:
    return User(
        id=user_id,
        email=f"{user_id}@example.test",
        display_name="Test",
        created_at="2026-06-29T00:00:00+00:00",
    )


def _processor(user_id: str = "user-1") -> tuple[PolarWebhookProcessor, RecordingFlow]:
    flow = RecordingFlow()
    proc = PolarWebhookProcessor(flow, FakeUsers({user_id: _user(user_id)}))
    return proc, flow


def _subscription_event(event_type: str) -> dict[str, Any]:
    return {
        "type": event_type,
        "data": {
            "id": "polar-sub-123",
            "status": "active",
            "current_period_end": "2026-07-29T00:00:00+00:00",
            "current_period_start": "2026-06-29T00:00:00+00:00",
            "created_at": "2026-06-29T00:00:00+00:00",
            "metadata": {
                "user_id": "user-1",
                "tier": "PRO",
                "interval": "monthly",
                "fluctara_session_id": "sess-9",
            },
        },
    }


@pytest.mark.parametrize("event_type", ["subscription.active", "subscription.created"])
def test_active_events_queue_subscription_active_notice(event_type: str) -> None:
    """Created and active events queue one active notice with the checkout metadata."""
    proc, flow = _processor()
    outcome = proc.process(_subscription_event(event_type))
    assert outcome.action == "subscription_active_notified"
    assert outcome.ok is True
    name, kwargs = flow.calls[0]
    assert name == "active"
    sub = kwargs["subscription"]
    assert sub.subscription_id == "polar-sub-123"
    assert sub.tier == "PRO"
    assert sub.interval == "monthly"
    assert sub.current_period_end == "2026-07-29T00:00:00+00:00"
    assert kwargs["user"].id == "user-1"
    assert kwargs["session_id"] == "sess-9"


def test_scheduled_cancellation_keeps_access_until_ends_at_and_names_the_cancellation() -> None:
    """A cancel-at-period-end event says access lasts until ``ends_at``, keyed by cancellation."""
    proc, flow = _processor()
    event = _subscription_event("subscription.canceled")
    event["data"].update(
        cancel_at_period_end=True,
        canceled_at="2026-07-01T10:00:00+00:00",
        ends_at="2026-07-29T00:00:00+00:00",
        current_period_end="2026-07-29T00:00:00+00:00",
    )
    outcome = proc.process(event)
    assert outcome.action == "subscription_cancelled_notified"
    name, kwargs = flow.calls[0]
    assert name == "cancelled"
    assert kwargs["subscription"].current_period_end == "2026-07-29T00:00:00+00:00"
    assert kwargs["cancellation_id"] == "2026-07-01T10:00:00+00:00"


def test_scheduled_cancellation_without_ends_at_falls_back_to_the_period_end() -> None:
    """Without ``ends_at`` the notice uses the period end and the per-subscription key."""
    proc, flow = _processor()
    outcome = proc.process(_subscription_event("subscription.canceled"))
    assert outcome.action == "subscription_cancelled_notified"
    kwargs = flow.calls[0][1]
    assert kwargs["subscription"].current_period_end == "2026-07-29T00:00:00+00:00"
    assert kwargs["cancellation_id"] == ""


@pytest.mark.parametrize(
    ("event_type", "fields", "ended_at"),
    [
        (
            "subscription.revoked",
            {"status": "canceled", "ended_at": "2026-07-02T08:00:00+00:00"},
            "2026-07-02T08:00:00+00:00",
        ),
        (
            "subscription.revoked",
            {"ends_at": "2026-07-03T00:00:00+00:00"},
            "2026-07-03T00:00:00+00:00",
        ),
        (
            "subscription.canceled",
            {"status": "canceled", "canceled_at": "2026-07-04T00:00:00+00:00"},
            "2026-07-04T00:00:00+00:00",
        ),
        (
            "subscription.canceled",
            {"ended_at": "2026-07-05T00:00:00+00:00"},
            "2026-07-05T00:00:00+00:00",
        ),
    ],
)
def test_ended_access_queues_the_ended_notice_not_the_scheduled_one(
    event_type: str, fields: dict[str, str], ended_at: str
) -> None:
    """Revocation, or a cancellation that already ended access, never claims access remains."""
    proc, flow = _processor()
    event = _subscription_event(event_type)
    event["data"].update(fields)
    outcome = proc.process(event)
    assert outcome.action == "subscription_ended_notified"
    name, kwargs = flow.calls[0]
    assert name == "ended"
    assert kwargs["ended_at"] == ended_at
    assert kwargs["subscription"].subscription_id == "polar-sub-123"


class EndedFlow(RecordingFlow):
    """Flow whose subscription end was already announced, so it declines later notices."""

    def queue_subscription_cancelled(self, **kwargs: Any) -> dict[str, Any] | None:
        """Decline the late cancellation notice."""
        self.calls.append(("cancelled", kwargs))
        return None

    def queue_subscription_resumed(self, **kwargs: Any) -> dict[str, Any] | None:
        """Decline the late withdrawal notice."""
        self.calls.append(("resumed", kwargs))
        return None


@pytest.mark.parametrize("event_type", ["subscription.canceled", "subscription.uncanceled"])
def test_late_events_after_the_announced_end_report_ignored_after_end(event_type: str) -> None:
    """The route's audit shows that a late event was received but announced nothing."""
    flow = EndedFlow()
    proc = PolarWebhookProcessor(flow, FakeUsers({"user-1": _user()}))
    outcome = proc.process(_subscription_event(event_type))
    assert outcome.action == "ignored_after_end"
    assert len(flow.calls) == 1


def test_uncanceled_queues_the_resumed_notice_keyed_by_modification() -> None:
    """A withdrawn cancellation queues the resumed notice keyed by its modification time."""
    proc, flow = _processor()
    event = _subscription_event("subscription.uncanceled")
    event["data"]["modified_at"] = "2026-07-06T09:30:00+00:00"
    outcome = proc.process(event)
    assert outcome.action == "subscription_resumed_notified"
    name, kwargs = flow.calls[0]
    assert name == "resumed"
    assert kwargs["resumed_at"] == "2026-07-06T09:30:00+00:00"
    assert kwargs["subscription"].current_period_end == "2026-07-29T00:00:00+00:00"


def test_order_paid_queues_invoice_available_notice() -> None:
    """A paid order queues the invoice notice with the provider amount and currency."""
    proc, flow = _processor()
    event = {
        "type": "order.paid",
        "data": {
            "id": "polar-order-9",
            "subscription_id": "polar-sub-123",
            "total_amount": 1999,
            "currency": "chf",
            "metadata": {"user_id": "user-1"},
        },
    }
    outcome = proc.process(event)
    assert outcome.action == "invoice_available_notified"
    name, kwargs = flow.calls[0]
    assert name == "invoice"
    assert kwargs["provider"] == "polar"
    assert kwargs["invoice_id"] == "polar-order-9"
    assert kwargs["subscription_id"] == "polar-sub-123"
    assert kwargs["amount_paid_cents"] == 1999
    assert kwargs["currency"] == "chf"


def test_past_due_queues_payment_failed_notice() -> None:
    """A past-due subscription queues the payment-failure notice keyed by ``past_due_at``."""
    proc, flow = _processor()
    event = {
        "type": "subscription.past_due",
        "data": {
            "id": "polar-sub-123",
            "amount": 1999,
            "currency": "chf",
            "past_due_at": "2026-08-01T00:00:00+00:00",
            "metadata": {"user_id": "user-1"},
        },
    }
    outcome = proc.process(event)
    assert outcome.action == "payment_failed_notified"
    assert flow.calls[0][1]["occurrence"] == "2026-08-01T00:00:00+00:00"
    name, kwargs = flow.calls[0]
    assert name == "payment_failed"
    assert kwargs["invoice_id"] == "polar-sub-123"
    assert kwargs["subscription_id"] == "polar-sub-123"
    assert kwargs["amount_due_cents"] == 1999
    assert kwargs["currency"] == "chf"


def test_datetime_period_fields_are_normalised_to_iso_strings() -> None:
    """SDK datetime fields become ISO strings and absent periods become empty."""
    from datetime import UTC, datetime

    proc, flow = _processor()
    event = {
        "type": "subscription.active",
        "data": {
            "id": "s1",
            "current_period_end": datetime(2026, 7, 29, tzinfo=UTC),
            "current_period_start": None,
            "metadata": {"user_id": "user-1", "tier": "PREMIUM", "interval": "yearly"},
        },
    }
    proc.process(event)
    sub = flow.calls[0][1]["subscription"]
    assert sub.current_period_end == "2026-07-29T00:00:00+00:00"
    assert sub.current_period_start == ""


def test_unknown_event_is_ignored_without_notice() -> None:
    """Events the processor does not handle queue nothing."""
    proc, flow = _processor()
    outcome = proc.process({"type": "benefit.granted", "data": {"metadata": {"user_id": "user-1"}}})
    assert outcome.action == "ignored"
    assert flow.calls == []


def test_user_resolved_from_customer_external_id_fallback() -> None:
    """Without metadata the account comes from the customer's external id."""
    proc, flow = _processor()
    event = {
        "type": "subscription.active",
        "data": {"id": "s1", "metadata": {}, "customer": {"external_id": "user-1"}},
    }
    outcome = proc.process(event)
    assert outcome.action == "subscription_active_notified"
    assert flow.calls[0][1]["user"].id == "user-1"


def test_event_without_user_reference_is_ignored() -> None:
    """An event naming no account is acknowledged without a notice."""
    proc, flow = _processor()
    outcome = proc.process({"type": "subscription.active", "data": {"id": "s1", "metadata": {}}})
    assert outcome.action == "ignored_no_user_reference"
    assert flow.calls == []


def test_unknown_user_is_ignored() -> None:
    """An account that does not exist receives no notice."""
    proc, flow = _processor()
    event = _subscription_event("subscription.active")
    event["data"]["metadata"]["user_id"] = "ghost"
    outcome = proc.process(event)
    assert outcome.action == "ignored_unknown_user"
    assert flow.calls == []


def test_outcome_carries_entity_id_for_audit_tracing() -> None:
    """Each processed event carries its Polar object id.

    The route keys audit rows on the Standard Webhooks message id and stores this
    object id beside it, so every event of one subscription can be traced.
    """
    proc, _ = _processor()
    first = proc.process(_subscription_event("subscription.active"))
    second_event = _subscription_event("subscription.active")
    second_event["data"]["id"] = "polar-sub-999"
    second = proc.process(second_event)

    assert first.entity_id == "polar-sub-123"
    assert second.entity_id == "polar-sub-999"


def test_ignored_outcomes_still_carry_entity_id() -> None:
    """Even events dispatched to no notice audit under their own object id."""
    proc, _ = _processor()
    outcome = proc.process(
        {"type": "subscription.active", "data": {"id": "s-ghost", "metadata": {}}}
    )
    assert outcome.action == "ignored_no_user_reference"
    assert outcome.entity_id == "s-ghost"


def _sign(secret: str, payload: bytes) -> dict[str, str]:
    from datetime import UTC, datetime

    from standardwebhooks import Webhook

    msg_id = "msg_test_1"
    ts = datetime.now(UTC)
    signature = Webhook(secret).sign(msg_id, ts, payload.decode())
    return {
        "webhook-id": msg_id,
        "webhook-timestamp": str(int(ts.timestamp())),
        "webhook-signature": signature,
    }


_TEST_SECRET = "whsec_" + base64.b64encode(b"0123456789abcdef0123456789abcdef").decode()


def test_verify_polar_event_accepts_correctly_signed_payload() -> None:
    """A body signed with the specification-native secret verifies and parses."""
    payload = b'{"type":"subscription.active","data":{"id":"s1"}}'
    result = verify_polar_event(payload, _sign(_TEST_SECRET, payload), _TEST_SECRET)
    assert result["type"] == "subscription.active"
    assert result["data"]["id"] == "s1"


def test_verify_polar_event_rejects_tampered_payload() -> None:
    """Changing the body after signing fails verification."""
    headers = _sign(_TEST_SECRET, b'{"type":"subscription.active","data":{"id":"s1"}}')
    tampered = b'{"type":"subscription.active","data":{"id":"HACKED"}}'
    with pytest.raises(PolarWebhookError, match="invalid polar webhook signature"):
        verify_polar_event(tampered, headers, _TEST_SECRET)


def test_verify_polar_event_accepts_the_legacy_literal_secret_derivation() -> None:
    """Endpoints created before Polar's migration sign with the literal secret as the HMAC key."""
    legacy_secret = "polar-legacy-endpoint-secret"
    payload = b'{"type":"subscription.revoked","data":{"id":"s2"}}'
    headers = _sign(base64.b64encode(legacy_secret.encode()).decode(), payload)
    assert verify_polar_event(payload, headers, legacy_secret)["data"]["id"] == "s2"


def test_verify_polar_event_rejects_a_signed_body_that_is_not_json() -> None:
    """A correctly signed body that is not JSON is refused, not treated as empty."""
    payload = b"not json"
    with pytest.raises(PolarWebhookError):
        verify_polar_event(payload, _sign(_TEST_SECRET, payload), _TEST_SECRET)


def test_verify_polar_event_returns_empty_mapping_for_a_signed_non_object() -> None:
    """A signed JSON value that is not an object yields no event fields."""
    payload = b"[1,2]"
    assert verify_polar_event(payload, _sign(_TEST_SECRET, payload), _TEST_SECRET) == {}


def test_verify_polar_event_rejects_wrong_secret() -> None:
    """A signature from another endpoint's secret fails under both derivations."""
    payload = b'{"type":"order.paid","data":{"id":"o1"}}'
    headers = _sign(_TEST_SECRET, payload)
    other = "whsec_" + base64.b64encode(b"ffffffffffffffffffffffffffffffff").decode()
    with pytest.raises(PolarWebhookError):
        verify_polar_event(payload, headers, other)
