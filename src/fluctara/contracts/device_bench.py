# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Contract
"""Versioned contracts for device bench captures and evaluated bench records.

A capture is the recorded session of one exact unit on one transport path; a
bench record is the evaluation of one capture against a versioned procedure.
Every check outcome and the record verdict are derived from the measured values
and re-derived on validation, so a hand-set result cannot be stored. A capture
built synthetically never yields a passing verdict, and the replay receipt a
record cites is replay conformance only, never hardware evidence by itself.

Every digested integer stays within ``MAX_WIRE_INTEGER`` (2**53 - 1) so the
browser, Python and Rust producers serialise the same canonical JSON.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from collections.abc import Mapping
from datetime import date
from enum import StrEnum
from itertools import pairwise
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)

from fluctara.contracts.qualification import DetachedSignature
from fluctara.contracts.timing_qualification import MAX_WIRE_INTEGER

DEVICE_SESSION_CAPTURE_SCHEMA_V1 = "fluctara.device-session-capture.v1"
DEVICE_BENCH_RECORD_SCHEMA_V1 = "fluctara.device-bench-record.v1"
DEVICE_UNIT_INVENTORY_SCHEMA_V1 = "fluctara.device-unit-inventory.v1"
ZERO_DIGEST = "sha256:" + "0" * 64
MAX_PACKETS = 2_000_000
MAX_PAYLOAD_B64_CHARS = 65_536
MAX_LIFECYCLE_EVENTS = 1_024
MAX_DECODED_FRAMES = 2_000_000
MAX_CHECKS = 128
MAX_LIMITATIONS = 32
MAX_LSL_CHANNELS = 1_024
MAX_SCALE_EXPONENT = 18

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[a-z0-9][a-z0-9_.:/+-]*$"),
]
VersionString = Annotated[
    str,
    Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9._+-]*$"),
]
UcumCode = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[\x21-\x7e]+$")]
Label = Annotated[
    str,
    Field(min_length=1, max_length=512, pattern=r"^[^\x00-\x1f\x7f-\x9f]+$"),
]
Digest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
WireCount = Annotated[int, Field(ge=0, le=MAX_WIRE_INTEGER)]
SignedWireInteger = Annotated[int, Field(ge=-MAX_WIRE_INTEGER, le=MAX_WIRE_INTEGER)]
ScaleExponent = Annotated[int, Field(ge=-MAX_SCALE_EXPONENT, le=MAX_SCALE_EXPONENT)]
Revision = Annotated[int, Field(ge=1, le=2**31 - 1)]


class FrozenModel(BaseModel):
    """Closed immutable base for device bench wire records."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class EvidenceTier(StrEnum):
    """Which bench tier produced the evidence."""

    SIGNAL_PATH = "signal_path"
    ON_BODY = "on_body"


class CaptureAuthority(StrEnum):
    """Whether a capture came from a live unit or was built as a test fixture."""

    LIVE_HARDWARE = "live_hardware"
    SYNTHETIC_FIXTURE = "synthetic_fixture"


class PayloadEncoding(StrEnum):
    """How the captured packet payloads are encoded."""

    TRANSPORT_BYTES = "transport_bytes"
    BRAINFLOW_ROWS_F64LE = "brainflow_rows_f64le"
    LSL_CHUNK_F64LE = "lsl_chunk_f64le"


class LifecycleKind(StrEnum):
    """Connection lifecycle event observed by the capturing host."""

    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    RECONNECTED = "reconnected"
    PERMISSION_LOST = "permission_lost"


class Comparator(StrEnum):
    """Comparison between a measured value and its cited limit."""

    EQ = "eq"
    LE = "le"
    LT = "lt"
    GE = "ge"
    GT = "gt"


class CheckOutcome(StrEnum):
    """Derived result of one bench check."""

    PASS = "pass"
    FAIL = "fail"
    MEASURED_ONLY = "measured_only"
    NOT_MEASURED = "not_measured"
    NOT_APPLICABLE = "not_applicable"


class BenchVerdict(StrEnum):
    """Derived result of one bench record."""

    PASS = "pass"
    FAIL = "fail"
    INCOMPLETE = "incomplete"


