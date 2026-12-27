# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Universal LSL Research Profiles & Bounded <desc> XML Auto-Mapping
"""Research-grade Lab Streaming Layer (LSL) hardware profiles and XML auto-mapping.

Provides fifteen unqualified reference profiles for major EEG and multimodal
physiological LSL ecosystems, strict bounded ``<desc>`` XML parsing with
DTD/entity refusal, case-sensitive UCUM physical unit normalisation with
channel-type dimension checking, 3D electrode coordinate extraction in
millimetres, and local-only lazy ``pylsl`` window acquisition with
``time_correction()`` clock-offset compensation.

References
----------
- XDF ``EEG_Meta_Data`` Specification (SCCN / Extensible Data Format,
  ``sccn/xdf``): specifies ``microvolts`` as the preferred EEG ``<unit>`` and
  millimetres as the default ``<location>`` coordinate unit, with fail-closed
  scaling for declared millimetre, centimetre, and metre units.
- Unified Code for Units of Measure (UCUM, Regenstrief Institute): defines
  case-sensitive SI unit symbols in which ``S`` denotes siemens (conductance),
  ``s`` denotes second (time), ``m`` denotes milli (``1e-3``), and ``M``
  denotes mega (``1e6``).
- BioSemi ActiveTwo 24-bit ADC specification (``31.25 nV`` LSB) and official
  Brain Products / BioSemi LSL connector ``<desc>`` conventions.
- ``liblsl`` clock-synchronisation protocol (``inlet.time_correction()``,
  ``1 ms`` conservative uncertainty floor).
"""

from __future__ import annotations

import html
import math
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

from fluctara.config import local_hardware_transports_enabled
from fluctara.devices.errors import LocalHardwareRuntimeRequiredError
from fluctara.refusals import RequestRefusal

#: Maximum accepted LSL ``<info>`` / ``<desc>`` XML payload size in UTF-8 bytes.
MAX_LSL_XML_BYTES = 131_072
#: Maximum accepted XML nesting depth inside an LSL stream header.
MAX_XML_DEPTH = 16
#: Conservative floor on LSL clock-sync uncertainty (1 ms per liblsl specification).
MIN_CLOCK_UNCERTAINTY_NS = 1_000_000

_XML_DECL_RE = re.compile(r"^\s*<\?xml\b[^?]*\?>", re.IGNORECASE)
_XML_NAME_RE = re.compile(r"[A-Za-z_][\w:.-]*")
type _XmlTag = tuple[bool, str, bool]


class LslUnsupportedUnitError(ValueError):
    """Raised when an LSL ``<unit>`` string is empty, miscased, or unsupported."""


class LslUnsupportedLocationUnitError(LslUnsupportedUnitError):
    """Raised when an LSL ``<location><unit>`` string is miscased or unsupported."""


class LslUnitDimensionMismatchError(ValueError):
    """Raised when an LSL channel's ``<unit>`` dimension contradicts its ``<type>``."""


# Case-sensitive UCUM / SI symbol table: exact match ONLY (never case-folded).
# Value tuple: (canonical_ucum_unit, scale, offset, physical_dimension).
_UCUM_SYMBOL_TABLE: dict[str, tuple[str, float, float, str]] = {
    # Electric potential -> canonical uV
    "uV": ("uV", 1.0, 0.0, "voltage"),
    "µV": ("uV", 1.0, 0.0, "voltage"),
    "μV": ("uV", 1.0, 0.0, "voltage"),
    "mV": ("uV", 1000.0, 0.0, "voltage"),
    "V": ("uV", 1_000_000.0, 0.0, "voltage"),
    "nV": ("uV", 0.001, 0.0, "voltage"),
    # Electrical conductance -> canonical uS (uppercase S = siemens in UCUM)
    "uS": ("uS", 1.0, 0.0, "conductance"),
    "µS": ("uS", 1.0, 0.0, "conductance"),
    "μS": ("uS", 1.0, 0.0, "conductance"),
    "mS": ("uS", 1000.0, 0.0, "conductance"),
    "S": ("uS", 1_000_000.0, 0.0, "conductance"),
    # Temperature -> canonical Cel
    "Cel": ("Cel", 1.0, 0.0, "temperature"),
    "degC": ("Cel", 1.0, 0.0, "temperature"),
    "°C": ("Cel", 1.0, 0.0, "temperature"),
    "[degF]": ("Cel", 5.0 / 9.0, -160.0 / 9.0, "temperature"),
    "degF": ("Cel", 5.0 / 9.0, -160.0 / 9.0, "temperature"),
    "°F": ("Cel", 5.0 / 9.0, -160.0 / 9.0, "temperature"),
    "K": ("Cel", 1.0, -273.15, "temperature"),
    # Time / interval -> canonical ms (lowercase s = second in UCUM)
    "ms": ("ms", 1.0, 0.0, "time"),
    "s": ("ms", 1000.0, 0.0, "time"),
    "us": ("ms", 0.001, 0.0, "time"),
    "µs": ("ms", 0.001, 0.0, "time"),
    "μs": ("ms", 0.001, 0.0, "time"),
    # Pressure -> canonical mm[Hg]
    "mm[Hg]": ("mm[Hg]", 1.0, 0.0, "pressure"),
    "mmHg": ("mm[Hg]", 1.0, 0.0, "pressure"),
    # Dimensionless ratio / percentage
    "%": ("%", 1.0, 0.0, "ratio"),
    # Rate
    "1/min": ("1/min", 1.0, 0.0, "rate"),
    "{beats}/min": ("1/min", 1.0, 0.0, "rate"),
    # Kinematics
    "m/s2": ("m/s2", 1.0, 0.0, "acceleration"),
    "m/s^2": ("m/s2", 1.0, 0.0, "acceleration"),
    "rad/s": ("rad/s", 1.0, 0.0, "angular_velocity"),
    "deg/s": ("deg/s", 1.0, 0.0, "angular_velocity"),
}

