# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Stripe subscription state ordering tests
"""Pure rules that turn Stripe subscription events into ordered local state."""

from __future__ import annotations

from typing import Any

import pytest

from fluctara.billing.stripe_lifecycle import (
    StripeSubscriptionState,
    iso_timestamp,
    state_from_event,
    stripe_id,
)
from tests.unit.stripe_event_support import NEXT_PERIOD_END, PERIOD_END, subscription_object


def _state(
    event_type: str = "customer.subscription.updated",
    *,
    created: int = 100,
    data: dict[str, Any] | None = None,
) -> StripeSubscriptionState:
    """Read one event into a state, failing the test when it is not a subscription event."""
    state = state_from_event(
        event_type,
        data if data is not None else subscription_object(),
        event_id=f"evt_{created}",
        event_created=created,
    )
    assert state is not None
    return state


def test_active_subscription_grants_access_until_the_item_period_end() -> None:
    """An active subscription grants access until its item period end and announces nothing."""
    state = _state("customer.subscription.created")
    assert state.stripe_subscription_id == "sub_ordered"
    assert state.user_id == "stripe-user"
    assert (state.local_status, state.ended) == ("active", False)
    assert state.current_period_end == iso_timestamp(PERIOD_END)
    assert state.access_until == state.current_period_end
    assert state.transition_from(None) is None


def test_the_latest_of_several_item_periods_is_the_period_end() -> None:
    """The latest valid item period wins; malformed items are skipped."""
    data = subscription_object()
    data["items"]["data"].append({"id": "si_second", "current_period_end": NEXT_PERIOD_END})
    data["items"]["data"].append({"id": "si_broken", "current_period_end": True})
    data["items"]["data"].append("not-an-item")
    assert _state(data=data).current_period_end == iso_timestamp(NEXT_PERIOD_END)


def test_an_account_still_sending_the_top_level_period_is_read() -> None:
    """The pre-2025 top-level period field is still read when items carry none."""
    data = subscription_object()
    del data["items"]
    data["current_period_end"] = NEXT_PERIOD_END
    assert _state(data=data).current_period_end == iso_timestamp(NEXT_PERIOD_END)


def test_a_subscription_without_any_period_has_no_period_end() -> None:
    """Missing periods, metadata and status read as empty, and the state grants nothing."""
    data = subscription_object()
    data["items"] = {"data": []}
    data["metadata"] = "unexpected"
    data["status"] = 7
    state = _state(data=data)
    assert (state.current_period_end, state.user_id, state.status) == ("", "", "")
    assert state.local_status == "inactive"


def test_a_scheduled_cancellation_keeps_access_and_is_announced_once() -> None:
    """Cancel at period end keeps access to the period end and is a single transition."""
    active = _state(created=100)
    scheduled = _state(
        created=200, data=subscription_object(cancel_at_period_end=True, canceled_at=150)
    )
    assert scheduled.local_status == "canceled"
    assert scheduled.access_until == iso_timestamp(PERIOD_END)
    assert scheduled.canceled_at == iso_timestamp(150)
    assert scheduled.transition_from(active) == "scheduled"
    assert scheduled.transition_from(scheduled) is None


def test_withdrawing_a_scheduled_cancellation_is_a_resumption() -> None:
    """Clearing ``cancel_at_period_end`` after scheduling is reported as resumed."""
    scheduled = _state(created=200, data=subscription_object(cancel_at_period_end=True))
    assert _state(created=300).transition_from(scheduled) == "resumed"


@pytest.mark.parametrize(
    ("event_type", "status"),
    [
        ("customer.subscription.deleted", "canceled"),
        ("customer.subscription.updated", "canceled"),
        ("customer.subscription.updated", "incomplete_expired"),
        ("customer.subscription.updated", "unpaid"),
    ],
)
def test_an_ended_subscription_ends_access_at_its_end_time(event_type: str, status: str) -> None:
    """Deletion and terminal statuses end access at ``ended_at``, announced once."""
    ended = _state(event_type, created=400, data=subscription_object(status=status, ended_at=390))
    assert (ended.ended, ended.local_status) == (True, "ended")
    assert ended.access_until == iso_timestamp(390)
    assert ended.transition_from(_state(created=100)) == "ended"
    assert ended.transition_from(ended) is None


def test_an_end_without_ended_at_uses_the_event_time() -> None:
    """An end without ``ended_at`` is dated by the event's creation time."""
    ended = _state(
        "customer.subscription.deleted", created=500, data=subscription_object(status="canceled")
    )
    assert ended.ended_at == iso_timestamp(500)


def test_past_due_and_trialing_keep_access_while_incomplete_and_paused_do_not() -> None:
    """Only active, trialing and past-due subscriptions keep paid access."""
    assert _state(data=subscription_object(status="past_due")).local_status == "active"
    assert _state(data=subscription_object(status="trialing")).local_status == "active"
    assert _state(data=subscription_object(status="incomplete")).local_status == "inactive"
    assert _state(data=subscription_object(status="paused")).local_status == "inactive"


def test_older_observations_never_replace_newer_ones() -> None:
    """An event older than the applied state is refused; equal or newer ones apply."""
    applied = _state(created=200)
    assert _state(created=100).supersedes(applied) is False
    assert _state(created=200).supersedes(applied) is True
    assert _state(created=300).supersedes(None) is True


def test_nothing_revives_an_ended_subscription() -> None:
    """After an end, only another end observation may replace the state."""
    ended = _state(
        "customer.subscription.deleted", created=200, data=subscription_object(status="canceled")
    )
    assert _state(created=200).supersedes(ended) is False
    assert _state(created=900).supersedes(ended) is False
    assert (
        _state(
            "customer.subscription.deleted",
            created=900,
            data=subscription_object(status="canceled"),
        ).supersedes(ended)
        is True
    )


@pytest.mark.parametrize(
    ("event_type", "data"),
    [
        ("customer.subscription.updated", {"id": "cus_not_a_subscription"}),
        ("customer.subscription.updated", {}),
        ("invoice.paid", subscription_object()),
    ],
)
def test_events_without_a_subscription_yield_no_state(
    event_type: str, data: dict[str, Any]
) -> None:
    """Non-subscription events and ids that are not ``sub_`` ids yield no state."""
    assert state_from_event(event_type, data, event_id="evt_x", event_created=1) is None


def test_expandable_ids_are_read_from_strings_and_objects() -> None:
    """Expandable fields yield their id whether sent as a string or an object."""
    assert stripe_id("sub_1") == "sub_1"
    assert stripe_id({"id": "sub_2", "object": "subscription"}) == "sub_2"
    assert stripe_id({"id": 3}) == ""
    assert stripe_id(None) == ""


@pytest.mark.parametrize("value", [None, 0, -5, True, "1790592000", 1.5])
def test_only_positive_integer_timestamps_render(value: object) -> None:
    """Only positive integer Unix times render; everything else is empty."""
    assert iso_timestamp(value) == ""
