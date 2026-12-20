# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actuation Intent and Intervention IR Contracts
"""Python boundary for versioned actuation intent and intervention IR.

The models mirror ``fluctara_types::actuation``. Rust remains the semantic
authority; this module validates Python/API compiler inputs and outputs without
claiming device support, successful delivery, human safety, clinical evidence,
regulatory clearance, or release readiness. Unknown modalities can survive an
intent only with an explicit fail-closed behavior and can enter IR only as
route-free non-actuating artifacts.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from enum import StrEnum
from itertools import pairwise
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from fluctara.contracts.frames import TimePoint

ACTUATION_INTENT_SCHEMA_V1 = "fluctara.actuation-intent.v1"
INTERVENTION_IR_SCHEMA_V1 = "fluctara.intervention-ir.v1"
MAX_WIRE_INTEGER = 9_007_199_254_740_991
SUPPORTED_MODALITIES_V1 = frozenset(
    {
        "audio_air",
        "audio_bone",
        "visual_display",
        "optical_emitter",
        "tactile_local",
        "vibration_hand_arm",
        "vibration_whole_body",
        "vestibular_motion",
        "thermal_contact",
        "electrical_surface",
        "ultrasound_active",
        "rf_active",
        "active_sensing",
    }
)

MAX_CHANNELS = 256
MAX_CONSTRAINTS = 256
MAX_POLICY_REFS = 32
MAX_POLICY_ITEMS = 64
MAX_ENVELOPE_POINTS = 4_096
MAX_SEGMENTS = 4_096
MAX_LIMITS = 64
MAX_ROUTE_CHANNELS = 64
MAX_COUPLING_GROUPS = 256
MAX_EXTENSIONS = 64
MAX_EXTENSION_DEPTH = 8
MAX_EXTENSION_NODES = 4_096

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[^\x00-\x1f\x7f-\x9f]+$"),
]
Digest = Annotated[
    str,
    Field(min_length=1, max_length=256, pattern=r"^[^\x00-\x1f\x7f-\x9f]+$"),
]


class UnsupportedModalityBehavior(StrEnum):
    """Compiler behavior for modalities unknown to the current contract."""

    REJECT = "reject"
    NON_ACTUATING_ARTIFACT = "non_actuating_artifact"


class DeliveryMode(StrEnum):
    """Whether an IR channel can command physical output."""

    LIVE_OUTPUT = "live_output"
    NON_ACTUATING_ARTIFACT = "non_actuating_artifact"


class QualificationState(StrEnum):
    """Qualification vocabulary copied from the governing safety policy."""

    PASSIVE_READ_ONLY = "passive_read_only"
    QUALIFIED_OUTPUT = "qualified_output"
    CONSTRAINED_OUTPUT = "constrained_output"
    UNQUALIFIED_OUTPUT = "unqualified_output"


class LimitCertainty(StrEnum):
    """Provenance certainty for one physical limit."""

    NORMATIVE_LIMIT = "normative_limit"
    EXTERNAL_REFERENCE_NOT_PRODUCT_LIMIT = "external_reference_not_product_limit"
    QUALIFIED_DEVICE_PROFILE = "qualified_device_profile"
    EMPIRICAL_LOCAL_BOUND = "empirical_local_bound"
    UNKNOWN = "unknown"


class EnvelopeInterpolation(StrEnum):
    """Interpolation between normalized intent envelope points."""

    STEP = "step"
    LINEAR = "linear"


class StrictModel(BaseModel):
    """Base for nested v1 records whose keys are closed."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class SafetyPolicyReference(StrictModel):
    """Immutable reference to a versioned policy and exact rule identifiers."""

    reference_id: Identifier
    policy_id: Identifier
    policy_version: Identifier
    policy_digest: Digest
    rule_ids: list[Identifier] = Field(min_length=1, max_length=MAX_POLICY_ITEMS)

    @model_validator(mode="after")
    def validate_rule_ids(self) -> SafetyPolicyReference:
        """Reject duplicate rule references."""
        _require_unique("policy rule_ids", self.rule_ids)
        return self


class ActuationSite(StrictModel):
    """Open body, object, or environment placement descriptor."""

    site_id: Identifier
    laterality: Identifier | None = None
    placement: Identifier | None = None
    reference_frame: Identifier | None = None

    def rejects_electrical_route(self) -> bool:
        """Return whether the site expresses a forbidden electrical route."""
        values = (self.site_id, self.placement or "")
        return any(
            forbidden in value.casefold()
            for value in values
            for forbidden in ("transthoracic", "transcerebral")
        )


class PhysicalQuantity(StrictModel):
    """Finite physical scalar with an explicit UCUM unit."""

    value: Annotated[float, Field(allow_inf_nan=False)]
    unit_ucum: Identifier


class IntensityRange(StrictModel):
    """Requested physical range; it is not a qualified safety envelope."""

    minimum: PhysicalQuantity
    nominal: PhysicalQuantity
    maximum: PhysicalQuantity

    @model_validator(mode="after")
    def validate_bounds(self) -> IntensityRange:
        """Require matching units and ordered requested values."""
        units = {self.minimum.unit_ucum, self.nominal.unit_ucum, self.maximum.unit_ucum}
        if len(units) != 1 or not (self.minimum.value <= self.nominal.value <= self.maximum.value):
            raise ValueError("intensity bounds are unordered or dimensionally incompatible")
        return self


class EnvelopePoint(StrictModel):
    """One normalized point in a requested channel envelope."""

    offset_ns: Annotated[int, Field(ge=0, le=MAX_WIRE_INTEGER)]
    scale: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class IntensityEnvelope(StrictModel):
    """Bounded normalized envelope applied to requested intensity."""

    interpolation: EnvelopeInterpolation
    points: list[EnvelopePoint] = Field(
        min_length=2,
        max_length=MAX_ENVELOPE_POINTS,
    )

    def validate_duration(self, duration_ns: int) -> None:
        """Require zero origin, strict ordering, and bounded offsets."""
        if self.points[0].offset_ns != 0:
            raise ValueError("envelope must start at offset zero")
        if any(first.offset_ns >= second.offset_ns for first, second in pairwise(self.points)):
            raise ValueError("envelope offsets must increase strictly")
        if self.points[-1].offset_ns > duration_ns:
            raise ValueError("envelope exceeds contract duration")


class IntentConstraint(StrictModel):
    """Requested physical bound linked to one safety-policy reference."""

    constraint_id: Identifier
    quantity_id: Identifier
    unit_ucum: Identifier
    minimum: Annotated[float, Field(allow_inf_nan=False)] | None = None
    maximum: Annotated[float, Field(allow_inf_nan=False)] | None = None
    policy_ref_id: Identifier

    @model_validator(mode="after")
    def validate_bounds(self) -> IntentConstraint:
        """Require at least one finite bound and preserve ordering."""
        _validate_optional_bounds(self.minimum, self.maximum)
        return self