# Case-insensitive full-word table queried ONLY after exact symbol lookup misses.
# Deliberately excludes short SI symbols so case collisions (ms vs mS, MV vs mV) fail closed.
_SPELLED_UNIT_TABLE: dict[str, tuple[str, float, float, str]] = {
    "microvolt": ("uV", 1.0, 0.0, "voltage"),
    "microvolts": ("uV", 1.0, 0.0, "voltage"),
    "millivolt": ("uV", 1000.0, 0.0, "voltage"),
    "millivolts": ("uV", 1000.0, 0.0, "voltage"),
    "volt": ("uV", 1_000_000.0, 0.0, "voltage"),
    "volts": ("uV", 1_000_000.0, 0.0, "voltage"),
    "nanovolt": ("uV", 0.001, 0.0, "voltage"),
    "nanovolts": ("uV", 0.001, 0.0, "voltage"),
    "microsiemens": ("uS", 1.0, 0.0, "conductance"),
    "millisiemens": ("uS", 1000.0, 0.0, "conductance"),
    "siemens": ("uS", 1_000_000.0, 0.0, "conductance"),
    "celsius": ("Cel", 1.0, 0.0, "temperature"),
    "fahrenheit": ("Cel", 5.0 / 9.0, -160.0 / 9.0, "temperature"),
    "kelvin": ("Cel", 1.0, -273.15, "temperature"),
    "millisecond": ("ms", 1.0, 0.0, "time"),
    "milliseconds": ("ms", 1.0, 0.0, "time"),
    "second": ("ms", 1000.0, 0.0, "time"),
    "seconds": ("ms", 1000.0, 0.0, "time"),
    "microsecond": ("ms", 0.001, 0.0, "time"),
    "microseconds": ("ms", 0.001, 0.0, "time"),
    "percent": ("%", 1.0, 0.0, "ratio"),
    "bpm": ("1/min", 1.0, 0.0, "rate"),
}

# Required physical dimension for known physiological channel <type> declarations.
# Generic auxiliary types (for example "Misc" or "Aux") are unrestricted.
_CHANNEL_TYPE_DIMENSIONS: dict[str, str] = {
    "eeg": "voltage",
    "emg": "voltage",
    "eog": "voltage",
    "ecg": "voltage",
    "exg": "voltage",
    "eda": "conductance",
    "gsr": "conductance",
    "temp": "temperature",
    "temperature": "temperature",
    "rr": "time",
    "ibi": "time",
    "spo2": "ratio",
    "hr": "rate",
    "heart_rate": "rate",
    "acc": "acceleration",
    "accelerometer": "acceleration",
    "gyro": "angular_velocity",
    "gyroscope": "angular_velocity",
}

# Case-sensitive electrode <location><unit> symbol scales to millimetres.
# Exact match ONLY (never case-folded) so miscased symbols like "M" or "CM" fail closed.
_LOCATION_SYMBOL_SCALE_MM: dict[str, float] = {
    "": 1.0,
    "mm": 1.0,
    "cm": 10.0,
    "m": 1000.0,
}

# Case-insensitive spelled-out electrode <location><unit> names to millimetres.
_LOCATION_SPELLED_SCALE_MM: dict[str, float] = {
    "millimetre": 1.0,
    "millimetres": 1.0,
    "millimeter": 1.0,
    "millimeters": 1.0,
    "centimetre": 10.0,
    "centimetres": 10.0,
    "centimeter": 10.0,
    "centimeters": 10.0,
    "metre": 1000.0,
    "metres": 1000.0,
    "meter": 1000.0,
    "meters": 1000.0,
}


