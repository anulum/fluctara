# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL XML Metadata & Modality Normalisation
"""Safe Lab Streaming Layer (LSL) ``<desc>`` XML parsing and modality normalisation.

Extracts bounded stream metadata, per-channel labels, canonical ``measure_id``
identifiers, UCUM units, exact power-of-10 unit scaling exponents, and optional
3D sensor coordinates from an LSL ``StreamInfo.as_xml()`` payload without
allowing DTD or XML entity expansion from untrusted local-network sources.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal
from xml.parsers import expat

from fluctara.devices.neuro.lsl_locations import location_unit_scale_mm, scale_location_mm

#: Upper bound in UTF-8 bytes accepted for one LSL XML descriptor payload.
MAX_LSL_XML_BYTES = 262_144
#: Upper bound on XML element nesting depth accepted in one LSL descriptor.
MAX_LSL_XML_DEPTH = 32
#: Upper bound on XML elements parsed from one LSL descriptor.
MAX_LSL_XML_NODES = 4_096
#: Quality code emitted when malformed or unsafe LSL XML triggers stream defaults.
LSL_XML_FALLBACK_QUALITY_CODE = "lsl_xml_metadata_fallback"
#: Quality code emitted when a non-marker LSL channel omits ``<unit>``.
LSL_UNIT_NOT_DECLARED_QUALITY_CODE: Literal["lsl_unit_not_declared"] = "lsl_unit_not_declared"
#: Quality code emitted when an LSL channel declares an unrecognised ``<unit>``.
LSL_UNIT_UNRECOGNISED_QUALITY_CODE: Literal["lsl_unit_unrecognised"] = "lsl_unit_unrecognised"

#: Allowed per-channel unit-honesty quality codes emitted for LSL streams.
LslUnitWarningCode = Literal["lsl_unit_not_declared", "lsl_unit_unrecognised"]

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
_ID_UNSAFE_RE = re.compile(r"[^a-z0-9_.:/+-]+")

#: Canonical ``(measure_id, unit_ucum)`` mapping for LSL stream and channel types.
#:
#: Kept aligned with BrainFlow and wearable canonical descriptors across the repo.
LSL_MODALITY_MAP: dict[str, tuple[str, str]] = {
    "eeg": ("eeg.potential", "uV"),
    "emg": ("emg.potential", "uV"),
    "ecg": ("ecg.potential", "uV"),
    "ekg": ("ecg.potential", "uV"),
    "eog": ("eog.potential", "uV"),
    "ppg": ("ppg.optical", "1"),
    "eda": ("eda.conductance", "uS"),
    "gsr": ("eda.conductance", "uS"),
    "temperature": ("skin.temperature", "Cel"),
    "temp": ("skin.temperature", "Cel"),
    "accel": ("imu.acceleration", "g"),
    "accelerometer": ("imu.acceleration", "g"),
    "acc": ("imu.acceleration", "g"),
    "gyro": ("imu.angular_velocity", "deg/s"),
    "gyroscope": ("imu.angular_velocity", "deg/s"),
    "mocap": ("kinematics.position", "mm"),
    "position": ("kinematics.position", "mm"),
    "resp": ("respiration.effort", "1"),
    "respiration": ("respiration.effort", "1"),
    "nirs": ("optical.fnirs", "1"),
    "fnirs": ("optical.fnirs", "1"),
    "gaze": ("ocular.gaze", "deg"),
    "eyetracking": ("ocular.gaze", "deg"),
    "pupil": ("ocular.pupil_diameter", "mm"),
    "markers": ("event.marker", "1"),
    "marker": ("event.marker", "1"),
    "events": ("event.marker", "1"),
    "event": ("event.marker", "1"),
}

_VOLTAGE_SYMBOLS: dict[str, int] = {"V": 6, "mV": 3, "nV": -3}
_VOLTAGE_WORDS: dict[str, int] = {
    "volt": 6,
    "volts": 6,
    "millivolt": 3,
    "millivolts": 3,
    "microvolt": 0,
    "microvolts": 0,
    "nanovolt": -3,
    "nanovolts": -3,
}

_CONDUCTANCE_SYMBOLS: dict[str, int] = {"S": 6, "mS": 3, "nS": -3}
_CONDUCTANCE_WORDS: dict[str, int] = {
    "siemens": 6,
    "millisiemens": 3,
    "microsiemens": 0,
    "nanosiemens": -3,
}

_LENGTH_MM_SYMBOLS: dict[str, int] = {"m": 3, "cm": 1, "um": -3}
_LENGTH_MM_WORDS: dict[str, int] = {
    "meter": 3,
    "metre": 3,
    "meters": 3,
    "metres": 3,
    "micrometer": -3,
    "micrometre": -3,
}


type _Conversions = dict[str, tuple[str, int]]


def _scales(unit: str, exponents: dict[str, int]) -> _Conversions:
    """Pair each prefix or word with its resulting unit and power of ten."""
    return {label: (unit, exponent) for label, exponent in exponents.items()}


# Only alternatives to the canonical symbol need lookup. Each dimension has
# a case-sensitive symbol table and a table of full names in lowercase.
_UNIT_ALIASES: dict[str, tuple[_Conversions, _Conversions]] = {
    "uV": (_scales("uV", _VOLTAGE_SYMBOLS), _scales("uV", _VOLTAGE_WORDS)),
    "uS": (_scales("uS", _CONDUCTANCE_SYMBOLS), _scales("uS", _CONDUCTANCE_WORDS)),
    "mm": (_scales("mm", _LENGTH_MM_SYMBOLS), _scales("mm", _LENGTH_MM_WORDS)),
    "Cel": (dict.fromkeys(("C", "degC", "°C"), ("Cel", 0)), {"celsius": ("Cel", 0)}),
    "g": (dict.fromkeys(("m/s2", "m/s^2", "m/s²"), ("m/s2", 0)), {}),
    "deg/s": ({"dps": ("deg/s", 0), "rad/s": ("rad/s", 0)}, {}),
    "deg": ({"rad": ("rad", 0)}, {"degree": ("deg", 0), "degrees": ("deg", 0)}),
    "1": ({"%": ("%", 0)}, {"percent": ("%", 0)}),
}


class LslXmlError(ValueError):
    """Raised when an LSL XML metadata document is unsafe, oversized or malformed."""


@dataclass(frozen=True)
class LslXmlNode:
    """Immutable bounded XML element parsed from an LSL ``<info>`` descriptor."""

    tag: str
    text: str
    children: tuple[LslXmlNode, ...] = ()

    def find(self, tag: str) -> LslXmlNode | None:
        """Return the first direct child matching ``tag``, or ``None``."""
        for child in self.children:
            if child.tag == tag:
                return child
        return None

    def findtext(self, tag: str) -> str | None:
        """Return the text content of the first direct child matching ``tag``."""
        child = self.find(tag)
        return child.text if child is not None else None

    def find_children(self, parent_tag: str, child_tag: str) -> tuple[LslXmlNode, ...]:
        """Return all ``<parent_tag>/<child_tag>`` elements under this node."""
        parent = self.find(parent_tag)
        if parent is None:
            return ()
        return tuple(child for child in parent.children if child.tag == child_tag)


@dataclass(frozen=True)
class LslChannelSpec:
    """Normalised descriptor for one LSL stream channel.

    Attributes
    ----------
    index : int
        Zero-based channel index in the LSL chunk.
    channel_id : str
        Canonical lowercase contract identifier for ``SignalFrame.channels``.
    label : str
        Human-readable channel label (e.g. ``"Fp1"``, ``"Cz"``).
    measure_id : str
        Canonical physiological or physical measure identifier.
    unit_ucum : str
        Target UCUM unit emitted after applying ``10**scale_exponent``.
    scale_exponent : int
        Power-of-10 scaling exponent converting raw LSL values to ``unit_ucum``.
    channel_type : str | None
        Optional raw channel type declared in ``<desc><channels><channel><type>``.
    location_mm : tuple[float, float, float] | None
        Optional 3D electrode/sensor coordinates ``(X, Y, Z)`` in millimetres.
    unit_warning_code : LslUnitWarningCode | None
        Explicit warning code when the channel omitted ``<unit>``
        (:data:`LSL_UNIT_NOT_DECLARED_QUALITY_CODE`) or declared an unrecognised
        unit (:data:`LSL_UNIT_UNRECOGNISED_QUALITY_CODE`).
    """

    index: int
    channel_id: str
    label: str
    measure_id: str
    unit_ucum: str
    scale_exponent: int = 0
    channel_type: str | None = None
    location_mm: tuple[float, float, float] | None = None
    unit_warning_code: LslUnitWarningCode | None = None


@dataclass(frozen=True)
class LslStreamMetadata:
    """Resolved LSL stream metadata parsed from ``StreamInfo`` and ``<desc>`` XML.

    Attributes
    ----------
    name : str
        Bounded stream name.
    stream_type : str
        Declared LSL stream type (e.g. ``"EEG"``, ``"Markers"``).
    source_id : str
        Bounded LSL source identifier.
    nominal_srate : float
        Nominal sample rate in hertz (``0.0`` for irregular streams).
    channel_count : int
        Number of channels declared by the stream.
    manufacturer : str | None
        Optional manufacturer read from ``<desc><manufacturer>``.
    model : str | None
        Optional device model read from ``<desc><model>`` (or stream name).
    channels : tuple[LslChannelSpec, ...]
        Normalised channel specifications matching ``channel_count``.
    metadata_warning : str | None
        Non-``None`` detail when malformed or unsafe XML fell back to defaults.
    """

    name: str
    stream_type: str
    source_id: str
    nominal_srate: float
    channel_count: int
    manufacturer: str | None = None
    model: str | None = None
    channels: tuple[LslChannelSpec, ...] = ()
    metadata_warning: str | None = None


def sanitise_lsl_text(value: str | None, *, max_length: int = 96) -> str | None:
    """Strip control characters and bound an untrusted LSL metadata string."""
    if not isinstance(value, str):
        return None
    cleaned = _CONTROL_RE.sub(" ", value).strip()
    if not cleaned:
        return None
    return cleaned[:max_length]


def _normalise_unit_symbol(raw_unit: str) -> str:
    """Strip whitespace and fold both micro signs without changing the case of SI prefixes."""
    symbol = raw_unit.strip()
    if symbol.isascii():
        return symbol
    return symbol.replace("\u00b5", "u").replace("\u03bc", "u")


def _normalise_channel_id(label: str, index: int, used: set[str]) -> str:
    """Map a channel label into the contract identifier alphabet with uniqueness."""
    folded = _ID_UNSAFE_RE.sub("_", label.strip().lower()).strip("_.:/+-")
    base = folded if folded and (folded[0].islower() or folded[0].isdigit()) else f"ch_{index}"
    candidate = base[:96]
    attempt = 0
    while candidate in used:
        # The usual index suffix may itself be a label supplied by the device.
        suffix = f".{index}" if attempt == 0 else f".{index}.{attempt}"
        candidate = f"{base[: 96 - len(suffix)]}{suffix}"
        attempt += 1
    used.add(candidate)
    return candidate


def unit_warning_detail(
    *,
    channel_id: str,
    unit_ucum: str,
    warning_code: LslUnitWarningCode,
) -> str:
    """Build deterministic quality detail for an undeclared or unrecognised LSL unit.

    Parameters
    ----------
    channel_id : str
        Canonical channel identifier emitted on the frame.
    unit_ucum : str
        Effective UCUM unit carried on the frame.
    warning_code : LslUnitWarningCode
        Warning code produced during LSL unit resolution.

    Returns
    -------
    str
        Human-readable quality annotation detail shared identically by live
        streaming and deterministic bench replay.
    """
    if warning_code == LSL_UNIT_NOT_DECLARED_QUALITY_CODE:
        return (
            f"LSL channel {channel_id!r} omitted <unit>; "
            f"assumed modality default {unit_ucum!r} without scaling"
        )
    return (
        f"LSL channel {channel_id!r} declared an unrecognised <unit>; "
        f"retained unscaled raw values as UCUM {unit_ucum!r}"
    )


def _channel_measure(stream_type: str, channel_type: str | None) -> tuple[str, str]:
    """Prefer a recognised channel type, then the stream type, then a generic sample."""
    channel = LSL_MODALITY_MAP.get((channel_type or "").strip().lower())
    if channel is not None:
        return channel
    stream = stream_type.strip().lower()
    default = LSL_MODALITY_MAP.get(stream)
    if default is not None:
        return default
    kind = _ID_UNSAFE_RE.sub("_", stream).strip("_.:/+-") or "lsl"
    return f"{kind}.sample", "1"


def _alternate_unit(measure_id: str, canonical_unit: str, symbol: str) -> tuple[str, int] | None:
    """Resolve a declared alternative within the physical dimension of this measurement."""
    if canonical_unit == "1":
        if measure_id == "optical.fnirs" and symbol in {"umol/L", "mmol/L"}:
            return symbol, 0
        if measure_id.endswith(".sample") and symbol in {"Hz", "rad"}:
            return symbol, 0
    symbols, words = _UNIT_ALIASES[canonical_unit]
    return symbols.get(symbol) or words.get(symbol.lower())


def resolve_lsl_channel_unit(
    stream_type: str,
    channel_type: str | None = None,
    raw_unit: str | None = None,
) -> tuple[str, str, int, LslUnitWarningCode | None]:
    """Resolve canonical ``(measure_id, unit_ucum, scale_exponent, warning_code)``.

    Parameters
    ----------
    stream_type : str
        Top-level LSL stream ``type`` (e.g. ``"EEG"``, ``"ECG"``).
    channel_type : str | None
        Optional per-channel ``<type>`` element from ``<desc><channels>``.
    raw_unit : str | None
        Optional per-channel ``<unit>`` element from ``<desc><channels>``.

    Returns
    -------
    tuple[str, str, int, LslUnitWarningCode | None]
        ``(measure_id, unit_ucum, scale_exponent, warning_code)`` where raw
        samples multiplied by ``10**scale_exponent`` are expressed in
        ``unit_ucum``. Short UCUM symbols follow case-sensitive UCUM ``c/s``
        rules (and XDF ``<desc><channels><channel><unit>`` spelled-out names
        fold case only for full words), and every alternate unit is gated to
        its matching physical dimension. An omitted unit on a non-marker
        channel retains the modality's default unscaled and returns
        :data:`LSL_UNIT_NOT_DECLARED_QUALITY_CODE`. Any declared unit outside
        the modality's recognised dimension table is never relabelled as a
        physical unit: it returns dimensionless raw ``"1"`` unscaled with
        :data:`LSL_UNIT_UNRECOGNISED_QUALITY_CODE`.
    """
    measure_id, canonical_unit = _channel_measure(stream_type, channel_type)
    symbol = _normalise_unit_symbol(raw_unit) if raw_unit else ""
    if not symbol:
        warning: LslUnitWarningCode | None = (
            None if measure_id == "event.marker" else LSL_UNIT_NOT_DECLARED_QUALITY_CODE
        )
        return (measure_id, canonical_unit, 0, warning)

    if symbol == canonical_unit:
        return (measure_id, canonical_unit, 0, None)
    conversion = _alternate_unit(measure_id, canonical_unit, symbol)
    if conversion is not None:
        unit, exponent = conversion
        return (measure_id, unit, exponent, None)
    return (measure_id, "1", 0, LSL_UNIT_UNRECOGNISED_QUALITY_CODE)


def resolve_lsl_modality_and_unit(
    stream_type: str,
    channel_type: str | None = None,
    raw_unit: str | None = None,
) -> tuple[str, str, int]:
    """Resolve canonical ``(measure_id, unit_ucum, scale_exponent)`` for an LSL channel.

    Parameters
    ----------
    stream_type : str
        Top-level LSL stream ``type`` (e.g. ``"EEG"``, ``"ECG"``).
    channel_type : str | None
        Optional per-channel ``<type>`` element from ``<desc><channels>``.
    raw_unit : str | None
        Optional per-channel ``<unit>`` element from ``<desc><channels>``.

    Returns
    -------
    tuple[str, str, int]
        Canonical ``(measure_id, unit_ucum, scale_exponent)`` where raw samples
        multiplied by ``10**scale_exponent`` are expressed in ``unit_ucum``.
        Unrecognised declared units return raw dimensionless ``"1"`` with
        ``scale_exponent == 0`` rather than assuming the canonical unit.
    """
    measure_id, unit_ucum, scale_exponent, _warning = resolve_lsl_channel_unit(
        stream_type, channel_type, raw_unit
    )
    return (measure_id, unit_ucum, scale_exponent)


def _refuse_dtd_or_entity(*_args: object) -> None:
    """Abort Expat parsing immediately if any DTD or entity declaration appears."""
    raise LslXmlError("DTD or ENTITY declaration refused in LSL XML metadata")


def parse_lsl_xml_document(xml_text: str) -> LslXmlNode:
    """Parse an LSL XML string fail closed against oversize, depth, DTD, and entity attacks.

    Uses Expat directly with explicit ``StartDoctypeDeclHandler`` and
    ``EntityDeclHandler`` refusal callbacks plus strict byte, depth, and element
    count bounds so untrusted local-network descriptors cannot trigger DTD or
    entity expansion.

    Parameters
    ----------
    xml_text : str
        XML metadata supplied by the LSL stream.

    Returns
    -------
    LslXmlNode
        Root node of the parsed stream metadata.

    Raises
    ------
    LslXmlError
        If ``xml_text`` exceeds :data:`MAX_LSL_XML_BYTES`, exceeds
        :data:`MAX_LSL_XML_DEPTH` or :data:`MAX_LSL_XML_NODES`, contains a
        ``<!DOCTYPE`` or ``<!ENTITY`` declaration, or is not well-formed XML.
    """
    raw = xml_text.encode("utf-8")
    if len(raw) > MAX_LSL_XML_BYTES:
        raise LslXmlError(f"LSL XML descriptor exceeds {MAX_LSL_XML_BYTES} bytes")

    stack: list[tuple[str, list[str], list[LslXmlNode]]] = []
    roots: list[LslXmlNode] = []
    node_count = 0

    def _on_start(name: str, _attrs: dict[str, str]) -> None:
        """Enforce XML depth and node limits before opening a new element."""
        nonlocal node_count
        node_count += 1
        if len(stack) >= MAX_LSL_XML_DEPTH or node_count > MAX_LSL_XML_NODES:
            raise LslXmlError("LSL XML descriptor exceeds structural depth or node bounds")
        stack.append((name, [], []))

    def _on_char(data: str) -> None:
        """Append a text fragment to the current LSL element."""
        stack[-1][1].append(data)

    def _on_end(_name: str) -> None:
        """Assemble the completed node and attach it to its parent or the document roots."""
        tag, chunks, children = stack.pop()
        node = LslXmlNode(tag=tag, text="".join(chunks), children=tuple(children))
        if stack:
            stack[-1][2].append(node)
        else:
            roots.append(node)

    parser = expat.ParserCreate("UTF-8")
    parser.StartDoctypeDeclHandler = _refuse_dtd_or_entity
    parser.EntityDeclHandler = _refuse_dtd_or_entity
    parser.StartElementHandler = _on_start
    parser.CharacterDataHandler = _on_char
    parser.EndElementHandler = _on_end
    try:
        parser.Parse(raw, True)
    except expat.ExpatError as exc:
        raise LslXmlError(f"malformed LSL XML metadata: {exc}") from exc
    return roots[0]


def _parse_location_mm(channel_el: LslXmlNode) -> tuple[float, float, float] | None:
    """Omit incomplete or unsupported positions without discarding usable signal metadata."""
    loc = channel_el.find("location")
    if loc is None:
        return None
    unit = next((child.text for child in loc.children if child.tag.lower() == "unit"), "")
    scale = location_unit_scale_mm(unit)
    if scale is None:
        return None
    coords: list[float] = []
    for axis in ("X", "Y", "Z"):
        text = loc.findtext(axis)
        if text is None:
            text = loc.findtext(axis.lower())
        if text is None:
            return None
        try:
            coords.append(float(text.strip()))
        except ValueError:
            return None
    return scale_location_mm((coords[0], coords[1], coords[2]), scale)


def default_lsl_channels(stream_type: str, channel_count: int) -> tuple[LslChannelSpec, ...]:
    """Build deterministic fallback channel specifications when ``<desc>`` has none."""
    measure_id, unit_ucum, scale_exp, unit_warning = resolve_lsl_channel_unit(stream_type)
    return tuple(
        LslChannelSpec(
            index=index,
            channel_id=f"lsl.channel.{index}",
            label=f"ch{index}",
            measure_id=measure_id,
            unit_ucum=unit_ucum,
            scale_exponent=scale_exp,
            unit_warning_code=unit_warning,
        )
        for index in range(channel_count)
    )


def extract_lsl_stream_metadata(
    info: Any,
    *,
    fallback_name: str,
    fallback_type: str,
    fallback_source_id: str,
    nominal_srate: float,
    channel_count: int,
) -> LslStreamMetadata:
    """Extract bounded :class:`LslStreamMetadata` from a ``pylsl.StreamInfo`` object.

    Falls back cleanly to stream-level defaults and records ``metadata_warning``
    whenever ``info.as_xml()`` is malformed or carries unsafe DTD/ENTITY markup.
    """
    as_xml_fn = getattr(info, "as_xml", None)
    xml_raw = as_xml_fn() if callable(as_xml_fn) else None
    return parse_lsl_stream_metadata(
        xml_raw if isinstance(xml_raw, str) else "",
        fallback_name=fallback_name,
        fallback_type=fallback_type,
        fallback_source_id=fallback_source_id,
        nominal_srate=nominal_srate,
        channel_count=channel_count,
    )


def _channel_specs(
    xml_channels: tuple[LslXmlNode, ...], stream_type: str
) -> tuple[LslChannelSpec, ...]:
    """Resolve ordered descriptors with identifiers unique to this stream."""
    used_ids: set[str] = set()
    specs: list[LslChannelSpec] = []
    for index, ch_el in enumerate(xml_channels):
        label = sanitise_lsl_text(ch_el.findtext("label"), max_length=64) or f"ch{index}"
        ch_type = sanitise_lsl_text(ch_el.findtext("type"), max_length=64)
        raw_unit = sanitise_lsl_text(ch_el.findtext("unit"), max_length=64)
        measure_id, unit_ucum, scale_exp, unit_warning = resolve_lsl_channel_unit(
            stream_type, ch_type, raw_unit
        )
        specs.append(
            LslChannelSpec(
                index=index,
                channel_id=_normalise_channel_id(label, index, used_ids),
                label=label,
                measure_id=measure_id,
                unit_ucum=unit_ucum,
                scale_exponent=scale_exp,
                channel_type=ch_type,
                location_mm=_parse_location_mm(ch_el),
                unit_warning_code=unit_warning,
            )
        )
    return tuple(specs)


def parse_lsl_stream_metadata(
    xml_text: str,
    *,
    fallback_name: str,
    fallback_type: str,
    fallback_source_id: str,
    nominal_srate: float,
    channel_count: int,
) -> LslStreamMetadata:
    """Resolve a saved or live LSL header using the stream's declared identity and width.

    Parameters
    ----------
    xml_text : str
        A complete LSL ``<info>`` document, or an empty string when no header is available.
    fallback_name : str
        Stream name to use as the model when none is declared.
    fallback_type : str
        Stream modality for channels that do not declare their own.
    fallback_source_id : str
        Source identifier supplied by the stream or recording.
    nominal_srate : float
        Nominal sampling rate in hertz, zero for irregular streams.
    channel_count : int
        Expected width. A zero width allows the header to supply it.

    Returns
    -------
    LslStreamMetadata
        Ordered channel descriptors or stream defaults. Invalid XML or a conflicting
        channel count also supplies a warning for frames built from these defaults.
    """
    desc = None
    warning = None
    if xml_text.strip():
        try:
            desc = parse_lsl_xml_document(xml_text).find("desc")
        except LslXmlError as exc:
            warning = str(exc)

    manufacturer = sanitise_lsl_text(desc.findtext("manufacturer")) if desc is not None else None
    model = sanitise_lsl_text(desc.findtext("model")) if desc is not None else None
    xml_channels = desc.find_children("channels", "channel") if desc is not None else ()
    if xml_channels and channel_count > 0 and len(xml_channels) != channel_count:
        warning = (
            f"LSL XML declared {len(xml_channels)} channels for {channel_count}-channel stream"
        )
        xml_channels = ()

    if xml_channels:
        channels = _channel_specs(xml_channels, fallback_type)
        channel_count = len(channels)
    else:
        channels = default_lsl_channels(fallback_type, channel_count)
    return LslStreamMetadata(
        name=fallback_name,
        stream_type=fallback_type,
        source_id=fallback_source_id,
        nominal_srate=nominal_srate,
        channel_count=channel_count,
        manufacturer=manufacturer,
        model=model or fallback_name,
        channels=channels,
        metadata_warning=warning,
    )


def scale_lsl_channels(
    channels: list[list[float]],
    specs: tuple[LslChannelSpec, ...],
) -> list[list[float]]:
    """Apply exact ``10**scale_exponent`` scaling per channel when needed."""
    scaled: list[list[float]] = []
    for index, samples in enumerate(channels):
        exp = specs[index].scale_exponent if index < len(specs) else 0
        if exp == 0:
            scaled.append([float(v) for v in samples])
        else:
            factor = 10.0**exp
            scaled.append([float(v) * factor for v in samples])
    return scaled
