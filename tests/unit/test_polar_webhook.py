# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Polar Webhook Tests
"""Real-path tests for Polar webhook verification and notification dispatch."""

from __future__ import annotations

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
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def queue_subscription_active(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("active", kwargs))
        return {}

    def queue_subscription_cancelled(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("cancelled", kwargs))
        return {}

    def queue_invoice_available(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("invoice", kwargs))
        return {}

    def queue_payment_failed(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("payment_failed", kwargs))
        return {}


class FakeUsers:
    def __init__(self, users: dict[str, User]) -> None:
        self._users = users

    def get_user(self, user_id: str) -> User | None:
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
    proc = PolarWebhookProcessor(flow, FakeUsers({user_id: _user(user_id)}))  # type: ignore[arg-type]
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


@pytest.mark.parametrize("event_type", ["subscription.canceled", "subscription.revoked"])
def test_cancel_events_queue_subscription_cancelled_notice(event_type: str) -> None:
    proc, flow = _processor()
    outcome = proc.process(_subscription_event(event_type))
    assert outcome.action == "subscription_cancelled_notified"
    assert flow.calls[0][0] == "cancelled"
    assert flow.calls[0][1]["subscription"].subscription_id == "polar-sub-123"


def test_order_paid_queues_invoice_available_notice() -> None:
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
    proc, flow = _processor()
    event = {
        "type": "subscription.past_due",
        "data": {
            "id": "polar-sub-123",
            "amount": 1999,
            "currency": "chf",
            "metadata": {"user_id": "user-1"},
        },
    }
    outcome = proc.process(event)
    assert outcome.action == "payment_failed_notified"
    name, kwargs = flow.calls[0]
    assert name == "payment_failed"
    assert kwargs["invoice_id"] == "polar-sub-123"
    assert kwargs["subscription_id"] == "polar-sub-123"
    assert kwargs["amount_due_cents"] == 1999
    assert kwargs["currency"] == "chf"


def test_datetime_period_fields_are_normalised_to_iso_strings() -> None:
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
    proc, flow = _processor()
    outcome = proc.process({"type": "benefit.granted", "data": {"metadata": {"user_id": "user-1"}}})
    assert outcome.action == "ignored"
    assert flow.calls == []


def test_user_resolved_from_customer_external_id_fallback() -> None:
    proc, flow = _processor()
    event = {
        "type": "subscription.active",
        "data": {"id": "s1", "metadata": {}, "customer": {"external_id": "user-1"}},
    }
    outcome = proc.process(event)
    assert outcome.action == "subscription_active_notified"
    assert flow.calls[0][1]["user"].id == "user-1"


def test_event_without_user_reference_is_ignored() -> None:
    proc, flow = _processor()
    outcome = proc.process({"type": "subscription.active", "data": {"id": "s1", "metadata": {}}})
    assert outcome.action == "ignored_no_user_reference"
    assert flow.calls == []


def test_unknown_user_is_ignored() -> None:
    proc, flow = _processor()
    event = _subscription_event("subscription.active")
    event["data"]["metadata"]["user_id"] = "ghost"
    outcome = proc.process(event)
    assert outcome.action == "ignored_unknown_user"
    assert flow.calls == []


def test_verify_polar_event_returns_validated_event(monkeypatch: pytest.MonkeyPatch) -> None:
    from polar_sdk import webhooks as w

    sentinel = object()
    monkeypatch.setattr(w, "validate_event", lambda *_args, **_kwargs: sentinel)
    result = verify_polar_event(b"{}", {"webhook-signature": "v1,sig"}, "whsec_x")
    assert result is sentinel


def test_verify_polar_event_raises_on_invalid_signature(monkeypatch: pytest.MonkeyPatch) -> None:
    from polar_sdk import webhooks as w

    def _raise(*_args: Any, **_kwargs: Any) -> Any:
        raise w.WebhookVerificationError("bad signature")

    monkeypatch.setattr(w, "validate_event", _raise)
    with pytest.raises(PolarWebhookError, match="invalid polar webhook signature"):
        verify_polar_event(b"{}", {"webhook-signature": "v1,bad"}, "whsec_x")
