# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Discovery service refusals, stored-record custody and races
"""Every refusal of the capability discovery service, and how it fails closed.

Impossible transitions, tampered stored records, lost and concurrent writes, rate
selection and connectability each get a scenario. Like a request, every call uses a
fresh service on its own session. Tampering and loss are made in the stored rows;
a race is reproduced by letting the production service on a second connection
commit just before the service under test reads the same row again.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import sessionmaker

from fluctara.contracts.capability import (
    CAPABILITY_EVENT_SCHEMA_V1,
    CapabilityDescriptor,
    CapabilityNegotiationRequest,
    DiscoveryEvent,
    DiscoveryEventType,
)
from fluctara.db.engine import sqlite_url_for_path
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


Services = Callable[[], CapabilityDiscoveryService]


@pytest.fixture
def database(tmp_path: Path) -> Iterator[Engine]:
    """A file database that separate sessions, like separate requests, share."""
    engine = create_engine(
        sqlite_url_for_path(tmp_path / "capability.db"), connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


class _Request:
    """Hands out a discovery service on a fresh session per call, as each request has."""

    def __init__(self, engine: Engine) -> None:
        """Initialise the request-scoped session factory."""
        self._factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        self._sessions: list[Any] = []

    def __call__(self) -> CapabilityDiscoveryService:
        """Return a fresh discovery service backed by a new session."""
        session = self._factory()
        self._sessions.append(session)
        return CapabilityDiscoveryService(session)

    def close(self) -> None:
        """Close every session handed out."""
        for session in self._sessions:
            session.close()


@pytest.fixture
def service(database: Engine) -> Iterator[Services]:
    """A factory for request-scoped discovery services over the shared database."""
    requests = _Request(database)
    yield requests
    requests.close()


def _rows(engine: Engine, statement: str, **values: object) -> int:
    """Run one statement against the stored discovery rows and return the rows it touched."""
    with engine.begin() as connection:
        return int(connection.execute(text(statement), values).rowcount)


def _committed_elsewhere(engine: Engine, kind: str, record_id: str, data: dict[str, Any]) -> None:
    """Commit one discovery row the way another worker process writes it."""
    _rows(
        engine,
        "INSERT INTO generic_store (engine, entity_type, entity_id, user_id, data_json, "
        "created_at, updated_at) VALUES ('device_capability', :kind, :key, :owner, :data, "
        "'2026-11-21 08:00:00', '2026-11-21 08:00:00')",
        kind=kind,
        key=f"{OWNER}:{record_id}",
        owner=OWNER,
        data=json.dumps(data),
    )


@contextmanager
def _before_read(
    engine: Engine, key: str, nth: int, competitor: Callable[[], None]
) -> Iterator[None]:
    """Run ``competitor`` once, just before the ``nth`` read of stored row ``key``."""
    reads = [0]

    def listener(
        connection: Any, cursor: Any, statement: str, parameters: Any, context: Any, many: bool
    ) -> None:
        del connection, cursor, context, many
        if not statement.lstrip().upper().startswith("SELECT") or "generic_store" not in statement:
            return
        values = parameters.values() if isinstance(parameters, dict) else parameters
        if key not in tuple(values):
            return
        reads[0] += 1
        if reads[0] == nth:
            competitor()

    event.listen(engine, "before_cursor_execute", listener)
    try:
        yield
    finally:
        event.remove(engine, "before_cursor_execute", listener)


def _descriptor(revision: int = 1, **fields: Any) -> dict[str, Any]:
    """Return the known descriptor at ``revision`` with ``fields`` replaced."""
    payload: dict[str, Any] = copy.deepcopy(EXAMPLES["known"])
    payload["revision"] = revision
    payload.update(fields)
    return payload


def _device(device_id: str, **fields: Any) -> CapabilityDescriptor:
    """Return the known descriptor renamed to ``device_id`` with ``fields`` replaced."""
    payload = _descriptor(descriptor_id=device_id, **fields)
    payload["identity"] = {**payload["identity"], "runtime_device_id": device_id}
    return CapabilityDescriptor.model_validate(payload)


def _event(
    event_type: DiscoveryEventType,
    revision: int,
    device_id: str = "device_alpha",
    **payload: object,
) -> DiscoveryEvent:
    """Return a validated discovery event for ``device_id``."""
    return DiscoveryEvent.model_validate(
        {
            "schema": CAPABILITY_EVENT_SCHEMA_V1,
            "event_id": f"event.{event_type.value}.{revision}",
            "device_id": device_id,
            "revision": revision,
            "observed_at_ns": 1_700_000_000_000_000_000 + revision,
            "event_type": event_type,
            **payload,
        }
    )


def _recorded(service: Services) -> CapabilityDescriptor:
    """Record the known descriptor and return it."""
    return service().record_descriptor(OWNER, CapabilityDescriptor.model_validate(_descriptor()))


def _request(revision: int, **fields: Any) -> CapabilityNegotiationRequest:
    """Return the fixture's partial request against ``revision``."""
    payload = copy.deepcopy(EXAMPLES["requests"]["partial"])
    payload["descriptor_revision"] = revision
    payload.update(fields)
    return CapabilityNegotiationRequest.model_validate(payload)


