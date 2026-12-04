# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cutaneous and nervous system anatomical SVG path builders
"""Generate anterior and posterior cutaneous and nervous system SVG layer paths."""

from __future__ import annotations

from collections.abc import Callable, Mapping

from tools.public_sensory_figure import (
    AXIS_X,
    LANDMARK_Y,
    SOLE_Y,
    FigureWidthParams,
    _tidy,
)


def mirror_bilateral(fmt: Callable[[int], str]) -> str:
    """Concatenate right (+1) and left (-1) bilaterally mirrored SVG path fragments."""

    return fmt(1) + fmt(-1)


def build_cutaneous_paths(
    params: FigureWidthParams,
    arm: Mapping[str, tuple[float, float]],
) -> tuple[dict[str, str], dict[str, str]]:
    """Build anterior and posterior cutaneous receptor, EDA hotspot, and PPG window paths."""

    c_w = params.chest
    y = LANDMARK_Y
    ax = AXIS_X
    wrist = arm["W"]
    knuckle = arm["K"]
    tip = arm["T"]
    forearm = arm["F"]
    palm_x = (knuckle[0] + tip[0]) / 2.0 - 1.5
    palm_y = (knuckle[1] + tip[1]) / 2.0 - 4.0

    zones_front = _tidy(
        # Hairy-skin C-tactile afferent territories on bilateral forearms and anterior trunk.
        mirror_bilateral(
            lambda s: (
                f"M{ax + s * (forearm[0] - 8):.1f} {forearm[1] - 18:.1f}"
                f"Q{ax + s * (forearm[0] + 7):.1f} {forearm[1]:.1f} "
                f"{ax + s * (wrist[0] - 3):.1f} {wrist[1] - 12:.1f}"
                f"L{ax + s * (wrist[0] - 10):.1f} {wrist[1] - 10:.1f}"
                f"Q{ax + s * (forearm[0] - 10):.1f} {forearm[1] + 2:.1f} "
                f"{ax + s * (forearm[0] - 8):.1f} {forearm[1] - 18:.1f}Z"
            )
        )
        + (
            f"M{ax - c_w + 18:.1f} {y['shoulder'] + 24:.1f}"
            f"Q{ax:.1f} {y['shoulder'] + 16:.1f} {ax + c_w - 18:.1f} {y['shoulder'] + 24:.1f}"
            f"L{ax + c_w - 22:.1f} {y['navel'] + 28:.1f}"
            f"Q{ax:.1f} {y['navel'] + 36:.1f} {ax - c_w + 22:.1f} {y['navel'] + 28:.1f}Z"
        )
    )
    hotspots_front = _tidy(
        # Glabrous palmar eccrine sweat-gland EDA peaks, plantar pads, and supraorbital forehead.
        mirror_bilateral(
            lambda s: (
                f"M{ax + s * palm_x - 7:.1f} {palm_y:.1f}a7 11 0 1 0 14 0a7 11 0 1 0-14 0"
                f"M{ax + s * 22 - 6:.1f} {SOLE_Y - 8:.1f}a6 4 0 1 0 12 0a6 4 0 1 0-12 0"
            )
        )
        + f"M{ax - 17:.1f} {y['vertex'] + 24:.1f}a17 6 0 1 0 34 0a17 6 0 1 0-34 0"
    )
    ppg_front = _tidy(
        # Optical PPG perfusion windows: forehead, pinnae/tragi, radial wrists, volar fingertips.
        f"M{ax + 8:.1f} {y['vertex'] + 24:.1f}a6 4 0 1 0 12 0a6 4 0 1 0-12 0"
        + mirror_bilateral(
            lambda s: (
                f"M{ax + s * 34 - 3:.1f} {y['nose'] + 4:.1f}a3 5 0 1 0 6 0a3 5 0 1 0-6 0"
                f"M{ax + s * wrist[0] - 5:.1f} {wrist[1]:.1f}a5 5 0 1 0 10 0a5 5 0 1 0-10 0"
                f"M{ax + s * tip[0] - 3.5:.1f} {tip[1] - 4:.1f}a3.5 3.5 0 1 0 7 0a3.5 3.5 0 1 0-7 0"
            )
        )
    )

    zones_back = _tidy(
        # Dorsal C-tactile hairy-skin field across scapular, thoracic, lumbar back & dorsal arms.
        f"M{ax - c_w + 14:.1f} {y['shoulder'] + 16:.1f}"
        f"Q{ax:.1f} {y['shoulder'] + 10:.1f} {ax + c_w - 14:.1f} {y['shoulder'] + 16:.1f}"
        f"L{ax + c_w - 20:.1f} {y['iliac'] - 4:.1f}"
        f"Q{ax:.1f} {y['iliac'] + 8:.1f} {ax - c_w + 20:.1f} {y['iliac'] - 4:.1f}Z"
        + mirror_bilateral(
            lambda s: (
                f"M{ax + s * (forearm[0] - 6):.1f} {forearm[1] - 14:.1f}"
                f"Q{ax + s * (forearm[0] + 6):.1f} {forearm[1] + 2:.1f} "
                f"{ax + s * (wrist[0] - 2):.1f} {wrist[1] - 10:.1f}"
            )
        )
    )
    hotspots_back = _tidy(
        # Posterior heel/sole pads and palmar edge wrap.
        mirror_bilateral(
            lambda s: (
                f"M{ax + s * 20 - 5:.1f} {SOLE_Y - 7:.1f}a5 4 0 1 0 10 0a5 4 0 1 0-10 0"
                f"M{ax + s * palm_x - 6:.1f} {palm_y:.1f}a6 9 0 1 0 12 0a6 9 0 1 0-12 0"
            )
        )
    )
    ppg_back = _tidy(
        mirror_bilateral(
            lambda s: (
                f"M{ax + s * 34 - 3:.1f} {y['nose'] + 4:.1f}a3 5 0 1 0 6 0a3 5 0 1 0-6 0"
                f"M{ax + s * wrist[0] - 5:.1f} {wrist[1]:.1f}a5 5 0 1 0 10 0a5 5 0 1 0-10 0"
            )
        )
    )
    return (
        {"zones": zones_front, "hotspots": hotspots_front, "ppg_windows": ppg_front},
        {"zones": zones_back, "hotspots": hotspots_back, "ppg_windows": ppg_back},
    )