class BenchTarget(FrozenModel):
    """Exact unit, transport path, firmware and host software under test.

    ``unit_serial_sha256`` is the digest of the unit serial; the raw serial is
    never recorded.
    """

    device_type: Identifier
    transport: Identifier
    adapter_id: Identifier
    adapter_version: VersionString
    unit_serial_sha256: Digest
    firmware_version: VersionString
    hardware_revision: VersionString | None = None
    host_os: Identifier
    host_os_version: VersionString
    runtime_id: Identifier
    runtime_version: VersionString
    application_version: VersionString
    site_id: Identifier


class CapturedPacket(FrozenModel):
    """One transport payload in arrival order.

    ``host_receive_ns`` counts nanoseconds on the host monotonic clock since the
    capture started; ``device_counter`` is the device's own sequence counter or
    timestamp when its protocol provides one.
    """

    index: WireCount
    host_receive_ns: WireCount
    channel: Identifier
    payload_b64: str = Field(min_length=0, max_length=MAX_PAYLOAD_B64_CHARS)
    device_counter: WireCount | None = None

    @field_validator("payload_b64")
    @classmethod
    def strict_base64(cls, value: str) -> str:
        """Accept only canonical padded base64 so every producer encodes alike."""
        try:
            decoded = base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("payload_b64 must be strict base64") from exc
        if base64.b64encode(decoded).decode("ascii") != value:
            raise ValueError("payload_b64 must be strict base64")
        return value

    def payload(self) -> bytes:
        """Return the decoded payload bytes."""
        return base64.b64decode(self.payload_b64, validate=True)


class LifecycleEvent(FrozenModel):
    """One connection lifecycle event on the capture's host clock."""

    event: LifecycleKind
    host_receive_ns: WireCount


LslUnitWarningCode = Literal["lsl_unit_not_declared", "lsl_unit_unrecognised"]