def _stored(kind: str, record_id: str) -> dict[str, str]:
    """Return the bind values naming one stored discovery row of the owner."""
    return {"kind": kind, "key": f"{OWNER}:{record_id}"}


STORED_ROW = "engine = 'device_capability' AND entity_type = :kind AND entity_id = :key"


def test_descriptors_are_listed_in_device_id_order(service: Services) -> None:
    """Every owned descriptor is listed, sorted by device id."""
    service().record_descriptor(OWNER, _device("device_beta"))
    _recorded(service)
    assert [item.descriptor_id for item in service().list_descriptors(OWNER)] == [
        "device_alpha",
        "device_beta",
    ]


def test_tampered_stored_records_fail_closed(database: Engine, service: Services) -> None:
    """A stored descriptor, event or event result that is not a mapping is refused, not trusted."""
    _recorded(service)
    tampered = _rows(
        database,
        f"UPDATE generic_store SET data_json = :data WHERE {STORED_ROW}",
        data=json.dumps({"descriptor": "tampered", "last_event": None}),
        **_stored("device", "device_alpha"),
    )
    assert tampered == 1
    with pytest.raises(CapabilityConflictError, match="stored capability descriptor is malformed"):
        service().get_descriptor(OWNER, "device_alpha")

    _rows(database, "DELETE FROM generic_store WHERE engine = 'device_capability'")
    _recorded(service)
    disconnected = _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged")
    service().apply_event(OWNER, disconnected)
    event_row = _stored("event", disconnected.event_id)
    _rows(
        database,
        f"UPDATE generic_store SET data_json = :data WHERE {STORED_ROW}",
        data=json.dumps({"event": None, "result_descriptor": None}),
        **event_row,
    )
    with pytest.raises(CapabilityConflictError, match="stored discovery event is malformed"):
        service().apply_event(OWNER, disconnected)
    _rows(
        database,
        f"UPDATE generic_store SET data_json = :data WHERE {STORED_ROW}",
        data=json.dumps(
            {"event": disconnected.model_dump(mode="json", by_alias=True), "result_descriptor": 7}
        ),
        **event_row,
    )
    with pytest.raises(CapabilityConflictError, match="stored discovery event result is malformed"):
        service().apply_event(OWNER, disconnected)


def test_first_discovery_and_unknown_devices(service: Services) -> None:
    """A first hot plug must be revision 1; other events need a recorded device."""
    with pytest.raises(
        CapabilityConflictError, match="initial hot_plugged event must carry revision 1"
    ):
        service().apply_event(
            OWNER, _event(DiscoveryEventType.HOT_PLUGGED, 2, descriptor=_descriptor(2))
        )
    with pytest.raises(CapabilityNotFoundError, match="capability device not found"):
        service().apply_event(OWNER, _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged"))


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
        (
            _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged").model_copy(
                update={"event_type": DiscoveryEventType.FIRMWARE_DRIFT}
            ),
            "firmware_drift requires firmware_version",
        ),
        (
            _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged").model_copy(
                update={"event_type": DiscoveryEventType.PERMISSION_LOST}
            ),
            "permission_lost requires permission_id",
        ),
        (
            _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged").model_copy(
                update={"event_type": SimpleNamespace(value="unknown_transition")}
            ),
            "unsupported discovery event: unknown_transition",
        ),
    ],
)
def test_a_present_device_refuses_impossible_transitions(
    service: Services, event: DiscoveryEvent, message: str
) -> None:
    """A present device refuses invalid transitions, missing payloads and unknown event types."""
    _recorded(service)
    with pytest.raises(CapabilityConflictError, match=message):
        service().apply_event(OWNER, event)


