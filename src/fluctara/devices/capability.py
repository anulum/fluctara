# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Capability Discovery Service
"""Owner-scoped capability discovery, transitions and negotiation."""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from fluctara.contracts.actuation import QualificationState
from fluctara.contracts.capability import (
    CalibrationState,
    CapabilityChannel,
    CapabilityDescriptor,
    CapabilityNegotiationRequest,
    CapabilityNegotiationResult,
    CapabilityRequirement,
    CapabilitySelection,
    DeviceCapabilityState,
    DiscoveryEvent,
    DiscoveryEventType,
    PermissionDescriptor,
    PermissionState,
    RejectedCapability,
    TransportDescriptor,
    canonical_capability_json,
)
from fluctara.db.persistent import PersistentEngineMixin


class CapabilityNotFoundError(LookupError):
    """Raised when an owner-scoped capability record is absent."""


class CapabilityConflictError(ValueError):
    """Raised for non-idempotent identifiers or stale revisions."""


class CapabilityUnavailableError(ValueError):
    """Raised when runtime state cannot safely support an operation."""


class CapabilityDiscoveryService(PersistentEngineMixin):
    """Persist discovered descriptors, state transitions and negotiations.

    The ORM ``GenericStore`` is the authority under engine
    ``"device_capability"``. Device and event identifiers are namespaced by
    owner before persistence, and reads additionally match the owner column.
    Descriptor revisions are monotonic. Each transition stores its resulting
    descriptor in the event row, so idempotent replay returns the original
    outcome even after later transitions.
    """

    _engine_name = "device_capability"

    def __init__(self, db: Session | None = None) -> None:
        """Create a request-scoped discovery service.

        Parameters
        ----------
        db : Session | None
            Database session. ``None`` selects the in-memory direct-call path.
        """
        self._init_persistent(db)

    @staticmethod
    def _owner_key(owner_id: str, record_id: str) -> str:
        """Scope a capability record ID to its owner."""
        return f"{owner_id}:{record_id}"

    @staticmethod
    def _device_record(
        descriptor: CapabilityDescriptor,
        last_event: DiscoveryEvent | None,
    ) -> dict[str, Any]:
        """Serialise a descriptor with the most recent discovery event, if present."""
        return {
            "descriptor": descriptor.model_dump(mode="json", by_alias=True),
            "last_event": (
                last_event.model_dump(mode="json", by_alias=True)
                if last_event is not None
                else None
            ),
        }

    @staticmethod
    def _descriptor_from_record(record: dict[str, Any]) -> CapabilityDescriptor:
        """Require a stored descriptor object and validate it against the capability schema."""
        descriptor = record.get("descriptor")
        if not isinstance(descriptor, dict):
            raise CapabilityConflictError("stored capability descriptor is malformed")
        return CapabilityDescriptor.model_validate(descriptor)

    @staticmethod
    def _event_from_record(record: dict[str, Any]) -> DiscoveryEvent:
        """Require a stored event object and validate it as a discovery event."""
        event = record.get("event")
        if not isinstance(event, dict):
            raise CapabilityConflictError("stored discovery event is malformed")
        return DiscoveryEvent.model_validate(event)

    def record_descriptor(
        self,
        owner_id: str,
        descriptor: CapabilityDescriptor,
    ) -> CapabilityDescriptor:
        """Persist an initial full capability observation idempotently.

        Parameters
        ----------
        owner_id : str
            Authenticated account owning the discovery state.
        descriptor : CapabilityDescriptor
            Initial descriptor. Later revisions must arrive as discovery
            events so their transition semantics remain explicit.

        Returns
        -------
        CapabilityDescriptor
            The stored descriptor.

        Raises
        ------
        CapabilityConflictError
            If the device id already names different content.
        """
        key = self._owner_key(owner_id, descriptor.descriptor_id)
        proposed = self._device_record(descriptor, None)
        stored = self._store_if_absent("device", key, proposed, user_id=owner_id)
        existing = self._descriptor_from_record(stored)
        if canonical_capability_json(existing) != canonical_capability_json(descriptor):
            raise CapabilityConflictError(
                "device already exists; apply a monotonic discovery event for changes"
            )
        return existing

    def get_descriptor(self, owner_id: str, device_id: str) -> CapabilityDescriptor:
        """Load one owner-scoped descriptor.

        Foreign and absent records produce the same error.
        """
        record = self._load_owned("device", self._owner_key(owner_id, device_id), owner_id)
        if record is None:
            raise CapabilityNotFoundError("capability device not found")
        return self._descriptor_from_record(record)

    def list_descriptors(self, owner_id: str) -> tuple[CapabilityDescriptor, ...]:
        """List all descriptors owned by one account in stable id order."""
        records = self._list_entities("device", user_id=owner_id, limit=None)
        descriptors = [self._descriptor_from_record(record) for record in records]
        return tuple(sorted(descriptors, key=lambda item: item.descriptor_id))

    def apply_event(self, owner_id: str, event: DiscoveryEvent) -> CapabilityDescriptor:
        """Apply one idempotent monotonic discovery transition.

        Parameters
        ----------
        owner_id : str
            Authenticated account owning the device.
        event : DiscoveryEvent
            Hot-plug, permission loss, firmware drift, disconnect or reconnect
            event.

        Returns
        -------
        CapabilityDescriptor
            Descriptor produced by the transition.

        Raises
        ------
        CapabilityNotFoundError
            If a non-hot-plug event targets no owned descriptor.
        CapabilityConflictError
            If the event id conflicts, its revision is stale, or the transition
            is invalid for current state.
        """
        event_key = self._owner_key(owner_id, event.event_id)
        persisted_event = self._load_owned("event", event_key, owner_id)
        if persisted_event is not None:
            persisted_event_contract = self._event_from_record(persisted_event)
            if canonical_capability_json(persisted_event_contract) != canonical_capability_json(
                event
            ):
                raise CapabilityConflictError("event_id already names different content")
            result = persisted_event.get("result_descriptor")
            if not isinstance(result, dict):
                raise CapabilityConflictError("stored discovery event result is malformed")
            return CapabilityDescriptor.model_validate(result)

        device_key = self._owner_key(owner_id, event.device_id)
        current_record = self._load_owned("device", device_key, owner_id)
        if current_record is None and event.event_type is DiscoveryEventType.HOT_PLUGGED:
            if event.revision != 1 or event.descriptor is None:
                raise CapabilityConflictError("initial hot_plugged event must carry revision 1")
            result_descriptor = self._validated_descriptor_event(event)
            proposed = self._device_record(result_descriptor, event)
            stored = self._store_if_absent("device", device_key, proposed, user_id=owner_id)
            stored_descriptor = self._descriptor_from_record(stored)
            if canonical_capability_json(stored_descriptor) != canonical_capability_json(
                result_descriptor
            ):
                raise CapabilityConflictError("device was concurrently discovered differently")
            result_descriptor = stored_descriptor
        else:
            if current_record is None:
                raise CapabilityNotFoundError("capability device not found")

            def apply_transition(record: dict[str, Any]) -> dict[str, Any]:
                """Apply the event once and reject conflicting reuse of the last event ID."""
                current = self._descriptor_from_record(record)
                last_event_payload = record.get("last_event")
                if isinstance(last_event_payload, dict):
                    last_event = DiscoveryEvent.model_validate(last_event_payload)
                    if last_event.event_id == event.event_id:
                        if canonical_capability_json(last_event) != canonical_capability_json(
                            event
                        ):
                            raise CapabilityConflictError(
                                "event_id already names different content"
                            )
                        return record
                if event.revision != current.revision + 1:
                    raise CapabilityConflictError(f"event revision must be {current.revision + 1}")
                result = self._transition(current, event)
                return self._device_record(result, event)

            updated = self._mutate("device", device_key, apply_transition, user_id=owner_id)
            if updated is None:
                raise CapabilityNotFoundError("capability device not found")
            result_descriptor = self._descriptor_from_record(updated)

        event_record = {
            "event": event.model_dump(mode="json", by_alias=True),
            "result_descriptor": result_descriptor.model_dump(mode="json", by_alias=True),
        }
        stored_event = self._store_if_absent(
            "event",
            event_key,
            event_record,
            user_id=owner_id,
        )
        if stored_event != event_record:
            existing_event = self._event_from_record(stored_event)
            if canonical_capability_json(existing_event) != canonical_capability_json(event):
                raise CapabilityConflictError("event_id already names different content")
        return result_descriptor

    @staticmethod
    def _validated_descriptor_event(event: DiscoveryEvent) -> CapabilityDescriptor:
        """Require a supplied descriptor in a present or degraded state."""
        descriptor = event.descriptor
        if descriptor is None:
            raise CapabilityConflictError(f"{event.event_type.value} requires a descriptor")
        if descriptor.state not in {
            DeviceCapabilityState.PRESENT,
            DeviceCapabilityState.DEGRADED,
        }:
            raise CapabilityConflictError(
                f"{event.event_type.value} descriptor must be present or degraded"
            )
        return descriptor

    def _transition(
        self,
        current: CapabilityDescriptor,
        event: DiscoveryEvent,
    ) -> CapabilityDescriptor:
        """Apply a discovery event to the current capability state."""
        if event.event_type is DiscoveryEventType.HOT_PLUGGED:
            if current.state not in {
                DeviceCapabilityState.DISCONNECTED,
                DeviceCapabilityState.UNAVAILABLE,
            }:
                raise CapabilityConflictError("hot_plugged requires disconnected state")
            return self._validated_descriptor_event(event)
        if event.event_type is DiscoveryEventType.RECONNECTED:
            if current.state is DeviceCapabilityState.PRESENT:
                raise CapabilityConflictError("reconnected requires a non-present state")
            return self._validated_descriptor_event(event)
        if event.event_type is DiscoveryEventType.PERMISSION_LOST:
            return self._permission_lost(current, event)
        if event.event_type is DiscoveryEventType.FIRMWARE_DRIFT:
            firmware_version = event.firmware_version
            if firmware_version is None:
                raise CapabilityConflictError("firmware_drift requires firmware_version")
            if firmware_version == current.identity.firmware_version:
                raise CapabilityConflictError("firmware_drift must change firmware_version")
            identity = current.identity.model_copy(update={"firmware_version": firmware_version})
            return self._copy_descriptor(
                current,
                revision=event.revision,
                observed_at_ns=event.observed_at_ns,
                identity=identity,
                state=DeviceCapabilityState.FIRMWARE_DRIFT,
            )
        if event.event_type is DiscoveryEventType.DISCONNECTED:
            return self._copy_descriptor(
                current,
                revision=event.revision,
                observed_at_ns=event.observed_at_ns,
                state=DeviceCapabilityState.DISCONNECTED,
            )
        raise CapabilityConflictError(f"unsupported discovery event: {event.event_type.value}")

    def _permission_lost(
        self,
        current: CapabilityDescriptor,
        event: DiscoveryEvent,
    ) -> CapabilityDescriptor:
        """Update the affected permission and mark the descriptor as having lost permission."""
        permission_id = event.permission_id
        if permission_id is None:
            raise CapabilityConflictError("permission_lost requires permission_id")
        updated_permissions: list[PermissionDescriptor] = []
        found = False
        for permission in current.permissions:
            if permission.permission_id == permission_id:
                found = True
                updated_permissions.append(
                    permission.model_copy(
                        update={
                            "state": PermissionState.DENIED,
                            "observed_at_ns": event.observed_at_ns,
                        }
                    )
                )
            else:
                updated_permissions.append(permission)
        if not found:
            raise CapabilityConflictError("permission_lost references an unknown permission")
        return self._copy_descriptor(
            current,
            revision=event.revision,
            observed_at_ns=event.observed_at_ns,
            state=DeviceCapabilityState.PERMISSION_LOST,
            permissions=tuple(updated_permissions),
        )

    @staticmethod
    def _copy_descriptor(
        descriptor: CapabilityDescriptor,
        **updates: object,
    ) -> CapabilityDescriptor:
        """Revalidate the descriptor after applying the requested field changes."""
        payload = descriptor.model_dump(mode="python", by_alias=True)
        payload.update(updates)
        return CapabilityDescriptor.model_validate(payload)

    def list_events(self, owner_id: str) -> tuple[DiscoveryEvent, ...]:
        """List an owner's discovery events in revision and id order."""
        records = self._list_entities("event", user_id=owner_id, limit=None)
        events = [self._event_from_record(record) for record in records]
        return tuple(
            sorted(
                events,
                key=lambda item: (item.device_id, item.revision, item.event_id),
            )
        )

    def negotiate(
        self,
        owner_id: str,
        request: CapabilityNegotiationRequest,
    ) -> CapabilityNegotiationResult:
        """Deterministically bind requirements to mutually supported channels.

        Negotiation reads exactly the requested descriptor revision. A blocked
        device state rejects every requirement. Partial results are returned
        only when the request explicitly permits them. The result is persisted
        idempotently under a content-derived identifier.
        """
        descriptor = self.get_descriptor(owner_id, request.device_id)
        if descriptor.revision != request.descriptor_revision:
            raise CapabilityConflictError(
                f"descriptor revision is {descriptor.revision}, not {request.descriptor_revision}"
            )
        descriptor_json = canonical_capability_json(descriptor)
        request_json = canonical_capability_json(request)
        descriptor_sha256 = hashlib.sha256(descriptor_json.encode()).hexdigest()
        negotiation_digest = hashlib.sha256(
            f"{owner_id}\n{descriptor_json}\n{request_json}".encode()
        ).hexdigest()
        negotiation_id = f"neg_{negotiation_digest[:32]}"
        negotiation_key = self._owner_key(owner_id, negotiation_id)
        existing = self._load_owned("negotiation", negotiation_key, owner_id)
        if existing is not None:
            return CapabilityNegotiationResult.model_validate(existing)

        selections: list[CapabilitySelection] = []
        rejections: list[RejectedCapability] = []
        blocked_reason = self._blocked_state_reason(descriptor)
        for requirement in request.requirements:
            if blocked_reason is not None:
                rejections.append(
                    RejectedCapability(
                        requirement_id=requirement.requirement_id,
                        reason_code="device_state",
                        detail=blocked_reason,
                    )
                )
                continue
            outcome = self._select_requirement(descriptor, requirement)
            if isinstance(outcome, CapabilitySelection):
                selections.append(outcome)
            else:
                rejections.append(outcome)

        if rejections and not request.allow_partial:
            rejected_by_id = {item.requirement_id: item for item in rejections}
            rejections = [
                rejected_by_id.get(
                    requirement.requirement_id,
                    RejectedCapability(
                        requirement_id=requirement.requirement_id,
                        reason_code="partial_not_allowed",
                        detail="another requirement failed and atomic negotiation was requested",
                    ),
                )
                for requirement in request.requirements
            ]
            selections = []

        result = CapabilityNegotiationResult(
            schema="fluctara.capability-negotiation-result.v1",
            negotiation_id=negotiation_id,
            request_id=request.request_id,
            device_id=request.device_id,
            descriptor_id=descriptor.descriptor_id,
            descriptor_revision=descriptor.revision,
            descriptor_sha256=descriptor_sha256,
            negotiated_at_ns=time.time_ns(),
            complete=not rejections,
            selections=tuple(selections),
            rejections=tuple(rejections),
        )
        stored = self._store_if_absent(
            "negotiation",
            negotiation_key,
            result.model_dump(mode="json", by_alias=True),
            user_id=owner_id,
        )
        return CapabilityNegotiationResult.model_validate(stored)

    @staticmethod
    def _blocked_state_reason(descriptor: CapabilityDescriptor) -> str | None:
        """Explain why the current device state blocks negotiation, if applicable."""
        if descriptor.state in {
            DeviceCapabilityState.FIRMWARE_DRIFT,
            DeviceCapabilityState.DISCONNECTED,
            DeviceCapabilityState.UNAVAILABLE,
        }:
            return f"device state {descriptor.state.value} blocks negotiation"
        return None

    def _select_requirement(
        self,
        descriptor: CapabilityDescriptor,
        requirement: CapabilityRequirement,
    ) -> CapabilitySelection | RejectedCapability:
        """Match the requirement to a usable channel or explain why negotiation failed."""
        candidates = sorted(
            (
                channel
                for channel in descriptor.channels
                if channel.role is requirement.role
                and channel.modality_id == requirement.modality_id
            ),
            key=lambda item: item.channel_id,
        )
        if not candidates:
            return self._rejection(requirement, "unsupported_modality")

        disabled_channels = {
            channel_id
            for mode in descriptor.degraded_modes
            for channel_id in mode.disabled_channel_ids
        }
        filters: tuple[
            tuple[str, Callable[[CapabilityChannel], bool]],
            ...,
        ] = (
            (
                "degraded_mode",
                lambda channel: channel.channel_id not in disabled_channels,
            ),
            (
                "unsupported_site",
                lambda channel: (
                    not requirement.site_ids
                    or bool(set(channel.site_ids) & set(requirement.site_ids))
                ),
            ),
            (
                "unsupported_format",
                lambda channel: bool(
                    {item.format_id for item in channel.formats}
                    & set(requirement.acceptable_format_ids)
                ),
            ),
            (
                "unsupported_rate",
                lambda channel: self._select_rate(channel, requirement) is not None,
            ),
            (
                "unsupported_transport",
                lambda channel: (
                    self._select_transport(descriptor, channel, requirement) is not None
                ),
            ),
            (
                "permission_unavailable",
                lambda channel: self._permissions_satisfied(descriptor, channel, requirement),
            ),
            (
                "calibration_unavailable",
                lambda channel: (
                    not requirement.require_current_calibration
                    or channel.calibration.state is CalibrationState.CURRENT
                ),
            ),
            (
                "telemetry_unavailable",
                lambda channel: self._telemetry_satisfied(channel, requirement),
            ),
            (
                "clock_quality",
                lambda channel: (
                    channel.clock.maximum_error_ns <= requirement.maximum_clock_error_ns
                ),
            ),
            (
                "unqualified_not_allowed",
                lambda channel: (
                    requirement.allow_unqualified or not self._is_unqualified(descriptor, channel)
                ),
            ),
        )
        for reason_code, predicate in filters:
            candidates = [channel for channel in candidates if predicate(channel)]
            if not candidates:
                return self._rejection(requirement, reason_code)

        channel = candidates[0]
        format_by_id = {item.format_id: item for item in channel.formats}
        format_id = next(item for item in requirement.acceptable_format_ids if item in format_by_id)
        rate_hz = self._select_rate(channel, requirement)
        transport_id = self._select_transport(descriptor, channel, requirement)
        assert rate_hz is not None and transport_id is not None
        telemetry_ids = tuple(
            telemetry.telemetry_id
            for telemetry in channel.telemetry
            if telemetry.available
            and telemetry.telemetry_id in set(requirement.required_telemetry_ids)
        )
        return CapabilitySelection(
            requirement_id=requirement.requirement_id,
            channel_id=channel.channel_id,
            format_id=format_id,
            rate_hz=rate_hz,
            transport_id=transport_id,
            telemetry_ids=telemetry_ids,
            unqualified=self._is_unqualified(descriptor, channel),
        )

    @staticmethod
    def _rejection(
        requirement: CapabilityRequirement,
        reason_code: str,
    ) -> RejectedCapability:
        """Attach a human-readable explanation to a channel rejection code."""
        details = {
            "unsupported_modality": "no channel supports the requested role and modality",
            "degraded_mode": "all matching channels are disabled by a degraded mode",
            "unsupported_site": "no matching channel supports a requested site",
            "unsupported_format": "no matching channel supports an acceptable format",
            "unsupported_rate": "no matching channel supports the requested rate interval",
            "unsupported_transport": "no matching channel supports a requested transport",
            "permission_unavailable": "required runtime permissions are not granted",
            "calibration_unavailable": "current calibration is required but unavailable",
            "telemetry_unavailable": "required telemetry is unavailable",
            "clock_quality": "clock error exceeds the requested ceiling",
            "unqualified_not_allowed": "the requirement did not permit unqualified use",
        }
        return RejectedCapability(
            requirement_id=requirement.requirement_id,
            reason_code=reason_code,
            detail=details[reason_code],
        )

    @staticmethod
    def _select_rate(
        channel: CapabilityChannel,
        requirement: CapabilityRequirement,
    ) -> float | None:
        """Choose a sample rate within the overlap of channel and requirement bounds."""
        minimum_hz = max(channel.rate.minimum_hz, requirement.minimum_rate_hz)
        maximum_hz = min(channel.rate.maximum_hz, requirement.maximum_rate_hz)
        if maximum_hz < minimum_hz:
            return None
        discrete = tuple(
            value for value in channel.rate.supported_hz if minimum_hz <= value <= maximum_hz
        )
        if discrete:
            if channel.rate.preferred_hz in discrete:
                return channel.rate.preferred_hz
            return discrete[-1]
        if (
            channel.rate.preferred_hz is not None
            and minimum_hz <= channel.rate.preferred_hz <= maximum_hz
        ):
            return channel.rate.preferred_hz
        return minimum_hz

    @staticmethod
    def _select_transport(
        descriptor: CapabilityDescriptor,
        channel: CapabilityChannel,
        requirement: CapabilityRequirement,
    ) -> str | None:
        """Choose the first compatible transport from the channel’s declared options."""
        transport_by_id: dict[str, TransportDescriptor] = {
            item.transport_id: item for item in descriptor.transports
        }
        allowed_kinds = set(requirement.transport_kinds)
        compatible = sorted(
            transport_id
            for transport_id in channel.transport_ids
            if transport_id in transport_by_id
            and (not allowed_kinds or transport_by_id[transport_id].kind in allowed_kinds)
        )
        return compatible[0] if compatible else None

    @staticmethod
    def _permissions_satisfied(
        descriptor: CapabilityDescriptor,
        channel: CapabilityChannel,
        requirement: CapabilityRequirement,
    ) -> bool:
        """Require grants for permissions specified by either the channel or the requirement."""
        permission_by_id = {item.permission_id: item for item in descriptor.permissions}
        required = set(channel.permission_ids) | set(requirement.required_permission_ids)
        return all(
            permission_id in permission_by_id
            and permission_by_id[permission_id].state is PermissionState.GRANTED
            for permission_id in required
        )

    @staticmethod
    def _telemetry_satisfied(
        channel: CapabilityChannel,
        requirement: CapabilityRequirement,
    ) -> bool:
        """Check that the channel offers all required telemetry identifiers."""
        available = {item.telemetry_id for item in channel.telemetry if item.available}
        return set(requirement.required_telemetry_ids) <= available

    @staticmethod
    def _is_unqualified(
        descriptor: CapabilityDescriptor,
        channel: CapabilityChannel,
    ) -> bool:
        """Flag an unknown device or a channel marked as an unqualified output."""
        return (
            descriptor.identity.unknown_device
            or channel.qualification_state is QualificationState.UNQUALIFIED_OUTPUT
        )

    def get_negotiation(
        self,
        owner_id: str,
        negotiation_id: str,
    ) -> CapabilityNegotiationResult:
        """Load one owner-scoped negotiation result."""
        record = self._load_owned(
            "negotiation",
            self._owner_key(owner_id, negotiation_id),
            owner_id,
        )
        if record is None:
            raise CapabilityNotFoundError("capability negotiation not found")
        return CapabilityNegotiationResult.model_validate(record)

    def require_connectable(
        self,
        owner_id: str,
        device_id: str,
        catalogue_type: str,
        *,
        allow_unqualified_device: bool,
    ) -> CapabilityDescriptor:
        """Validate a discovered descriptor before legacy adapter connection.

        The catalogue type selects an adapter implementation only. It must
        match the descriptor's explicit adapter type, while the descriptor
        supplies runtime capability truth. Unknown devices require an explicit
        unqualified-use opt-in.
        """
        descriptor = self.get_descriptor(owner_id, device_id)
        if descriptor.state not in {
            DeviceCapabilityState.PRESENT,
            DeviceCapabilityState.DEGRADED,
        }:
            raise CapabilityUnavailableError(
                f"device state {descriptor.state.value} cannot connect"
            )
        if descriptor.identity.catalogue_type != catalogue_type:
            raise CapabilityUnavailableError(
                "discovered adapter type does not match the requested catalogue type"
            )
        if descriptor.identity.unknown_device and not allow_unqualified_device:
            raise CapabilityUnavailableError(
                "unknown device requires explicit allow_unqualified_device"
            )
        return descriptor
