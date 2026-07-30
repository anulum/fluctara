# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Delivery Receipt Contract
"""Versioned delivery and synchronisation evidence contract.

The contract records declared control-plane checkpoints, observed executor or
device facts, and explicit evidence unavailability without treating any of them
as proof of a human effect. Raw waveform and secret-bearing fields are absent.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fluctara.contracts.frames import TimePoint

DELIVERY_RECEIPT_SCHEMA_V1 = "fluctara.delivery-receipt.v1"
MAX_CHANNELS = 256
MAX_EVENTS = 4_096
MAX_METADATA_ITEMS = 16
MAX_WIRE_INTEGER = 9_007_199_254_740_991

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[^\x00-\x1f\x7f-\x9f]+$"),
]
Digest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
MetadataKey = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
MetadataValue = (
    bool
    | Annotated[int, Field(ge=-(2**53 - 1), le=2**53 - 1)]
    | Annotated[
        str,
        Field(min_length=1, max_length=256, pattern=r"^[^\x00-\x1f\x7f-\x9f]+$"),
    ]
)

_DECLARABLE = frozenset({"requested", "compiled", "scheduled"})
_INCIDENTS = frozenset({"dropped", "clipped", "delayed", "stopped"})
_FORBIDDEN_METADATA_FRAGMENTS = (
    "authorization",
    "cookie",
    "credential",
    "password",
    "sample",
    "secret",
    "signal",
    "token",
    "waveform",
)


class StrictModel(BaseModel):
    """Closed v1 nested record."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class DeliveryCheckpoint(StrEnum):
    """Checkpoint expected from the compiler, scheduler, executor or device."""

    REQUESTED = "requested"
    COMPILED = "compiled"
    SCHEDULED = "scheduled"
    ACKNOWLEDGED = "acknowledged"
    DELIVERED = "delivered"
    MEASURED = "measured"
    DROPPED = "dropped"
    CLIPPED = "clipped"
    DELAYED = "delayed"
    STOPPED = "stopped"


class EvidenceAvailability(StrEnum):
    """Whether a checkpoint is declared, observed or explicitly unavailable."""

    DECLARED = "declared"
    OBSERVED = "observed"
    UNAVAILABLE = "unavailable"


class ObservationLayer(StrEnum):
    """Authority that supplied one checkpoint record."""

    COMPILER = "compiler"
    SCHEDULER = "scheduler"
    EXECUTOR = "executor"
    DEVICE_TELEMETRY = "device_telemetry"
    HOST_OBSERVER = "host_observer"


class ClockAlignmentState(StrEnum):
    """Known relationship between the observation clock and experiment time."""

    ALIGNED = "aligned"
    UNALIGNED = "unaligned"
    UNAVAILABLE = "unavailable"


class ClockAlignment(StrictModel):
    """Clock alignment evidence retained without rewriting source time."""

    state: ClockAlignmentState
    correction_ref: Identifier | None = None
    residual_uncertainty_ns: Annotated[int, Field(ge=0, le=MAX_WIRE_INTEGER)]

    @model_validator(mode="after")
    def validate_correction(self) -> ClockAlignment:
        """Allow a correction reference only for an aligned observation."""
        if (self.correction_ref is not None) != (self.state is ClockAlignmentState.ALIGNED):
            raise ValueError("aligned clock evidence requires exactly one correction_ref")
        return self


