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
    min_luminance
        Smallest per-pixel Rec.709 relative luminance observed across all frames.
    max_luminance
        Largest per-pixel Rec.709 relative luminance observed across all frames.
    max_luminance_swing
        Absolute per-pixel luminance range ``max_luminance - min_luminance``.
    max_frame_mean_swing
        Range of frame-mean Rec.709 luminance across the sequence.
    max_red_ratio
        Largest linear saturated-red ratio ``R / (R + G + B)`` observed.
    max_red_transition
        Largest ITU-R BT.1702-3 §2.2 saturated-red transition metric observed
        between consecutive frames when either state reaches ``>= 0.80`` red ratio.
    concerns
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
    srgb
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
    linear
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
    linear_rgb
        Linear-light RGB vector or array whose final dimension has length 3.

    Returns
    -------
    NDArray[np.float64]
        Relative luminance values in ``[0, 1]``.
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
    linear_rgb
        Linear-light RGB vector or array whose final dimension has length 3.

    Returns
    -------
    NDArray[np.float64]
        Red ratio in ``[0, 1]`` (``0.0`` where ``R + G + B <= 1e-12``).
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
    srgb_unit
        Three-element normalised sRGB sequence ``(r, g, b)`` in ``[0, 1]``.
    target_y
        Target Rec.709 relative luminance in ``(0, 1)``.
    max_red_ratio
        Upper bound on ``R / (R + G + B)`` in ``(1/3, 0.80]``.

    Returns
    -------
    tuple[float, float, float]
        Projected linear-light RGB triple ``(R, G, B)`` in ``[0, 1]^3``.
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
    rgb_u8
        8-bit sRGB triple ``(R, G, B)`` in ``0..255``.
    target_y
        Target Rec.709 relative luminance in ``(0, 1)``.
    max_red_ratio
        Upper bound on linear ``R / (R + G + B)`` in ``(1/3, 0.80]``.

    Returns
    -------
    tuple[int, int, int]
        Quantised 8-bit sRGB triple ``(R, G, B)``.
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
    scheme
        Palette identifier from :data:`fluctara.cymatics.catalogue.PALETTES`.
    target_y
        Target Rec.709 relative luminance in ``(0, 1)``.
    max_red_ratio
        Upper bound on linear ``R / (R + G + B)`` in ``(1/3, 0.80]``.

    Returns
    -------
    tuple[tuple[float, float, float], ...]
        Two or more linear-light stops, each at exact luminance ``target_y``.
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
    field_unit
        2-D scalar array in ``[0, 1]``.
    scheme
        Cymatic palette name.
    target_y
        Target Rec.709 relative luminance in ``(0, 1)``.
    max_red_ratio
        Upper bound on linear ``R / (R + G + B)`` in ``(1/3, 0.80]``.

    Returns
    -------
    NDArray[np.uint8]
        ``(H, W, 3)`` 8-bit sRGB image.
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
    frames_u8
        Sequence of ``(H, W, 3)`` ``uint8`` frames or a ``(T, H, W, 3)`` array
        containing at least two frames.
    max_luminance_swing
        Maximum allowed ``max(Y) - min(Y)`` across all pixels and frames.

    Returns
    -------
    RgbSequenceScreening
        Measured luminance bounds, saturated-red ratios, and any concerns.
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