@dataclass(frozen=True, slots=True)
class LslResearchProfile:
    """Reference descriptor for a research-grade Lab Streaming Layer hardware ecosystem."""

    profile_id: str
    manufacturer: str
    model: str
    primary_modality: str
    min_channels: int
    max_channels: int
    nominal_srate_hz: float
    default_ucum_unit: str
    montage_scheme: str
    match_tokens: tuple[str, ...]
    qualification_status: str = "ADAPTER_IMPLEMENTED_UNQUALIFIED"


#: Fifteen unqualified research LSL profiles spanning EEG caps, ear-EEG, and multimodal ExG rigs.
LSL_RESEARCH_PROFILES: tuple[LslResearchProfile, ...] = (
    LslResearchProfile(
        profile_id="brain_products_ceegrid",
        manufacturer="Brain Products",
        model="cEEGrid",
        primary_modality="EEG",
        min_channels=10,
        max_channels=20,
        nominal_srate_hz=500.0,
        default_ucum_unit="uV",
        montage_scheme="around-ear",
        match_tokens=("ceegrid",),
    ),
    LslResearchProfile(
        profile_id="brain_products_liveamp",
        manufacturer="Brain Products",
        model="LiveAmp",
        primary_modality="EEG",
        min_channels=8,
        max_channels=64,
        nominal_srate_hz=500.0,
        default_ucum_unit="uV",
        montage_scheme="10-20",
        match_tokens=("liveamp",),
    ),
    LslResearchProfile(
        profile_id="brain_products_actichamp_plus",
        manufacturer="Brain Products",
        model="actiCHamp Plus",
        primary_modality="EEG",
        min_channels=32,
        max_channels=160,
        nominal_srate_hz=1000.0,
        default_ucum_unit="uV",
        montage_scheme="10-10",
        match_tokens=("actichamp", "brain products", "brainvision"),
    ),
    LslResearchProfile(
        profile_id="biosemi_activetwo",
        manufacturer="BioSemi",
        model="ActiveTwo",
        primary_modality="EEG",
        min_channels=32,
        max_channels=256,
        nominal_srate_hz=2048.0,
        default_ucum_unit="uV",
        montage_scheme="ABC-radial",
        match_tokens=("biosemi", "activetwo"),
    ),
    LslResearchProfile(
        profile_id="cgx_quick_20r",
        manufacturer="CGX",
        model="Quick-20r",
        primary_modality="EEG",
        min_channels=20,
        max_channels=64,
        nominal_srate_hz=500.0,
        default_ucum_unit="uV",
        montage_scheme="10-20",
        match_tokens=("cgx", "cognionics", "quick-20"),
    ),
    LslResearchProfile(
        profile_id="wearable_sensing_dsi24",
        manufacturer="Wearable Sensing",
        model="DSI-24",
        primary_modality="EEG",
        min_channels=7,
        max_channels=24,
        nominal_srate_hz=300.0,
        default_ucum_unit="uV",
        montage_scheme="10-20",
        match_tokens=("wearable sensing", "dsi-24", "dsi-7"),
    ),
    LslResearchProfile(
        profile_id="mbraintrain_smarting_pro",
        manufacturer="mBrainTrain",
        model="Smarting PRO",
        primary_modality="EEG",
        min_channels=24,
        max_channels=64,
        nominal_srate_hz=500.0,
        default_ucum_unit="uV",
        montage_scheme="10-20",
        match_tokens=("mbraintrain", "smarting"),
    ),
    LslResearchProfile(
        profile_id="bitbrain_diadem_versatile",
        manufacturer="Bitbrain",
        model="Diadem",
        primary_modality="EEG",
        min_channels=12,
        max_channels=32,
        nominal_srate_hz=256.0,
        default_ucum_unit="uV",
        montage_scheme="10-20",
        match_tokens=("bitbrain", "diadem"),
    ),
    LslResearchProfile(
        profile_id="tmsi_saga",
        manufacturer="TMSi",
        model="SAGA",
        primary_modality="EEG",
        min_channels=32,
        max_channels=64,
        nominal_srate_hz=4000.0,
        default_ucum_unit="uV",
        montage_scheme="10-10",
        match_tokens=("tmsi", "saga"),
    ),
    LslResearchProfile(
        profile_id="brainaccess_halo",
        manufacturer="BrainAccess",
        model="HALO",
        primary_modality="EEG",
        min_channels=4,
        max_channels=32,
        nominal_srate_hz=250.0,
        default_ucum_unit="uV",
        montage_scheme="10-20",
        match_tokens=("brainaccess", "halo"),
    ),
    LslResearchProfile(
        profile_id="plux_biosignalsplux",
        manufacturer="PLUX",
        model="biosignalsplux OpenSignals",
        primary_modality="EXG",
        min_channels=1,
        max_channels=16,
        nominal_srate_hz=1000.0,
        default_ucum_unit="uV",
        montage_scheme="multimodal-exg",
        match_tokens=("plux", "bitalino", "opensignals", "biosignalsplux"),
    ),
    LslResearchProfile(
        profile_id="biopac_mp160_acqknowledge",
        manufacturer="BIOPAC",
        model="MP160 AcqKnowledge",
        primary_modality="EXG",
        min_channels=1,
        max_channels=16,
        nominal_srate_hz=2000.0,
        default_ucum_unit="uV",
        montage_scheme="multimodal-exg",
        match_tokens=("biopac", "acqknowledge", "mp160", "mp200"),
    ),
    LslResearchProfile(
        profile_id="adinstruments_labchart",
        manufacturer="ADInstruments",
        model="PowerLab LabChart",
        primary_modality="EXG",
        min_channels=1,
        max_channels=16,
        nominal_srate_hz=1000.0,
        default_ucum_unit="uV",
        montage_scheme="multimodal-exg",
        match_tokens=("adinstruments", "labchart", "powerlab"),
    ),
    LslResearchProfile(
        profile_id="thought_technology_procomp",
        manufacturer="Thought Technology",
        model="ProComp Infiniti",
        primary_modality="EXG",
        min_channels=2,
        max_channels=8,
        nominal_srate_hz=256.0,
        default_ucum_unit="uV",
        montage_scheme="multimodal-exg",
        match_tokens=("thought technology", "procomp", "infiniti"),
    ),
    LslResearchProfile(
        profile_id="mind_media_nexus",
        manufacturer="Mind Media",
        model="NeXus-32",
        primary_modality="EXG",
        min_channels=4,
        max_channels=32,
        nominal_srate_hz=256.0,
        default_ucum_unit="uV",
        montage_scheme="10-20",
        match_tokens=("mind media", "nexus"),
    ),
)


