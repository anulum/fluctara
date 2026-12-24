# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Infrared Pupillometry & Declared-Schema LSL Gaze Intake
"""Infrared pupillometry conditioning and declared-schema LSL gaze intake.

Processes numerical gaze angles (degrees) and pupil diameter (millimetres) with
deterministic short-blink linear interpolation, long-occlusion exclusion, zero
eye or scene video persistence, and local-runtime LSL acquisition mapped
strictly by declared ``<desc><channels><channel>`` labels and case-sensitive
SI/UCUM units.

Notes
-----
- Pupil diameter is strongly confounded by ambient luminance and accommodation
  via the pupillary light reflex. ``tonic_pupil_dilation_index`` is a bounded
  logistic transform of ``mean_pupil_mm − baseline_pupil_mm`` and does not
  control for luminance or directly measure locus coeruleus–norepinephrine
  (LC-NE) neural activity.
- Pupil Labs Neon is intentionally not listed as an LSL pupillometry profile
  because ``pupil-labs/lsl-relay`` (commit ``da699cf9``,
  ``src/pupil_labs/lsl_relay/channels.py:36-55``) publishes only two ``Gaze``
  channels (``x``, ``y`` in pixels) with no pupil-diameter channel; such
  streams are refused fail closed with :class:`OcularLslSchemaError`.

References
----------
- Pupil Core LSL relay schema: ``labstreaminglayer/App-PupilLabs`` commit
  ``37dedd64c6a7691f9d8d3900f46d9b89f8e35e7e``,
  ``pupil_capture/pupil_capture_lsl_relay/gaze_scene_camera.py:31-40`` and
  ``channel.py:37-135`` (22-channel ``Gaze`` stream declaring ``confidence``,
  ``norm_pos_x/y``, ``gaze_point_3d_x/y/z``, ``eye_center{0,1}_3d_x/y/z``,
  ``gaze_normal{0,1}_x/y/z``, ``diameter{0,1}_2d`` in pixels, and
  ``diameter{0,1}_3d`` in millimetres).
- Pupil Labs Neon LSL relay schema: ``pupil-labs/lsl-relay`` commit
  ``da699cf91cd566d965cd70c402a8f9bae6316954``,
  ``src/pupil_labs/lsl_relay/channels.py:36-55`` (2-channel pixel gaze only).
- Physiological human pupil diameter bounds (0.8–10.0 mm, spanning constricted
  photopic/miotic states through scotopic mydriasis with tracker margin):
  B. Winn et al., *Investigative Ophthalmology & Visual Science* 35(3):1132–1137
  (1994); A. B. Watson and J. I. Yellott, *Journal of Vision* 12(10):12 (2012).
- Short-blink linear interpolation (<= 250 ms) and luminance caveats:
  S. Mathôt et al., *Behavior Research Methods* 50:94–106 (2018);
  S. Mathôt, *Journal of Cognition* 1(1):16 (2018).
- Background literature on pupil–arousal covariation under controlled luminance:
  S. Joshi et al., *Neuron* 89(1):221–233 (2016).
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal
from xml.parsers import expat

from fluctara.config import local_hardware_transports_enabled
from fluctara.devices.errors import LocalHardwareRuntimeRequiredError

MIN_PHYSIOLOGICAL_PUPIL_MM = 0.8
"""Lower physiological pupil bound in mm (Winn et al., 1994; Watson & Yellott, 2012)."""

MAX_PHYSIOLOGICAL_PUPIL_MM = 10.0
"""Upper physiological pupil bound in mm (Winn et al., 1994; Watson & Yellott, 2012)."""

DEFAULT_MIN_CONFIDENCE = 0.6
"""Minimum tracker confidence required to treat a pupil sample as unoccluded."""

DEFAULT_MAX_BLINK_INTERP_MS = 250.0
"""Maximum internal blink gap (ms) eligible for linear interpolation (Mathôt et al., 2018)."""

TONIC_DILATION_LOGISTIC_SLOPE_PER_MM = 1.5
"""Heuristic logistic scaling slope (mm^-1) mapping ±1.5 mm tonic dilation onto ~[0.095, 0.905]."""

MAX_OCULAR_LSL_XML_BYTES = 262_144
"""Maximum UTF-8 byte length accepted for an LSL ``<info>`` XML descriptor."""

MAX_OCULAR_LSL_XML_DEPTH = 32
"""Maximum XML element nesting depth accepted in an LSL ``<info>`` descriptor."""

MAX_OCULAR_LSL_XML_NODES = 4_096
"""Maximum XML element count accepted in an LSL ``<info>`` descriptor."""

_LENGTH_TO_MM_SYMBOLS: dict[str, float] = {
    "mm": 1.0,
    "m": 1000.0,
    "cm": 10.0,
    "um": 0.001,
}
_LENGTH_TO_MM_WORDS: dict[str, float] = {
    "millimeter": 1.0,
    "millimeters": 1.0,
    "millimetre": 1.0,
    "millimetres": 1.0,
    "meter": 1000.0,
    "meters": 1000.0,
    "metre": 1000.0,
    "metres": 1000.0,
    "centimeter": 10.0,
    "centimeters": 10.0,
    "centimetre": 10.0,
    "centimetres": 10.0,
    "micrometer": 0.001,
    "micrometers": 0.001,
    "micrometre": 0.001,
    "micrometres": 0.001,
}
_ANGLE_TO_DEG_SYMBOLS: dict[str, float] = {
    "deg": 1.0,
    "rad": 180.0 / math.pi,
}
_ANGLE_TO_DEG_WORDS: dict[str, float] = {
    "degree": 1.0,
    "degrees": 1.0,
    "radian": 180.0 / math.pi,
    "radians": 180.0 / math.pi,
}
_CONFIDENCE_UNITS: frozenset[str] = frozenset({"1", "normalized", "normalised", "unitless"})
_MM_DEFAULT_PUPIL_LABELS: frozenset[str] = frozenset(
    {"diameter0_3d", "diameter1_3d", "pupil_diameter_mm", "pupil_left_mm", "pupil_right_mm"}
)
_UNIT_REQUIRED_PUPIL_LABELS: frozenset[str] = frozenset(
    {"pupil_diameter", "pupil_left", "pupil_right", "diameter_left", "diameter_right"}
)


class OcularLslSchemaError(ValueError):
    """Raised when an ocular LSL stream lacks valid declared channel labels or units."""


@dataclass(frozen=True)
class OcularDeviceProfile:
    """Reference descriptor for one eye-tracking or pupillometry hardware family.

    Attributes
    ----------
    profile_id : str
        Stable lowercase identifier.
    display_name : str
        Human-readable sensor family name.
    nominal_rate_hz : float
        Nominal optical tracking rate in hertz.
    transport : str
        Required local acquisition transport.
    video_persistence : str
        Explicit guarantee that zero eye/scene video frames are persisted.
    qualification_status : str
        Honest integration and bench qualification status
        (``"ADAPTER_IMPLEMENTED_UNQUALIFIED"`` only when a reader exists;
        ``"NOT_INTEGRATED"`` otherwise).
    notes : str
        Primary-specification provenance or explicit reason when not integrated.
    """

    profile_id: str
    display_name: str
    nominal_rate_hz: float
    transport: str
    video_persistence: str = "NONE_EPHEMERAL_NUMERICAL_ONLY"
    qualification_status: str = "ADAPTER_IMPLEMENTED_UNQUALIFIED"
    notes: str = ""


OCULAR_DEVICE_PROFILES: tuple[OcularDeviceProfile, ...] = (
    OcularDeviceProfile(
        profile_id="pupil_labs_core",
        display_name="Pupil Labs Core (App-PupilLabs LSL 3D Pupil & Gaze)",
        nominal_rate_hz=200.0,
        transport="lsl_local",
        qualification_status="ADAPTER_IMPLEMENTED_UNQUALIFIED",
        notes=(
            "Ingested via declared <desc><channels> mapping for the 22-channel "
            "App-PupilLabs Gaze relay (diameter0_3d/diameter1_3d in mm, confidence, "
            "gaze_point_3d_x/y/z); bench qualification pending."
        ),
    ),
    OcularDeviceProfile(
        profile_id="gazepoint_gp3_hd",
        display_name="Gazepoint GP3 HD (Open Gaze TCP API v2.0)",
        nominal_rate_hz=150.0,
        transport="local_tcp",
        qualification_status="ADAPTER_IMPLEMENTED_UNQUALIFIED",
        notes=(
            "Ingested via Open Gaze API v2.0 local TCP reader enabling TIME, POG_FIX, "
            "PUPIL_LEFT/RIGHT, and EYE_LEFT/RIGHT (LPUPILD/RPUPILD in SI metres gated "
            "by LPUPILV/RPUPILV); bench qualification pending."
        ),
    ),
    OcularDeviceProfile(
        profile_id="lsl_labelled_pupillometry",
        display_name="Labelled LSL Infrared Pupillometry Stream",
        nominal_rate_hz=200.0,
        transport="lsl_local",
        qualification_status="ADAPTER_IMPLEMENTED_UNQUALIFIED",
        notes=(
            "Generic local LSL reader requiring declared <desc><channels> labels "
            "(confidence plus SI/UCUM length-unit pupil channels in mm, m, cm, or um); "
            "unlabelled or pixel-only streams are refused fail closed."
        ),
    ),
    OcularDeviceProfile(
        profile_id="tobii_pro_fusion",
        display_name="Tobii Pro Fusion / Spectrum",
        nominal_rate_hz=250.0,
        transport="vendor_sdk",
        qualification_status="NOT_INTEGRATED",
        notes="No vendor Tobii Pro SDK or LSL relay reader is implemented in this package.",
    ),
    OcularDeviceProfile(
        profile_id="sr_research_eyelink",
        display_name="SR Research EyeLink 1000 Plus",
        nominal_rate_hz=500.0,
        transport="vendor_sdk",
        qualification_status="NOT_INTEGRATED",
        notes=(
            "No EyeLink SDK or relay reader is implemented; EyeLink outputs uncalibrated "
            "camera pupil area or diameter counts rather than SI millimetres without "
            "physical artificial-pupil calibration."
        ),
    ),
)
"""Open eye-tracking and infrared pupillometry hardware reference profiles."""


@dataclass(frozen=True)
class OcularLslChannelMap:
    """Resolved channel indices and physical scale factors for an ocular LSL stream.

    Attributes
    ----------
    pupil_channels : tuple[tuple[int, float], ...]
        Non-empty sequence of ``(channel_index, scale_to_mm)`` pairs for valid
        physical pupil-diameter channels.
    confidence_index : int
        Zero-based channel index carrying sample tracking confidence in ``[0, 1]``.
    gaze_mode : Literal["angular", "gaze_point_3d", "none"]
        How gaze direction is extracted from each sample row.
    azimuth_index : int | None
        Zero-based horizontal gaze angle channel index when ``gaze_mode == "angular"``.
    azimuth_scale_to_deg : float
        Multiplier converting raw azimuth samples to degrees.
    elevation_index : int | None
        Zero-based vertical gaze angle channel index when ``gaze_mode == "angular"``.
    elevation_scale_to_deg : float
        Multiplier converting raw elevation samples to degrees.
    gaze_3d_indices : tuple[int, int, int] | None
        Zero-based ``(x, y, z)`` channel indices when ``gaze_mode == "gaze_point_3d"``.
    """

    pupil_channels: tuple[tuple[int, float], ...]
    confidence_index: int
    gaze_mode: Literal["angular", "gaze_point_3d", "none"] = "none"
    azimuth_index: int | None = None
    azimuth_scale_to_deg: float = 1.0
    elevation_index: int | None = None
    elevation_scale_to_deg: float = 1.0
    gaze_3d_indices: tuple[int, int, int] | None = None


@dataclass(frozen=True)
class _XmlNode:
    """Represent one ocular stream metadata element with its text and ordered children."""

    tag: str
    text: str
    children: tuple[_XmlNode, ...] = ()

    def find(self, tag: str) -> _XmlNode | None:
        """Return the first direct child with the requested tag, if present."""
        for child in self.children:
            if child.tag == tag:
                return child
        return None

    def findtext(self, tag: str) -> str:
        """Read the first matching child’s trimmed text or return an empty string."""
        child = self.find(tag)
        return child.text.strip() if child is not None else ""


def _refuse_dtd_or_entity(*_args: object) -> None:
    """Reject document type and entity declarations in ocular stream metadata."""
    raise OcularLslSchemaError("DTD or ENTITY declarations are refused in ocular LSL XML.")


def _parse_bounded_lsl_xml(xml_text: str) -> _XmlNode:
    """Parse an LSL ``<info>`` XML string with Expat under strict size, depth, and DTD guards."""
    raw = xml_text.encode("utf-8")
    if len(raw) > MAX_OCULAR_LSL_XML_BYTES:
        raise OcularLslSchemaError(
            f"Ocular LSL XML descriptor exceeds {MAX_OCULAR_LSL_XML_BYTES} bytes."
        )
    stack: list[tuple[str, list[str], list[_XmlNode]]] = []
    roots: list[_XmlNode] = []
    node_count = 0

    def _on_start(name: str, _attrs: dict[str, str]) -> None:
        """Apply the ocular XML depth and node limits before opening an element."""
        nonlocal node_count
        node_count += 1
        if len(stack) >= MAX_OCULAR_LSL_XML_DEPTH or node_count > MAX_OCULAR_LSL_XML_NODES:
            raise OcularLslSchemaError(
                "Ocular LSL XML descriptor exceeds structural depth or node limits."
            )
        stack.append((name, [], []))

    def _on_char(data: str) -> None:
        """Accumulate text fragments for the current ocular metadata element."""
        stack[-1][1].append(data)

    def _on_end(_name: str) -> None:
        """Attach a completed ocular metadata node to its parent or the document roots."""
        tag, chunks, children = stack.pop()
        node = _XmlNode(tag=tag, text="".join(chunks), children=tuple(children))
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
        raise OcularLslSchemaError(f"Malformed ocular LSL XML metadata: {exc}") from exc
    return roots[0]


def _normalise_ucum_micro(raw_unit: str) -> str:
    """Trim the unit and replace either Unicode micro character with ASCII u."""
    return raw_unit.strip().replace("\u00b5", "u").replace("\u03bc", "u")


def _resolve_length_scale_to_mm(raw_unit: str, label: str) -> float:
    """Resolve the conversion factor from a supported length unit to millimetres."""
    symbol = _normalise_ucum_micro(raw_unit)
    if symbol in _LENGTH_TO_MM_SYMBOLS:
        return _LENGTH_TO_MM_SYMBOLS[symbol]
    word_scale = _LENGTH_TO_MM_WORDS.get(symbol.lower())
    if word_scale is not None:
        return word_scale
    raise OcularLslSchemaError(
        f"Ocular LSL channel {label!r} declares unsupported length unit {raw_unit!r}; "
        "expected case-sensitive SI/UCUM length unit ('mm', 'm', 'cm', or 'um')."
    )


def _resolve_angle_scale_to_deg(raw_unit: str, label: str) -> float:
    """Resolve the case-sensitive degree or radian symbol to a scale in degrees."""
    symbol = raw_unit.strip()
    if symbol in _ANGLE_TO_DEG_SYMBOLS:
        return _ANGLE_TO_DEG_SYMBOLS[symbol]
    word_scale = _ANGLE_TO_DEG_WORDS.get(symbol.lower())
    if word_scale is not None:
        return word_scale
    raise OcularLslSchemaError(
        f"Ocular LSL gaze channel {label!r} declares unsupported angular unit {raw_unit!r}; "
        "expected case-sensitive 'deg' or 'rad'."
    )


def resolve_ocular_lsl_channel_map(xml_text: str, channel_count: int) -> OcularLslChannelMap:
    """Resolve ocular LSL channel indices and units strictly from ``<desc><channels>`` XML.

    Parameters
    ----------
    xml_text : str
        XML document returned by ``pylsl.StreamInfo.as_xml()``.
    channel_count : int
        Positive channel count declared on the LSL ``StreamInfo``.

    Returns
    -------
    OcularLslChannelMap
        Validated mapping of pupil diameter, confidence, and optional gaze channels.

    Raises
    ------
    OcularLslSchemaError
        When XML is unsafe/malformed, channel labels are absent or mismatched,
        a ``confidence`` channel is missing, units are wrong-case or incompatible
        with physical dimensions, or no millimetre pupil channel is declared.
    """
    if channel_count < 1:
        raise OcularLslSchemaError("Ocular LSL channel_count must be at least 1.")
    root = _parse_bounded_lsl_xml(xml_text)
    desc = root.find("desc")
    channels_el = desc.find("channels") if desc is not None else None
    if channels_el is None:
        raise OcularLslSchemaError(
            "Ocular LSL stream must declare <desc><channels> labels; "
            "positional layouts are refused."
        )
    channel_nodes = tuple(child for child in channels_el.children if child.tag == "channel")
    if len(channel_nodes) != channel_count:
        raise OcularLslSchemaError(
            f"Ocular LSL <desc><channels> count ({len(channel_nodes)}) does not match "
            f"stream channel_count ({channel_count})."
        )

    pupil_channels: list[tuple[int, float]] = []
    confidence_index: int | None = None
    azimuth: tuple[int, float] | None = None
    elevation: tuple[int, float] | None = None
    gaze_3d: dict[str, tuple[int, float]] = {}

    for idx, ch_el in enumerate(channel_nodes):
        raw_label = ch_el.findtext("label")
        if not raw_label:
            raise OcularLslSchemaError(
                f"Ocular LSL channel at index {idx} is missing a non-empty <label>."
            )
        label_key = raw_label.lower()
        raw_unit = ch_el.findtext("unit")

        if label_key in _MM_DEFAULT_PUPIL_LABELS:
            scale_mm = _resolve_length_scale_to_mm(raw_unit, raw_label) if raw_unit else 1.0
            pupil_channels.append((idx, scale_mm))
        elif label_key in _UNIT_REQUIRED_PUPIL_LABELS:
            if not raw_unit:
                raise OcularLslSchemaError(
                    f"Ocular LSL pupil channel {raw_label!r} must declare an explicit "
                    "SI/UCUM length <unit> ('mm', 'm', 'cm', or 'um')."
                )
            pupil_channels.append((idx, _resolve_length_scale_to_mm(raw_unit, raw_label)))
        elif label_key == "confidence":
            if raw_unit and raw_unit != "1" and raw_unit.lower() not in _CONFIDENCE_UNITS:
                raise OcularLslSchemaError(
                    f"Ocular LSL confidence channel declares incompatible unit {raw_unit!r}."
                )
            confidence_index = idx
        elif label_key in {"gaze_azimuth_deg", "azimuth"}:
            if not raw_unit:
                if label_key == "azimuth":
                    raise OcularLslSchemaError(
                        "Ocular LSL 'azimuth' channel must declare angular <unit> ('deg' or 'rad')."
                    )
                az_scale = 1.0
            else:
                az_scale = _resolve_angle_scale_to_deg(raw_unit, raw_label)
            azimuth = (idx, az_scale)
        elif label_key in {"gaze_elevation_deg", "elevation"}:
            if not raw_unit:
                if label_key == "elevation":
                    raise OcularLslSchemaError(
                        "Ocular LSL 'elevation' channel must declare angular <unit> "
                        "('deg' or 'rad')."
                    )
                el_scale = 1.0
            else:
                el_scale = _resolve_angle_scale_to_deg(raw_unit, raw_label)
            elevation = (idx, el_scale)
        elif label_key in {"gaze_point_3d_x", "gaze_point_3d_y", "gaze_point_3d_z"}:
            g3d_scale = _resolve_length_scale_to_mm(raw_unit, raw_label) if raw_unit else 1.0
            gaze_3d[label_key[-1]] = (idx, g3d_scale)

    if not pupil_channels:
        raise OcularLslSchemaError(
            "Ocular LSL stream declares no physical millimetre pupil-diameter channel "
            "(for example 'diameter0_3d', 'diameter1_3d', or 'pupil_diameter_mm')."
        )
    if confidence_index is None:
        raise OcularLslSchemaError(
            "Ocular LSL stream must declare a 'confidence' channel in <desc><channels>."
        )

    if azimuth is not None and elevation is not None:
        return OcularLslChannelMap(
            pupil_channels=tuple(pupil_channels),
            confidence_index=confidence_index,
            gaze_mode="angular",
            azimuth_index=azimuth[0],
            azimuth_scale_to_deg=azimuth[1],
            elevation_index=elevation[0],
            elevation_scale_to_deg=elevation[1],
        )
    if len(gaze_3d) == 3:
        scales = {gaze_3d["x"][1], gaze_3d["y"][1], gaze_3d["z"][1]}
        if len(scales) != 1:
            raise OcularLslSchemaError(
                "Ocular LSL gaze_point_3d_x/y/z channels must share identical length units."
            )
        return OcularLslChannelMap(
            pupil_channels=tuple(pupil_channels),
            confidence_index=confidence_index,
            gaze_mode="gaze_point_3d",
            gaze_3d_indices=(gaze_3d["x"][0], gaze_3d["y"][0], gaze_3d["z"][0]),
        )
    return OcularLslChannelMap(
        pupil_channels=tuple(pupil_channels),
        confidence_index=confidence_index,
        gaze_mode="none",
    )


@dataclass(frozen=True)
class PupilGazeSample:
    """One ephemeral numerical eye-tracking and pupillometry observation.

    Attributes
    ----------
    timestamp_s : float
        Monotonic or clock-corrected acquisition timestamp in seconds.
    gaze_azimuth_deg : float
        Horizontal gaze angle in degrees within ``[−90.0, 90.0]``.
    gaze_elevation_deg : float
        Vertical gaze angle in degrees within ``[−90.0, 90.0]``.
    pupil_diameter_mm : float
        Measured pupil diameter in millimetres (values outside ``[0.8, 10.0]``
        or non-finite values are treated as blink/occlusion drops).
    confidence : float
        Tracker sample confidence in ``[0.0, 1.0]``.
    """

    timestamp_s: float
    gaze_azimuth_deg: float
    gaze_elevation_deg: float
    pupil_diameter_mm: float
    confidence: float = 1.0


@dataclass(frozen=True)
class PupillometrySummary:
    """Blink-conditioned pupillometry metrics and bounded tonic dilation index.

    Attributes
    ----------
    mean_pupil_mm : float
        Mean conditioned pupil diameter across valid and short-interpolated samples.
    tonic_dilation_delta_mm : float
        Signed dilation offset ``mean_pupil_mm − baseline_pupil_mm`` in millimetres.
    peak_dilation_velocity_mm_s : float
        Maximum absolute pupil change rate in millimetres per second.
    tonic_pupil_dilation_index : float
        Bounded logistic transform
        ``1 / (1 + exp(−1.5 * (mean_pupil_mm − baseline_pupil_mm)))`` in
        ``(0.0, 1.0)``. Confounded by ambient luminance (pupillary light reflex);
        does not directly measure LC-NE neural activity.
    valid_sample_fraction : float
        Fraction of raw input samples passing physiological and confidence gates.
    blink_dropped_samples : int
        Count of occluded samples excluded without extrapolation.
    interpolated_samples : int
        Count of short-blink samples linearly interpolated between valid bounds.
    cleaned_pupil_mm : tuple[float, ...]
        Finite conditioned pupil diameter sequence (excluded drops omitted).
    """

    mean_pupil_mm: float
    tonic_dilation_delta_mm: float
    peak_dilation_velocity_mm_s: float
    tonic_pupil_dilation_index: float
    valid_sample_fraction: float
    blink_dropped_samples: int
    interpolated_samples: int
    cleaned_pupil_mm: tuple[float, ...]


def analyse_pupillometry(
    samples: Sequence[PupilGazeSample],
    *,
    baseline_pupil_mm: float = 4.0,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
    max_blink_interp_ms: float = DEFAULT_MAX_BLINK_INTERP_MS,
) -> PupillometrySummary:
    """Condition pupillometry samples against blink occlusions and summarise tonic dilation.

    Short internal blink gaps bounded by valid samples on both sides and spanning
    at most ``max_blink_interp_ms`` (default 250 ms; Mathôt et al., 2018) are
    linearly interpolated. Longer occlusions and leading/trailing occluded spans
    are excluded rather than extrapolated. ``tonic_pupil_dilation_index`` applies
    the bounded logistic transform
    ``1 / (1 + exp(−1.5 * (mean_pupil_mm − baseline_pupil_mm)))`` where the
    heuristic ``1.5 mm^-1`` slope maps ``±1.5 mm`` dilation onto ``[0.095, 0.905]``;
    callers must control ambient luminance because the pupillary light reflex
    confounds pupil diameter.

    Parameters
    ----------
    samples : Sequence[PupilGazeSample]
        Strictly time-ordered sequence of at least 4 eye-tracking samples.
    baseline_pupil_mm : float
        Resting baseline pupil diameter in millimetres within ``[0.8, 10.0]``.
    min_confidence : float
        Minimum tracker confidence in ``(0.0, 1.0]`` required for valid samples.
    max_blink_interp_ms : float
        Non-negative maximum blink gap duration in milliseconds for interpolation.

    Returns
    -------
    PupillometrySummary
        Blink-conditioned pupil summary and bounded tonic pupil-dilation index.

    Raises
    ------
    ValueError
        When inputs violate timestamp, angle, parameter, or valid-sample bounds.
    """
    n = len(samples)
    if n < 4:
        raise ValueError("At least 4 pupillometry samples are required.")
    if not math.isfinite(baseline_pupil_mm) or not (
        MIN_PHYSIOLOGICAL_PUPIL_MM <= baseline_pupil_mm <= MAX_PHYSIOLOGICAL_PUPIL_MM
    ):
        raise ValueError("baseline_pupil_mm must be finite and within [0.8, 10.0] mm.")
    if not math.isfinite(min_confidence) or not (0.0 < min_confidence <= 1.0):
        raise ValueError("min_confidence must be finite and within (0.0, 1.0].")
    if not math.isfinite(max_blink_interp_ms) or max_blink_interp_ms < 0.0:
        raise ValueError("max_blink_interp_ms must be finite and non-negative.")

    timestamps: list[float] = []
    valid_flags: list[bool] = []
    prev_t = -math.inf
    for item in samples:
        t_val = float(item.timestamp_s)
        if not math.isfinite(t_val) or t_val < 0.0 or t_val <= prev_t:
            raise ValueError("Sample timestamps must be finite, non-negative, strictly increasing.")
        az = float(item.gaze_azimuth_deg)
        el = float(item.gaze_elevation_deg)
        if not (math.isfinite(az) and -90.0 <= az <= 90.0):
            raise ValueError("gaze_azimuth_deg must be finite and within [-90.0, 90.0].")
        if not (math.isfinite(el) and -90.0 <= el <= 90.0):
            raise ValueError("gaze_elevation_deg must be finite and within [-90.0, 90.0].")
        conf = float(item.confidence)
        if not (math.isfinite(conf) and 0.0 <= conf <= 1.0):
            raise ValueError("Sample confidence must be finite and within [0.0, 1.0].")

        pupil = float(item.pupil_diameter_mm)
        is_valid = (
            math.isfinite(pupil)
            and MIN_PHYSIOLOGICAL_PUPIL_MM <= pupil <= MAX_PHYSIOLOGICAL_PUPIL_MM
            and conf >= min_confidence
        )
        timestamps.append(t_val)
        valid_flags.append(is_valid)
        prev_t = t_val

    valid_count = sum(1 for flag in valid_flags if flag)
    if valid_count < 2:
        raise ValueError("At least two valid non-occluded pupil samples are required.")

    cleaned: list[float | None] = [
        float(item.pupil_diameter_mm) if flag else None
        for item, flag in zip(samples, valid_flags, strict=True)
    ]

    interpolated_samples = 0
    blink_dropped_samples = 0
    idx = 0
    while idx < n:
        if valid_flags[idx]:
            idx += 1
            continue
        run_start = idx
        while idx < n and not valid_flags[idx]:
            idx += 1
        run_end = idx - 1
        run_len = run_end - run_start + 1
        left = run_start - 1
        right = run_end + 1
        if left >= 0 and right < n:
            dt_s = timestamps[right] - timestamps[left]
            if dt_s * 1000.0 <= max_blink_interp_ms:
                p_left = float(samples[left].pupil_diameter_mm)
                p_right = float(samples[right].pupil_diameter_mm)
                for k in range(run_start, run_end + 1):
                    alpha = (timestamps[k] - timestamps[left]) / dt_s
                    cleaned[k] = p_left + alpha * (p_right - p_left)
                interpolated_samples += run_len
            else:
                blink_dropped_samples += run_len
        else:
            blink_dropped_samples += run_len

    kept: list[tuple[float, float]] = [
        (t_val, p_val)
        for t_val, p_val in zip(timestamps, cleaned, strict=True)
        if p_val is not None
    ]
    mean_pupil = sum(p_val for _, p_val in kept) / len(kept)
    tonic_delta = mean_pupil - baseline_pupil_mm
    peak_vel = max(abs((p2 - p1) / (t2 - t1)) for (t1, p1), (t2, p2) in itertools.pairwise(kept))
    dilation_index = 1.0 / (1.0 + math.exp(-TONIC_DILATION_LOGISTIC_SLOPE_PER_MM * tonic_delta))

    return PupillometrySummary(
        mean_pupil_mm=mean_pupil,
        tonic_dilation_delta_mm=tonic_delta,
        peak_dilation_velocity_mm_s=peak_vel,
        tonic_pupil_dilation_index=dilation_index,
        valid_sample_fraction=valid_count / n,
        blink_dropped_samples=blink_dropped_samples,
        interpolated_samples=interpolated_samples,
        cleaned_pupil_mm=tuple(p_val for _, p_val in kept),
    )


def _clamp_angle(deg: float) -> float:
    """Limit ocular angles to the range from minus 90 to 90 degrees."""
    return max(-90.0, min(90.0, deg))


def _row_to_sample(
    row: Sequence[float],
    timestamp_s: float,
    channel_map: OcularLslChannelMap,
) -> PupilGazeSample:
    """Convert one numerical LSL sample row using a validated channel map."""
    valid_pupils: list[float] = []
    for ch_idx, scale_mm in channel_map.pupil_channels:
        val = float(row[ch_idx]) * scale_mm
        if math.isfinite(val) and val > 0.0:
            valid_pupils.append(val)
    pupil_mm = sum(valid_pupils) / len(valid_pupils) if valid_pupils else 0.0

    raw_conf = float(row[channel_map.confidence_index])
    confidence = raw_conf if math.isfinite(raw_conf) else 0.0

    az_deg = 0.0
    el_deg = 0.0
    if (
        channel_map.gaze_mode == "angular"
        and channel_map.azimuth_index is not None
        and channel_map.elevation_index is not None
    ):
        raw_az = float(row[channel_map.azimuth_index]) * channel_map.azimuth_scale_to_deg
        raw_el = float(row[channel_map.elevation_index]) * channel_map.elevation_scale_to_deg
        if math.isfinite(raw_az) and math.isfinite(raw_el):
            az_deg = _clamp_angle(raw_az)
            el_deg = _clamp_angle(raw_el)
        else:
            confidence = 0.0
    elif channel_map.gaze_mode == "gaze_point_3d" and channel_map.gaze_3d_indices is not None:
        ix, iy, iz = channel_map.gaze_3d_indices
        gx, gy, gz = float(row[ix]), float(row[iy]), float(row[iz])
        if math.isfinite(gx) and math.isfinite(gy) and math.isfinite(gz) and gz > 0.0:
            az_deg = _clamp_angle(math.degrees(math.atan2(gx, gz)))
            el_deg = _clamp_angle(math.degrees(math.atan2(gy, math.hypot(gx, gz))))
        else:
            confidence = 0.0

    return PupilGazeSample(
        timestamp_s=timestamp_s,
        gaze_azimuth_deg=az_deg,
        gaze_elevation_deg=el_deg,
        pupil_diameter_mm=pupil_mm,
        confidence=confidence,
    )


def capture_pupil_lsl_chunk(
    *,
    stream_name: str | None = None,
    stream_type: str = "Gaze",
    max_samples: int = 256,
    resolve_timeout_s: float = 2.0,
    baseline_pupil_mm: float = 4.0,
) -> PupillometrySummary:
    """Capture one clock-corrected pupillometry chunk over local LSL by declared channel schema.

    Channels are resolved strictly from the stream's ``<desc><channels>`` labels
    and case-sensitive SI/UCUM units (for example, Pupil Core ``App-PupilLabs``
    ``diameter0_3d``/``diameter1_3d`` + ``confidence`` + ``gaze_point_3d_x/y/z``,
    or labelled pupillometry streams declaring ``mm``/``m``/``cm``/``um``).
    Unlabelled streams or gaze-pixel-only relays (such as Neon's 2-channel
    ``[x, y]`` relay) are refused with :class:`OcularLslSchemaError`. Zero
    camera or eye-video frames are ever requested or stored.

    Parameters
    ----------
    stream_name : str | None
        Optional exact LSL stream name filter (falls back to ``stream_type``).
    stream_type : str
        LSL stream type filter when ``stream_name`` is ``None`` (default ``"Gaze"``).
    max_samples : int
        Maximum samples to pull from the inlet (must be ``>= 4``).
    resolve_timeout_s : float
        Positive LSL discovery timeout in seconds.
    baseline_pupil_mm : float
        Resting baseline pupil diameter in millimetres.

    Returns
    -------
    PupillometrySummary
        Blink-conditioned pupillometry summary and bounded tonic pupil-dilation index.

    Raises
    ------
    LocalHardwareRuntimeRequiredError
        When invoked under the hosted production profile.
    ValueError
        When parameters are invalid, no matching LSL stream is found, or fewer
        than 4 samples arrive.

    Notes
    -----
    ``OcularLslSchemaError`` — When the stream's ``<desc><channels>`` metadata lacks
    valid labels or physical millimetre pupil channels.
    """
    if not local_hardware_transports_enabled():
        raise LocalHardwareRuntimeRequiredError()
    if max_samples < 4:
        raise ValueError("max_samples must be at least 4.")
    if not math.isfinite(resolve_timeout_s) or resolve_timeout_s <= 0.0:
        raise ValueError("resolve_timeout_s must be positive and finite.")
    if not stream_type.strip():
        raise ValueError("stream_type must be non-empty.")

    import pylsl

    if stream_name is not None:
        streams = pylsl.resolve_byprop("name", stream_name, minimum=1, timeout=resolve_timeout_s)
    else:
        streams = pylsl.resolve_byprop("type", stream_type, minimum=1, timeout=resolve_timeout_s)
    if not streams:
        raise ValueError("No matching local LSL ocular stream found within timeout.")

    inlet = pylsl.StreamInlet(streams[0], max_buflen=10, recover=False)
    try:
        inlet.open_stream(timeout=max(2.0, resolve_timeout_s))
        info = inlet.info(timeout=max(2.0, resolve_timeout_s))
        channel_map = resolve_ocular_lsl_channel_map(
            str(info.as_xml()),
            int(info.channel_count()),
        )
        offset_s = float(inlet.time_correction(timeout=max(2.0, resolve_timeout_s)))
        raw_samples, raw_ts = inlet.pull_chunk(timeout=resolve_timeout_s, max_samples=max_samples)
    finally:
        inlet.close_stream()

    if raw_samples is None or raw_ts is None or len(raw_samples) < 4:
        raise ValueError("Insufficient ocular LSL samples received (at least 4 required).")

    base_ts = float(raw_ts[0]) + offset_s
    parsed_samples = [
        _row_to_sample(row, max(0.0, (float(ts) + offset_s) - base_ts), channel_map)
        for row, ts in zip(raw_samples, raw_ts, strict=True)
    ]
    return analyse_pupillometry(parsed_samples, baseline_pupil_mm=baseline_pupil_mm)
