# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Muscular and skeletal anatomical SVG path builders
"""Generate anterior and posterior surface myography and skeletal landmark SVG paths."""

from __future__ import annotations

from collections.abc import Mapping

from tools.public_sensory.layers_neural_cutaneous import mirror_bilateral
from tools.public_sensory_figure import (
    AXIS_X,
    LANDMARK_Y,
    SOLE_Y,
    FigureWidthParams,
    _tidy,
)


def build_muscular_paths(
    params: FigureWidthParams,
    arm: Mapping[str, tuple[float, float]],
) -> tuple[dict[str, str], dict[str, str]]:
    """Build anterior and posterior sEMG muscle bellies, fibre lines, and EEG EMG artefact zones."""

    s_w = params.shoulder
    c_w = params.chest
    w_w = params.waist
    h_w = params.hip
    nk = params.neck
    lw = params.leg
    y = LANDMARK_Y
    ax = AXIS_X
    joint = arm["J"]
    mid_upper = arm["Mu"]
    elbow = arm["E"]
    forearm = arm["F"]
    wrist = arm["W"]

    bellies_front = _tidy(
        mirror_bilateral(
            lambda s: (
                # Sternocleidomastoid, deltoid cap, pectoralis major fan, biceps/forearm flexor,
                # rectus abdominis segments, external oblique, quadriceps, and tibialis anterior.
                f"M{ax + s * (nk + 2):.1f} {y['chin'] - 2:.1f}"
                f"L{ax + s * 7:.1f} {y['shoulder'] - 4:.1f}"
                f"M{ax + s * (s_w - 22):.1f} {y['shoulder'] + 1:.1f}"
                f"Q{ax + s * (s_w + 1):.1f} {y['shoulder'] + 20:.1f} "
                f"{ax + s * (mid_upper[0] - 4):.1f} {mid_upper[1] - 12:.1f}"
                f"M{ax + s * 6:.1f} {y['shoulder'] + 8:.1f}"
                f"Q{ax + s * (c_w - 10):.1f} {y['shoulder'] + 12:.1f} "
                f"{ax + s * (c_w - 4):.1f} {y['axilla'] + 10:.1f}"
                f"Q{ax + s * (c_w * 0.45):.1f} {y['nipple'] + 20:.1f} "
                f"{ax + s * 6:.1f} {y['nipple'] + 14:.1f}Z"
                f"M{ax + s * (joint[0] + 2):.1f} {joint[1] + 20:.1f}"
                f"Q{ax + s * (mid_upper[0] + 4):.1f} {mid_upper[1] + 10:.1f} "
                f"{ax + s * elbow[0]:.1f} {elbow[1] - 6:.1f}"
                f"M{ax + s * elbow[0]:.1f} {elbow[1] + 4:.1f}"
                f"Q{ax + s * (forearm[0] + 4):.1f} {forearm[1]:.1f} "
                f"{ax + s * wrist[0]:.1f} {wrist[1] - 8:.1f}"
                f"M{ax + s * 4:.1f} {y['xiphoid'] + 10:.1f}"
                f"L{ax + s * 19:.1f} {y['xiphoid'] + 14:.1f}"
                f"Q{ax + s * 20:.1f} {y['navel'] + 12:.1f} {ax + s * 13:.1f} {y['hip'] - 6:.1f}"
                f"L{ax + s * 4:.1f} {y['hip'] - 2:.1f}Z"
                f"M{ax + s * (c_w - 6):.1f} {y['xiphoid'] + 12:.1f}"
                f"Q{ax + s * (w_w - 3):.1f} {y['waist'] + 6:.1f} "
                f"{ax + s * (h_w - 14):.1f} {y['iliac'] + 8:.1f}"
                f"M{ax + s * (26 * lw):.1f} {y['crotch'] + 18:.1f}"
                f"Q{ax + s * (40 * lw):.1f} {y['knee'] - 64:.1f} "
                f"{ax + s * (33 * lw):.1f} {y['knee'] - 14:.1f}"
                f"Q{ax + s * (20 * lw):.1f} {y['knee'] - 16:.1f} "
                f"{ax + s * (16 * lw):.1f} {y['knee'] - 56:.1f}Z"
                f"M{ax + s * (28 * lw):.1f} {y['knee'] + 14:.1f}"
                f"Q{ax + s * (36 * lw):.1f} {y['calf'] + 6:.1f} "
                f"{ax + s * (24 * lw):.1f} {y['ankle'] - 10:.1f}"
            )
        )
    )
    fibers_front = _tidy(
        mirror_bilateral(
            lambda s: (
                # Pectoral striation lines, tendinous rectus inscriptions, and quadriceps pennation.
                f"M{ax + s * 9:.1f} {y['shoulder'] + 18:.1f}"
                f"L{ax + s * (c_w - 8):.1f} {y['axilla'] + 4:.1f}"
                f"M{ax + s * 9:.1f} {y['nipple'] + 2:.1f}"
                f"L{ax + s * (c_w - 6):.1f} {y['axilla'] + 10:.1f}"
                f"M{ax + s * 5:.1f} {y['xiphoid'] + 28:.1f}h{s * 13:.1f}"
                f"M{ax + s * 5:.1f} {y['waist'] + 4:.1f}h{s * 13:.1f}"
                f"M{ax + s * 5:.1f} {y['navel'] + 18:.1f}h{s * 11:.1f}"
                f"M{ax + s * (26 * lw):.1f} {y['crotch'] + 34:.1f}"
                f"L{ax + s * (26 * lw):.1f} {y['knee'] - 18:.1f}"
            )
        )
    )
    # Craniofacial myogenic artefact sources (frontalis, temporalis, masseter).
    artefact_front = _tidy(
        f"M{ax - 18:.1f} {y['vertex'] + 22:.1f}"
        f"Q{ax:.1f} {y['vertex'] + 16:.1f} {ax + 18:.1f} {y['vertex'] + 22:.1f}"
        f"Q{ax:.1f} {y['eye'] - 8:.1f} {ax - 18:.1f} {y['vertex'] + 22:.1f}Z"
        + mirror_bilateral(
            lambda s: (
                # Temporalis fan over temples and masseter over jaw angle (20-200 Hz EEG EMG noise).
                f"M{ax + s * 22:.1f} {y['vertex'] + 24:.1f}"
                f"Q{ax + s * 31:.1f} {y['eye'] - 6:.1f} {ax + s * 28:.1f} {y['eye'] + 8:.1f}"
                f"Q{ax + s * 21:.1f} {y['eye'] + 2:.1f} {ax + s * 22:.1f} {y['vertex'] + 24:.1f}Z"
                f"M{ax + s * 18:.1f} {y['nose'] + 2:.1f}"
                f"L{ax + s * 28:.1f} {y['nose'] + 6:.1f}"
                f"L{ax + s * 22:.1f} {y['chin'] - 8:.1f}"
                f"L{ax + s * 14:.1f} {y['mouth'] + 4:.1f}Z"
            )
        )
    )

    bellies_back = _tidy(
        mirror_bilateral(
            lambda s: (
                # Upper/middle/lower trapezius diamond, latissimus dorsi sweep, erector spinae
                # columns, gluteus maximus/medius, hamstrings, and medial/lateral gastrocnemius.
                f"M{ax + s * 2:.1f} {y['eye'] + 14:.1f}"
                f"L{ax + s * (s_w - 18):.1f} {y['shoulder'] + 4:.1f}"
                f"L{ax + s * 2:.1f} {y['xiphoid'] + 4:.1f}Z"
                f"M{ax + s * (c_w + 1):.1f} {y['axilla'] + 6:.1f}"
                f"Q{ax + s * (w_w + 4):.1f} {y['waist'] - 6:.1f} "
                f"{ax + s * 6:.1f} {y['iliac'] - 4:.1f}"
                f"M{ax + s * 6:.1f} {y['axilla'] + 16:.1f}"
                f"L{ax + s * 16:.1f} {y['axilla'] + 18:.1f}"
                f"L{ax + s * 15:.1f} {y['iliac'] - 2:.1f}"
                f"L{ax + s * 6:.1f} {y['iliac'] - 2:.1f}Z"
                f"M{ax + s * 4:.1f} {y['iliac'] + 4:.1f}"
                f"Q{ax + s * (h_w - 4):.1f} {y['hip'] - 6:.1f} "
                f"{ax + s * (h_w - 6):.1f} {y['crotch'] + 16:.1f}"
                f"Q{ax + s * 26:.1f} {y['crotch'] + 28:.1f} "
                f"{ax + s * 4:.1f} {y['crotch'] + 16:.1f}Z"
                f"M{ax + s * (16 * lw):.1f} {y['crotch'] + 26:.1f}"
                f"Q{ax + s * (36 * lw):.1f} {y['knee'] - 56:.1f} "
                f"{ax + s * (28 * lw):.1f} {y['knee'] - 4:.1f}"
                f"M{ax + s * (18 * lw):.1f} {y['knee'] + 12:.1f}"
                f"Q{ax + s * (42 * lw):.1f} {y['calf'] - 2:.1f} "
                f"{ax + s * (24 * lw):.1f} {y['calf'] + 34:.1f}"
                f"Q{ax + s * (14 * lw):.1f} {y['calf'] + 4:.1f} "
                f"{ax + s * (18 * lw):.1f} {y['knee'] + 12:.1f}Z"
            )
        )
    )
    fibers_back = _tidy(
        mirror_bilateral(
            lambda s: (
                f"M{ax + s * 5:.1f} {y['shoulder'] + 6:.1f}"
                f"L{ax + s * (s_w - 28):.1f} {y['shoulder'] + 6:.1f}"
                f"M{ax + s * 6:.1f} {y['axilla'] + 18:.1f}"
                f"L{ax + s * (c_w - 8):.1f} {y['axilla'] + 10:.1f}"
                f"M{ax + s * 11:.1f} {y['axilla'] + 24:.1f}V{y['iliac'] - 8:.1f}"
                f"M{ax + s * (23 * lw):.1f} {y['calf'] + 34:.1f}V{y['ankle'] - 2:.1f}"
            )
        )
    )
    return (
        {"bellies": bellies_front, "fibers": fibers_front, "artefact_zones": artefact_front},
        {"bellies": bellies_back, "fibers": fibers_back},
    )


