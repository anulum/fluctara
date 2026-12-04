# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cardiopulmonary and arterial pulse-tree SVG path builder
"""Generate cardiopulmonary organs, arterial Pulse Transit Time paths, and pulse tracks."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from tools.public_sensory.layers_neural_cutaneous import mirror_bilateral
from tools.public_sensory_figure import (
    AXIS_X,
    LANDMARK_Y,
    FigureWidthParams,
    _tidy,
)


def build_cardiovascular_paths(
    params: FigureWidthParams,
    arm: Mapping[str, tuple[float, float]],
) -> tuple[dict[str, object], dict[str, str]]:
    """Build cardiopulmonary organs, arterial Pulse Transit Time tree, and pulse tracks."""

    s_w = params.shoulder
    c_w = params.chest
    lw = params.leg
    y = LANDMARK_Y
    ax = AXIS_X
    joint = arm["J"]
    mid_upper = arm["Mu"]
    elbow = arm["E"]
    forearm = arm["F"]
    wrist = arm["W"]
    knuckle = arm["K"]
    tip = arm["T"]

    lungs_front = _tidy(
        mirror_bilateral(
            lambda s: (
                f"M{ax + s * 9:.1f} {y['shoulder'] + 12:.1f}"
                f"C{ax + s * (c_w - 16):.1f} {y['shoulder'] + 8:.1f} "
                f"{ax + s * (c_w - 5):.1f} {y['axilla'] + 18:.1f} "
                f"{ax + s * (c_w - 7):.1f} {y['xiphoid'] + 2:.1f}"
                f"Q{ax + s * 32:.1f} {y['xiphoid'] + 12:.1f} "
                f"{ax + s * 12:.1f} {y['xiphoid'] - 1:.1f}Z"
            )
        )
    )
    bronchi_front = _tidy(
        f"M{ax:.1f} {y['neck'] + 8:.1f}V{y['shoulder'] + 34:.1f}"
        + mirror_bilateral(
            lambda s: (
                f"M{ax:.1f} {y['shoulder'] + 34:.1f}"
                f"Q{ax + s * 14:.1f} {y['axilla'] - 4:.1f} {ax + s * 24:.1f} {y['axilla'] + 10:.1f}"
                f"M{ax + s * 18:.1f} {y['axilla'] + 2:.1f}"
                f"L{ax + s * 28:.1f} {y['axilla'] - 4:.1f}"
                f"M{ax + s * 24:.1f} {y['axilla'] + 10:.1f}"
                f"L{ax + s * 32:.1f} {y['xiphoid'] - 10:.1f}"
            )
        )
    )
    diaphragm_front = _tidy(
        f"M{ax - c_w + 7:.1f} {y['xiphoid'] + 10:.1f}"
        f"Q{ax - 24:.1f} {y['xiphoid'] - 10:.1f} {ax:.1f} {y['xiphoid'] + 3:.1f}"
        f"Q{ax + 24:.1f} {y['xiphoid'] - 10:.1f} {ax + c_w - 7:.1f} {y['xiphoid'] + 10:.1f}"
    )
    heart_front = _tidy(
        # Four-chamber anatomical heart silhouette + interventricular septum hint.
        f"M{ax - 5:.1f} {y['nipple'] - 8:.1f}"
        f"C{ax + 12:.1f} {y['nipple'] - 16:.1f} {ax + 28:.1f} {y['nipple'] - 2:.1f} "
        f"{ax + 22:.1f} {y['nipple'] + 16:.1f}"
        f"C{ax + 17:.1f} {y['nipple'] + 30:.1f} {ax + 6:.1f} {y['nipple'] + 37:.1f} "
        f"{ax - 4:.1f} {y['nipple'] + 38:.1f}"
        f"C{ax - 14:.1f} {y['nipple'] + 30:.1f} {ax - 18:.1f} {y['nipple'] + 12:.1f} "
        f"{ax - 5:.1f} {y['nipple'] - 8:.1f}Z"
        f"M{ax - 2:.1f} {y['nipple'] + 4:.1f}"
        f"Q{ax + 8:.1f} {y['nipple'] + 14:.1f} {ax + 12:.1f} {y['nipple'] + 28:.1f}"
    )
    sa_node = [round(ax - 7.0, 1), round(y["nipple"] + 1.0, 1)]

    aorta_top_y = y["shoulder"] + 22
    arteries_front = _tidy(
        # Aortic arch, descending aorta, bilateral carotids + carotid sinuses, subclavian-brachial-
        # radial/ulnar-palmar arterial tree, and iliac-femoral-popliteal-posterior tibial arteries.
        f"M{ax + 1:.1f} {y['nipple'] - 6:.1f}"
        f"C{ax - 10:.1f} {aorta_top_y:.1f} {ax + 12:.1f} {aorta_top_y:.1f} "
        f"{ax + 4:.1f} {y['nipple'] + 8:.1f}"
        f"L{ax + 2:.1f} {y['iliac'] - 4:.1f}"
        + mirror_bilateral(
            lambda s: (
                # Common carotid artery + carotid sinus baroreceptor expansion.
                f"M{ax + s * 5:.1f} {aorta_top_y + 4:.1f}"
                f"Q{ax + s * 10:.1f} {y['neck'] + 8:.1f} {ax + s * 11:.1f} {y['chin'] - 4:.1f}"
                f"Q{ax + s * 14:.1f} {y['mouth']:.1f} {ax + s * 16:.1f} {y['eye'] + 6:.1f}"
                # Subclavian -> axillary -> brachial -> radial -> palmar arch -> digital artery.
                f"M{ax + s * 6:.1f} {aorta_top_y + 6:.1f}"
                f"Q{ax + s * (s_w * 0.45):.1f} {y['shoulder'] + 6:.1f} "
                f"{ax + s * joint[0]:.1f} {joint[1] + 8:.1f}"
                f"L{ax + s * mid_upper[0]:.1f} {mid_upper[1]:.1f}"
                f"L{ax + s * elbow[0]:.1f} {elbow[1]:.1f}"
                f"L{ax + s * (forearm[0] + 3):.1f} {forearm[1]:.1f}"
                f"L{ax + s * (wrist[0] + 2):.1f} {wrist[1]:.1f}"
                f"Q{ax + s * knuckle[0]:.1f} {knuckle[1] + 6:.1f} "
                f"{ax + s * tip[0]:.1f} {tip[1] - 6:.1f}"
                # Ulnar companion branch.
                f"M{ax + s * elbow[0]:.1f} {elbow[1] + 2:.1f}"
                f"L{ax + s * (forearm[0] - 4):.1f} {forearm[1] + 2:.1f}"
                f"L{ax + s * (wrist[0] - 3):.1f} {wrist[1] + 1:.1f}"
                # Iliac -> femoral -> popliteal -> tibial arterial trunk.
                f"M{ax + 2:.1f} {y['iliac'] - 4:.1f}"
                f"Q{ax + s * (22 * lw):.1f} {y['hip']:.1f} "
                f"{ax + s * (25 * lw):.1f} {y['crotch'] + 42:.1f}"
                f"L{ax + s * (23 * lw):.1f} {y['knee']:.1f}"
                f"L{ax + s * (24 * lw):.1f} {y['calf'] + 18:.1f}"
                f"L{ax + s * (22 * lw):.1f} {y['ankle']:.1f}"
            )
        )
    )

    def _round_track(points: Sequence[tuple[float, float]]) -> list[list[float]]:
        return [[round(px, 1), round(py, 1)] for px, py in points]

    # Deterministic arterial pulse-wave propagation polylines (SA/aortic root -> radial/digital
    # bilateral arms + carotid baroreceptor branch) for live PTT visualisation.
    pulse_tracks_front: list[list[list[float]]] = [
        _round_track(
            (
                (ax + 1.0, y["nipple"] - 4.0),
                (ax + 6.0, aorta_top_y + 6.0),
                (ax + s_w * 0.45, y["shoulder"] + 7.0),
                (ax + joint[0], joint[1] + 8.0),
                (ax + mid_upper[0], mid_upper[1]),
                (ax + elbow[0], elbow[1]),
                (ax + forearm[0] + 3.0, forearm[1]),
                (ax + wrist[0] + 2.0, wrist[1]),
                (ax + knuckle[0], knuckle[1] + 6.0),
                (ax + tip[0], tip[1] - 6.0),
            )
        ),
        _round_track(
            (
                (ax - 1.0, y["nipple"] - 4.0),
                (ax - 6.0, aorta_top_y + 6.0),
                (ax - s_w * 0.45, y["shoulder"] + 7.0),
                (ax - joint[0], joint[1] + 8.0),
                (ax - mid_upper[0], mid_upper[1]),
                (ax - elbow[0], elbow[1]),
                (ax - (forearm[0] + 3.0), forearm[1]),
                (ax - (wrist[0] + 2.0), wrist[1]),
                (ax - knuckle[0], knuckle[1] + 6.0),
                (ax - tip[0], tip[1] - 6.0),
            )
        ),
        _round_track(
            (
                (ax + 1.0, y["nipple"] - 4.0),
                (ax + 5.0, aorta_top_y + 4.0),
                (ax + 10.0, y["neck"] + 8.0),
                (ax + 11.0, y["chin"] - 4.0),
                (ax + 15.0, y["eye"] + 8.0),
            )
        ),
    ]

    lungs_back = _tidy(
        mirror_bilateral(
            lambda s: (
                f"M{ax + s * 10:.1f} {y['shoulder'] + 14:.1f}"
                f"C{ax + s * (c_w - 14):.1f} {y['shoulder'] + 12:.1f} "
                f"{ax + s * (c_w - 4):.1f} {y['axilla'] + 24:.1f} "
                f"{ax + s * (c_w - 8):.1f} {y['xiphoid'] + 8:.1f}"
                f"Q{ax + s * 30:.1f} {y['xiphoid'] + 16:.1f} "
                f"{ax + s * 10:.1f} {y['xiphoid'] + 4:.1f}Z"
            )
        )
    )
    arteries_back = _tidy(
        f"M{ax - 2:.1f} {y['shoulder'] + 24:.1f}V{y['iliac'] - 2:.1f}"
        + mirror_bilateral(
            lambda s: (
                f"M{ax + s * 5:.1f} {y['shoulder'] + 20:.1f}"
                f"Q{ax + s * (s_w * 0.50):.1f} {y['shoulder'] + 10:.1f} "
                f"{ax + s * elbow[0]:.1f} {elbow[1]:.1f}"
                f"L{ax + s * wrist[0]:.1f} {wrist[1]:.1f}"
                f"M{ax - 2:.1f} {y['iliac'] - 2:.1f}"
                f"Q{ax + s * (24 * lw):.1f} {y['hip'] + 2:.1f} "
                f"{ax + s * (24 * lw):.1f} {y['knee'] + 2:.1f}"
                f"L{ax + s * (23 * lw):.1f} {y['ankle'] - 2:.1f}"
            )
        )
    )
    return (
        {
            "lungs": lungs_front,
            "bronchi": bronchi_front,
            "diaphragm": diaphragm_front,
            "heart": heart_front,
            "sa_node": sa_node,
            "arteries": arteries_front,
            "pulse_tracks": pulse_tracks_front,
        },
        {"lungs": lungs_back, "arteries": arteries_back},
    )