def test_a_reconnection_must_bring_a_usable_descriptor(service: Services) -> None:
    """After a disconnect, reconnections missing or carrying unusable descriptors refuse."""
    _recorded(service)
    disconnected = _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged")
    service().apply_event(OWNER, disconnected)
    missing_descriptor = disconnected.model_copy(
        update={
            "event_id": "event.reconnected.missing.3",
            "revision": 3,
            "event_type": DiscoveryEventType.RECONNECTED,
        }
    )
    with pytest.raises(CapabilityConflictError, match="reconnected requires a descriptor"):
        service().apply_event(OWNER, missing_descriptor)
    drifted = _event(
        DiscoveryEventType.RECONNECTED, 3, descriptor=_descriptor(3, state="firmware_drift")
    )
    with pytest.raises(
        CapabilityConflictError, match="reconnected descriptor must be present or degraded"
    ):
        service().apply_event(OWNER, drifted)


def test_a_lost_event_record_is_replayed_from_the_device(
    database: Engine, service: Services
) -> None:
    """With the event record lost after the device moved, the event replays and another refuses."""
    _recorded(service)
    disconnected = _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged")
    first = service().apply_event(OWNER, disconnected)
    lose = f"DELETE FROM generic_store WHERE {STORED_ROW}"
    assert _rows(database, lose, **_stored("event", disconnected.event_id)) == 1
    assert service().apply_event(OWNER, disconnected) == first
    assert _rows(database, lose, **_stored("event", disconnected.event_id)) == 1
    changed = _event(DiscoveryEventType.DISCONNECTED, 2, reason="battery")
    with pytest.raises(CapabilityConflictError, match="event_id already names different content"):
        service().apply_event(OWNER, changed)


def test_a_device_discovered_differently_meanwhile_is_refused(
    database: Engine, service: Services
) -> None:
    """A first discovery that another request settled differently meanwhile refuses."""
    other = _device(
        "device_alpha", identity={**EXAMPLES["known"]["identity"], "model_name": "Other"}
    )
    key = f"{OWNER}:device_alpha"
    record = {"descriptor": other.model_dump(mode="json", by_alias=True), "last_event": None}

    def other_worker() -> None:
        _committed_elsewhere(database, "device", "device_alpha", record)

    plugged = _event(DiscoveryEventType.HOT_PLUGGED, 1, descriptor=_descriptor())
    refused = pytest.raises(CapabilityConflictError, match="concurrently discovered differently")
    with _before_read(database, key, 2, other_worker), refused:
        service().apply_event(OWNER, plugged)
    assert service().get_descriptor(OWNER, "device_alpha").identity.model_name == "Other"


def test_a_device_erased_meanwhile_is_not_found(database: Engine, service: Services) -> None:
    """A transition whose device another request erased meanwhile finds no device."""
    _recorded(service)
    key = f"{OWNER}:device_alpha"

    def erase() -> None:
        _rows(
            database,
            f"DELETE FROM generic_store WHERE {STORED_ROW}",
            **_stored("device", "device_alpha"),
        )

    unplugged = _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged")
    refused = pytest.raises(CapabilityNotFoundError, match="capability device not found")
    with _before_read(database, key, 2, erase), refused:
        service().apply_event(OWNER, unplugged)


def test_an_event_id_taken_meanwhile_by_another_device_is_refused(
    database: Engine, service: Services
) -> None:
    """A conflicting concurrent event record refuses; an identical concurrent event succeeds."""
    _recorded(service)
    disconnected = _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged")
    other_device = _event(
        DiscoveryEventType.DISCONNECTED, 2, device_id="device_beta", reason="unplugged"
    )
    key = f"{OWNER}:{disconnected.event_id}"
    record = {
        "event": other_device.model_dump(mode="json", by_alias=True),
        "result_descriptor": _device("device_beta").model_dump(mode="json", by_alias=True),
    }

    def other_worker() -> None:
        _committed_elsewhere(database, "event", disconnected.event_id, record)

    refused = pytest.raises(
        CapabilityConflictError, match="event_id already names different content"
    )
    with _before_read(database, key, 2, other_worker), refused:
        service().apply_event(OWNER, disconnected)

    _rows(database, "DELETE FROM generic_store WHERE engine = 'device_capability'")
    _recorded(service)
    same_disconnected = _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged")
    same_key = f"{OWNER}:{same_disconnected.event_id}"
    same_record = {
        "event": same_disconnected.model_dump(mode="json", by_alias=True),
        "result_descriptor": _descriptor(1),
    }

    def same_worker() -> None:
        _committed_elsewhere(database, "event", same_disconnected.event_id, same_record)

    with _before_read(database, same_key, 2, same_worker):
        applied = service().apply_event(OWNER, same_disconnected)
    assert (applied.revision, applied.state.value) == (2, "disconnected")