class LslCapturedChannel(FrozenModel):
    """One recorded LSL channel descriptor carried inside a capture's stream identity."""

    channel_id: Identifier
    label: Label
    measure_id: Identifier
    unit_ucum: UcumCode
    scale_exponent: ScaleExponent = 0
    unit_warning_code: LslUnitWarningCode | None = None

    @model_validator(mode="after")
    def validate_unit_warning(self) -> LslCapturedChannel:
        """Refuse scaled or physically relabelled channels that carry a unit warning."""
        if self.unit_warning_code == "lsl_unit_unrecognised" and (
            self.unit_ucum != "1" or self.scale_exponent != 0
        ):
            raise ValueError("lsl_unit_unrecognised requires unit_ucum '1' and scale_exponent 0")
        if self.unit_warning_code == "lsl_unit_not_declared" and self.scale_exponent != 0:
            raise ValueError("lsl_unit_not_declared requires scale_exponent 0")
        return self

    @model_serializer(mode="wrap")
    def _serialise(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """Omit absent ``unit_warning_code`` to match Rust serde."""
        data = dict(handler(self))
        if self.unit_warning_code is None:
            data.pop("unit_warning_code", None)
        return data


class LslStreamCapture(FrozenModel):
    """Stream identity and exact rational nominal rate of a recorded LSL capture."""

    name: Label
    source_id: Label
    stream_type: Label
    rate_numerator_hz: Revision
    rate_denominator: Revision = 1
    manufacturer: Label | None = None
    model: Label | None = None
    channels: tuple[LslCapturedChannel, ...] = Field(min_length=1, max_length=MAX_LSL_CHANNELS)

    @model_validator(mode="after")
    def validate_channels(self) -> LslStreamCapture:
        """Require unique channel identifiers within the captured LSL stream."""
        channel_ids = [channel.channel_id for channel in self.channels]
        if len(channel_ids) != len(set(channel_ids)):
            raise ValueError("lsl_stream channel_ids must be unique")
        return self

    @model_serializer(mode="wrap")
    def _serialise(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """Omit absent optional manufacturer/model fields to match Rust serde."""
        data = dict(handler(self))
        if self.manufacturer is None:
            data.pop("manufacturer", None)
        if self.model is None:
            data.pop("model", None)
        return data


class DeviceSessionCapture(FrozenModel):
    """The recorded session of one unit, sealed by its canonical digest."""

    schema_id: Literal["fluctara.device-session-capture.v1"] = Field(alias="schema")
    capture_id: Identifier
    target: BenchTarget
    tier: EvidenceTier
    authority: CaptureAuthority
    raw_custody_ref: Identifier | None = None
    procedure_id: Identifier
    procedure_version: Revision
    started_at_utc_us: WireCount
    host_clock_domain: Identifier
    payload_encoding: PayloadEncoding
    lsl_stream: LslStreamCapture | None = None
    packets: tuple[CapturedPacket, ...] = Field(max_length=MAX_PACKETS)
    lifecycle: tuple[LifecycleEvent, ...] = Field(default=(), max_length=MAX_LIFECYCLE_EVENTS)
    decoded_frame_sha256: tuple[Digest, ...] = Field(default=(), max_length=MAX_DECODED_FRAMES)
    capture_sha256: Digest

    @model_validator(mode="after")
    def validate_capture(self) -> DeviceSessionCapture:
        """Check custody, LSL stream identity, packet and lifecycle order, then the seal."""
        if self.tier is EvidenceTier.ON_BODY and self.raw_custody_ref is None:
            raise ValueError("on_body evidence requires raw_custody_ref")
        if self.tier is EvidenceTier.SIGNAL_PATH and self.raw_custody_ref is not None:
            raise ValueError("raw_custody_ref is only valid for on_body evidence")
        if self.payload_encoding is PayloadEncoding.LSL_CHUNK_F64LE and self.lsl_stream is None:
            raise ValueError("lsl_chunk_f64le captures require lsl_stream")
        if self.payload_encoding is not PayloadEncoding.LSL_CHUNK_F64LE and (
            self.lsl_stream is not None
        ):
            raise ValueError("lsl_stream is only valid for lsl_chunk_f64le captures")
        if not self.packets:
            raise ValueError("capture requires at least one packet")
        if any(packet.index != position for position, packet in enumerate(self.packets)):
            raise ValueError("packet indices must be contiguous from zero")
        receive_times = [packet.host_receive_ns for packet in self.packets]
        if any(later < earlier for earlier, later in pairwise(receive_times)):
            raise ValueError("packet host receive times must not decrease")
        event_times = [event.host_receive_ns for event in self.lifecycle]
        if any(later < earlier for earlier, later in pairwise(event_times)):
            raise ValueError("lifecycle times must not decrease")
        if self.capture_sha256 != device_session_capture_digest(self):
            raise ValueError("capture digest is invalid")
        return self

    @model_serializer(mode="wrap")
    def _serialise(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """Omit ``lsl_stream`` when absent to match Rust serde and v1 digests."""
        data = dict(handler(self))
        if self.lsl_stream is None:
            data.pop("lsl_stream", None)
        return data


class MeasuredValue(FrozenModel):
    """An integer measurement ``value * 10**scale_exponent`` in ``unit_ucum``."""

    value: SignedWireInteger
    scale_exponent: ScaleExponent
    unit_ucum: UcumCode


class CitedThreshold(FrozenModel):
    """A limit taken from a cited primary source, in the measurement's scale."""

    comparator: Comparator
    limit: SignedWireInteger
    scale_exponent: ScaleExponent
    source_id: Identifier


class BenchCheck(FrozenModel):
    """One check result whose outcome is derived from its measurement."""

    check_id: Identifier
    required: bool
    measured: MeasuredValue | None = None
    threshold: CitedThreshold | None = None
    outcome: CheckOutcome
    detail: Label

    @model_validator(mode="after")
    def validate_outcome(self) -> BenchCheck:
        """Refuse an outcome that its measurement and threshold do not produce."""
        if self.outcome is CheckOutcome.NOT_APPLICABLE:
            if self.required:
                raise ValueError("not_applicable checks cannot be required")
            if self.measured is not None or self.threshold is not None:
                raise ValueError("not_applicable checks carry no measurement or threshold")
            return self
        if self.outcome is CheckOutcome.NOT_MEASURED:
            if self.measured is not None:
                raise ValueError("not_measured checks carry no measurement")
            return self
        if self.measured is None:
            raise ValueError("measured value is required for an applicable check")
        if self.threshold is not None and (
            self.threshold.scale_exponent != self.measured.scale_exponent
        ):
            raise ValueError("threshold scale must match the measured scale")
        if self.outcome is not derive_check_outcome(self.measured, self.threshold):
            raise ValueError("check outcome disagrees with its measurement")
        return self


class DeviceBenchRecord(FrozenModel):
    """The evaluated bench result for one capture, sealed by its canonical digest.

    The optional detached signature covers ``record_sha256`` and is excluded
    from the digest itself.
    """

    schema_id: Literal["fluctara.device-bench-record.v1"] = Field(alias="schema")
    record_id: Identifier
    target: BenchTarget
    tier: EvidenceTier
    capture_authority: CaptureAuthority
    procedure_id: Identifier
    procedure_version: Revision
    capture_sha256: Digest
    capture_duration_ns: WireCount
    evaluator_version: VersionString
    acceptance_policy_id: Identifier
    acceptance_policy_version: Revision
    evaluated_at_utc_us: WireCount
    checks: tuple[BenchCheck, ...] = Field(min_length=1, max_length=MAX_CHECKS)
    replay_receipt_sha256: Digest | None
    replay_passed: bool | None
    verdict: BenchVerdict
    limitations: tuple[Label, ...] = Field(min_length=1, max_length=MAX_LIMITATIONS)
    operator_id: Identifier
    signature: DetachedSignature | None = None
    record_sha256: Digest

    @model_validator(mode="after")
    def validate_record(self) -> DeviceBenchRecord:
        """Check identities and the derived verdict, then the signature and seal."""
        check_ids = [check.check_id for check in self.checks]
        if len(check_ids) != len(set(check_ids)):
            raise ValueError("check ids must be unique")
        if len(self.limitations) != len(set(self.limitations)):
            raise ValueError("limitations must be unique")
        if (self.replay_receipt_sha256 is None) != (self.replay_passed is None):
            raise ValueError("replay receipt and result must be both present or both absent")
        expected = derive_verdict(self.capture_authority, self.checks, self.replay_passed)
        if self.verdict is not expected:
            raise ValueError("record verdict disagrees with its checks")
        if self.signature is not None and (
            self.signature.signed_sha256 != self.record_sha256.removeprefix("sha256:")
        ):
            raise ValueError("signature must cover record_sha256")
        if self.record_sha256 != device_bench_record_digest(self):
            raise ValueError("record digest is invalid")
        return self


class UnitAcquisition(StrEnum):
    """How a bench unit was obtained."""

    LOAN = "loan"
    PURCHASE = "purchase"
    DONATION = "donation"


class DeviceUnitInventory(FrozenModel):
    """One physical unit received for the bench, sealed by its canonical digest.

    The unit serial is recorded only as its digest, which bench captures and
    records repeat in their target, so a record can be traced to a received unit.
    """

    schema_id: Literal["fluctara.device-unit-inventory.v1"] = Field(alias="schema")
    entry_id: Identifier
    device_type: Identifier
    unit_serial_sha256: Digest
    received_on: Annotated[str, Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]
    acquisition: UnitAcquisition
    supplier: Label
    entry_sha256: Digest

    @field_validator("received_on")
    @classmethod
    def calendar_date(cls, value: str) -> str:
        """Accept only a real calendar date in ISO form."""
        try:
            date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("received_on must be a calendar date") from exc
        return value

    @model_validator(mode="after")
    def validate_seal(self) -> DeviceUnitInventory:
        """Refuse an entry whose digest does not seal its content."""
        if self.entry_sha256 != device_unit_inventory_digest(self):
            raise ValueError("inventory digest is invalid")
        return self


DeviceBenchContract = DeviceSessionCapture | DeviceBenchRecord | DeviceUnitInventory


def derive_check_outcome(
    measured: MeasuredValue,
    threshold: CitedThreshold | None,
) -> CheckOutcome:
    """Return the outcome a measurement and an optional cited threshold produce.

    Parameters
    ----------
    measured : MeasuredValue
        The integer measurement.
    threshold : CitedThreshold or None
        The cited limit in the same scale; ``None`` when no source exists yet.

    Returns
    -------
    CheckOutcome
        ``measured_only`` without a threshold, otherwise ``pass`` or ``fail``.
    """
    if threshold is None:
        return CheckOutcome.MEASURED_ONLY
    value, limit = measured.value, threshold.limit
    satisfied = {
        Comparator.EQ: value == limit,
        Comparator.LE: value <= limit,
        Comparator.LT: value < limit,
        Comparator.GE: value >= limit,
        Comparator.GT: value > limit,
    }[threshold.comparator]
    return CheckOutcome.PASS if satisfied else CheckOutcome.FAIL


def derive_verdict(
    authority: CaptureAuthority,
    checks: tuple[BenchCheck, ...],
    replay_passed: bool | None,
) -> BenchVerdict:
    """Return the verdict a record's authority, checks and replay result produce.

    Parameters
    ----------
    authority : CaptureAuthority
        Whether the evaluated capture came from a live unit.
    checks : tuple of BenchCheck
        The evaluated checks.
    replay_passed : bool or None
        Whether the replay conformance receipt passed; ``None`` when no replay
        exists for the path yet.

    Returns
    -------
    BenchVerdict
        ``fail`` when the replay or any required check failed; ``incomplete``
        when no replay exists, the capture is synthetic, a required check is
        measured only or not measured, or no check is required; otherwise ``pass``.
    """
    required = [check for check in checks if check.required]
    if replay_passed is False or any(check.outcome is CheckOutcome.FAIL for check in required):
        return BenchVerdict.FAIL
    if (
        replay_passed is None
        or authority is CaptureAuthority.SYNTHETIC_FIXTURE
        or not required
        or any(
            check.outcome in (CheckOutcome.MEASURED_ONLY, CheckOutcome.NOT_MEASURED)
            for check in required
        )
    ):
        return BenchVerdict.INCOMPLETE
    return BenchVerdict.PASS


def device_session_capture_digest(capture: DeviceSessionCapture) -> str:
    """Return the canonical digest of a capture with its seal zeroed.

    Parameters
    ----------
    capture : DeviceSessionCapture
        The capture to digest.

    Returns
    -------
    str
        ``sha256:`` followed by 64 lowercase hexadecimal digits.
    """
    payload = capture.model_dump(mode="json", by_alias=True)
    payload["capture_sha256"] = ZERO_DIGEST
    return _digest(_canonical(payload))


def device_bench_record_digest(record: DeviceBenchRecord) -> str:
    """Return the canonical digest of a record with its seal and signature removed.

    Parameters
    ----------
    record : DeviceBenchRecord
        The record to digest.

    Returns
    -------
    str
        ``sha256:`` followed by 64 lowercase hexadecimal digits.
    """
    payload = record.model_dump(mode="json", by_alias=True)
    payload["record_sha256"] = ZERO_DIGEST
    payload["signature"] = None
    return _digest(_canonical(payload))


def device_unit_inventory_digest(entry: DeviceUnitInventory) -> str:
    """Return the canonical digest of an inventory entry with its seal zeroed.

    Parameters
    ----------
    entry : DeviceUnitInventory
        The entry to digest.

    Returns
    -------
    str
        ``sha256:`` followed by 64 lowercase hexadecimal digits.
    """
    payload = entry.model_dump(mode="json", by_alias=True)
    payload["entry_sha256"] = ZERO_DIGEST
    return _digest(_canonical(payload))


def canonical_device_bench_json(contract: DeviceBenchContract) -> str:
    """Return the recursively sorted compact UTF-8 JSON of a contract.

    Parameters
    ----------
    contract : DeviceSessionCapture, DeviceBenchRecord or DeviceUnitInventory
        The validated contract.

    Returns
    -------
    str
        Canonical JSON text.
    """
    return _canonical(contract.model_dump(mode="json", by_alias=True))


def parse_device_bench_contract(
    payload: str | bytes | Mapping[str, Any],
) -> DeviceBenchContract:
    """Parse and validate a capture, bench record or inventory entry; fail closed otherwise.

    Parameters
    ----------
    payload : str, bytes or Mapping
        JSON text or an already decoded JSON object.

    Returns
    -------
    DeviceSessionCapture, DeviceBenchRecord or DeviceUnitInventory
        The validated contract.

    Raises
    ------
    ValueError
        When the payload is not a JSON object or names an unsupported schema.
    pydantic.ValidationError
        When the contract fails validation.
    """
    data = json.loads(payload) if isinstance(payload, str | bytes) else dict(payload)
    if not isinstance(data, dict):
        raise ValueError("device bench contract must be a JSON object")
    schema = data.get("schema")
    if schema == DEVICE_SESSION_CAPTURE_SCHEMA_V1:
        return DeviceSessionCapture.model_validate(data)
    if schema == DEVICE_BENCH_RECORD_SCHEMA_V1:
        return DeviceBenchRecord.model_validate(data)
    if schema == DEVICE_UNIT_INVENTORY_SCHEMA_V1:
        return DeviceUnitInventory.model_validate(data)
    raise ValueError(f"unsupported device bench schema: {schema!r}")


def _canonical(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _digest(canonical: str) -> str:
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()