class IntentChannel(StrictModel):
    """One logical requested output channel."""

    channel_id: Identifier
    modality_id: Identifier
    emitted_energy_modality_id: Identifier | None = None
    site: ActuationSite
    intensity: IntensityRange
    envelope: IntensityEnvelope
    constraint_refs: list[Identifier] = Field(max_length=MAX_CONSTRAINTS)

    @model_validator(mode="after")
    def validate_modality(self) -> IntentChannel:
        """Validate active-sensing emission and forbidden electrical sites."""
        _validate_energy_modality(self.modality_id, self.emitted_energy_modality_id)
        _require_unique("channel constraint_refs", self.constraint_refs)
        if self.modality_id == "electrical_surface" and self.site.rejects_electrical_route():
            raise ValueError(
                "electrical surface cannot use transthoracic or transcerebral placement"
            )
        return self


class ActuationIntent(BaseModel):
    """Modality-neutral request compiled later against capabilities and policy."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    contract_type: Literal["actuation_intent"]
    schema_id: Literal["fluctara.actuation-intent.v1"] = Field(alias="schema")
    intent_id: Identifier
    programme_id: Identifier
    requested_start: TimePoint
    duration_ns: Annotated[int, Field(gt=0, le=MAX_WIRE_INTEGER)]
    unsupported_modality_behavior: UnsupportedModalityBehavior
    policy_refs: list[SafetyPolicyReference] = Field(
        min_length=1,
        max_length=MAX_POLICY_REFS,
    )
    channels: list[IntentChannel] = Field(min_length=1, max_length=MAX_CHANNELS)
    constraints: list[IntentConstraint] = Field(max_length=MAX_CONSTRAINTS)

    @model_validator(mode="after")
    def validate_intent(self) -> ActuationIntent:
        """Validate references, envelopes, uniqueness, and bounded extensions."""
        policy_ids = _unique_set(
            "policy reference_id",
            [policy.reference_id for policy in self.policy_refs],
        )
        _validate_time_point(self.requested_start)
        constraint_ids = _unique_set(
            "constraint_id",
            [constraint.constraint_id for constraint in self.constraints],
        )
        _require_unique("intent channel_id", [channel.channel_id for channel in self.channels])
        for constraint in self.constraints:
            _require_reference("constraint policy_ref_id", policy_ids, constraint.policy_ref_id)
        for channel in self.channels:
            channel.envelope.validate_duration(self.duration_ns)
            for reference in channel.constraint_refs:
                _require_reference("channel constraint_ref", constraint_ids, reference)
        _validate_extensions(self.__pydantic_extra__ or {})
        return self

    def unsupported_modalities(self) -> list[str]:
        """Return sorted unique modalities unavailable for v1 live output."""
        return sorted(
            {
                channel.modality_id
                for channel in self.channels
                if channel.modality_id not in SUPPORTED_MODALITIES_V1
            }
        )


class CompilerIdentity(StrictModel):
    """Exact compiler identity and source/configuration digests."""

    compiler_id: Identifier
    compiler_version: Identifier
    configuration_digest: Digest
    source_intent_digest: Digest


class InterventionTiming(StrictModel):
    """Deterministic timing window for the complete IR."""

    start: TimePoint
    duration_ns: Annotated[int, Field(gt=0, le=MAX_WIRE_INTEGER)]


class RouteTarget(StrictModel):
    """Qualified physical route for one live IR channel."""

    device_profile_id: Identifier
    setup_profile_id: Identifier
    actuator_id: Identifier
    physical_channel_ids: list[Identifier] = Field(
        min_length=1,
        max_length=MAX_ROUTE_CHANNELS,
    )
    calibration_ref: Identifier

    @model_validator(mode="after")
    def validate_channels(self) -> RouteTarget:
        """Reject duplicate physical channel identities."""
        _require_unique("physical_channel_ids", self.physical_channel_ids)
        return self


class SafetyLimit(StrictModel):
    """One source-backed physical limit applied to a channel quantity."""

    limit_id: Identifier
    quantity_id: Identifier
    unit_ucum: Identifier
    minimum: Annotated[float, Field(allow_inf_nan=False)] | None = None
    maximum: Annotated[float, Field(allow_inf_nan=False)] | None = None
    certainty: LimitCertainty
    policy_ref_id: Identifier
    source_refs: list[Identifier] = Field(max_length=MAX_POLICY_ITEMS)

    @model_validator(mode="after")
    def validate_limit(self) -> SafetyLimit:
        """Require ordered bounds and unique evidence-source references."""
        _validate_optional_bounds(self.minimum, self.maximum)
        _require_unique("limit source_refs", self.source_refs)
        return self

    def covers(self, segment: CommandSegment) -> bool:
        """Return whether this limit covers a same-unit command target."""
        return (
            self.quantity_id == segment.quantity_id
            and self.unit_ucum == segment.target.unit_ucum
            and (self.minimum is None or segment.target.value >= self.minimum)
            and (self.maximum is None or segment.target.value <= self.maximum)
        )


class CommandSegment(StrictModel):
    """Exact, non-overlapping command segment for one physical quantity."""

    segment_id: Identifier
    offset_ns: Annotated[int, Field(ge=0, le=MAX_WIRE_INTEGER)]
    duration_ns: Annotated[int, Field(gt=0, le=MAX_WIRE_INTEGER)]
    quantity_id: Identifier
    target: PhysicalQuantity


class InterventionChannel(StrictModel):
    """One deterministic low-level output or route-free artifact channel."""

    channel_id: Identifier
    modality_id: Identifier
    emitted_energy_modality_id: Identifier | None = None
    site: ActuationSite
    delivery_mode: DeliveryMode
    qualification_state: QualificationState
    route: RouteTarget | None
    command_ttl_ns: Annotated[int, Field(gt=0, le=MAX_WIRE_INTEGER)] | None
    stop_group_id: Identifier
    safety_policy_ref_ids: list[Identifier] = Field(
        min_length=1,
        max_length=MAX_POLICY_REFS,
    )
    limits: list[SafetyLimit] = Field(max_length=MAX_LIMITS)
    segments: list[CommandSegment] = Field(min_length=1, max_length=MAX_SEGMENTS)

    @model_validator(mode="after")
    def validate_channel(self) -> InterventionChannel:
        """Validate modality, route mode, qualification, and local identities."""
        _validate_energy_modality(self.modality_id, self.emitted_energy_modality_id)
        if self.modality_id == "electrical_surface" and self.site.rejects_electrical_route():
            raise ValueError(
                "electrical surface cannot use transthoracic or transcerebral placement"
            )
        _require_unique("channel safety_policy_ref_ids", self.safety_policy_ref_ids)
        _require_unique("limit_id", [limit.limit_id for limit in self.limits])
        _require_unique("segment_id", [segment.segment_id for segment in self.segments])
        supported = self.modality_id in SUPPORTED_MODALITIES_V1
        if self.delivery_mode is DeliveryMode.LIVE_OUTPUT:
            qualified = self.qualification_state in {
                QualificationState.QUALIFIED_OUTPUT,
                QualificationState.CONSTRAINED_OUTPUT,
            }
            limits_valid = bool(self.limits) and all(
                limit.certainty is not LimitCertainty.UNKNOWN for limit in self.limits
            )
            if not all((supported, qualified, self.route is not None, limits_valid)):
                raise ValueError("live output requires supported qualified route and limits")
        elif any(
            (
                self.route is not None,
                self.command_ttl_ns is not None,
                self.qualification_state is not QualificationState.UNQUALIFIED_OUTPUT,
            )
        ):
            raise ValueError("non-actuating artifact must be unqualified and route-free")
        return self

    def validate_schedule(self, duration_ns: int) -> None:
        """Validate deterministic order, duration, and live-limit coverage."""
        for first, second in pairwise(self.segments):
            if first.offset_ns + first.duration_ns > second.offset_ns:
                raise ValueError("command segments overlap or are unordered")
        if any(segment.offset_ns + segment.duration_ns > duration_ns for segment in self.segments):
            raise ValueError("command segment exceeds intervention duration")
        if self.delivery_mode is DeliveryMode.LIVE_OUTPUT and any(
            not any(limit.covers(segment) for limit in self.limits) for segment in self.segments
        ):
            raise ValueError("live command target lacks a same-unit safety limit")


class CouplingGroup(StrictModel):
    """Stop topology and qualification for a channel combination."""

    group_id: Identifier
    channel_ids: list[Identifier] = Field(min_length=1, max_length=MAX_CHANNELS)
    combination_profile_id: Identifier | None
    stop_together: bool

    @model_validator(mode="after")
    def validate_channels(self) -> CouplingGroup:
        """Reject duplicate channel assignments within the group."""
        _require_unique("coupling channel_ids", self.channel_ids)
        return self


class InterventionIR(BaseModel):
    """Deterministic low-level intervention representation."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    contract_type: Literal["intervention_ir"]
    schema_id: Literal["fluctara.intervention-ir.v1"] = Field(alias="schema")
    ir_id: Identifier
    source_intent_id: Identifier
    timing: InterventionTiming
    compiler: CompilerIdentity
    policy_refs: list[SafetyPolicyReference] = Field(
        min_length=1,
        max_length=MAX_POLICY_REFS,
    )
    channels: list[InterventionChannel] = Field(min_length=1, max_length=MAX_CHANNELS)
    coupling_groups: list[CouplingGroup] = Field(
        min_length=1,
        max_length=MAX_COUPLING_GROUPS,
    )

    @model_validator(mode="after")
    def validate_ir(self) -> InterventionIR:
        """Validate policy references, routes, schedules, and coupling topology."""
        policy_ids = _unique_set(
            "policy reference_id",
            [policy.reference_id for policy in self.policy_refs],
        )
        _validate_time_point(self.timing.start)
        channel_ids = _unique_set(
            "intervention channel_id",
            [channel.channel_id for channel in self.channels],
        )
        _require_unique("coupling group_id", [group.group_id for group in self.coupling_groups])
        endpoints: set[tuple[str, str, str]] = set()
        channel_by_id = {channel.channel_id: channel for channel in self.channels}
        for channel in self.channels:
            channel.validate_schedule(self.timing.duration_ns)
            for reference in channel.safety_policy_ref_ids:
                _require_reference("channel safety_policy_ref_id", policy_ids, reference)
            for limit in channel.limits:
                _require_reference("limit policy_ref_id", policy_ids, limit.policy_ref_id)
            if channel.route is not None:
                for physical_channel in channel.route.physical_channel_ids:
                    endpoint = (
                        channel.route.device_profile_id,
                        channel.route.actuator_id,
                        physical_channel,
                    )
                    if endpoint in endpoints:
                        raise ValueError("physical route endpoints must be unique")
                    endpoints.add(endpoint)

        assigned: set[str] = set()
        for group in self.coupling_groups:
            modalities: set[str] = set()
            for channel_id in group.channel_ids:
                _require_reference("coupling channel_id", channel_ids, channel_id)
                if channel_id in assigned:
                    raise ValueError("channel belongs to more than one coupling group")
                assigned.add(channel_id)
                channel = channel_by_id[channel_id]
                if channel.stop_group_id != group.group_id:
                    raise ValueError("channel stop group does not match coupling group")
                modalities.add(channel.modality_id)
            if len(modalities) > 1 and (
                group.combination_profile_id is None or not group.stop_together
            ):
                raise ValueError("mixed coupling requires a profile and stop-together behavior")
        if assigned != channel_ids:
            raise ValueError("every intervention channel must belong to one coupling group")
        _validate_extensions(self.__pydantic_extra__ or {})
        return self


