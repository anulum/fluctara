# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ITU-R BT.1702-3 isoluminant and saturated-red colour screening
"""Project and screen sRGB palettes under ITU-R BT.1702-3 luminance and red-flash bounds.

Moving cymatic and sacred-geometry fields modulate scalar phase across every
pixel at 60 to 120 frames per second. Mapping a moving scalar field directly
through a raw luminance ramp turns spatial motion into per-pixel and frame-mean
luminance modulation, and raw warm palettes (such as ``thermal`` or ``chakra``)
contain deep red stops whose linear red ratio ``R / (R + G + B)`` exceeds the
``0.80`` saturated-red threshold in ITU-R BT.1702-3 Annex 1 §2.2.

Because relative luminance

    Y(R, G, B) = 0.2126·R + 0.7152·G + 0.0722·B

is a linear functional on linear sRGB ``[0, 1]^3`` and the saturated-red safety
bound ``R - rho_max * (R + G + B) <= 0`` is a closed half-space, their
intersection with ``[0, 1]^3`` at ``Y = Y_0`` is a convex polygon. Projecting
palette stops onto that polygon and interpolating **in linear light** before
IEC 61966-2-1 gamma encoding holds ``Y == Y_0`` and ``rho_red <= rho_max``
analytically at every scalar value ``v in [0, 1]`` and every quadrature angle.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import numpy as np
from numpy.typing import NDArray

#: Default Rec.709 relative luminance plane for isoluminant cymatic rendering
#: (encodes to ~0.461 sRGB neutral mid-charcoal, comfortable in dim rooms).
ISOLUMINANT_TARGET_Y = 0.18

#: ITU-R BT.1702-3 Annex 1 §2.2 linear red-ratio threshold defining a saturated red.
SATURATED_RED_RATIO_LIMIT = 0.80

#: ITU-R BT.1702-3 Annex 1 §2.2 opposing saturated-red transition threshold.
SATURATED_RED_DELTA_LIMIT = 20.0

#: Conservative red-ratio ceiling enforced during isoluminant stop projection.
MAX_SAFE_RED_RATIO = 0.72

#: Maximum Rec.709 luminance excursion across 8-bit sRGB quantised isoluminant frames.
MAX_ISOLUMINANT_DELTA_Y = 0.02

#: Rec.709 / sRGB linear-light relative luminance weights summing to 1.0.
_BT709_WEIGHTS = (0.2126, 0.7152, 0.0722)

#: Opponent cool-slate to warm-sand stops used when an input palette is achromatic.
_ACHROMATIC_OPPONENT_U8: tuple[tuple[int, int, int], tuple[int, int, int]] = (
    (28, 48, 78),
    (195, 168, 118),
)


@dataclass(frozen=True)
class RgbSequenceScreening:
    """ITU-R BT.1702-3 constant-luminance and saturated-red screening verdict.

    Attributes
    ----------
    min_luminance : float
        Smallest per-pixel Rec.709 relative luminance observed across all frames.
    max_luminance : float
        Largest per-pixel Rec.709 relative luminance observed across all frames.
    max_luminance_swing : float
        Absolute per-pixel luminance range ``max_luminance - min_luminance``.
    max_frame_mean_swing : float
        Range of frame-mean Rec.709 luminance across the sequence.
    max_red_ratio : float
        Largest linear saturated-red ratio ``R / (R + G + B)`` observed.
    max_red_transition : float
        Largest ITU-R BT.1702-3 §2.2 saturated-red transition metric observed
        between consecutive frames when either state reaches ``>= 0.80`` red ratio.
    concerns : tuple[str, ...]
        Reasons the frame sequence violated constant-luminance or red-flash bounds.
    """

    min_luminance: float
    max_luminance: float
    max_luminance_swing: float
    max_frame_mean_swing: float
    max_red_ratio: float
    max_red_transition: float
    concerns: tuple[str, ...] = field(default_factory=tuple)

    @property
    def passes(self) -> bool:
        """Return whether both isoluminance and saturated-red bounds held."""
        return not self.concerns


def srgb_to_linear(
    srgb: NDArray[np.floating[Any]] | Sequence[float] | float,
) -> NDArray[np.float64]:
    """Convert normalised IEC 61966-2-1 sRGB values in ``[0, 1]`` to linear light.

    Parameters
    ----------
    srgb : NDArray[np.floating[Any]] | Sequence[float] | float
        Normalised sRGB scalar, sequence, or array in ``[0, 1]``.

    Returns
    -------
    NDArray[np.float64]
        Linear-light array with the same shape as ``srgb``.
    """
    clipped = np.clip(np.asarray(srgb, dtype=np.float64), 0.0, 1.0)
    return np.where(
        clipped <= 0.04045,
        clipped / 12.92,
        ((clipped + 0.055) / 1.055) ** 2.4,
    )


def linear_to_srgb(
    linear: NDArray[np.floating[Any]] | Sequence[float] | float,
) -> NDArray[np.float64]:
    """Encode linear-light values in ``[0, 1]`` as normalised IEC 61966-2-1 sRGB.

    Parameters
    ----------
    linear : NDArray[np.floating[Any]] | Sequence[float] | float
        Linear-light scalar, sequence, or array in ``[0, 1]``.

    Returns
    -------
    NDArray[np.float64]
        Normalised sRGB array in ``[0, 1]``.
    """
    clipped = np.clip(np.asarray(linear, dtype=np.float64), 0.0, 1.0)
    safe_high = np.maximum(clipped, 0.0031308)
    return np.where(
        clipped <= 0.0031308,
        12.92 * clipped,
        1.055 * (safe_high ** (1.0 / 2.4)) - 0.055,
    )


def relative_luminance_bt709(
    linear_rgb: NDArray[np.floating[Any]] | Sequence[float],
) -> NDArray[np.float64]:
    """Compute Rec.709 relative luminance ``Y`` over the trailing RGB axis.

    Parameters
    ----------
    linear_rgb : NDArray[np.floating[Any]] | Sequence[float]
        Linear-light RGB vector or array whose final dimension has length 3.

    Returns
    -------
    NDArray[np.float64]
        Relative luminance values in ``[0, 1]``.

    Raises
    ------
    ValueError
        The final axis does not contain three colour channels.
    """
    arr = np.asarray(linear_rgb, dtype=np.float64)
    if arr.shape[-1:] != (3,):
        raise ValueError("linear_rgb must have trailing channel dimension 3")
    weights = np.asarray(_BT709_WEIGHTS, dtype=np.float64)
    result: NDArray[np.float64] = np.tensordot(arr, weights, axes=([-1], [0])).astype(np.float64)
    return result


def saturated_red_ratio(
    linear_rgb: NDArray[np.floating[Any]] | Sequence[float],
) -> NDArray[np.float64]:
    """Compute the ITU-R BT.1702-3 §2.2 linear red ratio ``R / (R + G + B)``.

    Parameters
    ----------
    linear_rgb : NDArray[np.floating[Any]] | Sequence[float]
        Linear-light RGB vector or array whose final dimension has length 3.

    Returns
    -------
    NDArray[np.float64]
        Red ratio in ``[0, 1]`` (``0.0`` where ``R + G + B <= 1e-12``).

    Raises
    ------
    ValueError
        The final axis does not contain three colour channels.
    """
    arr = np.asarray(linear_rgb, dtype=np.float64)
    if arr.shape[-1:] != (3,):
        raise ValueError("linear_rgb must have trailing channel dimension 3")
    total = np.sum(arr, axis=-1)
    safe_total = np.where(total > 1e-12, total, 1.0)
    ratio: NDArray[np.float64] = np.where(total > 1e-12, arr[..., 0] / safe_total, 0.0)
    return ratio


def project_isoluminant_linear(
    srgb_unit: Sequence[float],
    *,
    target_y: float = ISOLUMINANT_TARGET_Y,
    max_red_ratio: float = MAX_SAFE_RED_RATIO,
) -> tuple[float, float, float]:
    """Project one normalised sRGB colour onto ``Y == target_y`` and ``rho_red <= max_red_ratio``.

    Preserves chrominance direction ``d = rgb_lin - Y(rgb_lin)`` along the
    constant-luminance plane ``Y = target_y`` inside ``[0, 1]^3`` while bounding
    ``R / (R + G + B) <= max_red_ratio``. Matches ``projectIsoluminantLinear``
    in ``fluctara-app/src/lib/cymatics/quadrature-field.ts``.

    Parameters
    ----------
    srgb_unit : Sequence[float]
        Three-element normalised sRGB sequence ``(r, g, b)`` in ``[0, 1]``.
    target_y : float
        Target Rec.709 relative luminance in ``(0, 1)``.
    max_red_ratio : float
        Upper bound on ``R / (R + G + B)`` in ``(1/3, 0.80]``.

    Returns
    -------
    tuple[float, float, float]
        Projected linear-light RGB triple ``(R, G, B)`` in ``[0, 1]^3``.

    Raises
    ------
    ValueError
        The colour does not contain three finite components.
    """
    if len(srgb_unit) != 3 or not all(np.isfinite(channel) for channel in srgb_unit):
        raise ValueError("srgb_unit must contain three finite channels")
    if not np.isfinite(target_y) or target_y <= 0.0 or target_y >= 1.0:
        raise ValueError("target_y must lie strictly inside (0, 1)")
    if not np.isfinite(max_red_ratio) or max_red_ratio <= (1.0 / 3.0) or max_red_ratio > 0.80:
        raise ValueError("max_red_ratio must lie inside (1/3, 0.80]")

    lin = srgb_to_linear(srgb_unit)
    src_y = float(
        _BT709_WEIGHTS[0] * lin[0] + _BT709_WEIGHTS[1] * lin[1] + _BT709_WEIGHTS[2] * lin[2]
    )
    dr = float(lin[0] - src_y)
    dg = float(lin[1] - src_y)
    db = float(lin[2] - src_y)

    scale = 1.0
    for delta in (dr, dg, db):
        if delta < -1e-12:
            scale = min(scale, -target_y / delta)
        elif delta > 1e-12:
            scale = min(scale, (1.0 - target_y) / delta)

    sum_delta = dr + dg + db
    red_excess_slope = dr - max_red_ratio * sum_delta
    if red_excess_slope > 1e-12:
        red_cap = ((3.0 * max_red_ratio - 1.0) * target_y) / red_excess_slope
        scale = min(scale, red_cap)

    scale = max(0.0, scale)
    return (
        float(np.clip(target_y + scale * dr, 0.0, 1.0)),
        float(np.clip(target_y + scale * dg, 0.0, 1.0)),
        float(np.clip(target_y + scale * db, 0.0, 1.0)),
    )


def project_isoluminant_srgb(
    rgb_u8: tuple[int, int, int],
    *,
    target_y: float = ISOLUMINANT_TARGET_Y,
    max_red_ratio: float = MAX_SAFE_RED_RATIO,
) -> tuple[int, int, int]:
    """Project an 8-bit sRGB tuple onto ``Y == target_y`` and return 8-bit sRGB.

    Parameters
    ----------
    rgb_u8 : tuple[int, int, int]
        8-bit sRGB triple ``(R, G, B)`` in ``0..255``.
    target_y : float
        Target Rec.709 relative luminance in ``(0, 1)``.
    max_red_ratio : float
        Upper bound on linear ``R / (R + G + B)`` in ``(1/3, 0.80]``.

    Returns
    -------
    tuple[int, int, int]
        Quantised 8-bit sRGB triple ``(R, G, B)``.

    Raises
    ------
    ValueError
        The input does not contain three colour channels.
    """
    if len(rgb_u8) != 3:
        raise ValueError("rgb_u8 must contain three channels")
    lin = project_isoluminant_linear(
        (rgb_u8[0] / 255.0, rgb_u8[1] / 255.0, rgb_u8[2] / 255.0),
        target_y=target_y,
        max_red_ratio=max_red_ratio,
    )
    encoded = np.rint(linear_to_srgb(lin) * 255.0).astype(int)
    return (int(encoded[0]), int(encoded[1]), int(encoded[2]))


def isoluminant_palette_linear(
    scheme: str = "scpn",
    *,
    target_y: float = ISOLUMINANT_TARGET_Y,
    max_red_ratio: float = MAX_SAFE_RED_RATIO,
) -> tuple[tuple[float, float, float], ...]:
    """Return linear-light isoluminant stops for any cymatics ``ColourScheme``.

    Achromatic palettes (such as ``classic``) are mapped to a cool-slate /
    warm-sand opponent chrominance pair at ``Y == target_y`` so moving nodal
    lines remain clearly legible without luminance contrast.

    Parameters
    ----------
    scheme : str
        Palette identifier from :data:`fluctara.cymatics.catalogue.PALETTES`.
    target_y : float
        Target Rec.709 relative luminance in ``(0, 1)``.
    max_red_ratio : float
        Upper bound on linear ``R / (R + G + B)`` in ``(1/3, 0.80]``.

    Returns
    -------
    tuple[tuple[float, float, float], ...]
        Two or more linear-light stops, each at exact luminance ``target_y``.

    Raises
    ------
    ValueError
        The colour scheme is unknown.
    """
    from fluctara.cymatics.catalogue import PALETTES
    from fluctara.cymatics.studies import ColourScheme

    try:
        key = ColourScheme(scheme)
    except ValueError as exc:
        raise ValueError(f"unknown cymatic colour scheme {scheme!r}") from exc

    raw_stops: Sequence[tuple[int, int, int]] = (
        _ACHROMATIC_OPPONENT_U8 if key is ColourScheme.CLASSIC else PALETTES[key]
    )
    return tuple(
        project_isoluminant_linear(
            (r / 255.0, g / 255.0, b / 255.0),
            target_y=target_y,
            max_red_ratio=max_red_ratio,
        )
        for r, g, b in raw_stops
    )


def render_isoluminant_field_srgb(
    field_unit: NDArray[np.floating[Any]],
    scheme: str = "scpn",
    *,
    target_y: float = ISOLUMINANT_TARGET_Y,
    max_red_ratio: float = MAX_SAFE_RED_RATIO,
) -> NDArray[np.uint8]:
    """Map a normalised ``[0, 1]`` scalar field to 8-bit isoluminant sRGB pixels.

    Interpolates in **linear light** between the stops of
    :func:`isoluminant_palette_linear` before applying IEC 61966-2-1 sRGB
    encoding, preserving exact ``Y == target_y`` and ``rho_red <= max_red_ratio``
    prior to 8-bit rounding.

    Parameters
    ----------
    field_unit : NDArray[np.floating[Any]]
        2-D scalar array in ``[0, 1]``.
    scheme : str
        Cymatic palette name.
    target_y : float
        Target Rec.709 relative luminance in ``(0, 1)``.
    max_red_ratio : float
        Upper bound on linear ``R / (R + G + B)`` in ``(1/3, 0.80]``.

    Returns
    -------
    NDArray[np.uint8]
        ``(H, W, 3)`` 8-bit sRGB image.

    Raises
    ------
    ValueError
        The field is not a two-dimensional scalar array.
    """
    scalar = np.clip(np.asarray(field_unit, dtype=np.float64), 0.0, 1.0)
    if scalar.ndim != 2:
        raise ValueError("field_unit must be a 2-D scalar field")
    stops = np.asarray(
        isoluminant_palette_linear(scheme, target_y=target_y, max_red_ratio=max_red_ratio),
        dtype=np.float64,
    )
    positions = np.linspace(0.0, 1.0, len(stops))
    linear_rgb = np.stack(
        [np.interp(scalar, positions, stops[:, ch]) for ch in range(3)],
        axis=-1,
    )
    srgb_u8: NDArray[np.uint8] = np.rint(linear_to_srgb(linear_rgb) * 255.0).astype(np.uint8)
    return srgb_u8


def screen_rgb_frames_itu_bt1702(
    frames_u8: Sequence[NDArray[np.uint8]] | NDArray[np.uint8],
    *,
    max_luminance_swing: float = MAX_ISOLUMINANT_DELTA_Y,
) -> RgbSequenceScreening:
    """Screen an 8-bit sRGB frame sequence for isoluminance and ITU-R BT.1702-3 red flash.

    Parameters
    ----------
    frames_u8 : Sequence[NDArray[np.uint8]] | NDArray[np.uint8]
        Sequence of ``(H, W, 3)`` ``uint8`` frames or a ``(T, H, W, 3)`` array
        containing at least two frames.
    max_luminance_swing : float
        Maximum allowed ``max(Y) - min(Y)`` across all pixels and frames.

    Returns
    -------
    RgbSequenceScreening
        Measured luminance bounds, saturated-red ratios, and any concerns.

    Raises
    ------
    ValueError
        The input lacks two or more frames in the required RGB layout.
    """
    stack = np.asarray(frames_u8, dtype=np.float64)
    if stack.ndim != 4 or stack.shape[0] < 2 or stack.shape[-1] != 3:
        raise ValueError("frames_u8 must have shape (T >= 2, H, W, 3)")
    if not np.isfinite(max_luminance_swing) or max_luminance_swing <= 0.0:
        raise ValueError("max_luminance_swing must be finite and positive")

    linear = srgb_to_linear(stack / 255.0)
    lum = relative_luminance_bt709(linear)
    red_ratio = saturated_red_ratio(linear)

    min_y = float(np.min(lum))
    max_y = float(np.max(lum))
    swing_y = max_y - min_y
    frame_means = np.mean(lum, axis=(1, 2))
    mean_swing = float(np.max(frame_means) - np.min(frame_means))
    peak_red_ratio = float(np.max(red_ratio))

    red_dominance = linear[..., 0] - linear[..., 1] - linear[..., 2]
    pair_saturated = (red_ratio[1:] >= SATURATED_RED_RATIO_LIMIT) | (
        red_ratio[:-1] >= SATURATED_RED_RATIO_LIMIT
    )
    delta_red = 374.0 * np.abs(red_dominance[1:] - red_dominance[:-1])
    active_transitions = np.where(pair_saturated, delta_red, 0.0)
    peak_red_transition = float(np.max(active_transitions))

    concerns: list[str] = []
    if swing_y > max_luminance_swing:
        concerns.append(
            f"per-pixel relative luminance swings by {swing_y:.4f}, above the "
            f"{max_luminance_swing:.4f} isoluminant bound"
        )
    if peak_red_ratio >= SATURATED_RED_RATIO_LIMIT:
        concerns.append(
            f"linear red ratio reaches {peak_red_ratio:.3f}, meeting or exceeding the "
            f"{SATURATED_RED_RATIO_LIMIT:.2f} ITU-R BT.1702-3 §2.2 saturated-red threshold"
        )
    if peak_red_transition > SATURATED_RED_DELTA_LIMIT:
        concerns.append(
            f"saturated-red transition reaches {peak_red_transition:.1f}, exceeding the "
            f"{SATURATED_RED_DELTA_LIMIT:.1f} ITU-R BT.1702-3 §2.2 flash threshold"
        )

    return RgbSequenceScreening(
        min_luminance=min_y,
        max_luminance=max_y,
        max_luminance_swing=swing_y,
        max_frame_mean_swing=mean_swing,
        max_red_ratio=peak_red_ratio,
        max_red_transition=peak_red_transition,
        concerns=tuple(concerns),
    )


#: Minimum CIELAB ΔE76 separation required between CVD-simulated isoluminant endpoints.
CVD_MIN_ENDPOINT_DELTA_E = 25.0

#: IEC 61966-2-1 linear sRGB -> CIE 1931 XYZ (D65) matrix.
_SRGB_TO_XYZ = np.asarray(
    (
        (0.4124564, 0.3575761, 0.1804375),
        (0.2126729, 0.7151522, 0.0721750),
        (0.0193339, 0.1191920, 0.9503041),
    ),
    dtype=np.float64,
)

#: D65 reference white point in CIE 1931 XYZ (row sums of ``_SRGB_TO_XYZ``).
_D65_XYZ = np.sum(_SRGB_TO_XYZ, axis=1)

#: Hunt-Pointer-Estevez XYZ -> LMS cone-fundamentals matrix.
_XYZ_TO_HPE_LMS = np.asarray(
    (
        (0.4002, 0.7076, -0.0808),
        (-0.2263, 1.1653, 0.0457),
        (0.0000, 0.0000, 0.9182),
    ),
    dtype=np.float64,
)

#: Linear sRGB -> D65-normalised LMS matrix (maps white (1, 1, 1) to exact (1, 1, 1)).
_RAW_SRGB_TO_LMS = _XYZ_TO_HPE_LMS @ _SRGB_TO_XYZ
_LMS_WHITE = np.sum(_RAW_SRGB_TO_LMS, axis=1, keepdims=True)
_SRGB_TO_LMS: NDArray[np.float64] = _RAW_SRGB_TO_LMS / _LMS_WHITE
_LMS_TO_SRGB: NDArray[np.float64] = np.linalg.inv(_SRGB_TO_LMS)

# Exact Viénot, Brettel & Mollon (1999) / Brettel, Viénot & Mollon (1997) dichromat plane anchors:
# - Protanopia / Deuteranopia: reduction plane through 0, D65 white E=(1,1,1), and blue B=M*[0,0,1].
# - Tritanopia: two half-planes meeting on the achromatic line L=M, anchored at red (660 nm, L>M)
#   and cyan (485 nm, L<=M), ensuring exact C0 continuity across L==M and exact neutral invariance.
_BLUE_LMS = _SRGB_TO_LMS @ np.asarray((0.0, 0.0, 1.0), dtype=np.float64)
_RED_LMS = _SRGB_TO_LMS @ np.asarray((1.0, 0.0, 0.0), dtype=np.float64)
_CYAN_LMS = _SRGB_TO_LMS @ np.asarray((0.0, 1.0, 1.0), dtype=np.float64)

_PROTAN_A = float((_BLUE_LMS[0] - _BLUE_LMS[2]) / (_BLUE_LMS[1] - _BLUE_LMS[2]))
_PROTAN_B = 1.0 - _PROTAN_A
_DEUTAN_A = float((_BLUE_LMS[1] - _BLUE_LMS[2]) / (_BLUE_LMS[0] - _BLUE_LMS[2]))
_DEUTAN_B = 1.0 - _DEUTAN_A
_TRITAN_RED_A = float((_RED_LMS[2] - _RED_LMS[1]) / (_RED_LMS[0] - _RED_LMS[1]))
_TRITAN_RED_B = 1.0 - _TRITAN_RED_A
_TRITAN_CYAN_A = float((_CYAN_LMS[2] - _CYAN_LMS[1]) / (_CYAN_LMS[0] - _CYAN_LMS[1]))
_TRITAN_CYAN_B = 1.0 - _TRITAN_CYAN_A


class CvdDeficiency(StrEnum):
    """Supported dichromatic colour-vision deficiency profiles."""

    PROTANOPIA = "protanopia"
    DEUTERANOPIA = "deuteranopia"
    TRITANOPIA = "tritanopia"


#: Raw sRGB opponent stops selected orthogonal to each deficiency's confusion axis
#: before exact projection onto ``Y == ISOLUMINANT_TARGET_Y`` and ``rho_red <= 0.72``.
CVD_RAW_PALETTE_STOPS: dict[CvdDeficiency, tuple[tuple[int, int, int], ...]] = {
    CvdDeficiency.PROTANOPIA: ((18, 62, 195), (118, 124, 132), (205, 165, 24)),
    CvdDeficiency.DEUTERANOPIA: ((24, 58, 200), (116, 122, 134), (212, 152, 28)),
    CvdDeficiency.TRITANOPIA: ((12, 148, 156), (122, 122, 124), (190, 88, 116)),
}


@dataclass(frozen=True)
class CvdPaletteScreening:
    """Combined Brettel/Viénot CVD perceptual-contrast and ITU-R BT.1702-3 verdict.

    Attributes
    ----------
    deficiency : CvdDeficiency
        Target colour-vision deficiency profile screened against.
    endpoint_delta_e : float
        CIELAB ΔE76 separation between the simulated first and last LUT stops.
    midpoint_min_delta_e : float
        Smallest CIELAB ΔE76 distance from the simulated midpoint to either endpoint.
    max_luminance_swing : float
        Maximum Rec.709 relative luminance excursion across all 8-bit LUT entries.
    max_red_ratio : float
        Largest linear saturated-red ratio ``R / (R + G + B)`` across all LUT entries.
    concerns : tuple[str, ...]
        Reasons the palette failed CVD legibility or ITU-R BT.1702-3 isoluminance bounds.
    """

    deficiency: CvdDeficiency
    endpoint_delta_e: float
    midpoint_min_delta_e: float
    max_luminance_swing: float
    max_red_ratio: float
    concerns: tuple[str, ...] = field(default_factory=tuple)

    @property
    def passes(self) -> bool:
        """Return whether both CVD perceptual contrast and ITU-R BT.1702-3 invariants held."""
        return not self.concerns


def simulate_cvd_linear_rgb(
    linear_rgb: NDArray[np.floating[Any]] | Sequence[float],
    deficiency: CvdDeficiency | str,
) -> NDArray[np.float64]:
    """Simulate dichromatic colour perception in linear sRGB via Viénot (1999) / Brettel (1997).

    Parameters
    ----------
    linear_rgb : NDArray[np.floating[Any]] | Sequence[float]
        Linear-light RGB vector or array whose final dimension has length 3.
    deficiency : CvdDeficiency | str
        Target dichromacy (``"protanopia"``, ``"deuteranopia"``, or ``"tritanopia"``).

    Returns
    -------
    NDArray[np.float64]
        Simulated linear-light sRGB array clipped to ``[0, 1]`` with the same shape.

    Raises
    ------
    ValueError
        The colour array or requested vision model is invalid.
    """
    arr = np.asarray(linear_rgb, dtype=np.float64)
    if arr.shape[-1:] != (3,):
        raise ValueError("linear_rgb must have trailing channel dimension 3")
    if not np.all(np.isfinite(arr)):
        raise ValueError("linear_rgb must contain only finite channels")
    kind = CvdDeficiency(deficiency)
    clipped = np.clip(arr, 0.0, 1.0)
    lms = np.tensordot(clipped, _SRGB_TO_LMS.T, axes=([-1], [0]))
    l_ch = lms[..., 0]
    m_ch = lms[..., 1]
    s_ch = lms[..., 2]

    if kind is CvdDeficiency.PROTANOPIA:
        sim_lms = np.stack((_PROTAN_A * m_ch + _PROTAN_B * s_ch, m_ch, s_ch), axis=-1)
    elif kind is CvdDeficiency.DEUTERANOPIA:
        sim_lms = np.stack((l_ch, _DEUTAN_A * l_ch + _DEUTAN_B * s_ch, s_ch), axis=-1)
    else:
        s_red = _TRITAN_RED_A * l_ch + _TRITAN_RED_B * m_ch
        s_cyan = _TRITAN_CYAN_A * l_ch + _TRITAN_CYAN_B * m_ch
        sim_s = np.where(l_ch > m_ch, s_red, s_cyan)
        sim_lms = np.stack((l_ch, m_ch, sim_s), axis=-1)

    sim_rgb: NDArray[np.float64] = np.clip(
        np.tensordot(sim_lms, _LMS_TO_SRGB.T, axes=([-1], [0])), 0.0, 1.0
    ).astype(np.float64)
    return sim_rgb


def linear_rgb_to_cielab(
    linear_rgb: NDArray[np.floating[Any]] | Sequence[float],
) -> NDArray[np.float64]:
    """Convert linear-light sRGB in ``[0, 1]`` to CIE 1976 ``(L*, a*, b*)`` under D65.

    Parameters
    ----------
    linear_rgb : NDArray[np.floating[Any]] | Sequence[float]
        Linear-light RGB vector or array whose trailing dimension has length 3.

    Returns
    -------
    NDArray[np.float64]
        CIELAB coordinates with the same shape as ``linear_rgb``.

    Raises
    ------
    ValueError
        The final axis does not contain three colour channels.
    """
    arr = np.asarray(linear_rgb, dtype=np.float64)
    if arr.shape[-1:] != (3,):
        raise ValueError("linear_rgb must have trailing channel dimension 3")
    xyz = np.tensordot(np.clip(arr, 0.0, 1.0), _SRGB_TO_XYZ.T, axes=([-1], [0]))
    rel = xyz / _D65_XYZ
    delta = 6.0 / 29.0
    delta_cubed = delta**3
    f = np.where(rel > delta_cubed, np.cbrt(rel), rel / (3.0 * delta * delta) + 4.0 / 29.0)
    l_star = 116.0 * f[..., 1] - 16.0
    a_star = 500.0 * (f[..., 0] - f[..., 1])
    b_star = 200.0 * (f[..., 1] - f[..., 2])
    lab: NDArray[np.float64] = np.stack((l_star, a_star, b_star), axis=-1).astype(np.float64)
    return lab


def cielab_delta_e76(
    linear_rgb_a: Sequence[float] | NDArray[np.floating[Any]],
    linear_rgb_b: Sequence[float] | NDArray[np.floating[Any]],
) -> float:
    """Compute Euclidean CIELAB ΔE76 colour distance between two linear sRGB colours.

    Parameters
    ----------
    linear_rgb_a : Sequence[float] | NDArray[np.floating[Any]]
        First linear-light RGB triple in ``[0, 1]^3``.
    linear_rgb_b : Sequence[float] | NDArray[np.floating[Any]]
        Second linear-light RGB triple in ``[0, 1]^3``.

    Returns
    -------
    float
        Non-negative CIELAB ΔE76 perceptual distance.
    """
    lab_a = linear_rgb_to_cielab(linear_rgb_a)
    lab_b = linear_rgb_to_cielab(linear_rgb_b)
    return float(np.linalg.norm(lab_a - lab_b))


def cvd_isoluminant_palette_linear(
    deficiency: CvdDeficiency | str,
    *,
    target_y: float = ISOLUMINANT_TARGET_Y,
    max_red_ratio: float = MAX_SAFE_RED_RATIO,
) -> tuple[tuple[float, float, float], ...]:
    """Return linear-light isoluminant stops designed for ``deficiency``.

    Every stop is projected analytically onto ``Y == target_y`` and
    ``R / (R + G + B) <= max_red_ratio`` matching ``cvdIsoluminantPaletteLinear``
    in ``fluctara-app/src/lib/cymatics/palettes.ts``.

    Parameters
    ----------
    deficiency : CvdDeficiency | str
        Target colour-vision deficiency (``protanopia``, ``deuteranopia``, ``tritanopia``).
    target_y : float
        Target Rec.709 relative luminance in ``(0, 1)``.
    max_red_ratio : float
        Upper bound on linear ``R / (R + G + B)`` in ``(1/3, 0.80]``.

    Returns
    -------
    tuple[tuple[float, float, float], ...]
        Three linear-light stops at exact luminance ``target_y``.
    """
    kind = CvdDeficiency(deficiency)
    return tuple(
        project_isoluminant_linear(
            (r / 255.0, g / 255.0, b / 255.0),
            target_y=target_y,
            max_red_ratio=max_red_ratio,
        )
        for r, g, b in CVD_RAW_PALETTE_STOPS[kind]
    )


def cvd_isoluminant_lut_u8(
    deficiency: CvdDeficiency | str,
    *,
    size: int = 256,
    target_y: float = ISOLUMINANT_TARGET_Y,
    max_red_ratio: float = MAX_SAFE_RED_RATIO,
) -> NDArray[np.uint8]:
    """Generate an 8-bit sRGB lookup table of ``size`` isoluminant entries for ``deficiency``.

    Parameters
    ----------
    deficiency : CvdDeficiency | str
        Target colour-vision deficiency profile.
    size : int
        Number of LUT entries (minimum 2, default 256).
    target_y : float
        Target Rec.709 relative luminance in ``(0, 1)``.
    max_red_ratio : float
        Upper bound on linear ``R / (R + G + B)`` in ``(1/3, 0.80]``.

    Returns
    -------
    NDArray[np.uint8]
        ``(size, 3)`` 8-bit sRGB lookup table.

    Raises
    ------
    ValueError
        The lookup table size is outside the range from 2 to 4096.
    """
    if size < 2 or size > 4096:
        raise ValueError("size must be in 2..=4096")
    stops = np.asarray(
        cvd_isoluminant_palette_linear(deficiency, target_y=target_y, max_red_ratio=max_red_ratio),
        dtype=np.float64,
    )
    grid = np.linspace(0.0, 1.0, size)
    positions = np.linspace(0.0, 1.0, len(stops))
    linear_lut = np.stack(
        [np.interp(grid, positions, stops[:, ch]) for ch in range(3)],
        axis=-1,
    )
    lut_u8: NDArray[np.uint8] = np.rint(linear_to_srgb(linear_lut) * 255.0).astype(np.uint8)
    return lut_u8


def render_cvd_isoluminant_field_srgb(
    field_unit: NDArray[np.floating[Any]],
    deficiency: CvdDeficiency | str,
    *,
    target_y: float = ISOLUMINANT_TARGET_Y,
    max_red_ratio: float = MAX_SAFE_RED_RATIO,
) -> NDArray[np.uint8]:
    """Map a normalised 2-D ``[0, 1]`` scalar field through a CVD-safe isoluminant palette.

    Parameters
    ----------
    field_unit : NDArray[np.floating[Any]]
        2-D scalar array in ``[0, 1]``.
    deficiency : CvdDeficiency | str
        Target colour-vision deficiency profile.
    target_y : float
        Target Rec.709 relative luminance in ``(0, 1)``.
    max_red_ratio : float
        Upper bound on linear ``R / (R + G + B)`` in ``(1/3, 0.80]``.

    Returns
    -------
    NDArray[np.uint8]
        ``(H, W, 3)`` 8-bit sRGB image.

    Raises
    ------
    ValueError
        The field is not a two-dimensional scalar array.
    """
    scalar = np.clip(np.asarray(field_unit, dtype=np.float64), 0.0, 1.0)
    if scalar.ndim != 2:
        raise ValueError("field_unit must be a 2-D scalar field")
    stops = np.asarray(
        cvd_isoluminant_palette_linear(deficiency, target_y=target_y, max_red_ratio=max_red_ratio),
        dtype=np.float64,
    )
    positions = np.linspace(0.0, 1.0, len(stops))
    linear_rgb = np.stack(
        [np.interp(scalar, positions, stops[:, ch]) for ch in range(3)],
        axis=-1,
    )
    srgb_u8: NDArray[np.uint8] = np.rint(linear_to_srgb(linear_rgb) * 255.0).astype(np.uint8)
    return srgb_u8


def screen_cvd_palette_isoluminant(
    stops_linear: Sequence[Sequence[float]],
    deficiency: CvdDeficiency | str,
    *,
    min_endpoint_delta_e: float = CVD_MIN_ENDPOINT_DELTA_E,
    max_luminance_swing: float = MAX_ISOLUMINANT_DELTA_Y,
    max_red_ratio: float = MAX_SAFE_RED_RATIO,
) -> CvdPaletteScreening:
    """Screen a linear-light palette for CVD perceptual contrast and ITU-R BT.1702-3 bounds.

    Parameters
    ----------
    stops_linear : Sequence[Sequence[float]]
        Two or more linear-light RGB stops in ``[0, 1]^3``.
    deficiency : CvdDeficiency | str
        Target colour-vision deficiency profile.
    min_endpoint_delta_e : float
        Minimum required CIELAB ΔE76 contrast between simulated endpoints.
    max_luminance_swing : float
        Maximum allowed Rec.709 luminance swing across 256 quantised LUT entries.
    max_red_ratio : float
        Maximum allowed linear saturated-red ratio ``R / (R + G + B)``.

    Returns
    -------
    CvdPaletteScreening
        Measured perceptual contrast, luminance swing, red ratio, and any concerns.

    Raises
    ------
    ValueError
        The palette does not contain enough colour stops.
    """
    if len(stops_linear) < 2:
        raise ValueError("stops_linear must contain at least two linear-light stops")
    kind = CvdDeficiency(deficiency)
    arr = np.asarray(stops_linear, dtype=np.float64)
    if arr.ndim != 2 or arr.shape[1] != 3 or not np.all(np.isfinite(arr)):
        raise ValueError("stops_linear must have finite shape (N >= 2, 3)")

    grid = np.linspace(0.0, 1.0, 256)
    positions = np.linspace(0.0, 1.0, len(arr))
    linear_lut = np.stack(
        [np.interp(grid, positions, arr[:, ch]) for ch in range(3)],
        axis=-1,
    )
    quantised_linear = srgb_to_linear(np.rint(linear_to_srgb(linear_lut) * 255.0) / 255.0)
    lum = relative_luminance_bt709(quantised_linear)
    red_ratio = saturated_red_ratio(quantised_linear)
    swing_y = float(np.max(lum) - np.min(lum))
    peak_red = float(np.max(red_ratio))

    sim_start = simulate_cvd_linear_rgb(quantised_linear[0], kind)
    sim_mid = simulate_cvd_linear_rgb(quantised_linear[128], kind)
    sim_end = simulate_cvd_linear_rgb(quantised_linear[-1], kind)
    endpoint_de = cielab_delta_e76(sim_start, sim_end)
    midpoint_min_de = min(
        cielab_delta_e76(sim_start, sim_mid),
        cielab_delta_e76(sim_mid, sim_end),
    )

    concerns: list[str] = []
    if swing_y > max_luminance_swing:
        concerns.append(
            f"palette luminance swings by {swing_y:.4f}, exceeding {max_luminance_swing:.4f}"
        )
    if peak_red > max_red_ratio + 1e-6:
        concerns.append(
            f"palette linear red ratio reaches {peak_red:.3f}, exceeding {max_red_ratio:.2f}"
        )
    if endpoint_de < min_endpoint_delta_e:
        concerns.append(
            f"simulated {kind.value} endpoint contrast ΔE={endpoint_de:.1f} is below "
            f"{min_endpoint_delta_e:.1f}"
        )
    if midpoint_min_de < min_endpoint_delta_e * 0.35:
        concerns.append(
            f"simulated {kind.value} midpoint contrast ΔE={midpoint_min_de:.1f} collapses "
            "towards an endpoint"
        )

    return CvdPaletteScreening(
        deficiency=kind,
        endpoint_delta_e=endpoint_de,
        midpoint_min_delta_e=midpoint_min_de,
        max_luminance_swing=swing_y,
        max_red_ratio=peak_red,
        concerns=tuple(concerns),
    )