def test_negotiation_revision_replay_blocked_state_and_lookup(service: Services) -> None:
    """A stale revision refuses, a repeat returns the stored result, a blocked device rejects."""
    _recorded(service)
    with pytest.raises(CapabilityConflictError, match="descriptor revision is 1, not 2"):
        service().negotiate(OWNER, _request(2))
    first = service().negotiate(OWNER, _request(1))
    assert service().negotiate(OWNER, _request(1)) == first
    service().apply_event(OWNER, _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged"))
    blocked = service().negotiate(OWNER, _request(2))
    assert {item.reason_code for item in blocked.rejections} == {"device_state"}
    assert {item.detail for item in blocked.rejections} == {
        "device state disconnected blocks negotiation"
    }
    with pytest.raises(CapabilityNotFoundError, match="capability negotiation not found"):
        service().get_negotiation(OWNER, "neg_absent")


@pytest.mark.parametrize(
    ("rate", "requested", "selected"),
    [
        (
            {
                "minimum_hz": 128.0,
                "maximum_hz": 256.0,
                "preferred_hz": 256.0,
                "supported_hz": [128.0, 256.0],
            },
            (100.0, 200.0),
            128.0,
        ),
        (
            {"minimum_hz": 128.0, "maximum_hz": 256.0, "preferred_hz": 250.0, "supported_hz": []},
            (200.0, 300.0),
            250.0,
        ),
        (
            {
                "minimum_hz": 128.0,
                "maximum_hz": 256.0,
                "preferred_hz": 256.0,
                "supported_hz": [128.0, 256.0],
            },
            (300.0, 400.0),
            None,
        ),
    ],
)
def test_rate_selection_prefers_the_preferred_then_the_highest_discrete_rate(
    service: Services, rate: dict[str, Any], requested: tuple[float, float], selected: float | None
) -> None:
    """No overlap selects nothing; discrete rates win, then the preferred rate."""
    channels = copy.deepcopy(EXAMPLES["known"]["channels"])
    channels[0]["rate"] = rate
    service().record_descriptor(OWNER, _device("device_alpha", channels=channels))
    requirement = copy.deepcopy(EXAMPLES["requests"]["partial"]["requirements"][0])
    requirement.update(minimum_rate_hz=requested[0], maximum_rate_hz=requested[1])
    result = service().negotiate(OWNER, _request(1, requirements=[requirement]))
    rates = [item.rate_hz for item in result.selections]
    assert rates == ([] if selected is None else [selected])
    assert bool(result.rejections) is (selected is None)


def test_connectability_needs_a_live_matching_device(service: Services) -> None:
    """Another adapter type and a disconnected device cannot connect."""
    _recorded(service)
    with pytest.raises(
        CapabilityUnavailableError, match="does not match the requested catalogue type"
    ):
        service().require_connectable(
            OWNER, "device_alpha", "polar_h10", allow_unqualified_device=False
        )
    service().apply_event(OWNER, _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged"))
    with pytest.raises(
        CapabilityUnavailableError, match="device state disconnected cannot connect"
    ):
        service().require_connectable(
            OWNER, "device_alpha", "muse_2", allow_unqualified_device=False
        )


def test_revisions_advance_one_at_a_time_and_a_disconnected_device_can_be_replugged(
    service: Services,
) -> None:
    """A skipped revision refuses; after a disconnect a hot plug brings the device back."""
    _recorded(service)
    with pytest.raises(CapabilityConflictError, match="event revision must be 2"):
        service().apply_event(OWNER, _event(DiscoveryEventType.DISCONNECTED, 3, reason="unplugged"))
    service().apply_event(OWNER, _event(DiscoveryEventType.DISCONNECTED, 2, reason="unplugged"))
    replugged = service().apply_event(
        OWNER, _event(DiscoveryEventType.HOT_PLUGGED, 3, descriptor=_descriptor(3))
    )
    assert (replugged.revision, replugged.state.value) == (3, "present")