@dataclass(frozen=True, slots=True)
class LslChannelDescriptor:
    """Auto-mapped physical descriptor for one LSL channel parsed from ``<desc>`` XML."""

    index: int
    label: str
    channel_type: str
    raw_unit: str
    ucum_unit: str
    physical_dimension: str
    scale_to_ucum: float
    offset_to_ucum: float
    location_mm: tuple[float, float, float] | None


@dataclass(frozen=True, slots=True)
class LslAutoMappedStream:
    """Validated channel, unit, montage, and profile mapping extracted from an LSL header."""

    stream_name: str
    stream_type: str
    nominal_srate_hz: float
    manufacturer: str
    montage_scheme: str
    matched_profile_id: str | None
    channels: tuple[LslChannelDescriptor, ...]


@dataclass(frozen=True, slots=True)
class LslAcquiredWindow:
    """Real ``pylsl`` sample window scaled to canonical SI/UCUM units with clock offset applied."""

    stream: LslAutoMappedStream
    clock_offset_s: float
    clock_uncertainty_ns: int
    corrected_timestamps_s: tuple[float, ...]
    scaled_samples: tuple[tuple[float, ...], ...]


@dataclass(slots=True)
class _XmlNode:
    """Minimal bounded XML element tree node constructed without external entity expansion."""

    tag: str
    text_parts: list[str]
    children: list[_XmlNode]

    def text(self) -> str:
        """Return trimmed unescaped character data directly inside this element."""
        return html.unescape("".join(self.text_parts)).strip()

    def find_child(self, tag: str) -> _XmlNode | None:
        """Return the first direct child matching ``tag`` case-insensitively, or ``None``."""
        target = tag.lower()
        for child in self.children:
            if child.tag.lower() == target:
                return child
        return None

    def child_text(self, tag: str) -> str:
        """Return the first matching direct child's text, or an empty string if absent."""
        child = self.find_child(tag)
        return child.text() if child is not None else ""

    def find_children(self, tag: str) -> list[_XmlNode]:
        """Return all direct children matching ``tag`` case-insensitively."""
        target = tag.lower()
        return [child for child in self.children if child.tag.lower() == target]


