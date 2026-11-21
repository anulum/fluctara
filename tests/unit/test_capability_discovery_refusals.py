# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Discovery service refusals, stored-record custody and races
"""Every refusal of the capability discovery service, and how it fails closed.

Impossible transitions, tampered stored records, lost and concurrent writes, rate
selection and connectability each get a scenario. Guards that a validated contract
already makes unreachable are exercised directly, so a future change that lets one
through still meets a refusal.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.contracts.capability import (
    CAPABILITY_EVENT_SCHEMA_V1,
    CapabilityChannel,
    CapabilityDescriptor,
    CapabilityNegotiationRequest,
    CapabilityRequirement,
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

EXAMPLES: dict[str, Any] = json.loads(
    Path("tests/fixtures/capability_descriptor_v1_examples.json").read_text(encoding="utf-8")
)
OWNER = "owner-alpha"


@pytest.fixture
def service() -> Iterator[CapabilityDiscoveryService]:
    """A discovery service over a private in-memory database."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        yield CapabilityDiscoveryService(session)
    engine.dispose()


def _descriptor(revision: int = 1, **fields: Any) -> dict[str, Any]:
    """Return the known descriptor at ``revision`` with ``fields`` replaced."""
    payload: dict[str, Any] = copy.deepcopy(EXAMPLES["known"])
    payload["revision"] = revision
    payload.update(fields)
    return payload


def _event(event_type: DiscoveryEventType, revision: int, **payload: object) -> DiscoveryEvent:
    """Return a validated discovery event for the known device."""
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


def _recorded(service: CapabilityDiscoveryService) -> CapabilityDescriptor:
    """Record the known descriptor and return it."""
    return service.record_descriptor(OWNER, CapabilityDescriptor.model_validate(_descriptor()))


def _request(revision: int, **fields: Any) -> CapabilityNegotiationRequest:
    """Return the fixture's partial request against ``revision``."""
    payload = copy.deepcopy(EXAMPLES["requests"]["partial"])
    payload["descriptor_revision"] = revision
    payload.update(fields)
    return CapabilityNegotiationRequest.model_validate(payload)


def test_descriptors_are_listed_in_device_id_order(service: CapabilityDiscoveryService) -> None:
    """Every owned descriptor is listed, sorted by device id."""
    beta = _descriptor(descriptor_id="device_beta")
    beta["identity"] = {**beta["identity"], "runtime_device_id": "device_beta"}
    service.record_descriptor(OWNER, CapabilityDescriptor.model_validate(beta))
    _recorded(service)
    assert [item.descriptor_id for item in service.list_descriptors(OWNER)] == [
        "device_alpha",
        "device_beta",
    ]


def test_tampered_stored_records_fail_closed(service: CapabilityDiscoveryService) -> None:
    """A stored descriptor, event or event result that is not a mapping is refused, not trusted."""
    key = service._owner_key(OWNER, "device_alpha")
    service._store_if_absent("device", key, {"descriptor": "tampered"}, user_id=OWNER)
    with pytest.raises(CapabilityConflictError, match="stored capability descriptor is malformed"):
        service.get_descriptor(OWNER, "device_alpha")

    disconnected = _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged")
    event_key = service._owner_key(OWNER, disconnected.event_id)
    service._store_if_absent("event", event_key, {"event": None}, user_id=OWNER)
    with pytest.raises(CapabilityConflictError, match="stored discovery event is malformed"):
        service.apply_event(OWNER, disconnected)

    reconnected = _event(DiscoveryEventType.RECONNECTED, 3, descriptor=_descriptor(3))
    stored = {"event": reconnected.model_dump(mode="json", by_alias=True)}
    service._store_if_absent(
        "event", service._owner_key(OWNER, reconnected.event_id), stored, user_id=OWNER
    )
    with pytest.raises(CapabilityConflictError, match="stored discovery event result is malformed"):
        service.apply_event(OWNER, reconnected)