def build_nervous_paths(
    params: FigureWidthParams,
    arm: Mapping[str, tuple[float, float]],
) -> tuple[dict[str, str], dict[str, str]]:
    """Build anterior and posterior CNS, vagus (CN X), sympathetic chain, and peripheral paths."""

    s_w = params.shoulder
    lw = params.leg
    y = LANDMARK_Y
    ax = AXIS_X
    joint = arm["J"]
    elbow = arm["E"]
    wrist = arm["W"]
    knuckle = arm["K"]

    cns_front = _tidy(
        # Paired cerebral hemispheres with central/frontal sulci and brainstem (NTS / LC).
        mirror_bilateral(
            lambda s: (
                f"M{ax + s * 2:.1f} {y['vertex'] + 8:.1f}"
                f"C{ax + s * 24:.1f} {y['vertex'] + 6:.1f} "
                f"{ax + s * 27:.1f} {y['eye'] - 2:.1f} "
                f"{ax + s * 14:.1f} {y['eye'] + 10:.1f}"
                f"Q{ax + s * 5:.1f} {y['eye'] + 12:.1f} "
                f"{ax + s * 2:.1f} {y['vertex'] + 8:.1f}"
                f"M{ax + s * 7:.1f} {y['vertex'] + 16:.1f}"
                f"Q{ax + s * 16:.1f} {y['vertex'] + 20:.1f} "
                f"{ax + s * 19:.1f} {y['eye'] - 4:.1f}"
                f"M{ax + s * 6:.1f} {y['vertex'] + 27:.1f}"
                f"Q{ax + s * 15:.1f} {y['eye'] - 2:.1f} "
                f"{ax + s * 12:.1f} {y['eye'] + 6:.1f}"
            )
        )
        + f"M{ax:.1f} {y['eye'] + 8:.1f}V{y['neck'] + 16:.1f}"
        + f"M{ax - 3.5:.1f} {y['nose'] + 2:.1f}a3.5 5 0 1 0 7 0a3.5 5 0 1 0-7 0"
    )
    vagus_front = _tidy(
        # Bilateral cranial nerve X (vagus) from brainstem through carotid sheath to SA cardiac
        # plexus, pulmonary plexus, diaphragm esophageal hiatus, celiac/enteric plexus, plus ABVN.
        mirror_bilateral(
            lambda s: (
                f"M{ax + s * 4:.1f} {y['nose'] + 6:.1f}"
                f"Q{ax + s * 19:.1f} {y['nose'] + 4:.1f} {ax + s * 33:.1f} {y['nose'] + 4:.1f}"
                f"M{ax + s * 5:.1f} {y['nose'] + 8:.1f}"
                f"C{ax + s * 11:.1f} {y['neck'] + 8:.1f} "
                f"{ax + s * 10:.1f} {y['shoulder'] + 10:.1f} "
                f"{ax + s * 8:.1f} {y['nipple'] + 2:.1f}"
                f"C{ax + s * 7:.1f} {y['xiphoid'] - 10:.1f} "
                f"{ax + s * 5:.1f} {y['xiphoid'] + 8:.1f} "
                f"{ax + s * 7:.1f} {y['waist'] + 4:.1f}"
                f"Q{ax + s * 14:.1f} {y['navel'] + 14:.1f} "
                f"{ax + s * 9:.1f} {y['iliac'] - 4:.1f}"
                f"M{ax + s * 8:.1f} {y['nipple'] + 2:.1f}"
                f"Q{ax + s * 18:.1f} {y['nipple'] + 10:.1f} "
                f"{ax + s * 22:.1f} {y['axilla'] + 20:.1f}"
            )
        )
        # Cardiac vagal branch into SA node on anatomical right / visual right-of-midline heart.
        + (
            f"M{ax + 8:.1f} {y['nipple'] + 2:.1f}"
            f"Q{ax + 12:.1f} {y['nipple'] + 12:.1f} {ax + 14:.1f} {y['nipple'] + 14:.1f}"
        )
    )
    peripheral_front = _tidy(
        # Brachial plexus into median/ulnar nerves and femoral nerve branch.
        mirror_bilateral(
            lambda s: (
                f"M{ax + s * 6:.1f} {y['neck'] + 12:.1f}"
                f"Q{ax + s * (s_w * 0.48):.1f} {y['shoulder'] + 8:.1f} "
                f"{ax + s * joint[0]:.1f} {joint[1] + 6:.1f}"
                f"L{ax + s * elbow[0]:.1f} {elbow[1]:.1f}"
                f"L{ax + s * wrist[0]:.1f} {wrist[1]:.1f}"
                f"L{ax + s * knuckle[0]:.1f} {knuckle[1] + 8:.1f}"
                f"M{ax + s * 12:.1f} {y['iliac'] + 14:.1f}"
                f"Q{ax + s * (26 * lw):.1f} {y['crotch'] + 38:.1f} "
                f"{ax + s * (24 * lw):.1f} {y['knee'] - 10:.1f}"
            )
        )
    )

    cns_back = _tidy(
        # Occipital cortex, cerebellum lobes, and full dorsal spinal cord C1-L2 + cauda equina.
        mirror_bilateral(
            lambda s: (
                f"M{ax + s * 2:.1f} {y['vertex'] + 10:.1f}"
                f"C{ax + s * 24:.1f} {y['vertex'] + 10:.1f} "
                f"{ax + s * 26:.1f} {y['eye'] + 6:.1f} "
                f"{ax + s * 14:.1f} {y['eye'] + 14:.1f}"
                f"M{ax + s * 3:.1f} {y['eye'] + 14:.1f}"
                f"Q{ax + s * 16:.1f} {y['eye'] + 18:.1f} "
                f"{ax + s * 12:.1f} {y['nose'] + 8:.1f}"
                f"Q{ax + s * 5:.1f} {y['nose'] + 10:.1f} {ax + s * 2:.1f} {y['eye'] + 14:.1f}"
            )
        )
        + f"M{ax:.1f} {y['nose'] + 6:.1f}V{y['iliac'] + 6:.1f}"
    )
    sympathetic_back = _tidy(
        # Bilateral paravertebral sympathetic ganglion chains (T1-L2) with segmental rami.
        mirror_bilateral(
            lambda s: (
                f"M{ax + s * 12:.1f} {y['shoulder'] + 4:.1f}"
                f"Q{ax + s * 13:.1f} {y['xiphoid']:.1f} "
                f"{ax + s * 11:.1f} {y['iliac'] - 8:.1f}"
                + "".join(
                    f"M{ax + s * 12:.1f} {yy:.1f}a1.8 1.8 0 1 0 0.1 0.1"
                    for yy in range(int(y["shoulder"] + 12), int(y["iliac"] - 10), 22)
                )
            )
        )
    )
    peripheral_back = _tidy(
        # Dorsal brachial roots and lumbosacral sciatic-tibial trunks descending through calves.
        mirror_bilateral(
            lambda s: (
                f"M{ax + s * 4:.1f} {y['shoulder'] - 4:.1f}"
                f"Q{ax + s * (s_w * 0.50):.1f} {y['shoulder'] + 6:.1f} "
                f"{ax + s * elbow[0]:.1f} {elbow[1]:.1f}"
                f"L{ax + s * wrist[0]:.1f} {wrist[1]:.1f}"
                f"M{ax + s * 6:.1f} {y['iliac'] + 6:.1f}"
                f"Q{ax + s * (26 * lw):.1f} {y['hip'] + 2:.1f} "
                f"{ax + s * (25 * lw):.1f} {y['knee'] + 2:.1f}"
                f"L{ax + s * (23 * lw):.1f} {y['calf'] + 24:.1f}"
                f"L{ax + s * (21 * lw):.1f} {y['ankle']:.1f}"
            )
        )
    )
    return (
        {"cns": cns_front, "vagus": vagus_front, "peripheral": peripheral_front},
        {"cns": cns_back, "sympathetic": sympathetic_back, "peripheral": peripheral_back},
    )