def resolve_lsl_unit(raw_unit: str) -> tuple[str, float, float, str]:
    """Resolve an LSL unit string to ``(ucum_unit, scale, offset, physical_dimension)``.

    UCUM symbols (for example ``uV``, ``mV``, ``mS``, ``ms``, ``us``, ``Cel``,
    ``[degF]``, ``mm[Hg]``) are matched case-sensitively so distinct SI units
    (such as ``ms`` milliseconds vs ``mS`` millisiemens, or ``mV`` millivolts
    vs ``MV`` megavolts) can never collide. Only spelled-out unit names (for
    example ``microvolts``, ``millisiemens``, ``milliseconds``) are folded to
    lowercase.

    Parameters
    ----------
    raw_unit : str
        Vendor unit text from an LSL ``<unit>`` element.

    Returns
    -------
    tuple[str, float, float, str]
        ``(ucum_unit, scale, offset, physical_dimension)`` such that
        ``canonical = raw * scale + offset``.

    Raises
    ------
    LslUnsupportedUnitError
        When ``raw_unit`` is empty, miscased, or not in the audited SI/UCUM tables.
    """
    stripped = raw_unit.strip()
    if stripped in _UCUM_SYMBOL_TABLE:
        return _UCUM_SYMBOL_TABLE[stripped]
    lowered = stripped.lower()
    if lowered in _SPELLED_UNIT_TABLE:
        return _SPELLED_UNIT_TABLE[lowered]
    raise LslUnsupportedUnitError(f"Unsupported LSL physical unit: {raw_unit!r}")


def normalise_lsl_unit(raw_unit: str) -> tuple[str, float, float]:
    """Normalise an LSL channel unit string into a canonical SI/UCUM unit and affine transform.

    Parameters
    ----------
    raw_unit : str
        Vendor unit text from an LSL ``<unit>`` element (for example ``"mV"``,
        ``"microvolts"``, ``"degF"``, ``"uS"``, or ``"ms"``).

    Returns
    -------
    tuple[str, float, float]
        ``(ucum_unit, scale, offset)`` such that ``canonical = raw * scale + offset``.

    Notes
    -----
    ``LslUnsupportedUnitError`` — When ``raw_unit`` is empty, miscased, or not in
    the audited SI/UCUM tables.
    """
    ucum_unit, scale, offset, _dimension = resolve_lsl_unit(raw_unit)
    return (ucum_unit, scale, offset)


def validate_lsl_channel_unit_dimension(
    channel_type: str,
    raw_unit: str,
    unit_dimension: str,
) -> None:
    """Verify that a channel's physical unit dimension agrees with its declared ``<type>``.

    Parameters
    ----------
    channel_type : str
        Declared LSL channel ``<type>`` (for example ``"EEG"``, ``"EDA"``,
        ``"Temp"``, ``"RR"``, or ``"Misc"``).
    raw_unit : str
        Original declared ``<unit>`` text included in error diagnostics.
    unit_dimension : str
        Physical dimension returned by :func:`resolve_lsl_unit`.

    Raises
    ------
    LslUnitDimensionMismatchError
        When ``channel_type`` has a known required physical dimension that
        differs from ``unit_dimension``.
    """
    expected = _CHANNEL_TYPE_DIMENSIONS.get(channel_type.strip().lower())
    if expected is not None and unit_dimension != expected:
        raise LslUnitDimensionMismatchError(
            f"LSL channel type {channel_type!r} requires physical dimension "
            f"{expected!r}, got unit {raw_unit!r} ({unit_dimension!r})"
        )


def _strip_xml_comments(text: str) -> str:
    """Remove every ``<!-- … -->`` comment in one pass; an unclosed comment is refused."""
    parts: list[str] = []
    position = 0
    while True:
        start = text.find("<!--", position)
        if start < 0:
            parts.append(text[position:])
            return "".join(parts)
        end = text.find("-->", start + 4)
        if end < 0:
            raise RequestRefusal("LSL XML payload contains an unclosed comment")
        parts.append(text[position:start])
        position = end + 3


# Only fixed spellings from channel descriptors are shared across headers.
# Other spellings, attributes and empty elements use the general tag reader.
_CHANNEL_TAGS: dict[str, _XmlTag] = {
    f"<{prefix}{name}>": (bool(prefix), name, False)
    for name in ("channel", "label", "unit", "type", "location", "X", "Y", "Z")
    for prefix in ("", "/")
}


def _xml_tokens(text: str) -> Iterator[_XmlTag | str]:
    """Yield parsed tags and direct character data in document order."""
    position, length = 0, len(text)
    while position < length:
        if text[position] == "<":
            end = text.find(">", position + 1)
            stop = length if end < 0 else end + 1
            token = text[position:stop]
            parsed = _CHANNEL_TAGS.get(token) or _parse_xml_tag(token)
            if parsed is None:
                raise RequestRefusal(f"Malformed XML tag in LSL header: {token[:48]!r}")
            yield parsed
        else:
            next_tag = text.find("<", position)
            stop = length if next_tag < 0 else next_tag
            yield text[position:stop]
        position = stop


