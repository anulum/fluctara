# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Capability Route Tests
"""Authenticated persistence and BOLA tests for capability routes."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

FIXTURE = Path("tests/fixtures/capability_descriptor_v1_examples.json")
API = "/api/v1/capabilities"

_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_Session = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)


def _override_db() -> Iterator[Any]:
    with _Session() as db:
        yield db


_app = create_app()
_app.dependency_overrides[get_db] = _override_db


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


@pytest.fixture(scope="module")
def examples() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))


def _as(user_id: str) -> TestClient:
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def test_descriptor_event_and_negotiation_round_trip(examples: dict[str, Any]) -> None:
    alice = _as("alice-capability")
    created = alice.post(f"{API}/devices", json=examples["known"])
    assert created.status_code == 200
    assert alice.get(f"{API}/devices/device_alpha").status_code == 200
    assert len(alice.get(f"{API}/devices").json()) == 1

    negotiated = alice.post(f"{API}/negotiate", json=examples["requests"]["complete"])
    assert negotiated.status_code == 200
    result = negotiated.json()
    assert result["complete"] is True
    assert alice.get(f"{API}/negotiations/{result['negotiation_id']}").json() == result

    event = {
        "schema": "fluctara.capability-event.v1",
        "event_id": "event.permission.2",
        "device_id": "device_alpha",
        "revision": 2,
        "observed_at_ns": 1700000000000000002,
        "event_type": "permission_lost",
        "permission_id": "eeg.read",
    }
    transitioned = alice.post(f"{API}/devices/device_alpha/events", json=event)
    assert transitioned.status_code == 200
    assert transitioned.json()["state"] == "permission_lost"
    stored_event = alice.get(f"{API}/events").json()[0]
    assert {key: stored_event[key] for key in event} == event


def test_foreign_owner_and_missing_are_indistinguishable(
    examples: dict[str, Any],
) -> None:
    assert _as("alice-capability").post(f"{API}/devices", json=examples["known"]).status_code == 200
    bob = _as("bob-capability")
    for path in ("device_alpha", "no-such-device"):
        missing = bob.get(f"{API}/devices/{path}")
        assert (missing.status_code, missing.json()) == (
            404,
            {"detail": "capability device not found"},
        )
    assert bob.get(f"{API}/devices").json() == []


def test_conflict_and_path_mismatch_return_409(examples: dict[str, Any]) -> None:
    alice = _as("alice-capability")
    assert alice.post(f"{API}/devices", json=examples["known"]).status_code == 200
    changed = dict(examples["known"])
    changed["observed_at_ns"] += 1
    duplicate = alice.post(f"{API}/devices", json=changed)
    assert (duplicate.status_code, duplicate.json()) == (
        409,
        {"detail": "device already exists; apply a monotonic discovery event for changes"},
    )

    event = {
        "schema": "fluctara.capability-event.v1",
        "event_id": "event.disconnect.2",
        "device_id": "device_alpha",
        "revision": 2,
        "observed_at_ns": 1700000000000000002,
        "event_type": "disconnected",
        "reason": "test",
    }
    mismatch = alice.post(f"{API}/devices/other/events", json=event)
    assert (mismatch.status_code, mismatch.json()) == (
        409,
        {"detail": "path and event device ids must match"},
    )


def test_missing_and_conflicting_events_and_negotiations_return_404_or_409(
    examples: dict[str, Any],
) -> None:
    """Absent/foreign devices, stale revisions and missing negotiations return 404 or 409."""
    alice = _as("alice-capability")
    bob = _as("bob-capability")
    assert alice.post(f"{API}/devices", json=examples["known"]).status_code == 200
    negotiated = alice.post(f"{API}/negotiate", json=examples["requests"]["complete"])
    assert negotiated.status_code == 200
    negotiation_id = negotiated.json()["negotiation_id"]

    event = {
        "schema": "fluctara.capability-event.v1",
        "event_id": "event.permission.2",
        "device_id": "device_alpha",
        "revision": 2,
        "observed_at_ns": 1700000000000000002,
        "event_type": "permission_lost",
        "permission_id": "eeg.read",
    }
    assert bob.post(f"{API}/devices/device_alpha/events", json=event).status_code == 404
    stale_event = {**event, "event_id": "event.stale.9", "revision": 9}
    assert alice.post(f"{API}/devices/device_alpha/events", json=stale_event).status_code == 409

    assert bob.post(f"{API}/negotiate", json=examples["requests"]["complete"]).status_code == 404
    stale_neg = {
        **examples["requests"]["complete"],
        "request_id": "request.stale.9",
        "descriptor_revision": 9,
    }
    assert alice.post(f"{API}/negotiate", json=stale_neg).status_code == 409

    for missing_id in (negotiation_id, "negotiation.missing"):
        resp = bob.get(f"{API}/negotiations/{missing_id}")
        assert resp.status_code == 404
