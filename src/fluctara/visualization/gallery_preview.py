# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Static visual gallery previews
"""Render one motionless SVG study from each existing visual producer.

The images are representative deterministic samples, not measured cymatics,
display qualification or a moving visual dose. No preview accepts user-selected
rate, brightness or consent as input.
"""

from __future__ import annotations

from functools import lru_cache
from html import escape

import numpy as np

from fluctara.cymatics.fields import Style
from fluctara.cymatics.generator import CymaticsGenerator
from fluctara.visualization.vocabulary import figure


def _signal_path(name: str, generator: CymaticsGenerator) -> str:
    """Trace a deterministic signal sample through the existing signal renderer."""

    if name == "lissajous":
        rendered = generator.lissajous(freq_x=3.0, freq_y=4.0, n_points=320)
        x = np.asarray(rendered["x"], dtype=float)
        y = np.asarray(rendered["y"], dtype=float)
        x = 80.0 + x * 64.0
        y = 45.0 - y * 33.0
    elif name == "oscilloscope":
        rendered = generator.oscilloscope(
            frequencies=[220.0, 440.0], amplitudes=[0.65, 0.35], duration_ms=25.0
        )
        values = np.asarray(rendered["data"], dtype=float)
        sample = values[np.linspace(0, len(values) - 1, 320, dtype=int)]
        x = np.linspace(8.0, 152.0, len(sample))
        y = 45.0 - sample * 32.0
    elif name == "spectrum":
        rendered = generator.spectrum(frequencies=[220.0, 440.0], sample_rate=4096)
        frequencies = np.asarray(rendered["frequency_bins"], dtype=float)
        magnitudes = np.asarray(rendered["magnitude_db"], dtype=float)
        mask = frequencies <= 1000.0
        x = 8.0 + frequencies[mask] * (144.0 / 1000.0)
        y = 13.0 - np.clip(magnitudes[mask], -70.0, 0.0) / 70.0 * 65.0
    else:
        raise ValueError(f"{name!r} has no signal renderer")

    points = " ".join(f"{a:.2f},{b:.2f}" for a, b in zip(x, y, strict=True))
    return f'<polyline points="{points}" fill="none" stroke="#67e8f9" stroke-width="1.5"/>'


def _field_path(name: str, generator: CymaticsGenerator) -> tuple[int, int, str]:
    """Rasterise the production field pair at angle zero as static SVG runs."""

    field = generator.field_pair(name, aspect=16.0 / 9.0)
    value = field.mix(0.0)
    visible = np.abs(value) < 0.08 if field.style is Style.NODAL else value > 0.0
    if field.support is not None:
        visible &= field.support
    height, width = visible.shape
    runs: list[str] = []
    for row_number, row in enumerate(visible):
        starts = np.flatnonzero(row & ~np.r_[False, row[:-1]])
        ends = np.flatnonzero(row & ~np.r_[row[1:], False])
        runs.extend(
            f"M{int(start)} {row_number}h{int(end - start + 1)}v1h-{int(end - start + 1)}z"
            for start, end in zip(starts, ends, strict=True)
        )
    return width, height, f'<path d="{" ".join(runs)}" fill="#67e8f9"/>'


@lru_cache(maxsize=12)
def static_visual_preview(name: str) -> str:
    """Return a static SVG for a known figure; refuse unknown identifiers.

    Signal samples use the actual signal renderer with declared deterministic
    tones. Field samples use the actual quadrature field at one instant.
    Entrainment is a solid, non-flashing alternative, not a preview of flicker.
    """

    item = figure(name)
    generator = CymaticsGenerator(resolution=45)
    if name in {"lissajous", "oscilloscope", "spectrum"}:
        width, height = 160, 90
        drawing = _signal_path(name, generator)
    elif name == "entrainment":
        width, height = 160, 90
        drawing = '<rect x="40" y="10" width="80" height="70" rx="8" fill="#67e8f9"/>'
    else:
        width, height, drawing = _field_path(name, generator)

    title = escape(item.title)
    description = (
        "Motionless alternative to full-field flicker; no flashing is shown."
        if name == "entrainment"
        else "Deterministic static sample from the named production figure renderer."
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180" '
        f'viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">'
        f'<title id="title">Static sample: {title}</title>'
        f'<desc id="desc">{description}</desc>'
        f'<rect width="{width}" height="{height}" fill="#0d1721"/>'
        f"{drawing}</svg>"
    )