type ActuationContract = Annotated[
    ActuationIntent | InterventionIR,
    Field(discriminator="contract_type"),
]
_ACTUATION_ADAPTER: TypeAdapter[ActuationContract] = TypeAdapter(ActuationContract)


def parse_actuation_contract(data: Mapping[str, Any] | str | bytes) -> ActuationContract:
    """Parse and validate one v1 intent or IR while preserving bounded extras.

    Parameters
    ----------
    data : Mapping[str, Any] | str | bytes
        JSON bytes/string or a mapping at the trust boundary.

    Returns
    -------
    ActuationContract
        A validated v1 actuation contract.
    """
    if isinstance(data, (str, bytes)):
        return _ACTUATION_ADAPTER.validate_json(data)
    return _ACTUATION_ADAPTER.validate_python(data)


def _validate_energy_modality(modality_id: str, emitted: str | None) -> None:
    """Require active sensing to identify one supported emitted-energy route."""
    if modality_id == "active_sensing":
        if emitted is None or emitted == "active_sensing" or emitted not in SUPPORTED_MODALITIES_V1:
            raise ValueError("active sensing must name one supported emitted-energy modality")
    elif emitted is not None:
        raise ValueError("emitted-energy modality is valid only for active sensing")


def _validate_time_point(time: TimePoint) -> None:
    """Reject integers that JavaScript cannot round trip exactly."""
    values = [time.ticks, time.uncertainty_ns]
    if time.sequence is not None:
        values.append(time.sequence)
    if any(value > MAX_WIRE_INTEGER for value in values):
        raise ValueError("scientific time exceeds the cross-runtime exact-integer maximum")


