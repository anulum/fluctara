# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Paid programme video visuals
"""Render accepted cymatic field pairs without full-field brightness pulses."""

from __future__ import annotations

from typing import Final

import numpy as np
import numpy.typing as npt

from fluctara.cymatics.fields import FieldPair, coverage, deliverable_pair

RgbFrame = npt.NDArray[np.uint8]

BACKGROUND: Final = (5, 12, 16)
FIGURE_COLOURS: Final[dict[str, tuple[int, int, int]]] = {
    "faraday": (0, 212, 255),
    "membrane": (91, 214, 224),
    "spiral-right": (48, 181, 220),
    "spiral-left": (231, 164, 62),
    "double-spiral": (130, 205, 207),
}


class ProgrammeVideoVisualError(ValueError):
    """A paid visual request outside the reviewed figure vocabulary."""


def visual_field(figure: str, width: int, height: int) -> FieldPair:
    """Return one reviewed field pair at the exact output aspect ratio."""

    if figure not in FIGURE_COLOURS:
        raise ProgrammeVideoVisualError(f"no paid-video palette for {figure!r}")
    if width < 64 or height < 64:
        raise ProgrammeVideoVisualError("a paid-video field needs at least 64 pixels per axis")
    return deliverable_pair(figure, resolution=height, aspect=width / height)


def render_programme_frame(pair: FieldPair, figure: str, angle: float) -> RgbFrame:
    """Return one dark, low-red RGB frame whose position is the field state."""

    try:
        colour = FIGURE_COLOURS[figure]
    except KeyError as exc:
        raise ProgrammeVideoVisualError(f"no paid-video palette for {figure!r}") from exc
    visible = coverage(pair, angle)
    frame = np.empty((*pair.shape, 3), dtype=np.uint8)
    scratch = np.empty(pair.shape, dtype=np.float64)
    for channel, (base, peak) in enumerate(zip(BACKGROUND, colour, strict=True)):
        np.multiply(visible, peak - base, out=scratch)
        scratch += base
        np.rint(scratch, out=scratch)
        frame[:, :, channel] = scratch.astype(np.uint8)
    return frame
