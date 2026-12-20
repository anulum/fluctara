# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session award route tests
"""``POST /api/v1/gamification/sessions/{history_id}/award`` over the real session chain.

A registered setup is compiled, its receipt created, the history record retained, and
playback checkpoints appended through the delivery API, exactly as the app does. The
delivery store and the rewards store share a controlled clock, so the server receive times
and therefore the awarded seconds are known. The compiled programme bounds playback to ten
seconds for short sessions or one minute for the first completed session.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import delivery as delivery_api
from fluctara.api.v1.delivery import reset_delivery_store
from fluctara.contracts.protocol_package import (
    LegacyProtocolPackageV0,
    ProtocolPackageV1,
    migrate_protocol_package_v0,
    rollback_protocol_package_v1,
)
from fluctara.db.engine import get_session
from fluctara.evidence.delivery import DeliveryReceiptStore
from fluctara.rewards import listening
from fluctara.rewards.listening import CLAIM_WINDOW
from fluctara.rewards.store import RewardsStore
from tests.integration.test_session_history_routes import (
    OWNER,
    _client,
    _compiled_event,
    _create_history,
    _seed_owner,
    history_runtime,
)
from tests.integration.test_session_history_routes import examples as history_examples

__all__ = ["history_examples", "history_runtime"]

AWARD = "/api/v1/gamification/sessions/{}/award"


@pytest.fixture
def examples(history_examples: dict[str, Any], request: pytest.FixtureRequest) -> dict[str, Any]:
    """Build the longer programme before registering its content identity."""
    if not hasattr(request, "param"):
        return history_examples
    duration_ns = int(request.param) * 1_000_000_000
    result = deepcopy(history_examples)
    original = ProtocolPackageV1.model_validate(result["package_v1"])
    body = rollback_protocol_package_v1(original).model_dump(mode="json", by_alias=True)
    template = body["ir_template"]
    template["timing"]["duration_ns"] = duration_ns
    for channel in template["channels"]:
        (segment,) = channel["segments"]
        segment["duration_ns"] = duration_ns
    extended = migrate_protocol_package_v0(LegacyProtocolPackageV0.model_validate(body))
    result["package_v1"] = extended.model_dump(mode="json", by_alias=True)
    return result


class _Clock:
    """Server clock shared by the delivery and rewards stores."""

    def __init__(self) -> None:
        """Start at the current second."""
        self.now = datetime.now(UTC).replace(microsecond=0)

    def __call__(self) -> datetime:
        """Return the current setting."""
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    """Give both stores the controlled clock."""
    controller = _Clock()
    monkeypatch.setattr(
        delivery_api,
        "DeliveryReceiptStore",
        lambda path: DeliveryReceiptStore(path, clock=controller),
    )
    monkeypatch.setattr(RewardsStore, "_now", staticmethod(controller))
    reset_delivery_store()
    return controller


def _playback(client: TestClient, history: dict[str, Any], checkpoint: str, tag: str) -> None:
    """Append an executor ``checkpoint`` for every channel of the history's receipt."""
    receipt = client.get(f"/api/v1/delivery/receipts/{history['receipt_id']}").json()
    for channel_id in receipt["expected_channel_ids"]:
        event = _compiled_event(channel_id, tag, datetime.now(UTC))
        event.update(
            event_id=f"{checkpoint}-{tag}-{channel_id}",
            idempotency_key=f"{checkpoint}-{tag}-{channel_id}",
            checkpoint=checkpoint,
            availability="observed",
            observation_layer="executor",
            reason_code="user_local_stop" if checkpoint == "stopped" else None,
        )
        response = client.post(
            f"/api/v1/delivery/receipts/{history['receipt_id']}/events", json=event
        )
        assert response.status_code == 200, response.text


Runtime = tuple[Any, Path, Path, datetime]


@pytest.fixture
def session(
    history_runtime: Runtime, examples: dict[str, Any], clock: _Clock
) -> tuple[Any, Path, TestClient, dict[str, Any]]:
    """Return the app, delivery database, owner client and a history played for 4 seconds."""
    app, _, delivery_db, compile_at = history_runtime
    owner = _client(app)
    _seed_owner(owner, examples, compile_at)
    history = _create_history(owner, compile_at, "award")
    clock.now += timedelta(minutes=1)
    # Keep daily XP arithmetic inside one UTC day even when the test starts near midnight.
    if (clock.now + timedelta(seconds=61)).date() != clock.now.date():
        clock.now += timedelta(minutes=2)
    _playback(owner, history, "delivered", "one")
    clock.now += timedelta(seconds=4)
    _playback(owner, history, "stopped", "one")
    return app, delivery_db, owner, history


