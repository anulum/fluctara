# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Standalone cymatic stills
"""Map legacy selections to bounded mathematical field studies and indexed PNGs."""

from __future__ import annotations

import math
import struct
import zlib
from threading import BoundedSemaphore

import numpy as np
from numpy.typing import NDArray

from fluctara.cymatics import fields
from fluctara.cymatics.catalogue import PALETTES
from fluctara.cymatics.images import _chunk
from fluctara.cymatics.studies import ColourScheme

# Bound simultaneous grids even when all synchronous HTTP workers are busy.
_RENDER_SLOTS = BoundedSemaphore(2)


def plate_modes(frequency_hz: float) -> tuple[int, int]:
    """Return the legacy frequency-derived indices shared by metadata and stills."""
    return int(frequency_hz**0.25) % 12 + 1, int(frequency_hz**0.3) % 12 + 1


def _brightness(size: int, frequency: float, medium: str) -> NDArray[np.float64]:
    """Sample a static mixture, compressing the drive logarithmically for display."""
    m, n = plate_modes(frequency)
    position = math.log2(2 * frequency) / math.log2(40000)
    # Keep equal plate modes in phase, including low-frequency presets.
    angle = -position * math.pi / 2
    if medium == "water":
        pair = fields.faraday_pair(size, frequency=10 + 150 * position)
    elif medium == "membrane":
        pair = fields.membrane_pair(size, m, n)
    elif medium == "sand":
        pair = fields.sacred_mandala_pair(size, layer=1 + int(position * 15))
    else:
        pair = fields.chladni_pair(size, m, n)
        if medium == "3d":
            # Illuminate the plate height map from the upper left.
            dy, dx = np.gradient(pair.mix(angle), 2.0 / (size - 1))
            return np.asarray(np.clip((1 + dx + dy) / np.sqrt(3 * (1 + dx * dx + dy * dy)), 0, 1))
    return np.asarray(fields.coverage(pair, angle, limit=0.085))


def _raster(resolution: int, frequency: float, medium: str) -> bytes:
    """Average small studies over four samples or enlarge a bounded grid bilinearly."""
    size = 2 * resolution if resolution <= 256 else min(resolution, 512)
    pixels = _brightness(size, frequency, medium)
    lines = np.zeros((resolution, resolution + 1), dtype=np.uint8)
    if resolution > size:
        # Keep the second pass row-sized even at the 2,048 pixel limit.
        axis = np.arange(size)
        target = np.linspace(0, size - 1, resolution)
        columns = np.stack([np.interp(target, axis, row) for row in pixels.T])
        for index, row in enumerate(columns.T):
            lines[index, 1:] = np.rint(255 * np.interp(target, axis, row))
    else:
        if resolution < size:
            pixels = pixels.reshape(resolution, 2, resolution, 2).mean(axis=(1, 3))
        lines[:, 1:] = np.rint(255 * pixels)
    return zlib.compress(lines.tobytes(), level=3)


def render_png(frequency_hz: float, medium: str, colour: ColourScheme, resolution: int) -> bytes:
    """Encode a validated standalone selection as an opaque square still.

    The router admits 0.5 to 20,000 Hz and 64 to 2,048 pixels. Each index
    addresses a colour interpolated from the shared study palette.
    """
    with _RENDER_SLOTS:
        data = _raster(resolution, frequency_hz, medium)
    stops = np.asarray(PALETTES[colour])
    axis = np.linspace(0, 255, len(stops))
    palette = np.stack([np.interp(np.arange(256), axis, channel) for channel in stops.T], axis=1)
    header = struct.pack("!IIBBBBB", resolution, resolution, 8, 3, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"PLTE", np.rint(palette).astype(np.uint8).tobytes())
        + _chunk(b"IDAT", data)
        + _chunk(b"IEND", b"")
    )