class DeliveryEvent(StrictModel):
    """One immutable per-channel delivery checkpoint."""

    event_id: Identifier
    idempotency_key: Identifier
    channel_id: Identifier
    device_ref: Identifier | None = None
    checkpoint: DeliveryCheckpoint
    availability: EvidenceAvailability
    observation_layer: ObservationLayer
    observed_at: TimePoint
    clock_alignment: ClockAlignment
    reason_code: Identifier | None = None
    delay_ns: Annotated[int, Field(ge=0, le=MAX_WIRE_INTEGER)] | None = None
    clipped_samples: Annotated[int, Field(ge=0, le=MAX_WIRE_INTEGER)] | None = None
    delivery_fraction: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)] | None = None
    metadata: dict[MetadataKey, MetadataValue] = Field(
        default_factory=dict,
        max_length=MAX_METADATA_ITEMS,
    )

    @model_validator(mode="after")
    def validate_evidence(self) -> DeliveryEvent:
        """Enforce evidence authority, metric locality and privacy bounds."""
        checkpoint = self.checkpoint.value
        if self.availability is EvidenceAvailability.DECLARED:
            if checkpoint not in _DECLARABLE:
                raise ValueError("only requested, compiled and scheduled may be declared")
            expected_layer = (
                ObservationLayer.SCHEDULER
                if self.checkpoint is DeliveryCheckpoint.SCHEDULED
                else ObservationLayer.COMPILER
            )
            if self.observation_layer is not expected_layer:
                raise ValueError("declared checkpoint has the wrong authority layer")
        if self.availability is EvidenceAvailability.OBSERVED:
            if self.checkpoint is DeliveryCheckpoint.MEASURED and (
                self.observation_layer is not ObservationLayer.DEVICE_TELEMETRY
            ):
                raise ValueError("measured evidence requires device telemetry")
            if self.checkpoint is DeliveryCheckpoint.DELIVERED and self.observation_layer not in {
                ObservationLayer.EXECUTOR,
                ObservationLayer.DEVICE_TELEMETRY,
            }:
                raise ValueError("delivered evidence requires executor or device telemetry")
        if self.availability is EvidenceAvailability.UNAVAILABLE:
            if self.reason_code is None:
                raise ValueError("unavailable evidence requires a reason_code")
            if any(
                value is not None
                for value in (self.delay_ns, self.clipped_samples, self.delivery_fraction)
            ):
                raise ValueError("unavailable evidence cannot carry observed quantities")
        if checkpoint in _INCIDENTS and self.reason_code is None:
            raise ValueError("incident checkpoints require a reason_code")
        if (self.delay_ns is not None) != (self.checkpoint is DeliveryCheckpoint.DELAYED):
            raise ValueError("delay_ns is valid only for delayed checkpoints")
        if (self.clipped_samples is not None) != (self.checkpoint is DeliveryCheckpoint.CLIPPED):
            raise ValueError("clipped_samples is valid only for clipped checkpoints")
        if self.delivery_fraction is not None and self.checkpoint not in {
            DeliveryCheckpoint.DELIVERED,
            DeliveryCheckpoint.MEASURED,
        }:
            raise ValueError("delivery_fraction is valid only for delivered or measured")
        for key in self.metadata:
            lowered = key.lower()
            if any(fragment in lowered for fragment in _FORBIDDEN_METADATA_FRAGMENTS):
                raise ValueError(f"secret or waveform metadata key is forbidden: {key!r}")
        _validate_time(self.observed_at)
        return self


class DeliveryReceipt(StrictModel):
    """Complete immutable receipt payload before storage integrity annotations."""

    schema_id: Literal["fluctara.delivery-receipt.v1"] = Field(alias="schema")
    receipt_id: Identifier
    ir_id: Identifier
    ir_digest: Digest
    expected_channel_ids: list[Identifier] = Field(min_length=1, max_length=MAX_CHANNELS)
    events: list[DeliveryEvent] = Field(default_factory=list, max_length=MAX_EVENTS)

    @model_validator(mode="after")
    def validate_receipt(self) -> DeliveryReceipt:
        """Resolve channels and reject duplicate event identities."""
        if len(set(self.expected_channel_ids)) != len(self.expected_channel_ids):
            raise ValueError("expected channel IDs must be unique")
        event_ids = [event.event_id for event in self.events]
        idempotency_keys = [event.idempotency_key for event in self.events]
        if len(set(event_ids)) != len(event_ids):
            raise ValueError("event IDs must be unique")
        if len(set(idempotency_keys)) != len(idempotency_keys):
            raise ValueError("event idempotency keys must be unique")
        expected = set(self.expected_channel_ids)
        if any(event.channel_id not in expected for event in self.events):
            raise ValueError("event channel does not resolve in receipt")
        return self


def parse_delivery_receipt(data: Mapping[str, Any] | str | bytes) -> DeliveryReceipt:
    """Parse and validate one canonical v1 delivery receipt."""
    if isinstance(data, (str, bytes)):
        return DeliveryReceipt.model_validate_json(data)
    return DeliveryReceipt.model_validate(data)


def canonical_delivery_json(receipt: DeliveryReceipt) -> str:
    """Return stable canonical JSON used by fixtures and integrity code."""
    return json.dumps(
        receipt.model_dump(by_alias=True, mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    )


def _validate_time(time: TimePoint) -> None:
    """Keep scientific time exactly representable by browser consumers."""
    values = [time.ticks, time.uncertainty_ns]
    if time.sequence is not None:
        values.append(time.sequence)
    if any(value > MAX_WIRE_INTEGER for value in values):
        raise ValueError("scientific time exceeds the exact cross-runtime integer maximum")


__all__ = [
    "DELIVERY_RECEIPT_SCHEMA_V1",
    "ClockAlignment",
    "ClockAlignmentState",
    "DeliveryCheckpoint",
    "DeliveryEvent",
    "DeliveryReceipt",
    "EvidenceAvailability",
    "ObservationLayer",
    "canonical_delivery_json",
    "parse_delivery_receipt",
]