def test_first_discovery_and_unknown_devices(service: CapabilityDiscoveryService) -> None:
    """A first hot plug must be revision 1; other events need a recorded device."""
    with pytest.raises(
        CapabilityConflictError, match="initial hot_plugged event must carry revision 1"
    ):
        service.apply_event(
            OWNER, _event(DiscoveryEventType.HOT_PLUGGED, 2, descriptor=_descriptor(2))
        )
    with pytest.raises(CapabilityNotFoundError, match="capability device not found"):
        service.apply_event(OWNER, _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged"))


@pytest.mark.parametrize(
    ("event", "message"),
    [
        (
            _event(DiscoveryEventType.HOT_PLUGGED, 2, descriptor=_descriptor(2)),
            "hot_plugged requires disconnected state",
        ),
        (
            _event(DiscoveryEventType.RECONNECTED, 2, descriptor=_descriptor(2)),
            "reconnected requires a non-present state",
        ),
        (
            _event(DiscoveryEventType.FIRMWARE_DRIFT, 2, firmware_version="1.2.3"),
            "firmware_drift must change firmware_version",
        ),
        (
            _event(DiscoveryEventType.PERMISSION_LOST, 2, permission_id="camera.read"),
            "references an unknown permission",
        ),
    ],
)
def test_a_present_device_refuses_impossible_transitions(
    service: CapabilityDiscoveryService, event: DiscoveryEvent, message: str
) -> None:
    """A present device refuses re-plugs, reconnects, unchanged firmware and unknown permissions."""
    _recorded(service)
    with pytest.raises(CapabilityConflictError, match=message):
        service.apply_event(OWNER, event)


def test_a_reconnection_must_bring_a_usable_descriptor(service: CapabilityDiscoveryService) -> None:
    """After a disconnect, a reconnection whose descriptor is not present or degraded refuses."""
    _recorded(service)
    service.apply_event(OWNER, _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged"))
    drifted = _event(
        DiscoveryEventType.RECONNECTED, 3, descriptor=_descriptor(3, state="firmware_drift")
    )
    with pytest.raises(
        CapabilityConflictError, match="reconnected descriptor must be present or degraded"
    ):
        service.apply_event(OWNER, drifted)


def test_a_lost_event_record_is_replayed_from_the_device(
    service: CapabilityDiscoveryService,
) -> None:
    """With the event record lost after the device moved, the event replays and another refuses."""
    _recorded(service)
    disconnected = _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged")
    first = service.apply_event(OWNER, disconnected)
    event_key = service._owner_key(OWNER, disconnected.event_id)
    assert service._delete("event", event_key)
    assert service.apply_event(OWNER, disconnected) == first
    assert service._delete("event", event_key)
    changed = _event(DiscoveryEventType.DISCONNECTED, 2, reason="battery")
    with pytest.raises(CapabilityConflictError, match="event_id already names different content"):
        service.apply_event(OWNER, changed)


def test_concurrent_writes_are_detected(
    service: CapabilityDiscoveryService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A device discovered differently, a vanished device and racing event records are handled."""
    _recorded(service)
    load = service._load_owned
    blind = {"device"}

    def unseen(entity_type: str, entity_id: str, user_id: str) -> dict[str, Any] | None:
        return None if entity_type in blind else load(entity_type, entity_id, user_id)

    monkeypatch.setattr(service, "_load_owned", unseen)
    other = _descriptor(identity={**EXAMPLES["known"]["identity"], "model_name": "Other"})
    with pytest.raises(CapabilityConflictError, match="concurrently discovered differently"):
        service.apply_event(OWNER, _event(DiscoveryEventType.HOT_PLUGGED, 1, descriptor=other))
    monkeypatch.setattr(service, "_load_owned", load)

    monkeypatch.setattr(service, "_mutate", lambda *args, **kwargs: None)
    with pytest.raises(CapabilityNotFoundError, match="capability device not found"):
        service.apply_event(OWNER, _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged"))
    monkeypatch.undo()

    disconnected = _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged")
    result = service.apply_event(OWNER, disconnected)
    event_key = service._owner_key(OWNER, disconnected.event_id)
    service._mutate(
        "event",
        event_key,
        lambda record: {**record, "result_descriptor": _descriptor()},
        user_id=OWNER,
    )
    blind = {"event"}
    monkeypatch.setattr(service, "_load_owned", unseen)
    assert service.apply_event(OWNER, disconnected) == result


def test_negotiation_revision_replay_blocked_state_and_lookup(
    service: CapabilityDiscoveryService,
) -> None:
    """A stale revision refuses, a repeat returns the stored result, a blocked device rejects."""
    _recorded(service)
    with pytest.raises(CapabilityConflictError, match="descriptor revision is 1, not 2"):
        service.negotiate(OWNER, _request(2))
    first = service.negotiate(OWNER, _request(1))
    assert service.negotiate(OWNER, _request(1)) == first
    service.apply_event(OWNER, _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged"))
    blocked = service.negotiate(OWNER, _request(2))
    assert {item.reason_code for item in blocked.rejections} == {"device_state"}
    assert {item.detail for item in blocked.rejections} == {
        "device state disconnected blocks negotiation"
    }
    with pytest.raises(CapabilityNotFoundError, match="capability negotiation not found"):
        service.get_negotiation(OWNER, "neg_absent")


def _channel(**rate: Any) -> CapabilityChannel:
    """Return the known sensor channel with its rate replaced."""
    channel = copy.deepcopy(EXAMPLES["known"]["channels"][0])
    channel["rate"] = rate
    return CapabilityChannel.model_validate(channel)


def _requirement(minimum: float, maximum: float) -> CapabilityRequirement:
    """Return the fixture's sensor requirement over ``[minimum, maximum]`` Hz."""
    payload = copy.deepcopy(EXAMPLES["requests"]["partial"]["requirements"][0])
    payload.update(minimum_rate_hz=minimum, maximum_rate_hz=maximum)
    return CapabilityRequirement.model_validate(payload)


def test_rate_selection_prefers_the_preferred_then_the_highest_discrete_rate() -> None:
    """No overlap selects nothing; discrete rates win, then the preferred rate."""
    select = CapabilityDiscoveryService._select_rate
    discrete = _channel(
        minimum_hz=128.0, maximum_hz=256.0, preferred_hz=256.0, supported_hz=[128.0, 256.0]
    )
    assert select(discrete, _requirement(300.0, 400.0)) is None
    assert select(discrete, _requirement(100.0, 200.0)) == 128.0
    continuous = _channel(minimum_hz=128.0, maximum_hz=256.0, preferred_hz=250.0, supported_hz=[])
    assert select(continuous, _requirement(200.0, 300.0)) == 250.0


def test_a_rate_that_vanishes_between_filter_and_selection_refuses(
    service: CapabilityDiscoveryService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Selection never invents a rate the filter accepted but cannot reproduce."""
    _recorded(service)
    real = CapabilityDiscoveryService._select_rate
    calls: list[int] = []

    def flaky(channel: CapabilityChannel, requirement: CapabilityRequirement) -> float | None:
        calls.append(1)
        return real(channel, requirement) if len(calls) == 1 else None

    monkeypatch.setattr(CapabilityDiscoveryService, "_select_rate", staticmethod(flaky))
    with pytest.raises(CapabilityConflictError, match="negotiation filter and selection diverged"):
        service.negotiate(
            OWNER, _request(1, requirements=[EXAMPLES["requests"]["partial"]["requirements"][0]])
        )


def test_connectability_needs_a_live_matching_device_with_channels(
    service: CapabilityDiscoveryService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A disconnected device, another adapter type and an empty channel set cannot connect."""
    recorded = _recorded(service)
    with pytest.raises(
        CapabilityUnavailableError, match="does not match the requested catalogue type"
    ):
        service.require_connectable(
            OWNER, "device_alpha", "polar_h10", allow_unqualified_device=False
        )
    empty = recorded.model_copy(update={"channels": ()})
    monkeypatch.setattr(service, "get_descriptor", lambda owner, device: empty)
    with pytest.raises(
        CapabilityUnavailableError, match="discovered device has no usable channels"
    ):
        service.require_connectable(OWNER, "device_alpha", "muse_2", allow_unqualified_device=False)
    monkeypatch.undo()
    service.apply_event(OWNER, _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged"))
    with pytest.raises(
        CapabilityUnavailableError, match="device state disconnected cannot connect"
    ):
        service.require_connectable(OWNER, "device_alpha", "muse_2", allow_unqualified_device=False)


def test_guards_behind_validated_events_still_refuse(service: CapabilityDiscoveryService) -> None:
    """Events the contract refuses, and a future event type, still meet a service refusal."""
    current = _recorded(service)
    base: dict[str, Any] = {
        "event_id": "e",
        "device_id": "device_alpha",
        "revision": 2,
        "observed_at_ns": 1,
    }
    hot = DiscoveryEvent.model_construct(
        **base, event_type=DiscoveryEventType.HOT_PLUGGED, descriptor=None
    )
    with pytest.raises(CapabilityConflictError, match="hot_plugged requires a descriptor"):
        CapabilityDiscoveryService._validated_descriptor_event(hot)
    drift = DiscoveryEvent.model_construct(
        **base, event_type=DiscoveryEventType.FIRMWARE_DRIFT, firmware_version=None
    )
    with pytest.raises(CapabilityConflictError, match="firmware_drift requires firmware_version"):
        service._transition(current, drift)
    lost = DiscoveryEvent.model_construct(
        **base, event_type=DiscoveryEventType.PERMISSION_LOST, permission_id=None
    )
    with pytest.raises(CapabilityConflictError, match="permission_lost requires permission_id"):
        service._transition(current, lost)
    future = cast(DiscoveryEvent, SimpleNamespace(event_type=SimpleNamespace(value="future_event")))
    with pytest.raises(CapabilityConflictError, match="unsupported discovery event: future_event"):
        service._transition(current, future)


def test_revisions_advance_one_at_a_time_and_a_disconnected_device_can_be_replugged(
    service: CapabilityDiscoveryService,
) -> None:
    """A skipped revision refuses; after a disconnect a hot plug brings the device back."""
    _recorded(service)
    with pytest.raises(CapabilityConflictError, match="event revision must be 2"):
        service.apply_event(OWNER, _event(DiscoveryEventType.DISCONNECTED, 3, reason="unplugged"))
    service.apply_event(OWNER, _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged"))
    replugged = service.apply_event(
        OWNER, _event(DiscoveryEventType.HOT_PLUGGED, 3, descriptor=_descriptor(3))
    )
    assert (replugged.revision, replugged.state.value) == (3, "present")


def test_a_racing_event_record_with_other_content_is_refused(
    service: CapabilityDiscoveryService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An event record written meanwhile under the same id with other content refuses the event."""
    _recorded(service)
    disconnected = _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged")
    service.apply_event(OWNER, disconnected)
    other = _event(DiscoveryEventType.DISCONNECTED, 2, reason="battery").model_dump(
        mode="json", by_alias=True
    )
    event_key = service._owner_key(OWNER, disconnected.event_id)
    service._mutate("event", event_key, lambda record: {**record, "event": other}, user_id=OWNER)
    load = service._load_owned

    def unseen(entity_type: str, entity_id: str, user_id: str) -> dict[str, Any] | None:
        return None if entity_type == "event" else load(entity_type, entity_id, user_id)

    monkeypatch.setattr(service, "_load_owned", unseen)
    with pytest.raises(CapabilityConflictError, match="event_id already names different content"):
        service.apply_event(OWNER, disconnected)