def _validate_optional_bounds(minimum: float | None, maximum: float | None) -> None:
    """Require one or two ordered bounds."""
    if minimum is None and maximum is None:
        raise ValueError("at least one bound is required")
    if minimum is not None and maximum is not None and minimum > maximum:
        raise ValueError("minimum cannot exceed maximum")


def _require_unique(field: str, values: list[str]) -> None:
    """Reject duplicate identifiers in a bounded list."""
    if len(set(values)) != len(values):
        raise ValueError(f"duplicate identifier in {field}")


def _unique_set(field: str, values: list[str]) -> set[str]:
    """Return a set after rejecting duplicate identifiers."""
    _require_unique(field, values)
    return set(values)


def _require_reference(field: str, values: set[str], reference: str) -> None:
    """Require an object-local reference to resolve."""
    if reference not in values:
        raise ValueError(f"unresolved reference in {field}")


def _validate_extensions(extras: Mapping[str, Any]) -> None:
    """Bound top-level unknown fields recursively while preserving values."""
    if len(extras) > MAX_EXTENSIONS:
        raise ValueError("too many extension fields")
    nodes = [0]
    for key, value in extras.items():
        _validate_extension_key(key)
        _count_extension(value, depth=1, nodes=nodes)


def _count_extension(value: Any, *, depth: int, nodes: list[int]) -> None:
    """Count JSON-compatible extension nodes and reject excessive complexity."""
    if depth > MAX_EXTENSION_DEPTH:
        raise ValueError("extension data exceeds complexity bounds")
    nodes[0] += 1
    if nodes[0] > MAX_EXTENSION_NODES:
        raise ValueError("extension data exceeds complexity bounds")
    if value is None or isinstance(value, (bool, int, str)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("extension number must be finite")
        return
    if isinstance(value, list):
        for item in value:
            _count_extension(item, depth=depth + 1, nodes=nodes)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            _validate_extension_key(key)
            _count_extension(item, depth=depth + 1, nodes=nodes)
        return
    raise ValueError("extensions must contain JSON-compatible values")


def _validate_extension_key(key: object) -> None:
    """Apply the cross-runtime identifier bound to extension object keys."""
    if (
        not isinstance(key, str)
        or not key
        or len(key) > 128
        or any(ord(character) < 32 or 127 <= ord(character) <= 159 for character in key)
    ):
        raise ValueError("invalid extension key")


def canonical_contract_json(contract: ActuationContract) -> str:
    """Serialize a validated contract with stable keys for digesting and replay.

    Parameters
    ----------
    contract : ActuationContract
        A validated intent or IR.

    Returns
    -------
    str
        Compact JSON with sorted object keys and wire aliases.
    """
    return json.dumps(
        contract.model_dump(mode="json", by_alias=True),
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


TACTILE_PROFILE_SCHEMA_V1: Literal["fluctara.tactile-profile.v1"] = "fluctara.tactile-profile.v1"
TACTILE_MIN_HZ = 25.0
TACTILE_MAX_HZ = 80.0
TACTILE_CEILING_DBFS = -12.0
TACTILE_CEILING_GAIN = 10.0 ** (TACTILE_CEILING_DBFS / 20.0)
RESONANCE_DAMPING_GAIN_DB = -3.0
RESONANCE_DAMPING_Q = 2.0
ISO_2631_EAV_A8_M_S2 = 0.5
ISO_2631_ELV_A8_M_S2 = 1.15
ISO_2631_EAV_VDV_M_S175 = 9.1
ISO_2631_ELV_VDV_M_S175 = 21.0
ISO_5349_EAV_A8_M_S2 = 2.5
ISO_5349_ELV_A8_M_S2 = 5.0
MAX_BONE_CONDUCTION_DELAY_MS = 20.0
MIN_BONE_CONDUCTION_TRIM_DB = -24.0
TACTILE_MODALITIES_V1 = frozenset(
    {"tactile_local", "vibration_whole_body", "vibration_hand_arm", "audio_bone"}
)

_SOURCE_UNPUBLISHED = "unpublished_by_manufacturer"
_SOURCE_FLUCTARA_SAFETY = (
    "Fluctara published safety envelope (25–80 Hz passband, -12 dBFS hard ceiling)"
)
_SOURCE_WOOJER_STRAP_4 = "Woojer official technical specifications (woojer.com, Strap 4)"
_SOURCE_WOOJER_VEST_4 = "Woojer official technical specifications (woojer.com, Vest 4)"
_SOURCE_WOOJER_MAT = "Woojer official technical specifications (woojer.com, Woojer Mat)"
_SOURCE_SUBPAC_X1 = "SUBPAC official technical specifications (subpac.com, X1)"
_SOURCE_DAYTON_BST1 = (
    "Dayton Audio BST-1 official datasheet (daytonaudio.com, High Power Pro Tactile Bass Shaker)"
)
_SOURCE_DAYTON_TT25_8 = (
    "Dayton Audio TT25-8 official datasheet"
    " (daytonaudio.com, Puck Tactile Transducer Mini Bass Shaker 8 Ohm)"
)
_SOURCE_DAYTON_TT25_16 = (
    "Dayton Audio TT25-16 official datasheet"
    " (daytonaudio.com, Puck Tactile Transducer Mini Bass Shaker 16 Ohm)"
)
_SOURCE_CLARK_TST209 = "Clark Synthesis TST209 official specification sheet (clarksynthesis.com)"
_SOURCE_CLARK_TST239 = (
    "Clark Synthesis TST239 Silver official specification sheet (clarksynthesis.com)"
)
_SOURCE_CLARK_TST429 = (
    "Clark Synthesis TST429 Platinum official specification sheet (clarksynthesis.com)"
)
_SOURCE_BUTTKICKER_LFE = (
    "ButtKicker LFE official product manual and specifications (thebuttkicker.com)"
)
_SOURCE_BUTTKICKER_MINI_LFE = (
    "ButtKicker Mini LFE official technical specifications (thebuttkicker.com)"
)
_SOURCE_BUTTKICKER_GAMER_PLUS = (
    "ButtKicker Gamer PLUS official technical specifications (thebuttkicker.com)"
)
_SOURCE_SENSIKS_POD = (
    "Sensiks Sensory Reality Pod official documentation"
    " (sensiks.com; electroacoustic parameters unpublished)"
)
_SOURCE_RAZER_FREYJA = (
    "Razer Freyja HD Haptic Gaming Cushion official technical specifications (razer.com)"
)
_SOURCE_SHOKZ_OPENRUN_PRO_2 = (
    "Shokz OpenRun Pro 2 official technical specifications"
    " (shokz.com, DualPitch bone + air conduction)"
)


class SpecProvenance(StrEnum):
    """Provenance classification for a transducer hardware specification scalar."""

    MANUFACTURER_PUBLISHED = "manufacturer_published"
    NORMATIVE_STANDARD = "normative_standard"
    FLUCTARA_SAFETY_ENVELOPE = "fluctara_safety_envelope"
    UNKNOWN = "unknown"


class VibrationWeighting(StrEnum):
    """Normative human-vibration frequency-weighting curve identifier."""

    ISO_2631_WK = "iso_2631_wk"
    ISO_2631_WD = "iso_2631_wd"
    ISO_5349_WH = "iso_5349_wh"


class ProvenanceScalarSpec(BaseModel):
    """Hardware specification value paired with explicit provenance and primary source."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    value: float | None = None
    unit: Identifier
    provenance: SpecProvenance
    source: Annotated[str, Field(min_length=1, max_length=256)]

    @model_validator(mode="after")
    def _validate_provenance(self) -> ProvenanceScalarSpec:
        if self.provenance is SpecProvenance.UNKNOWN:
            if self.value is not None or self.source != _SOURCE_UNPUBLISHED:
                raise ValueError("unknown provenance requires value=None and unpublished source")
            return self
        if self.value is None or not math.isfinite(self.value):
            raise ValueError("published provenance requires a finite numeric value")
        if self.source == _SOURCE_UNPUBLISHED:
            raise ValueError("published provenance requires an explicit primary source")
        return self


class SomaticScreenAttestation(BaseModel):
    """Four-item per-session somatic contraindication screen (never persisted)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    no_pacemaker_or_implant: bool = False
    no_acute_thrombosis: bool = False
    not_pregnant: bool = False
    intact_contact_skin: bool = False

    def is_complete(self) -> bool:
        """Return ``True`` only when all four somatic contraindication checks are confirmed."""
        return (
            self.no_pacemaker_or_implant
            and self.no_acute_thrombosis
            and self.not_pregnant
            and self.intact_contact_skin
        )

    def require_complete(self) -> None:
        """Raise ``ValueError`` if any of the four somatic screening checks is unconfirmed."""
        if not self.is_complete():
            raise ValueError("all four somatic contraindication screening checks must be confirmed")


class VibrationDoseEnvelopeSpec(BaseModel):
    """Normative ISO 2631-1 / ISO 5349-1 vibration-dose envelope bound to one transducer."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    weighting: VibrationWeighting
    eav_a8_m_s2: float
    elv_a8_m_s2: float
    calibration_m_s2_per_fs: float | None = None

    @model_validator(mode="after")
    def _validate_envelope(self) -> VibrationDoseEnvelopeSpec:
        if (
            not math.isfinite(self.eav_a8_m_s2)
            or not math.isfinite(self.elv_a8_m_s2)
            or self.eav_a8_m_s2 <= 0.0
            or self.elv_a8_m_s2 <= self.eav_a8_m_s2
        ):
            raise ValueError("vibration dose envelope requires 0 < eav_a8_m_s2 < elv_a8_m_s2")
        normative_elv = (
            ISO_5349_ELV_A8_M_S2
            if self.weighting is VibrationWeighting.ISO_5349_WH
            else ISO_2631_ELV_A8_M_S2
        )
        if self.elv_a8_m_s2 > normative_elv:
            raise ValueError("elv_a8_m_s2 cannot exceed normative EU Directive 2002/44/EC ELV")
        if self.calibration_m_s2_per_fs is not None and (
            not math.isfinite(self.calibration_m_s2_per_fs) or self.calibration_m_s2_per_fs <= 0.0
        ):
            raise ValueError("calibration_m_s2_per_fs must be finite and positive when supplied")
        return self


class BoneConductionRouteSpec(BaseModel):
    """Air+bone phase-alignment routing contract over strictly disjoint channel pairs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    air_channels: tuple[int, int] = (0, 1)
    bone_channels: tuple[int, int] = (2, 3)
    bone_delay_ms: float = 0.0
    bone_trim_db: float = 0.0
    invert_bone_polarity: bool = False
    delay_certainty: LimitCertainty = LimitCertainty.UNKNOWN

    @model_validator(mode="after")
    def _validate_route(self) -> BoneConductionRouteSpec:
        air_set = set(self.air_channels)
        bone_set = set(self.bone_channels)
        if (
            len(air_set) != 2
            or len(bone_set) != 2
            or min(air_set | bone_set) < 0
            or air_set & bone_set
        ):
            raise ValueError("air_channels and bone_channels must be non-negative disjoint pairs")
        if (
            not math.isfinite(self.bone_delay_ms)
            or self.bone_delay_ms < 0.0
            or self.bone_delay_ms > MAX_BONE_CONDUCTION_DELAY_MS
        ):
            raise ValueError("bone_delay_ms must lie within [0.0, 20.0]")
        if (
            not math.isfinite(self.bone_trim_db)
            or self.bone_trim_db > 0.0
            or self.bone_trim_db < MIN_BONE_CONDUCTION_TRIM_DB
        ):
            raise ValueError("bone_trim_db must lie within [-24.0, 0.0]")
        return self


class TactileTransducerProfileSpec(BaseModel):
    """Validated primary-source vibroacoustic transducer calibration profile contract."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_id: Literal["fluctara.tactile-profile.v1"] = Field(
        default=TACTILE_PROFILE_SCHEMA_V1,
        alias="schema",
    )
    profile_id: Identifier
    manufacturer: Identifier
    model: Identifier
    modality_id: Identifier
    default_weighting: VibrationWeighting
    supports_air_bone_routing: bool = False
    single_safety_scale_point: Literal[True] = True
    published_min_hz: ProvenanceScalarSpec
    published_max_hz: ProvenanceScalarSpec
    resonance_hz: ProvenanceScalarSpec
    resonance_q: ProvenanceScalarSpec
    impedance_ohm: ProvenanceScalarSpec
    continuous_power_w: ProvenanceScalarSpec
    transducer_count: ProvenanceScalarSpec
    excursion_limit_mm: ProvenanceScalarSpec
    sensitivity_m_s2_per_fs: ProvenanceScalarSpec
    air_sensitivity_db: ProvenanceScalarSpec
    bone_sensitivity_db: ProvenanceScalarSpec
    air_bone_delay_delta_ms: ProvenanceScalarSpec
    effective_min_hz: float
    effective_max_hz: float
    resonance_notch_hz: float | None = None
    resonance_notch_gain_db: float = 0.0
    resonance_notch_q: float = RESONANCE_DAMPING_Q
    ceiling_dbfs: float = TACTILE_CEILING_DBFS
    dose_envelope: VibrationDoseEnvelopeSpec
    primary_source: Annotated[str, Field(min_length=1, max_length=256)]

    @model_validator(mode="after")
    def _validate_profile(self) -> TactileTransducerProfileSpec:
        if self.modality_id not in TACTILE_MODALITIES_V1:
            raise ValueError("modality_id must be a supported tactile or bone-conduction modality")
        if (
            not math.isfinite(self.effective_min_hz)
            or not math.isfinite(self.effective_max_hz)
            or self.effective_min_hz < TACTILE_MIN_HZ
            or self.effective_max_hz > TACTILE_MAX_HZ
            or self.effective_min_hz >= self.effective_max_hz
        ):
            raise ValueError("effective passband must lie strictly within [25.0, 80.0] Hz")
        if not math.isfinite(self.ceiling_dbfs) or self.ceiling_dbfs > TACTILE_CEILING_DBFS:
            raise ValueError("ceiling_dbfs cannot exceed -12.0 dBFS")
        if not math.isfinite(self.resonance_notch_gain_db) or self.resonance_notch_gain_db > 0.0:
            raise ValueError("resonance_notch_gain_db must be passive (<= 0.0 dB)")
        if self.resonance_notch_hz is not None and (
            self.resonance_hz.provenance is not SpecProvenance.MANUFACTURER_PUBLISHED
            or self.resonance_notch_hz < self.effective_min_hz
            or self.resonance_notch_hz > self.effective_max_hz
        ):
            raise ValueError(
                "resonance_notch_hz requires a manufacturer-published resonance inside the passband"
            )
        return self


def _pub(value: float, unit: str, source: str) -> ProvenanceScalarSpec:
    return ProvenanceScalarSpec(
        value=value,
        unit=unit,
        provenance=SpecProvenance.MANUFACTURER_PUBLISHED,
        source=source,
    )


def _env(value: float, unit: str) -> ProvenanceScalarSpec:
    return ProvenanceScalarSpec(
        value=value,
        unit=unit,
        provenance=SpecProvenance.FLUCTARA_SAFETY_ENVELOPE,
        source=_SOURCE_FLUCTARA_SAFETY,
    )


def _unk(unit: str) -> ProvenanceScalarSpec:
    return ProvenanceScalarSpec(
        value=None,
        unit=unit,
        provenance=SpecProvenance.UNKNOWN,
        source=_SOURCE_UNPUBLISHED,
    )


def _make_tactile_profile(
    *,
    profile_id: str,
    manufacturer: str,
    model: str,
    modality_id: str,
    default_weighting: VibrationWeighting,
    primary_source: str,
    published_min_hz: ProvenanceScalarSpec,
    published_max_hz: ProvenanceScalarSpec,
    resonance_hz: ProvenanceScalarSpec | None = None,
    impedance_ohm: ProvenanceScalarSpec | None = None,
    continuous_power_w: ProvenanceScalarSpec | None = None,
    transducer_count: ProvenanceScalarSpec | None = None,
    supports_air_bone_routing: bool = False,
    air_sensitivity_db: ProvenanceScalarSpec | None = None,
    bone_sensitivity_db: ProvenanceScalarSpec | None = None,
) -> TactileTransducerProfileSpec:
    res = resonance_hz or _unk("Hz")
    eff_min = (
        published_min_hz.value
        if published_min_hz.value is not None
        and TACTILE_MIN_HZ < published_min_hz.value < TACTILE_MAX_HZ
        else TACTILE_MIN_HZ
    )
    eff_max = (
        published_max_hz.value
        if published_max_hz.value is not None and eff_min < published_max_hz.value < TACTILE_MAX_HZ
        else TACTILE_MAX_HZ
    )
    notch_hz = (
        res.value
        if res.provenance is SpecProvenance.MANUFACTURER_PUBLISHED
        and res.value is not None
        and eff_min <= res.value <= eff_max
        else None
    )
    eav, elv = (
        (ISO_5349_EAV_A8_M_S2, ISO_5349_ELV_A8_M_S2)
        if default_weighting is VibrationWeighting.ISO_5349_WH
        else (ISO_2631_EAV_A8_M_S2, ISO_2631_ELV_A8_M_S2)
    )
    return TactileTransducerProfileSpec(
        profile_id=profile_id,
        manufacturer=manufacturer,
        model=model,
        modality_id=modality_id,
        default_weighting=default_weighting,
        supports_air_bone_routing=supports_air_bone_routing,
        published_min_hz=published_min_hz,
        published_max_hz=published_max_hz,
        resonance_hz=res,
        resonance_q=_unk("ratio"),
        impedance_ohm=impedance_ohm or _unk("ohm"),
        continuous_power_w=continuous_power_w or _unk("W"),
        transducer_count=transducer_count or _unk("count"),
        excursion_limit_mm=_unk("mm"),
        sensitivity_m_s2_per_fs=_unk("m/s2/FS"),
        air_sensitivity_db=air_sensitivity_db or _unk("dB"),
        bone_sensitivity_db=bone_sensitivity_db or _unk("dB"),
        air_bone_delay_delta_ms=_unk("ms"),
        effective_min_hz=eff_min,
        effective_max_hz=eff_max,
        resonance_notch_hz=notch_hz,
        resonance_notch_gain_db=RESONANCE_DAMPING_GAIN_DB if notch_hz is not None else 0.0,
        dose_envelope=VibrationDoseEnvelopeSpec(
            weighting=default_weighting,
            eav_a8_m_s2=eav,
            elv_a8_m_s2=elv,
        ),
        primary_source=primary_source,
    )


TACTILE_TRANSDUCER_PROFILES: dict[str, TactileTransducerProfileSpec] = {
    profile.profile_id: profile
    for profile in (
        _make_tactile_profile(
            profile_id="generic_bounded_25_80hz",
            manufacturer="Generic",
            model="Bounded 25–80 Hz Tactile Transducer",
            modality_id="tactile_local",
            default_weighting=VibrationWeighting.ISO_2631_WK,
            primary_source=_SOURCE_FLUCTARA_SAFETY,
            published_min_hz=_env(TACTILE_MIN_HZ, "Hz"),
            published_max_hz=_env(TACTILE_MAX_HZ, "Hz"),
        ),
        _make_tactile_profile(
            profile_id="woojer_strap_4",
            manufacturer="Woojer",
            model="Strap 4",
            modality_id="tactile_local",
            default_weighting=VibrationWeighting.ISO_2631_WK,
            primary_source=_SOURCE_WOOJER_STRAP_4,
            published_min_hz=_pub(1.0, "Hz", _SOURCE_WOOJER_STRAP_4),
            published_max_hz=_pub(250.0, "Hz", _SOURCE_WOOJER_STRAP_4),
            transducer_count=_pub(1.0, "count", _SOURCE_WOOJER_STRAP_4),
        ),
        _make_tactile_profile(
            profile_id="woojer_vest_4",
            manufacturer="Woojer",
            model="Vest 4",
            modality_id="vibration_whole_body",
            default_weighting=VibrationWeighting.ISO_2631_WK,
            primary_source=_SOURCE_WOOJER_VEST_4,
            published_min_hz=_pub(1.0, "Hz", _SOURCE_WOOJER_VEST_4),
            published_max_hz=_pub(250.0, "Hz", _SOURCE_WOOJER_VEST_4),
            transducer_count=_pub(6.0, "count", _SOURCE_WOOJER_VEST_4),
        ),
        _make_tactile_profile(
            profile_id="woojer_mat",
            manufacturer="Woojer",
            model="Mat",
            modality_id="vibration_whole_body",
            default_weighting=VibrationWeighting.ISO_2631_WK,
            primary_source=_SOURCE_WOOJER_MAT,
            published_min_hz=_pub(1.0, "Hz", _SOURCE_WOOJER_MAT),
            published_max_hz=_pub(250.0, "Hz", _SOURCE_WOOJER_MAT),
            impedance_ohm=_pub(11.0, "ohm", _SOURCE_WOOJER_MAT),
            transducer_count=_pub(6.0, "count", _SOURCE_WOOJER_MAT),
        ),
        _make_tactile_profile(
            profile_id="subpac_x1",
            manufacturer="SUBPAC",
            model="X1",
            modality_id="vibration_whole_body",
            default_weighting=VibrationWeighting.ISO_2631_WK,
            primary_source=_SOURCE_SUBPAC_X1,
            published_min_hz=_pub(1.0, "Hz", _SOURCE_SUBPAC_X1),
            published_max_hz=_pub(250.0, "Hz", _SOURCE_SUBPAC_X1),
        ),
        _make_tactile_profile(
            profile_id="dayton_bst_1",
            manufacturer="Dayton Audio",
            model="BST-1",
            modality_id="vibration_whole_body",
            default_weighting=VibrationWeighting.ISO_2631_WK,
            primary_source=_SOURCE_DAYTON_BST1,
            published_min_hz=_pub(10.0, "Hz", _SOURCE_DAYTON_BST1),
            published_max_hz=_pub(80.0, "Hz", _SOURCE_DAYTON_BST1),
            resonance_hz=_pub(30.0, "Hz", _SOURCE_DAYTON_BST1),
            impedance_ohm=_pub(4.0, "ohm", _SOURCE_DAYTON_BST1),
            continuous_power_w=_pub(50.0, "W", _SOURCE_DAYTON_BST1),
            transducer_count=_pub(1.0, "count", _SOURCE_DAYTON_BST1),
        ),
        _make_tactile_profile(
            profile_id="dayton_tt25_8",
            manufacturer="Dayton Audio",
            model="TT25-8 Puck",
            modality_id="vibration_whole_body",
            default_weighting=VibrationWeighting.ISO_2631_WK,
            primary_source=_SOURCE_DAYTON_TT25_8,
            published_min_hz=_pub(20.0, "Hz", _SOURCE_DAYTON_TT25_8),
            published_max_hz=_pub(80.0, "Hz", _SOURCE_DAYTON_TT25_8),
            resonance_hz=_pub(40.0, "Hz", _SOURCE_DAYTON_TT25_8),
            impedance_ohm=_pub(8.0, "ohm", _SOURCE_DAYTON_TT25_8),
            continuous_power_w=_pub(15.0, "W", _SOURCE_DAYTON_TT25_8),
            transducer_count=_pub(1.0, "count", _SOURCE_DAYTON_TT25_8),
        ),
        _make_tactile_profile(
            profile_id="dayton_tt25_16",
            manufacturer="Dayton Audio",
            model="TT25-16 Puck",
            modality_id="vibration_whole_body",
            default_weighting=VibrationWeighting.ISO_2631_WK,
            primary_source=_SOURCE_DAYTON_TT25_16,
            published_min_hz=_pub(20.0, "Hz", _SOURCE_DAYTON_TT25_16),
            published_max_hz=_pub(80.0, "Hz", _SOURCE_DAYTON_TT25_16),
            resonance_hz=_pub(40.0, "Hz", _SOURCE_DAYTON_TT25_16),
            impedance_ohm=_pub(16.0, "ohm", _SOURCE_DAYTON_TT25_16),
            continuous_power_w=_pub(15.0, "W", _SOURCE_DAYTON_TT25_16),
            transducer_count=_pub(1.0, "count", _SOURCE_DAYTON_TT25_16),
        ),
        _make_tactile_profile(
            profile_id="clark_tst209",
            manufacturer="Clark Synthesis",
            model="TST209",
            modality_id="vibration_whole_body",
            default_weighting=VibrationWeighting.ISO_2631_WK,
            primary_source=_SOURCE_CLARK_TST209,
            published_min_hz=_pub(15.0, "Hz", _SOURCE_CLARK_TST209),
            published_max_hz=_pub(800.0, "Hz", _SOURCE_CLARK_TST209),
            impedance_ohm=_pub(4.0, "ohm", _SOURCE_CLARK_TST209),
            continuous_power_w=_pub(100.0, "W", _SOURCE_CLARK_TST209),
            transducer_count=_pub(1.0, "count", _SOURCE_CLARK_TST209),
        ),
        _make_tactile_profile(
            profile_id="clark_tst239",
            manufacturer="Clark Synthesis",
            model="TST239 Silver",
            modality_id="vibration_whole_body",
            default_weighting=VibrationWeighting.ISO_2631_WK,
            primary_source=_SOURCE_CLARK_TST239,
            published_min_hz=_pub(15.0, "Hz", _SOURCE_CLARK_TST239),
            published_max_hz=_pub(17_000.0, "Hz", _SOURCE_CLARK_TST239),
            impedance_ohm=_pub(4.0, "ohm", _SOURCE_CLARK_TST239),
            continuous_power_w=_pub(100.0, "W", _SOURCE_CLARK_TST239),
            transducer_count=_pub(1.0, "count", _SOURCE_CLARK_TST239),
        ),
        _make_tactile_profile(
            profile_id="clark_tst429",
            manufacturer="Clark Synthesis",
            model="TST429 Platinum",
            modality_id="vibration_whole_body",
            default_weighting=VibrationWeighting.ISO_2631_WK,
            primary_source=_SOURCE_CLARK_TST429,
            published_min_hz=_pub(5.0, "Hz", _SOURCE_CLARK_TST429),
            published_max_hz=_pub(17_000.0, "Hz", _SOURCE_CLARK_TST429),
            impedance_ohm=_pub(4.0, "ohm", _SOURCE_CLARK_TST429),
            continuous_power_w=_pub(135.0, "W", _SOURCE_CLARK_TST429),
            transducer_count=_pub(1.0, "count", _SOURCE_CLARK_TST429),
        ),
        _make_tactile_profile(
            profile_id="buttkicker_lfe",
            manufacturer="ButtKicker",
            model="LFE",
            modality_id="vibration_whole_body",
            default_weighting=VibrationWeighting.ISO_2631_WK,
            primary_source=_SOURCE_BUTTKICKER_LFE,
            published_min_hz=_pub(5.0, "Hz", _SOURCE_BUTTKICKER_LFE),
            published_max_hz=_pub(200.0, "Hz", _SOURCE_BUTTKICKER_LFE),
            resonance_hz=_pub(9.0, "Hz", _SOURCE_BUTTKICKER_LFE),
            impedance_ohm=_pub(4.0, "ohm", _SOURCE_BUTTKICKER_LFE),
            continuous_power_w=_pub(400.0, "W", _SOURCE_BUTTKICKER_LFE),
            transducer_count=_pub(1.0, "count", _SOURCE_BUTTKICKER_LFE),
        ),
        _make_tactile_profile(
            profile_id="buttkicker_mini_lfe",
            manufacturer="ButtKicker",
            model="Mini LFE",
            modality_id="vibration_whole_body",
            default_weighting=VibrationWeighting.ISO_2631_WK,
            primary_source=_SOURCE_BUTTKICKER_MINI_LFE,
            published_min_hz=_pub(10.0, "Hz", _SOURCE_BUTTKICKER_MINI_LFE),
            published_max_hz=_pub(200.0, "Hz", _SOURCE_BUTTKICKER_MINI_LFE),
            impedance_ohm=_pub(4.0, "ohm", _SOURCE_BUTTKICKER_MINI_LFE),
            transducer_count=_pub(1.0, "count", _SOURCE_BUTTKICKER_MINI_LFE),
        ),
        _make_tactile_profile(
            profile_id="buttkicker_gamer_plus",
            manufacturer="ButtKicker",
            model="Gamer PLUS",
            modality_id="vibration_whole_body",
            default_weighting=VibrationWeighting.ISO_2631_WK,
            primary_source=_SOURCE_BUTTKICKER_GAMER_PLUS,
            published_min_hz=_pub(5.0, "Hz", _SOURCE_BUTTKICKER_GAMER_PLUS),
            published_max_hz=_pub(200.0, "Hz", _SOURCE_BUTTKICKER_GAMER_PLUS),
            impedance_ohm=_pub(2.0, "ohm", _SOURCE_BUTTKICKER_GAMER_PLUS),
            transducer_count=_pub(1.0, "count", _SOURCE_BUTTKICKER_GAMER_PLUS),
        ),
        _make_tactile_profile(
            profile_id="sensiks_pod",
            manufacturer="Sensiks",
            model="Sensory Reality Pod",
            modality_id="vibration_whole_body",
            default_weighting=VibrationWeighting.ISO_2631_WK,
            primary_source=_SOURCE_SENSIKS_POD,
            published_min_hz=_unk("Hz"),
            published_max_hz=_unk("Hz"),
        ),
        _make_tactile_profile(
            profile_id="razer_freyja",
            manufacturer="Razer",
            model="Freyja HD Haptic Gaming Cushion",
            modality_id="vibration_whole_body",
            default_weighting=VibrationWeighting.ISO_2631_WK,
            primary_source=_SOURCE_RAZER_FREYJA,
            published_min_hz=_unk("Hz"),
            published_max_hz=_unk("Hz"),
            transducer_count=_pub(6.0, "count", _SOURCE_RAZER_FREYJA),
        ),
        _make_tactile_profile(
            profile_id="shokz_openrun_pro_2",
            manufacturer="Shokz",
            model="OpenRun Pro 2",
            modality_id="audio_bone",
            default_weighting=VibrationWeighting.ISO_5349_WH,
            primary_source=_SOURCE_SHOKZ_OPENRUN_PRO_2,
            published_min_hz=_pub(20.0, "Hz", _SOURCE_SHOKZ_OPENRUN_PRO_2),
            published_max_hz=_pub(20_000.0, "Hz", _SOURCE_SHOKZ_OPENRUN_PRO_2),
            supports_air_bone_routing=True,
            air_sensitivity_db=_pub(96.0, "dB", _SOURCE_SHOKZ_OPENRUN_PRO_2),
            bone_sensitivity_db=_pub(101.3, "dB", _SOURCE_SHOKZ_OPENRUN_PRO_2),
        ),
    )
}


def get_tactile_transducer_profile(profile_id: str) -> TactileTransducerProfileSpec:
    """Return one validated transducer calibration profile; unknown IDs fail closed."""
    key = profile_id.strip().lower()
    if key not in TACTILE_TRANSDUCER_PROFILES:
        raise ValueError(f"unknown tactile transducer profile '{profile_id}'")
    return TACTILE_TRANSDUCER_PROFILES[key]


def list_tactile_transducer_profiles() -> list[TactileTransducerProfileSpec]:
    """Return all primary-source tactile transducer calibration profiles in canonical order."""
    return list(TACTILE_TRANSDUCER_PROFILES.values())


def validate_tactile_actuation_request(
    profile_id: str,
    screen: SomaticScreenAttestation,
    safety_scale: float,
    *,
    bone_route: BoneConductionRouteSpec | None = None,
) -> TactileTransducerProfileSpec:
    """Validate somatic screening, safety scale point, and routing fail-closed."""
    screen.require_complete()
    if not math.isfinite(safety_scale) or safety_scale < 0.0 or safety_scale > 1.0:
        raise ValueError("safety_scale must be finite and bounded within [0.0, 1.0]")
    profile = get_tactile_transducer_profile(profile_id)
    if bone_route is not None and not profile.supports_air_bone_routing:
        raise ValueError(f"profile '{profile.profile_id}' does not support air+bone phase routing")
    return profile