def _parse_xml_tag(token: str) -> _XmlTag | None:
    """Split one ``<…>`` token into closing flag, element name and self-closing flag.

    The token is read once from left to right. ``None`` marks a malformed tag: no closing
    ``>``, a nested angle bracket, no valid name, or text glued to the name.
    """
    if len(token) < 3 or token[-1] != ">":
        return None
    is_close = token[1] == "/"
    is_self_close = token[-2] == "/"
    start = 2 if is_close else 1
    end = len(token) - (2 if is_self_close else 1)
    name = _XML_NAME_RE.match(token, start, end)
    if name is None:
        return None
    if name.end() != end:
        rest = token[name.end() : end]
        if not rest[0].isspace() or "<" in rest or ">" in rest:
            return None
    return is_close, name.group(), is_self_close


@dataclass(slots=True)
class _XmlTreeBuilder:
    """Track the document root and its open ancestors while reading one LSL header."""

    root: _XmlNode | None = None
    stack: list[_XmlNode] = field(default_factory=list)

    def add_text(self, text: str) -> None:
        """Keep character data on the innermost open element and allow whitespace outside."""
        if self.stack:
            self.stack[-1].text_parts.append(text)
        elif text.strip():
            raise RequestRefusal("Unexpected character data outside XML root element")

    def add_tag(self, tag: _XmlTag) -> None:
        """Close the matching element or attach a new child within the depth limit."""
        closing, name, self_closing = tag
        if closing:
            if not self.stack or self.stack[-1].tag != name:
                raise RequestRefusal(f"Mismatched closing XML tag </{name}>")
            self.stack.pop()
            return

        if len(self.stack) >= MAX_XML_DEPTH:
            raise RequestRefusal(f"LSL XML nesting exceeds maximum depth {MAX_XML_DEPTH}")
        node = _XmlNode(tag=name, text_parts=[], children=[])
        if self.stack:
            self.stack[-1].children.append(node)
        elif self.root is None:
            self.root = node
        else:
            raise RequestRefusal("LSL XML payload contains multiple root elements")
        if not self_closing:
            self.stack.append(node)

    def finish(self) -> _XmlNode:
        """Return the single root only once all elements have closed."""
        if self.root is None or self.stack:
            raise RequestRefusal("LSL XML payload is empty or has unclosed tags")
        return self.root


def _parse_bounded_xml(xml_text: str) -> _XmlNode:
    """Parse an LSL header XML string with strict byte, depth, and DTD/entity bounds."""
    if len(xml_text.encode("utf-8")) > MAX_LSL_XML_BYTES:
        raise RequestRefusal(f"LSL XML payload exceeds {MAX_LSL_XML_BYTES} byte ceiling")
    lower = xml_text.lower()
    if "<!doctype" in lower or "<!entity" in lower:
        raise RequestRefusal("LSL XML payload must not contain DOCTYPE or ENTITY declarations")
    cleaned = _XML_DECL_RE.sub("", xml_text, count=1)
    cleaned = _strip_xml_comments(cleaned)

    tree = _XmlTreeBuilder()
    for token in _xml_tokens(cleaned):
        if isinstance(token, str):
            tree.add_text(token)
        else:
            tree.add_tag(token)
    return tree.finish()


def _match_profile_id(manufacturer: str, stream_name: str) -> str | None:
    """Match an LSL stream header against the fifteen catalogued research hardware profiles."""
    haystack = f"{manufacturer} {stream_name}".lower()
    for profile in LSL_RESEARCH_PROFILES:
        if any(token in haystack for token in profile.match_tokens):
            return profile.profile_id
    return None


def resolve_lsl_location_unit_scale_mm(raw_unit: str) -> float:
    """Resolve an LSL ``<location><unit>`` token to a millimetre scaling factor.

    Accepts empty/omitted (default ``mm`` per XDF ``EEG_Meta_Data``), case-sensitive
    SI symbols ``mm`` (×1), ``cm`` (×10), and ``m`` (×1000), and case-insensitive
    spelled-out metric names (``millimetre(s)``, ``millimeter(s)``, ``centimetre(s)``,
    ``centimeter(s)``, ``metre(s)``, ``meter(s)``). Miscased symbols (such as ``M``
    or ``CM``) and unsupported units (such as ``in``) fail closed with
    :class:`LslUnsupportedLocationUnitError`.
    """
    token = raw_unit.strip()
    symbol_scale = _LOCATION_SYMBOL_SCALE_MM.get(token)
    if symbol_scale is not None:
        return symbol_scale
    spelled_scale = _LOCATION_SPELLED_SCALE_MM.get(token.casefold())
    if spelled_scale is not None:
        return spelled_scale
    raise LslUnsupportedLocationUnitError(
        f"Unsupported LSL <location><unit> {raw_unit!r}; "
        "expected empty, mm, cm, m, or spelled-out metric length unit"
    )