@pytest.mark.parametrize("examples", [60], indirect=True)
def test_played_session_is_awarded_once(
    session: tuple[Any, Path, TestClient, dict[str, Any]], clock: _Clock
) -> None:
    """Only completing the full minute earns First Step, even on repeat submission."""
    _, _, owner, history = session
    url = AWARD.format(history["history_id"])
    initial = owner.post(url)
    assert initial.status_code == 200, initial.text
    assert initial.json()["new_seconds"] == 4.0
    assert initial.json()["session_counted"] is False
    assert initial.json()["xp"] == 0
    clock.now += timedelta(seconds=1)
    _playback(owner, history, "delivered", "finish")
    clock.now += timedelta(seconds=56)
    _playback(owner, history, "stopped", "finish")
    first = owner.post(url)
    assert first.status_code == 200, first.text
    body = first.json()
    assert (body["new_seconds"], body["xp"], body["coins"]) == (56.0, 60, 10)
    assert (body["session_counted"], body["achievements_earned"]) == (True, ["first_session"])
    assert body["progress"]["sessions_completed"] == 1
    again = owner.post(url).json()
    assert (again["new_seconds"], again["xp"], again["achievements_earned"]) == (0.0, 0, [])
    assert owner.get("/api/v1/gamification/progress").json()["xp"] == 60


def test_resumed_playback_adds_only_new_time(
    session: tuple[Any, Path, TestClient, dict[str, Any]], clock: _Clock
) -> None:
    """Playing again earns only the new seconds, up to the compiled 10-second duration."""
    _, _, owner, history = session
    owner.post(AWARD.format(history["history_id"]))
    added = []
    for tag in ("two", "three"):
        clock.now += timedelta(minutes=1)
        _playback(owner, history, "delivered", tag)
        clock.now += timedelta(seconds=30)
        _playback(owner, history, "stopped", tag)
        added.append(owner.post(AWARD.format(history["history_id"])).json()["new_seconds"])
    assert added == [6.0, 0.0]
    assert owner.get("/api/v1/gamification/progress").json()["sessions_completed"] == 0


def test_other_accounts_and_unknown_sessions_are_not_found(
    session: tuple[Any, Path, TestClient, dict[str, Any]],
) -> None:
    """Another account cannot award itself for the owner's session."""
    app, _, _, history = session
    stranger = _client(app, "award-stranger")
    assert stranger.post(AWARD.format(history["history_id"])).status_code == 404
    assert stranger.post(AWARD.format("history-absent")).status_code == 404
    assert stranger.get("/api/v1/gamification/progress").json()["xp"] == 0


def _sql(path: Path, statement: str, receipt_id: str) -> None:
    """Run one tampering statement against the delivery database."""
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(statement, (receipt_id,))


@pytest.mark.parametrize(
    "tamper",
    [
        "UPDATE delivery_events SET received_at='2000-01-01T00:00:00+00:00' WHERE receipt_id=?",
        "DELETE FROM delivery_events WHERE receipt_id=?",
    ],
)
def test_receipt_must_verify(
    session: tuple[Any, Path, TestClient, dict[str, Any]],
    tamper: str,
) -> None:
    """A receipt whose stored times or events were changed earns nothing."""
    _, delivery_db, owner, history = session
    _sql(delivery_db, tamper, history["receipt_id"])
    response = owner.post(AWARD.format(history["history_id"]))
    assert (response.status_code, response.json()["detail"]) == (
        409,
        "Delivery receipt integrity failed",
    )
    assert owner.get("/api/v1/gamification/progress").json()["xp"] == 0


def test_missing_receipt_is_not_found(
    session: tuple[Any, Path, TestClient, dict[str, Any]],
) -> None:
    """A history record whose receipt is gone from the delivery authority earns nothing."""
    _, delivery_db, owner, history = session
    with closing(sqlite3.connect(delivery_db)) as conn, conn:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("DELETE FROM delivery_events WHERE receipt_id=?", (history["receipt_id"],))
        conn.execute("DELETE FROM delivery_receipts WHERE receipt_id=?", (history["receipt_id"],))
    response = owner.post(AWARD.format(history["history_id"]))
    assert (response.status_code, response.json()["detail"]) == (404, "Delivery receipt not found")


def test_expired_receipt_is_a_conflict(
    session: tuple[Any, Path, TestClient, dict[str, Any]], clock: _Clock
) -> None:
    """A receipt older than the claim window cannot earn XP."""
    _, _, owner, history = session
    clock.now += CLAIM_WINDOW
    response = owner.post(AWARD.format(history["history_id"]))
    assert (response.status_code, response.json()["detail"]) == (
        409,
        "Sessions can be awarded within 48 hours of starting them",
    )
    assert owner.get("/api/v1/gamification/progress").json()["xp"] == 0


def test_interval_overflow_is_a_conflict(
    session: tuple[Any, Path, TestClient, dict[str, Any]], clock: _Clock
) -> None:
    """Real disjoint playback intervals fill the account without earning a minute."""
    _, _, owner, history = session
    start = clock.now - timedelta(hours=2)
    intervals = [
        listening.Interval(
            start + timedelta(seconds=i), start + timedelta(seconds=i, milliseconds=10)
        )
        for i in range(listening.MAX_COVERED_INTERVALS)
    ]
    with get_session() as db:
        prior = RewardsStore(db=db).award_listening(
            OWNER, receipt_id="prior-playback", receipt_created_at=start, intervals=intervals
        )
        assert prior["new_seconds"] == pytest.approx(len(intervals) * 0.01)
        assert prior["xp"] == 0
    response = owner.post(AWARD.format(history["history_id"]))
    assert (response.status_code, response.json()["detail"]) == (
        409,
        "Too many separate session intervals to award",
    )
    assert owner.get("/api/v1/gamification/progress").json()["xp"] == 0
