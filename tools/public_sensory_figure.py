# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Deterministic 8-head clinical body-figure and marker-layout generator
"""Generate deterministic 8-head anatomical silhouettes, details, and marker layouts.

Every figure shares the same coordinate frame (axis ``x = 230``, vertex ``y = 46``,
soles ``y = 729``, ``viewBox="-166 0 792 760"``) and landmark heights across
``neutral``, ``female``, and ``male`` variants so clinical sensor landmarks and
chest-strap heights remain directly comparable.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Final, Literal

from tools.public_sensory_content import BodyView, MarkerPlacement

FigureVariantId = Literal["neutral", "female", "male"]

Point2D = tuple[float, float]
ContourPoint = tuple[float, float, int]
TactileRect = tuple[float, float, int, int]

#: Coordinate frame matching ``/sensory/`` SVG ``viewBox="-166 0 792 760"``.
AXIS_X: Final[float] = 230.0
VERTEX_Y: Final[float] = 46.0
SOLE_Y: Final[float] = 729.0
HEAD_UNITS: Final[float] = (SOLE_Y - VERTEX_Y) / 8.0

#: Shared 8-head anatomical canon heights across all three figure variants.
LANDMARK_Y: Final[Mapping[str, float]] = {
    "vertex": VERTEX_Y,
    "eye": VERTEX_Y + 0.5 * HEAD_UNITS,
    "nose": VERTEX_Y + 0.74 * HEAD_UNITS,
    "mouth": VERTEX_Y + 0.83 * HEAD_UNITS,
    "chin": VERTEX_Y + HEAD_UNITS,
    "neck": VERTEX_Y + 1.2 * HEAD_UNITS,
    "shoulder": VERTEX_Y + 1.5 * HEAD_UNITS,
    "axilla": VERTEX_Y + 1.97 * HEAD_UNITS,
    "nipple": VERTEX_Y + 2.0 * HEAD_UNITS,
    "xiphoid": VERTEX_Y + 2.52 * HEAD_UNITS,
    "waist": VERTEX_Y + 2.95 * HEAD_UNITS,
    "navel": VERTEX_Y + 3.05 * HEAD_UNITS,
    "iliac": VERTEX_Y + 3.4 * HEAD_UNITS,
    "hip": VERTEX_Y + 3.82 * HEAD_UNITS,
    "crotch": VERTEX_Y + 4.02 * HEAD_UNITS,
    "knee": VERTEX_Y + 5.85 * HEAD_UNITS,
    "calf": VERTEX_Y + 6.45 * HEAD_UNITS,
    "ankle": VERTEX_Y + 7.65 * HEAD_UNITS,
    "sole": SOLE_Y,
}

#: Callout column and elbow geometry for collision-free bilateral fan layout.
LABEL_SLOT_STEP: Final[int] = 46
LEFT_LABEL_X: Final[int] = 32
RIGHT_LABEL_X: Final[int] = 428
LEADER_ELBOW: Final[int] = 24

#: Cranial/facial sites rendered at 0.68 marker scale so all 9 sit cleanly on the head.
HEAD_MARKER_SCALE: Final[float] = 0.68
HEAD_SITE_IDS: Final[frozenset[str]] = frozenset(
    {
        "scalp-eeg",
        "forehead-fnirs",
        "forehead-ppg",
        "head-imu",
        "eyes-gaze",
        "eyes-visual",
        "face-expression",
        "mouth-breath",
        "ears-audio",
    }
)

_DEFAULT_SIDE_HINTS: Final[Mapping[str, Literal["left", "right"]]] = {
    # Keep the two midline callouts on opposite sides of the arm markers.
    "chest-breath": "left",
    "body-tactile": "right",
}


@dataclass(frozen=True)
class FigureWidthParams:
    """Non-sexualised half-width and limb-scale parameters for one figure variant."""

    variant_id: FigureVariantId
    shoulder: float
    chest: float
    waist: float
    hip: float
    neck: float
    arm: float
    leg: float
    strap_dy: float


FIGURE_WIDTH_PARAMS: Final[Mapping[FigureVariantId, FigureWidthParams]] = {
    "neutral": FigureWidthParams("neutral", 86, 63, 50, 64, 15, 1.0, 1.0, 0),
    "female": FigureWidthParams("female", 79, 59, 45, 68, 14, 0.9, 1.04, 7),
    "male": FigureWidthParams("male", 93, 69, 56, 62, 17, 1.12, 1.0, -5),
}


@dataclass(frozen=True)
class GeneratedFigure:
    """Deterministic anatomical paths, landmarks, organs, and marker placements."""

    variant_id: FigureVariantId
    silhouette_front: str
    silhouette_back: str
    silhouette_compact: str
    relief_front: str
    relief_back: str
    details_front: str
    details_back: str
    spine_back: str
    internal_front: str
    internal_back: str
    strap_y: int
    strap_path: str
    tactile_zones_front: tuple[TactileRect, ...]
    tactile_zones_back: tuple[TactileRect, ...]
    placements: Mapping[BodyView, Mapping[str, MarkerPlacement]]


def _norm(vec: Point2D) -> Point2D:
    """Return a unit direction while preserving the zero vector."""
    length = math.hypot(vec[0], vec[1]) or 1.0
    return (vec[0] / length, vec[1] / length)


def _add(origin: Point2D, delta: Point2D, scale: float = 1.0) -> Point2D:
    """Offset a point by a scaled vector."""
    return (origin[0] + delta[0] * scale, origin[1] + delta[1] * scale)


def _arm_contour(
    params: FigureWidthParams,
    *,
    dorsal: bool = False,
) -> tuple[list[ContourPoint], dict[str, Point2D]]:
    """Build the right-hand upper-limb contour from deltoid to axilla."""
    s_w = params.shoulder
    aw = params.arm
    y = LANDMARK_Y

    joint = (s_w - 12, y["shoulder"] + 11)
    mid_upper = (s_w + 2, y["axilla"] + 26)
    elbow = (s_w + 16, y["waist"] + 4)
    mid_forearm = (s_w + 27, y["waist"] + 48)
    wrist = (s_w + 38, y["crotch"] + 3)
    knuckle = (s_w + 45, y["crotch"] + 32)
    fingertip = (s_w + 51, y["crotch"] + 70)

    axis = [joint, mid_upper, elbow, mid_forearm, wrist, knuckle, fingertip]
    elbow_w = 11.4 if dorsal else 10.5
    forearm_w = 13.0 if dorsal else 12.5
    upper_w = 14.8 if dorsal else 14.5
    half = [
        15 * aw,
        upper_w * aw,
        elbow_w * aw,
        forearm_w * aw,
        8.5 * aw,
        13 * aw,
        10 * aw,
    ]
    tang = [
        _norm(
            (
                axis[min(i + 1, 6)][0] - axis[max(i - 1, 0)][0],
                axis[min(i + 1, 6)][1] - axis[max(i - 1, 0)][1],
            )
        )
        for i in range(7)
    ]
    nrm = [(t[1], -t[0]) for t in tang]
    lat = [_add(axis[i], nrm[i], half[i]) for i in range(7)]
    med = [_add(axis[i], nrm[i], -half[i]) for i in range(7)]

    t_w, n_w = tang[4], nrm[4]
    thumb_base = _add(_add(wrist, n_w, half[4] + 1), t_w, 5)
    thumb_mid = _add(_add(wrist, n_w, half[4] + 6), t_w, 22)
    thumb_tip = _add(_add(wrist, n_w, half[4] + 7), t_w, 37)
    thumb_in = _add(_add(wrist, n_w, half[4] + 1.5), t_w, 36)
    web = _add(_add(wrist, n_w, half[5] - 3), t_w, 24)
    t_t, n_t = tang[6], nrm[6]
    tips = [
        _add(_add(fingertip, n_t, half[6] * 0.75), t_t, -3),
        _add(fingertip, t_t, 3),
        _add(_add(fingertip, n_t, -half[6] * 0.75), t_t, -3),
    ]
    arm_pts: list[tuple[Point2D, int]] = [
        (lat[1], 0),
        (lat[2], 0),
        (lat[3], 0),
        (lat[4], 0),
        (thumb_base, 0),
        (thumb_mid, 0),
        (thumb_tip, 0),
        (thumb_in, 1),
        (web, 1),
        (lat[5], 0),
        (_add(lat[6], t_t, -4), 0),
        (tips[0], 0),
        (tips[1], 0),
        (tips[2], 0),
        (_add(med[6], t_t, -4), 0),
        (med[5], 0),
        (med[4], 0),
        (med[3], 0),
        (med[2], 0),
        (med[1], 0),
    ]
    contour = [(point[0], point[1], corner) for point, corner in arm_pts]
    arm_refs: dict[str, Point2D] = {
        "W": wrist,
        "K": knuckle,
        "T": fingertip,
        "nW": n_w,
        "Mu": mid_upper,
        "E": elbow,
        "F": mid_forearm,
        "J": joint,
    }
    return contour, arm_refs


def _right_half(params: FigureWidthParams) -> tuple[list[ContourPoint], dict[str, Point2D]]:
    """Build the anterior right-hand contour offsets (x >= 0) from vertex clockwise to crotch."""
    s_w = params.shoulder
    c_w = params.chest
    w_w = params.waist
    h_w = params.hip
    nk = params.neck
    lw = params.leg
    y = LANDMARK_Y

    pts: list[ContourPoint] = [
        (0.0, y["vertex"], 0),
        (15.0, y["vertex"] + 2, 0),
        (25.0, y["vertex"] + 9, 0),
        (30.5, y["vertex"] + 21, 0),
        (31.5, y["eye"] - 6, 0),
        (33.0, y["eye"] - 1, 1),
        (37.0, y["eye"] + 3, 0),
        (37.5, y["eye"] + 12, 0),
        (37.0, y["nose"] + 2, 0),
        (35.5, y["nose"] + 8, 0),
        (31.5, y["nose"] + 11, 1),
        (28.0, y["mouth"] + 5, 0),
        (21.0, y["chin"] - 6, 0),
        (nk + 1, y["chin"] + 1, 1),
        (nk, y["neck"] + 6, 0),
        (nk + 9, y["shoulder"] - 13, 0),
        (s_w * 0.62, y["shoulder"] - 5, 0),
        (s_w - 9, y["shoulder"] - 1, 0),
        (s_w - 1, y["shoulder"] + 8, 0),
    ]
    arm_pts, arm_refs = _arm_contour(params, dorsal=False)
    pts.extend(arm_pts)
    pts.extend(
        [
            (c_w + 3, y["axilla"], 1),
            (c_w, y["axilla"] + 18, 0),
            (c_w - 3, y["xiphoid"] - 6, 0),
            (w_w + 4, y["xiphoid"] + 18, 0),
            (w_w, y["waist"], 0),
            (w_w + 3, y["navel"] + 14, 0),
            (h_w - 7, y["iliac"] + 6, 0),
            (h_w, y["hip"] - 8, 0),
            (h_w - 1, y["crotch"] + 4, 0),
            (h_w - 7 * lw, y["crotch"] + 44, 0),
            (44 * lw, y["knee"] - 34, 0),
            (40 * lw, y["knee"], 0),
            (44 * lw, y["calf"] - 14, 0),
            (45 * lw, y["calf"] + 8, 0),
            (38 * lw, y["calf"] + 58, 0),
            (29 * lw, y["ankle"], 0),
            (34 * lw, y["ankle"] + 15, 0),
            (37 * lw, SOLE_Y - 4, 0),
            (35 * lw, SOLE_Y, 1),
            (11.0, SOLE_Y, 1),
            (10.0, SOLE_Y - 9, 0),
            (13.0, y["ankle"] + 1, 0),
            (12.5, y["calf"] + 50, 0),
            (14.0, y["calf"] - 4, 0),
            (10.0, y["knee"] + 4, 0),
            (9.0, y["knee"] - 22, 0),
            (6.5 * lw, y["crotch"] + 70, 0),
            (3.5, y["crotch"] + 22, 0),
            (0.0, y["crotch"], 1),
        ]
    )
    return pts, arm_refs


def _right_half_back(params: FigureWidthParams) -> list[ContourPoint]:
    """Build a distinct posterior right-hand contour preserving posterior sensor envelopes."""
    s_w = params.shoulder
    c_w = params.chest
    w_w = params.waist
    h_w = params.hip
    nk = params.neck
    lw = params.leg
    y = LANDMARK_Y

    pts: list[ContourPoint] = [
        (0.0, y["vertex"], 0),
        (16.0, y["vertex"] + 2, 0),
        (26.0, y["vertex"] + 9, 0),
        (31.5, y["vertex"] + 22, 0),
        (32.5, y["eye"] - 4, 0),
        (34.0, y["eye"] - 1, 1),
        (37.5, y["eye"] + 4, 0),
        (38.0, y["eye"] + 13, 0),
        (37.4, y["nose"] + 3, 0),
        (36.0, y["nose"] + 9, 0),
        (30.5, y["nose"] + 13, 1),
        (26.0, y["mouth"] + 4, 0),
        (nk + 5.5, y["chin"] - 3, 0),
        (nk + 2.8, y["neck"] + 3, 0),
        (nk + 13.0, y["shoulder"] - 15, 0),
        (s_w * 0.66, y["shoulder"] - 6, 0),
        (s_w - 7.5, y["shoulder"] - 1, 0),
        (s_w + 0.5, y["shoulder"] + 9, 0),
    ]
    arm_pts, _ = _arm_contour(params, dorsal=True)
    pts.extend(arm_pts)
    pts.extend(
        [
            (c_w + 4.5, y["axilla"] + 1, 1),
            (c_w + 2.0, y["axilla"] + 20, 0),
            (c_w - 3.5, y["xiphoid"] - 4, 0),
            (w_w + 2.5, y["xiphoid"] + 18, 0),
            (w_w - 1.5, y["waist"] + 1, 0),
            (w_w + 4.0, y["navel"] + 14, 0),
            (h_w - 3.5, y["iliac"] + 6, 0),
            (h_w + 2.5, y["hip"] - 4, 0),
            (h_w + 1.5, y["crotch"] + 10, 0),
            (h_w - 6.5 * lw, y["crotch"] + 48, 0),
            (43.5 * lw, y["knee"] - 32, 0),
            (39.0 * lw, y["knee"] + 2, 0),
            (46.5 * lw, y["calf"] - 8, 0),
            (46.0 * lw, y["calf"] + 14, 0),
            (35.0 * lw, y["calf"] + 60, 0),
            (25.5 * lw, y["ankle"] - 2, 0),
            (28.5 * lw, y["ankle"] + 16, 0),
            (30.0 * lw, SOLE_Y - 5, 0),
            (27.5 * lw, SOLE_Y, 1),
            (11.5, SOLE_Y, 1),
            (11.0, SOLE_Y - 8, 0),
            (12.5, y["ankle"] + 1, 0),
            (13.0, y["calf"] + 46, 0),
            (15.5, y["calf"] - 2, 0),
            (11.0, y["knee"] + 4, 0),
            (9.5, y["knee"] - 22, 0),
            (7.0 * lw, y["crotch"] + 70, 0),
            (4.0, y["crotch"] + 22, 0),
            (0.0, y["crotch"] + 4, 1),
        ]
    )
    return pts


def _absolute(points: list[ContourPoint]) -> list[ContourPoint]:
    """Mirror the right-hand contour across ``AXIS_X`` into a closed full-body loop."""
    right = [(AXIS_X + dx, yy, corner) for dx, yy, corner in points]
    left = [(AXIS_X - dx, yy, corner) for dx, yy, corner in reversed(points[1:-1])]
    return right + left


def _smooth_closed(pts: list[ContourPoint], tension: float = 1.0) -> str:
    """Convert contour points into a closed Catmull-Rom cubic Bezier SVG path."""
    count = len(pts)
    segments = [f"M{pts[0][0]:.1f} {pts[0][1]:.1f}"]
    for idx in range(count):
        p0 = pts[idx - 1]
        p1 = pts[idx]
        p2 = pts[(idx + 1) % count]
        p3 = pts[(idx + 2) % count]
        t1 = (
            (0.0, 0.0)
            if p1[2]
            else ((p2[0] - p0[0]) / 6.0 * tension, (p2[1] - p0[1]) / 6.0 * tension)
        )
        t2 = (
            (0.0, 0.0)
            if p2[2]
            else ((p3[0] - p1[0]) / 6.0 * tension, (p3[1] - p1[1]) / 6.0 * tension)
        )
        c1 = (p1[0] + t1[0], p1[1] + t1[1])
        c2 = (p2[0] - t2[0], p2[1] - t2[1])
        segments.append(f"C{c1[0]:.1f} {c1[1]:.1f} {c2[0]:.1f} {c2[1]:.1f} {p2[0]:.1f} {p2[1]:.1f}")
    return "".join(segments) + "Z"


def _tidy(path: str) -> str:
    """Remove redundant decimal zeros at SVG path boundaries."""
    return (
        path.replace(".0 ", " ")
        .replace(".0C", "C")
        .replace(".0Z", "Z")
        .replace(".0M", "M")
        .replace(".0Q", "Q")
        .replace(".0L", "L")
    )


def _compact_path(path: str) -> str:
    """Encode a closed cubic path with integer relative deltas for a lean static HTML fallback."""
    nums = [round(float(tok)) for tok in re.findall(r"-?\d+(?:\.\d+)?", path)]
    cx, cy = nums[0], nums[1]
    parts: list[str] = [f"M{cx} {cy}c"]
    first = True
    for idx in range(2, len(nums), 6):
        x1, y1, x2, y2, x, y = nums[idx : idx + 6]
        for val in (x1 - cx, y1 - cy, x2 - cx, y2 - cy, x - cx, y - cy):
            sep = "" if (first or val < 0) else " "
            parts.append(f"{sep}{val}")
            first = False
        cx, cy = x, y
    parts.append("Z")
    return "".join(parts)


def _mirror_pair(fmt: Callable[[int], str]) -> str:
    """Join both sides of a contour using opposite signs."""
    return fmt(1) + fmt(-1)


def _build_details(
    params: FigureWidthParams,
    arm: Mapping[str, Point2D],
) -> tuple[str, str, str, str, str, int, str, tuple[TactileRect, ...], tuple[TactileRect, ...]]:
    """Build anterior/posterior clinical landmarks, spine, organs, strap, and tactile zones."""
    s_w = params.shoulder
    c_w = params.chest
    w_w = params.waist
    h_w = params.hip
    y = LANDMARK_Y
    ax = AXIS_X
    wrist = arm["W"]
    n_w = arm["nW"]

    front_parts = [
        _mirror_pair(
            lambda s: (
                f"M{ax + s * 9:.0f} {y['shoulder'] - 4:.0f}"
                f"Q{ax + s * 34:.0f} {y['shoulder'] - 9:.0f} "
                f"{ax + s * (s_w - 20):.0f} {y['shoulder'] - 1:.0f}"
            )
        ),
        f"M{ax:.0f} {y['shoulder']:.0f}V{y['xiphoid']:.0f}",
    ]
    if params.variant_id == "female":
        front_parts.append(
            _mirror_pair(
                lambda s: (
                    f"M{ax + s * (c_w - 10):.0f} {y['xiphoid'] - 12:.0f}"
                    f"Q{ax + s * 30:.0f} {y['xiphoid'] + 8:.0f} "
                    f"{ax + s * 8:.0f} {y['xiphoid'] - 2:.0f}"
                )
            )
        )
    elif params.variant_id == "male":
        front_parts.append(
            _mirror_pair(
                lambda s: (
                    f"M{ax + s * (c_w - 8):.0f} {y['nipple'] + 12:.0f}"
                    f"Q{ax + s * 32:.0f} {y['nipple'] + 26:.0f} "
                    f"{ax + s * 6:.0f} {y['nipple'] + 18:.0f}"
                )
            )
        )
    front_parts.extend(
        [
            _mirror_pair(
                lambda s: (
                    f"M{ax + s * 5:.0f} {y['xiphoid'] + 2:.0f}"
                    f"Q{ax + s * 26:.0f} {y['xiphoid'] + 20:.0f} "
                    f"{ax + s * (w_w + 1):.0f} {y['xiphoid'] + 30:.0f}"
                )
            ),
            f"M{ax - 2:.0f} {y['navel']:.0f}a2 2 0 1 0 4 0a2 2 0 1 0-4 0",
            _mirror_pair(
                lambda s: (
                    f"M{ax + s * 26 - 7:.0f} {y['knee'] - 4:.0f}a7 9 0 1 0 14 0a7 9 0 1 0-14 0"
                )
            ),
            (
                f"M{ax - 26:.0f} {y['vertex'] + 14:.0f}"
                f"Q{ax:.0f} {y['vertex'] + 4:.0f} {ax + 26:.0f} {y['vertex'] + 14:.0f}"
                f"M{ax - 30:.0f} {y['vertex'] + 28:.0f}"
                f"Q{ax:.0f} {y['vertex'] + 18:.0f} {ax + 30:.0f} {y['vertex'] + 28:.0f}"
                f"M{ax:.0f} {y['vertex'] + 1:.0f}V{y['eye'] - 8:.0f}"
            ),
            _mirror_pair(lambda s: f"M{ax + s * 31:.0f} {y['nose'] + 8:.0f}l{s * 4:.0f} 5"),
            _mirror_pair(
                lambda s: (
                    f"M{ax + s * (wrist[0] - n_w[0] * 8):.0f} {wrist[1] - n_w[1] * 8:.0f}"
                    f"L{ax + s * (wrist[0] + n_w[0] * 8):.0f} {wrist[1] + n_w[1] * 8:.0f}"
                )
            ),
        ]
    )

    spine_back = f"M{ax:.0f} {y['chin'] + 4:.0f}V{y['crotch'] - 6:.0f}"
    spinous_ticks = "".join(
        f"M{ax - 3:.0f} {yy:.0f}h6" for yy in range(int(y["chin"] + 14), int(y["iliac"]), 16)
    )
    back_parts = [
        spinous_ticks,
        _mirror_pair(
            lambda s: (
                f"M{ax + s * 16:.0f} {y['shoulder'] + 6:.0f}"
                f"L{ax + s * (s_w - 30):.0f} {y['shoulder'] + 2:.0f}"
                f"L{ax + s * (s_w - 36):.0f} {y['axilla'] + 24:.0f}"
                f"Q{ax + s * 26:.0f} {y['axilla'] + 40:.0f} "
                f"{ax + s * 16:.0f} {y['shoulder'] + 6:.0f}"
            )
        ),
        (
            f"M{ax - (h_w - 10):.0f} {y['iliac']:.0f}"
            f"Q{ax:.0f} {y['iliac'] + 14:.0f} {ax + h_w - 10:.0f} {y['iliac']:.0f}"
        ),
        _mirror_pair(
            lambda s: (
                f"M{ax + s * 3:.0f} {y['crotch'] + 18:.0f}"
                f"Q{ax + s * 28:.0f} {y['crotch'] + 30:.0f} "
                f"{ax + s * (h_w - 12):.0f} {y['crotch'] + 18:.0f}"
            )
        ),
        _mirror_pair(lambda s: f"M{ax + s * 16:.0f} {y['knee'] + 2:.0f}h{s * 20:.0f}"),
        (
            f"M{ax - 28:.0f} {y['eye'] + 4:.0f}"
            f"Q{ax:.0f} {y['eye'] - 4:.0f} {ax + 28:.0f} {y['eye'] + 4:.0f}"
        ),
        _mirror_pair(lambda s: f"M{ax + s * 31:.0f} {y['nose'] + 8:.0f}l{s * 4:.0f} 5"),
        _mirror_pair(
            lambda s: (
                f"M{ax + s * (wrist[0] - n_w[0] * 8):.0f} {wrist[1] - n_w[1] * 8:.0f}"
                f"L{ax + s * (wrist[0] + n_w[0] * 8):.0f} {wrist[1] + n_w[1] * 8:.0f}"
            )
        ),
    ]

    internal_front = _tidy(
        _mirror_pair(
            lambda s: (
                f"M{ax + s * 8:.0f} {y['shoulder'] + 12:.0f}"
                f"C{ax + s * (c_w - 18):.0f} {y['shoulder'] + 6:.0f} "
                f"{ax + s * (c_w - 4):.0f} {y['axilla'] + 20:.0f} "
                f"{ax + s * (c_w - 6):.0f} {y['xiphoid'] + 4:.0f}"
                f"Q{ax + s * 34:.0f} {y['xiphoid'] + 16:.0f} "
                f"{ax + s * 12:.0f} {y['xiphoid']:.0f}Z"
            )
        )
        + f"M{ax - 4:.0f} {y['nipple'] - 8:.0f}c14-8 32 4 26 20s-18 22-24 26c-10-8-18-24-2-46z"
        + (
            f"M{ax - c_w + 6:.0f} {y['xiphoid'] + 10:.0f}"
            f"Q{ax - 26:.0f} {y['xiphoid'] - 12:.0f} {ax:.0f} {y['xiphoid'] + 2:.0f}"
            f"Q{ax + 26:.0f} {y['xiphoid'] - 12:.0f} {ax + c_w - 6:.0f} {y['xiphoid'] + 10:.0f}"
        )
    )
    internal_back = _tidy(
        _mirror_pair(
            lambda s: f"M{ax + s * 30 - 8:.0f} {y['navel'] + 6:.0f}a8 14 0 1 0 16 0a8 14 0 1 0-16 0"
        )
    )
    strap_y = round(y["xiphoid"] + params.strap_dy)
    strap_path = (
        f"M{ax - c_w + 2:.0f} {strap_y}Q{ax:.0f} {strap_y + 7} {ax + c_w - 2:.0f} {strap_y}"
    )

    zones_front: tuple[TactileRect, ...] = (
        (round(ax - 22, 1), round(y["shoulder"] + 18, 1), 44, 66),
        (round(ax - 26, 1), round(y["navel"] - 2, 1), 52, 50),
    )
    zones_back: tuple[TactileRect, ...] = (
        (round(ax - 24, 1), round(y["shoulder"] + 20, 1), 48, 70),
        (round(ax - 26, 1), round(y["navel"] - 4, 1), 52, 50),
    )
    return (
        _tidy("".join(front_parts)),
        _tidy("".join(back_parts)),
        spine_back,
        internal_front,
        internal_back,
        strap_y,
        strap_path,
        zones_front,
        zones_back,
    )


def _build_anchors(
    params: FigureWidthParams,
    arm: Mapping[str, Point2D],
) -> dict[BodyView, dict[str, tuple[float, ...]]]:
    """Compute exact per-variant anatomical marker coordinates for anterior and posterior views."""
    y = LANDMARK_Y
    ax = AXIS_X
    s_w = params.shoulder
    wrist = arm["W"]
    mid_upper = arm["Mu"]
    knuckle = arm["K"]
    fingertip = arm["T"]
    palm = ((knuckle[0] + fingertip[0]) / 2.0 - 2.0, (knuckle[1] + fingertip[1]) / 2.0 - 4.0)
    forearm = (wrist[0] - 6.0, wrist[1] - 28.0)

    # Match the illustrated sides of the 3D landmarks. Turning the figure
    # reverses the horizontal projection of a one-sided marker.
    front_raw: dict[str, tuple[float, ...]] = {
        "scalp-eeg": (ax, y["vertex"] + 9),
        "forehead-fnirs": (ax - 14, y["vertex"] + 24),
        "forehead-ppg": (ax + 14, y["vertex"] + 24),
        "head-imu": (ax + 23, y["vertex"] + 8),
        "eyes-gaze": (ax - 13, y["eye"]),
        "eyes-visual": (ax + 13, y["eye"]),
        "face-expression": (ax + 18, y["chin"] - 5),
        "mouth-breath": (ax, y["mouth"] + 2),
        "ears-audio": (ax - 34, y["nose"] + 4, ax + 34, y["nose"] + 4),
        "chest-motion": (ax, y["nipple"] + 6),
        "chest-ecg": (ax + 17, y["xiphoid"] + params.strap_dy),
        "chest-hr": (ax - 17, y["xiphoid"] + params.strap_dy),
        "chest-breath": (ax, y["waist"] + 2),
        "body-tactile": (ax, y["iliac"] - 2),
        "wrist-emotibit": (ax - wrist[0], wrist[1]),
        "wrist-apollo": (ax + forearm[0], forearm[1]),
        "wrist-wearables": (ax + wrist[0], wrist[1]),
        "surface-emg": (ax - mid_upper[0], mid_upper[1] - 6),
        "arm-glucose": (ax + mid_upper[0], mid_upper[1] - 6),
        "hands-haptics": (ax - palm[0], palm[1], ax + palm[0], palm[1]),
    }
    back_raw: dict[str, tuple[float, ...]] = {
        "scalp-eeg": (ax, y["vertex"] + 26),
        "face-expression": (ax - 0.55 * s_w, y["shoulder"] - 4),
        "body-tactile": (ax, y["axilla"] + 4),
    }
    for site in (
        "head-imu",
        "ears-audio",
        "surface-emg",
        "arm-glucose",
        "wrist-emotibit",
        "wrist-wearables",
        "wrist-apollo",
        "hands-haptics",
    ):
        # Preserve the primary side of paired markers such as ears and hands.
        back_raw[site] = tuple(
            2 * ax - value if index % 2 == 0 else value
            for index, value in enumerate(front_raw[site])
        )
    return {
        "front": {sid: tuple(round(v, 1) for v in coords) for sid, coords in front_raw.items()},
        "back": {sid: tuple(round(v, 1) for v in coords) for sid, coords in back_raw.items()},
    }


def _orient(p: Point2D, q: Point2D, r: Point2D) -> float:
    """Compute the signed double area of the triangle defined by three points."""
    return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])


def _seg_cross(a: Point2D, b: Point2D, c: Point2D, d: Point2D) -> bool:
    """Detect proper segment crossings, excluding endpoint contact."""
    return _orient(c, d, a) * _orient(c, d, b) < 0 and _orient(a, b, c) * _orient(a, b, d) < 0


def _leader_points(anchor: tuple[float, ...], side: str, ly: float) -> list[Point2D]:
    """Route the leader from its anchor through the elbow to the label."""
    if side == "right":
        return [(anchor[0], anchor[1]), (RIGHT_LABEL_X - LEADER_ELBOW, ly), (RIGHT_LABEL_X, ly)]
    return [(anchor[0], anchor[1]), (LEFT_LABEL_X + LEADER_ELBOW, ly), (LEFT_LABEL_X, ly)]


def _label_heights(ids: list[str], view_anchors: Mapping[str, tuple[float, ...]]) -> list[float]:
    """Space labels from top to bottom and shift the column up if it overflows."""
    heights: list[float] = []
    previous = 22.0
    for sid in ids:
        previous = max(view_anchors[sid][1] - 6.0, previous + LABEL_SLOT_STEP)
        heights.append(previous)
    if heights and heights[-1] > 724.0:
        overflow = heights[-1] - 724.0
        heights = [height - overflow for height in heights]
        for idx in range(len(heights) - 2, -1, -1):
            heights[idx] = min(heights[idx], heights[idx + 1] - LABEL_SLOT_STEP)
    return heights


def _solve_layout(
    view_anchors: Mapping[str, tuple[float, ...]],
    side_hints: Mapping[str, Literal["left", "right"]] = _DEFAULT_SIDE_HINTS,
    max_passes: int = 60,
) -> dict[str, tuple[int, float, Literal["start", "end"]]]:
    """Assign left/right callout slots sorted by height and untangle leader crossings."""
    sides: dict[str, list[str]] = {"left": [], "right": []}
    for sid, coords in view_anchors.items():
        hint = side_hints.get(sid)
        side: str | None = (
            hint
            if hint is not None
            else ("left" if coords[0] < AXIS_X - 3 else "right" if coords[0] > AXIS_X + 3 else None)
        )
        if side is None:
            side = "left" if len(sides["left"]) <= len(sides["right"]) else "right"
        sides[side].append(sid)

    result: dict[str, tuple[int, float, Literal["start", "end"]]] = {}
    for side, ids in sides.items():
        ids.sort(key=lambda s: view_anchors[s][1])
        heights = _label_heights(ids, view_anchors)

        order = list(ids)
        passes = 0
        changed = True
        while changed and passes < max_passes:
            changed = False
            passes += 1
            for idx in range(len(order) - 1):
                first, second = order[idx], order[idx + 1]
                la = _leader_points(view_anchors[first], side, heights[idx])
                lb = _leader_points(view_anchors[second], side, heights[idx + 1])
                if any(
                    _seg_cross(la[j], la[j + 1], lb[k], lb[k + 1])
                    for j in range(2)
                    for k in range(2)
                ):
                    order[idx], order[idx + 1] = second, first
                    changed = True

        lx = RIGHT_LABEL_X if side == "right" else LEFT_LABEL_X
        align: Literal["start", "end"] = "start" if side == "right" else "end"
        for sid, ly in zip(order, heights, strict=True):
            result[sid] = (lx, round(ly, 1), align)
    return result


def _build_relief(
    params: FigureWidthParams,
    arm: Mapping[str, Point2D],
) -> tuple[str, str]:
    """Build subtle always-on anatomical contour relief strokes for anterior and posterior views."""
    s_w = params.shoulder
    c_w = params.chest
    w_w = params.waist
    h_w = params.hip
    nk = params.neck
    lw = params.leg
    y = LANDMARK_Y
    ax = AXIS_X
    elbow = arm["E"]

    relief_front_parts = [
        # Sternocleidomastoid V-lines into the suprasternal notch.
        _mirror_pair(
            lambda s: (
                f"M{ax + s * (nk + 3):.0f} {y['chin'] - 1:.0f}"
                f"Q{ax + s * (nk - 2):.0f} {y['neck'] + 10:.0f} "
                f"{ax + s * 6:.0f} {y['shoulder'] - 5:.0f}"
            )
        ),
        # Suprasternal notch arc and deltopectoral grooves.
        (
            f"M{ax - 7:.0f} {y['shoulder'] - 5:.0f}"
            f"Q{ax:.0f} {y['shoulder']:.0f} {ax + 7:.0f} {y['shoulder'] - 5:.0f}"
        ),
        _mirror_pair(
            lambda s: (
                f"M{ax + s * (s_w - 22):.0f} {y['shoulder'] + 2:.0f}"
                f"Q{ax + s * (c_w + 4):.0f} {y['axilla'] - 10:.0f} "
                f"{ax + s * (c_w - 2):.0f} {y['axilla'] + 4:.0f}"
            )
        ),
        # Linea alba and rectus abdominis lateral contour hints.
        f"M{ax:.0f} {y['xiphoid'] + 8:.0f}V{y['navel'] - 5:.0f}",
        _mirror_pair(
            lambda s: (
                f"M{ax + s * 18:.0f} {y['xiphoid'] + 16:.0f}"
                f"Q{ax + s * 20:.0f} {y['waist'] + 6:.0f} "
                f"{ax + s * 15:.0f} {y['iliac'] + 4:.0f}"
            )
        ),
        # Iliac crest & inguinal V-contour.
        _mirror_pair(
            lambda s: (
                f"M{ax + s * (h_w - 14):.0f} {y['iliac'] + 12:.0f}"
                f"Q{ax + s * (w_w * 0.52):.0f} {y['hip'] + 2:.0f} "
                f"{ax + s * 11:.0f} {y['crotch'] - 6:.0f}"
            )
        ),
        # Anterior cubital crease, quadriceps rectus sweep, and tibial crest.
        _mirror_pair(
            lambda s: (
                f"M{ax + s * (elbow[0] - 6):.0f} {elbow[1] + 2:.0f}"
                f"Q{ax + s * elbow[0]:.0f} {elbow[1] + 5:.0f} "
                f"{ax + s * (elbow[0] + 6):.0f} {elbow[1] + 1:.0f}"
            )
        ),
        _mirror_pair(
            lambda s: (
                f"M{ax + s * (32 * lw):.0f} {y['crotch'] + 42:.0f}"
                f"Q{ax + s * (29 * lw):.0f} {y['knee'] - 54:.0f} "
                f"{ax + s * (26 * lw):.0f} {y['knee'] - 16:.0f}"
                f"M{ax + s * (25 * lw):.0f} {y['knee'] + 16:.0f}"
                f"Q{ax + s * (23 * lw):.0f} {y['calf'] + 20:.0f} "
                f"{ax + s * (22 * lw):.0f} {y['ankle'] - 6:.0f}"
            )
        ),
    ]

    relief_back_parts = [
        # Occipital-nuchal midline furrow and upper trapezius slope.
        f"M{ax:.0f} {y['eye'] + 10:.0f}V{y['neck'] + 14:.0f}",
        _mirror_pair(
            lambda s: (
                f"M{ax + s * (nk + 2):.0f} {y['neck'] + 2:.0f}"
                f"Q{ax + s * (s_w * 0.42):.0f} {y['shoulder'] - 8:.0f} "
                f"{ax + s * (s_w - 18):.0f} {y['shoulder'] + 4:.0f}"
            )
        ),
        # Scapular spine ridge and posterior deltoid fold.
        _mirror_pair(
            lambda s: (
                f"M{ax + s * 19:.0f} {y['shoulder'] + 15:.0f}"
                f"Q{ax + s * (s_w * 0.48):.0f} {y['shoulder'] + 8:.0f} "
                f"{ax + s * (s_w - 24):.0f} {y['shoulder'] + 12:.0f}"
                f"M{ax + s * (s_w - 16):.0f} {y['shoulder'] + 18:.0f}"
                f"Q{ax + s * (c_w + 6):.0f} {y['axilla'] - 4:.0f} "
                f"{ax + s * (c_w + 1):.0f} {y['axilla'] + 12:.0f}"
            )
        ),
        # Paraspinal erector groove and sacral dimples (PSIS).
        _mirror_pair(
            lambda s: (
                f"M{ax + s * 11:.0f} {y['axilla'] + 10:.0f}"
                f"Q{ax + s * 10:.0f} {y['waist']:.0f} "
                f"{ax + s * 12:.0f} {y['iliac'] - 4:.0f}"
                f"M{ax + s * 16:.0f} {y['iliac'] + 12:.0f}a2.5 2.5 0 1 0 {s * 0.1:.1f} 0.1"
            )
        ),
        # Posterior olecranon curve, popliteal fossa, and gastrocnemius-Achilles chevron.
        _mirror_pair(
            lambda s: (
                f"M{ax + s * (elbow[0] - 5):.0f} {elbow[1] + 2:.0f}"
                f"Q{ax + s * elbow[0]:.0f} {elbow[1] - 4:.0f} "
                f"{ax + s * (elbow[0] + 5):.0f} {elbow[1] + 2:.0f}"
                f"M{ax + s * (27 * lw):.0f} {y['calf'] - 24:.0f}"
                f"Q{ax + s * (21 * lw):.0f} {y['calf'] + 8:.0f} "
                f"{ax + s * (21 * lw):.0f} {y['ankle'] - 10:.0f}"
                f"M{ax + s * (27 * lw):.0f} {y['calf'] - 24:.0f}"
                f"Q{ax + s * (34 * lw):.0f} {y['calf'] + 8:.0f} "
                f"{ax + s * (22 * lw):.0f} {y['ankle'] - 10:.0f}"
            )
        ),
    ]
    return _tidy("".join(relief_front_parts)), _tidy("".join(relief_back_parts))


def generate_figure(
    variant_id: FigureVariantId,
    site_views: Mapping[str, tuple[BodyView, ...]],
) -> GeneratedFigure:
    """Deterministically generate one clinical figure variant and its 31 placements."""
    params = FIGURE_WIDTH_PARAMS[variant_id]
    half, arm = _right_half(params)
    full_pts = _absolute(half)
    silhouette = _tidy(_smooth_closed(full_pts))
    silhouette_back = _tidy(_smooth_closed(_absolute(_right_half_back(params))))
    compact = _compact_path(silhouette)
    relief_front, relief_back = _build_relief(params, arm)
    (
        details_front,
        details_back,
        spine_back,
        internal_front,
        internal_back,
        strap_y,
        strap_path,
        zones_front,
        zones_back,
    ) = _build_details(params, arm)
    all_anchors = _build_anchors(params, arm)

    placements: dict[BodyView, dict[str, MarkerPlacement]] = {}
    for view in ("front", "back"):
        view_key: BodyView = view
        active = {
            sid: coords
            for sid, coords in all_anchors[view_key].items()
            if view_key in site_views.get(sid, ())
        }
        solved = _solve_layout(active)
        view_map: dict[str, MarkerPlacement] = {}
        for sid, coords in active.items():
            lx, ly, align = solved[sid]
            scale = HEAD_MARKER_SCALE if sid in HEAD_SITE_IDS else 1.0
            x2 = coords[2] if len(coords) == 4 else None
            y2 = coords[3] if len(coords) == 4 else None
            waypoints: tuple[tuple[float, float], ...] = (
                ((366.0, ly - 8.0), (float(RIGHT_LABEL_X - LEADER_ELBOW), ly))
                if view_key == "front" and sid == "body-tactile"
                else ()
            )
            view_map[sid] = MarkerPlacement(
                x=coords[0],
                y=coords[1],
                lx=lx,
                ly=ly,
                align=align,
                x2=x2,
                y2=y2,
                waypoints=waypoints,
                scale=scale,
            )
        placements[view_key] = view_map

    return GeneratedFigure(
        variant_id=variant_id,
        silhouette_front=silhouette,
        silhouette_back=silhouette_back,
        silhouette_compact=compact,
        relief_front=relief_front,
        relief_back=relief_back,
        details_front=details_front,
        details_back=details_back,
        spine_back=spine_back,
        internal_front=internal_front,
        internal_back=internal_back,
        strap_y=strap_y,
        strap_path=strap_path,
        tactile_zones_front=zones_front,
        tactile_zones_back=zones_back,
        placements=placements,
    )


def generate_all_figures(
    site_views: Mapping[str, tuple[BodyView, ...]],
) -> dict[FigureVariantId, GeneratedFigure]:
    """Generate all three clinical figure variants (neutral, female, male)."""
    return {
        variant_id: generate_figure(variant_id, site_views)
        for variant_id in ("neutral", "female", "male")
    }