def _parse_location_mm(channel_node: _XmlNode) -> tuple[float, float, float] | None:
    """Extract optional 3D electrode coordinates normalised to millimetres."""
    loc = channel_node.find_child("location")
    if loc is None:
        return None
    x_node = loc.find_child("X")
    y_node = loc.find_child("Y")
    z_node = loc.find_child("Z")
    if x_node is None or y_node is None or z_node is None:
        raise RequestRefusal("LSL channel <location> must declare <X>, <Y>, and <Z>")
    try:
        coords = (float(x_node.text()), float(y_node.text()), float(z_node.text()))
    except ValueError as exc:
        raise RequestRefusal("LSL channel <location> coordinates must be numeric") from exc
    if not all(math.isfinite(val) for val in coords):
        raise RequestRefusal("LSL channel <location> coordinates must be finite")
    scale = resolve_lsl_location_unit_scale_mm(loc.child_text("unit"))
    converted = (coords[0] * scale, coords[1] * scale, coords[2] * scale)
    if not all(math.isfinite(val) for val in converted):
        raise RequestRefusal("LSL channel <location> coordinates must be finite in millimetres")
    return converted


def _header_rate_hz(info: _XmlNode, override_hz: float) -> float:
    """Prefer the caller's positive rate, otherwise validate the optional stream rate."""
    if override_hz > 0.0:
        return override_hz
    raw = info.child_text("nominal_srate")
    if not raw:
        return 0.0
    try:
        rate = float(raw)
    except ValueError as exc:
        raise RequestRefusal("LSL <nominal_srate> must be numeric") from exc
    if not math.isfinite(rate) or rate < 0.0:
        raise RequestRefusal("LSL <nominal_srate> must be finite and non-negative")
    return rate


def _channel_descriptor(index: int, channel: _XmlNode, default_type: str) -> LslChannelDescriptor:
    """Resolve the units, modality and electrode position of one channel in stream order."""
    label = channel.child_text("label")
    if not label:
        raise RequestRefusal(f"LSL channel {index} is missing a non-empty <label>")
    raw_unit = channel.child_text("unit")
    ucum_unit, scale, offset, dimension = resolve_lsl_unit(raw_unit)
    channel_type = channel.child_text("type") or default_type
    validate_lsl_channel_unit_dimension(channel_type, raw_unit, dimension)
    return LslChannelDescriptor(
        index=index,
        label=label,
        channel_type=channel_type,
        raw_unit=raw_unit,
        ucum_unit=ucum_unit,
        physical_dimension=dimension,
        scale_to_ucum=scale,
        offset_to_ucum=offset,
        location_mm=_parse_location_mm(channel),
    )


def parse_lsl_desc_xml(
    xml_text: str,
    *,
    stream_name: str = "",
    stream_type: str = "",
    nominal_srate_hz: float = 0.0,
) -> LslAutoMappedStream:
    """Parse an LSL ``<info>`` or ``<desc>`` XML document into SI/UCUM channel mappings.

    Parameters
    ----------
    xml_text : str
        Raw XML document from ``pylsl.StreamInfo.as_xml()`` or an isolated ``<desc>`` block.
    stream_name : str
        Optional stream name override; falls back to ``<info><name>`` when blank.
    stream_type : str
        Optional modality override; falls back to ``<info><type>`` when blank.
    nominal_srate_hz : float
        Optional sampling rate override in hertz; falls back to ``<info><nominal_srate>``.

    Returns
    -------
    LslAutoMappedStream
        Validated channel labels, SI/UCUM units, physical dimensions, scaling
        factors, 3D coordinates, and matched hardware profile identifier.

    Raises
    ------
    RequestRefusal
        The XML, sampling rate, channel metadata or electrode coordinates are invalid.
    """
    if not math.isfinite(nominal_srate_hz) or nominal_srate_hz < 0.0:
        raise RequestRefusal("nominal_srate_hz must be finite and non-negative")
    root = _parse_bounded_xml(xml_text)

    resolved_name = stream_name.strip()
    resolved_type = stream_type.strip()
    resolved_srate = nominal_srate_hz
    if root.tag.lower() == "info":
        desc = root.find_child("desc")
        if desc is None:
            raise RequestRefusal("LSL <info> element is missing required <desc> child")
        resolved_name = resolved_name or root.child_text("name")
        resolved_type = resolved_type or root.child_text("type")
        resolved_srate = _header_rate_hz(root, nominal_srate_hz)
    elif root.tag.lower() == "desc":
        desc = root
    else:
        raise RequestRefusal(f"Expected <info> or <desc> root element, got <{root.tag}>")

    manufacturer = desc.child_text("manufacturer")
    cap = desc.find_child("cap")
    montage_scheme = cap.child_text("labelscheme") if cap is not None else ""

    channels_node = desc.find_child("channels")
    channel_nodes = channels_node.find_children("channel") if channels_node is not None else []
    if not channel_nodes:
        raise RequestRefusal("LSL <desc> must declare at least one <channels><channel> entry")

    default_type = resolved_type or "EEG"
    descriptors = tuple(
        _channel_descriptor(index, node, default_type) for index, node in enumerate(channel_nodes)
    )
    matched_profile_id = _match_profile_id(manufacturer, resolved_name)
    return LslAutoMappedStream(
        stream_name=resolved_name,
        stream_type=resolved_type,
        nominal_srate_hz=resolved_srate,
        manufacturer=manufacturer,
        montage_scheme=montage_scheme,
        matched_profile_id=matched_profile_id,
        channels=descriptors,
    )