def build_skeletal_paths(
    params: FigureWidthParams,
    arm: Mapping[str, tuple[float, float]],
) -> tuple[dict[str, object], dict[str, object]]:
    """Build anterior and posterior cranial, axial, ribcage, pelvic, and limb skeletal paths."""

    s_w = params.shoulder
    c_w = params.chest
    h_w = params.hip
    lw = params.leg
    y = LANDMARK_Y
    ax = AXIS_X
    joint = arm["J"]
    elbow = arm["E"]
    wrist = arm["W"]
    knuckle = arm["K"]

    axial_front = _tidy(
        # Cranial vault, orbital rims, mandible, clavicles, manubrium, sternum, xiphoid, pelvis.
        f"M{ax - 25:.1f} {y['eye'] - 2:.1f}"
        f"A25 32 0 1 1 {ax + 25:.1f} {y['eye'] - 2:.1f}"
        f"Q{ax + 22:.1f} {y['chin'] - 4:.1f} {ax:.1f} {y['chin'] - 2:.1f}"
        f"Q{ax - 22:.1f} {y['chin'] - 4:.1f} {ax - 25:.1f} {y['eye'] - 2:.1f}"
        + mirror_bilateral(
            lambda s: (
                f"M{ax + s * 13 - 6:.1f} {y['eye']:.1f}a6 4 0 1 0 12 0a6 4 0 1 0-12 0"
                f"M{ax + s * 8:.1f} {y['shoulder'] - 2:.1f}"
                f"Q{ax + s * (s_w * 0.48):.1f} {y['shoulder'] - 8:.1f} "
                f"{ax + s * (joint[0] - 2):.1f} {y['shoulder'] + 2:.1f}"
                f"M{ax + s * 6:.1f} {y['iliac'] + 12:.1f}"
                f"Q{ax + s * (h_w - 14):.1f} {y['iliac'] - 4:.1f} "
                f"{ax + s * (h_w - 12):.1f} {y['hip'] - 6:.1f}"
                f"Q{ax + s * 28:.1f} {y['crotch'] - 4:.1f} "
                f"{ax + s * 4:.1f} {y['crotch'] - 8:.1f}Z"
            )
        )
        + f"M{ax - 7:.1f} {y['shoulder'] + 2:.1f}h14l-3 18l-2 52l-2 10l-2-10l-2-52z"
    )

    def _rib_pair(start_dx: float, base_dy: float, idx: int) -> str:
        return "".join(
            f"M{ax + s * start_dx:.1f} {y['shoulder'] + base_dy + idx * 12:.1f}"
            f"Q{ax + s * (c_w - 12 + min(idx, 4) * 1.5):.1f} "
            f"{y['shoulder'] + base_dy - 2 + idx * 12:.1f} "
            f"{ax + s * (c_w - 8 - max(0, idx - 5) * 4):.1f} "
            f"{y['shoulder'] + base_dy + 8 + idx * 12:.1f}"
            for s in (1, -1)
        )

    ribs_front = _tidy("".join(_rib_pair(6.0, 16.0, idx) for idx in range(7)))
    appendicular_front = _tidy(
        mirror_bilateral(
            lambda s: (
                # Humerus, radius + ulna, femur, patella, tibia + fibula.
                f"M{ax + s * joint[0]:.1f} {joint[1] + 4:.1f}"
                f"L{ax + s * elbow[0]:.1f} {elbow[1]:.1f}"
                f"M{ax + s * (elbow[0] + 2):.1f} {elbow[1] + 2:.1f}"
                f"L{ax + s * (wrist[0] + 2):.1f} {wrist[1]:.1f}"
                f"M{ax + s * (elbow[0] - 2):.1f} {elbow[1] + 2:.1f}"
                f"L{ax + s * (wrist[0] - 3):.1f} {wrist[1]:.1f}"
                f"L{ax + s * knuckle[0]:.1f} {knuckle[1]:.1f}"
                f"M{ax + s * (h_w - 22):.1f} {y['hip'] - 2:.1f}"
                f"L{ax + s * (26 * lw):.1f} {y['knee'] - 6:.1f}"
                f"M{ax + s * (26 * lw) - 5:.1f} {y['knee'] - 2:.1f}a5 6 0 1 0 10 0a5 6 0 1 0-10 0"
                f"M{ax + s * (25 * lw):.1f} {y['knee'] + 6:.1f}"
                f"L{ax + s * (21 * lw):.1f} {y['ankle']:.1f}"
                f"M{ax + s * (30 * lw):.1f} {y['knee'] + 10:.1f}"
                f"L{ax + s * (26 * lw):.1f} {y['ankle'] - 2:.1f}"
            )
        )
    )
    landmarks_front: list[list[object]] = [
        [round(ax, 1), round(y["vertex"] + 2, 1), "Vertex (Cz reference)"],
        [round(ax, 1), round(y["eye"] - 3, 1), "Nasion (10–20 anterior fiducial)"],
        [round(ax, 1), round(y["xiphoid"], 1), "Xiphoid process (chest-strap reference)"],
        [round(ax + h_w - 14, 1), round(y["iliac"] + 4, 1), "Anterior superior iliac spine (ASIS)"],
        [round(ax - wrist[0] + 3, 1), round(wrist[1] - 4, 1), "Ulnar styloid (wrist PPG spacing)"],
    ]

    axial_back = _tidy(
        # Occiput, vertebral column C1-L5 with spinous ticks, sacrum, scapulae, and iliac crests.
        f"M{ax - 25:.1f} {y['eye'] + 2:.1f}"
        f"A25 32 0 1 1 {ax + 25:.1f} {y['eye'] + 2:.1f}"
        f"Q{ax:.1f} {y['nose'] + 12:.1f} {ax - 25:.1f} {y['eye'] + 2:.1f}"
        f"M{ax:.1f} {y['nose'] + 10:.1f}V{y['crotch'] - 10:.1f}"
        + "".join(
            f"M{ax - 4.5:.1f} {yy:.1f}h9" for yy in range(int(y["neck"]), int(y["iliac"] + 4), 12)
        )
        + (f"M{ax - 12:.1f} {y['iliac'] + 2:.1f}h24l-12 28z")
        + mirror_bilateral(
            lambda s: (
                f"M{ax + s * 16:.1f} {y['shoulder'] + 8:.1f}"
                f"L{ax + s * (s_w - 28):.1f} {y['shoulder'] + 4:.1f}"
                f"L{ax + s * (s_w - 34):.1f} {y['axilla'] + 26:.1f}Z"
                f"M{ax + s * 10:.1f} {y['iliac'] + 6:.1f}"
                f"Q{ax + s * (h_w - 10):.1f} {y['iliac'] - 4:.1f} "
                f"{ax + s * (h_w - 10):.1f} {y['hip'] + 2:.1f}"
            )
        )
    )
    ribs_back = _tidy("".join(_rib_pair(5.0, 18.0, idx) for idx in range(7)))
    appendicular_back = _tidy(
        mirror_bilateral(
            lambda s: (
                f"M{ax + s * joint[0]:.1f} {joint[1] + 4:.1f}"
                f"L{ax + s * elbow[0]:.1f} {elbow[1]:.1f}"
                f"L{ax + s * wrist[0]:.1f} {wrist[1]:.1f}"
                f"M{ax + s * (h_w - 20):.1f} {y['hip']:.1f}"
                f"L{ax + s * (25 * lw):.1f} {y['knee']:.1f}"
                f"L{ax + s * (22 * lw):.1f} {y['ankle']:.1f}"
                f"M{ax + s * (22 * lw) - 4:.1f} {SOLE_Y - 10:.1f}a4 5 0 1 0 8 0a4 5 0 1 0-8 0"
            )
        )
    )
    c7_ring = [round(ax, 1), round(y["shoulder"] - 6.0, 1)]
    return (
        {
            "axial": axial_front,
            "ribs": ribs_front,
            "appendicular": appendicular_front,
            "landmarks": landmarks_front,
        },
        {
            "axial": axial_back,
            "ribs": ribs_back,
            "appendicular": appendicular_back,
            "c7_ring": c7_ring,
        },
    )
