# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Capability Discovery Tests
"""Persistence, lifecycle and deterministic negotiation tests."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.contracts.capability import (
    CAPABILITY_EVENT_SCHEMA_V1,
    CapabilityDescriptor,
    CapabilityNegotiationRequest,
    DiscoveryEvent,
    DiscoveryEventType,
)
from fluctara.db.models import Base
from fluctara.devices.capability import (
    CapabilityConflictError,
    CapabilityDiscoveryService,
    CapabilityNotFoundError,
    CapabilityUnavailableError,
)

FIXTURE = Path("tests/fixtures/capability_descriptor_v1_examples.json")


@pytest.fixture(scope="module")
def examples() -> dict[str, Any]:
    """Load the shared v1 capability descriptor fixture examples."""
    return cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))


@pytest.fixture
def db_session() -> Iterator[Session]:
    """Provide an isolated in-memory SQLite ORM session for each test."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        yield session
    engine.dispose()


def _event(
    event_type: DiscoveryEventType,
    revision: int,
    **payload: object,
) -> DiscoveryEvent:
    """Construct a validated discovery event for ``device_alpha``."""
    return DiscoveryEvent.model_validate(
        {
            "schema": CAPABILITY_EVENT_SCHEMA_V1,
            "event_id": f"event.{event_type.value}.{revision}",
            "device_id": "device_alpha",
            "revision": revision,
            "observed_at_ns": 1_700_000_000_000_000_000 + revision,
            "event_type": event_type,
            **payload,
        }
    )


def test_descriptor_survives_new_service_and_is_owner_scoped(
    db_session: Session,
    examples: dict[str, Any],
) -> None:
    """A recorded descriptor persists across service instances and stays owner-scoped."""
    descriptor = CapabilityDescriptor.model_validate(examples["known"])
    CapabilityDiscoveryService(db_session).record_descriptor("alice", descriptor)
    assert (
        CapabilityDiscoveryService(db_session).get_descriptor("alice", "device_alpha") == descriptor
    )
    with pytest.raises(CapabilityNotFoundError):
        CapabilityDiscoveryService(db_session).get_descriptor("bob", "device_alpha")


def test_descriptor_idempotency_rejects_conflicting_content(
    db_session: Session,
    examples: dict[str, Any],
) -> None:
    """Re-recording an identical descriptor is idempotent; conflicting content fails closed."""
    service = CapabilityDiscoveryService(db_session)
    descriptor = CapabilityDescriptor.model_validate(examples["known"])
    assert service.record_descriptor("alice", descriptor) == descriptor
    assert service.record_descriptor("alice", descriptor) == descriptor
    changed = descriptor.model_copy(update={"observed_at_ns": descriptor.observed_at_ns + 1})
    with pytest.raises(CapabilityConflictError, match="already exists"):
        service.record_descriptor("alice", changed)


def test_initial_hot_plug_is_idempotent_and_conflicts_fail_closed(
    db_session: Session,
    examples: dict[str, Any],
) -> None:
    """Replaying an identical initial hot-plug succeeds; conflicting content refuses."""
    service = CapabilityDiscoveryService(db_session)
    descriptor = CapabilityDescriptor.model_validate(examples["known"])
    event = _event(
        DiscoveryEventType.HOT_PLUGGED,
        1,
        descriptor=descriptor,
    )
    assert service.apply_event("alice", event) == descriptor
    assert service.apply_event("alice", event) == descriptor
    conflicting = event.model_copy(update={"observed_at_ns": event.observed_at_ns + 1})
    with pytest.raises(CapabilityConflictError, match="different content"):
        service.apply_event("alice", conflicting)


def test_permission_firmware_disconnect_and_reconnect_lifecycle(
    db_session: Session,
    examples: dict[str, Any],
) -> None:
    """Device state advances through permission loss, firmware drift, disconnect and reconnect."""
    service = CapabilityDiscoveryService(db_session)
    original = CapabilityDescriptor.model_validate(examples["known"])
    service.record_descriptor("alice", original)
    denied = service.apply_event(
        "alice",
        _event(DiscoveryEventType.PERMISSION_LOST, 2, permission_id="eeg.read"),
    )
    assert denied.state.value == "permission_lost"
    assert denied.permissions[0].state.value == "denied"

    drifted = service.apply_event(
        "alice",
        _event(DiscoveryEventType.FIRMWARE_DRIFT, 3, firmware_version="2.0.0"),
    )
    assert drifted.state.value == "firmware_drift"
    assert drifted.identity.firmware_version == "2.0.0"

    disconnected = service.apply_event(
        "alice",
        _event(DiscoveryEventType.DISCONNECTED, 4, reason="radio link lost"),
    )
    assert disconnected.state.value == "disconnected"

    reconnected_descriptor = original.model_copy(
        update={"revision": 5, "observed_at_ns": original.observed_at_ns + 5}
    )
    reconnected = service.apply_event(
        "alice",
        _event(
            DiscoveryEventType.RECONNECTED,
            5,
            descriptor=reconnected_descriptor,
        ),
    )
    assert reconnected.state.value == "present"
    assert reconnected.revision == 5
    assert len(service.list_events("alice")) == 4


def test_complete_partial_and_atomic_negotiation(
    db_session: Session,
    examples: dict[str, Any],
) -> None:
    """Negotiation supports complete, partial and all-or-nothing atomic requests."""
    service = CapabilityDiscoveryService(db_session)
    service.record_descriptor(
        "alice",
        CapabilityDescriptor.model_validate(examples["known"]),
    )
    requests = examples["requests"]
    complete = service.negotiate(
        "alice",
        CapabilityNegotiationRequest.model_validate(requests["complete"]),
    )
    assert complete.complete is True
    assert complete.selections[0].channel_id == "eeg.raw"
    assert complete.selections[0].rate_hz == 256.0
    assert service.get_negotiation("alice", complete.negotiation_id) == complete

    partial_request = CapabilityNegotiationRequest.model_validate(requests["partial"])
    partial = service.negotiate("alice", partial_request)
    assert partial.complete is False
    assert len(partial.selections) == 1
    assert partial.rejections[0].reason_code == "unsupported_modality"

    atomic_request = partial_request.model_copy(
        update={"request_id": "request.atomic", "allow_partial": False}
    )
    atomic = service.negotiate("alice", atomic_request)
    assert not atomic.selections
    assert len(atomic.rejections) == 2


def test_unknown_device_requires_explicit_unqualified_use(
    db_session: Session,
    examples: dict[str, Any],
) -> None:
    """Unknown devices refuse negotiation and connection unless unqualified use is allowed."""
    service = CapabilityDiscoveryService(db_session)
    unknown = CapabilityDescriptor.model_validate(examples["unknown"])
    service.record_descriptor("alice", unknown)
    denied_request = CapabilityNegotiationRequest.model_validate(
        examples["requests"]["unknown_denied"]
    )
    denied = service.negotiate("alice", denied_request)
    assert denied.rejections[0].reason_code == "unqualified_not_allowed"
    with pytest.raises(CapabilityUnavailableError, match="explicit"):
        service.require_connectable(
            "alice",
            "device_unknown",
            "muse_2",
            allow_unqualified_device=False,
        )
    assert (
        service.require_connectable(
            "alice",
            "device_unknown",
            "muse_2",
            allow_unqualified_device=True,
        )
        == unknown
    )