def _scale_lsl_sample(
    sample: Sequence[float | str], channels: tuple[LslChannelDescriptor, ...]
) -> tuple[float, ...]:
    """Check the sample width and convert each reading to its channel's canonical unit."""
    if len(sample) != len(channels):
        raise ValueError(
            f"LSL sample channel count {len(sample)} != XML channel count {len(channels)}"
        )
    row: list[float] = []
    for raw, channel in zip(sample, channels, strict=True):
        value = float(raw) * channel.scale_to_ucum + channel.offset_to_ucum
        if not math.isfinite(value):
            raise ValueError(f"Non-finite LSL sample value on channel {channel.label!r}")
        row.append(value)
    return tuple(row)


def acquire_lsl_profile_window(
    source_id: str,
    *,
    sample_count: int = 8,
    timeout_s: float = 3.0,
) -> LslAcquiredWindow:
    """Connect to a live local LSL stream, auto-map its ``<desc>`` XML, and pull scaled samples.

    Refuses activation under the hosted production runtime profile. Imports
    ``pylsl`` lazily on invocation, measures ``inlet.time_correction()``, and
    applies the clock offset to every received LSL sample timestamp, scaling
    all channels into canonical SI/UCUM units.

    Parameters
    ----------
    source_id : str
        Exact LSL ``source_id`` property identifying the target local outlet.
    sample_count : int
        Number of consecutive samples to acquire (must be ``>= 1``).
    timeout_s : float
        Maximum seconds to wait for stream resolution, clock sync, and each sample.

    Returns
    -------
    LslAcquiredWindow
        Auto-mapped stream metadata, measured clock offset, corrected timestamps,
        and SI/UCUM-normalised sample tuples.

    Raises
    ------
    LocalHardwareRuntimeRequiredError
        Acquisition requires a local hardware runtime.
    TimeoutError
        The stream could not be resolved or a sample did not arrive in time.
    ValueError
        The source identifier, window or channel metadata is invalid, a sample
        has the wrong width, or a scaled value or corrected timestamp is non-finite.
    """
    if not local_hardware_transports_enabled():
        raise LocalHardwareRuntimeRequiredError()
    if not source_id.strip():
        raise ValueError("source_id must be non-empty")
    if sample_count < 1:
        raise ValueError("sample_count must be at least 1")
    if not math.isfinite(timeout_s) or timeout_s <= 0.0:
        raise ValueError("timeout_s must be finite and positive")

    import pylsl

    streams = pylsl.resolve_byprop("source_id", source_id, minimum=1, timeout=timeout_s)
    if not streams:
        raise TimeoutError(f"No LSL stream resolved for source_id={source_id!r}")

    inlet = pylsl.StreamInlet(streams[0], max_buflen=10)
    try:
        info_xml = str(inlet.info(timeout=timeout_s).as_xml())
        mapped = parse_lsl_desc_xml(info_xml)
        clock_offset_s = float(inlet.time_correction(timeout=min(2.0, timeout_s)))

        corrected_ts: list[float] = []
        scaled_rows: list[tuple[float, ...]] = []
        for _ in range(sample_count):
            sample, raw_ts = inlet.pull_sample(timeout=timeout_s)
            if sample is None or raw_ts is None:
                raise TimeoutError(f"Timed out pulling sample from LSL stream {source_id!r}")
            row = _scale_lsl_sample(sample, mapped.channels)
            corrected = float(raw_ts) + clock_offset_s
            if not math.isfinite(corrected):
                raise ValueError("Non-finite corrected LSL sample timestamp")
            scaled_rows.append(row)
            corrected_ts.append(corrected)
    finally:
        inlet.close_stream()

    return LslAcquiredWindow(
        stream=mapped,
        clock_offset_s=clock_offset_s,
        clock_uncertainty_ns=MIN_CLOCK_UNCERTAINTY_NS,
        corrected_timestamps_s=tuple(corrected_ts),
        scaled_samples=tuple(scaled_rows),
    )
