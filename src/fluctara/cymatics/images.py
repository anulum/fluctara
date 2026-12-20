# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded cymatic PNG rendering
"""Render opaque still PNGs from the real version-admitted numerical generator.

Grid pixels use bilinear interpolation. Polar Faraday grids are projected into
the unit disc. Traces preserve minimum/maximum per pixel column; spectra retain
the largest bin per column. PNG encoding uses lossless RGB scanlines and standard
library CRC/zlib. These images confer neither visual-dose qualification nor sale
rights and do not modify the separate moving field-pair delivery contract.
"""

from __future__ import annotations

import json
import struct
import zlib
from dataclasses import dataclass
from typing import Annotated, Literal

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, Field

from fluctara.cymatics.catalogue import PALETTES
from fluctara.cymatics.contracts import MODEL_VERSION
from fluctara.cymatics.studies import (
    ChladniStudy,
    FaradayStudy,
    ImageRequest,
    LissajousStudy,
    OscilloscopeStudy,
    ScpnStudy,
)

FiniteValue = Annotated[float, Field(allow_inf_nan=False)]
Implementation = Literal["rust", "python-reference", "python-numpy"]


class GridValues(BaseModel):
    """Narrow a generator result to its finite signed grid and actual provenance."""

    data: list[list[FiniteValue]]
    model_version: Literal["fluctara.cymatics.v2"]
    implementation: Implementation


class CurveValues(BaseModel):
    """Narrow an inclusive-turn generator result to finite coordinate vectors."""

    x: list[FiniteValue]
    y: list[FiniteValue]
    model_version: Literal["fluctara.cymatics.v2"]
    implementation: Implementation


class TraceValues(BaseModel):
    """Narrow an exactly sampled generated trace to its finite samples."""

    data: list[FiniteValue]
    model_version: Literal["fluctara.cymatics.v2"]
    implementation: Implementation


class SpectrumValues(BaseModel):
    """Narrow a source-declared spectrum to finite frequency and relative-dB bins."""

    frequency_bins: list[FiniteValue]
    magnitude_db: list[FiniteValue]
    model_version: Literal["fluctara.cymatics.v2"]
    implementation: Implementation


@dataclass(frozen=True)
class RenderedImage:
    """Actual PNG bytes and the implementation admitted by the numerical owner.

    Attributes
    ----------
    png : bytes
        Lossless opaque RGB PNG with exact requested dimensions and metadata.
    implementation : Implementation
        Actual native, reference or NumPy generator used for this result.
    """

    png: bytes
    implementation: Implementation


def _grid_pixels(
    grid: NDArray[np.float64], width: int, height: int, polar: bool
) -> NDArray[np.float64]:
    extent = min(width - 1, height - 1)
    yy, xx = np.meshgrid(
        (np.arange(height) - (height - 1) / 2) / extent + 0.5,
        (np.arange(width) - (width - 1) / 2) / extent + 0.5,
        indexing="ij",
    )
    outside = (xx < 0) | (xx > 1) | (yy < 0) | (yy > 1)
    if polar:
        dx, dy = 2 * xx - 1, 2 * yy - 1
        xx = np.hypot(dx, dy)
        outside = xx > 1
        yy = np.mod(np.arctan2(dy, dx), 2 * np.pi) / (2 * np.pi)
    row = np.clip(yy, 0, 1) * (grid.shape[0] - 1)
    column = np.clip(xx, 0, 1) * (grid.shape[1] - 1)
    r0, c0 = np.floor(row).astype(int), np.floor(column).astype(int)
    r1, c1 = np.minimum(r0 + 1, grid.shape[0] - 1), np.minimum(c0 + 1, grid.shape[1] - 1)
    wr, wc = row - r0, column - c0
    field: NDArray[np.float64] = (1 - wr) * ((1 - wc) * grid[r0, c0] + wc * grid[r0, c1]) + wr * (
        (1 - wc) * grid[r1, c0] + wc * grid[r1, c1]
    )
    field = np.clip((field + 1) / 2, 0, 1)
    field[outside] = 0
    return field


def _curve_pixels(xs: list[float], ys: list[float], width: int, height: int) -> NDArray[np.float64]:
    pixels = np.zeros((height, width), dtype=np.float64)
    radius = min(width - 1, height - 1) / 2
    x = np.rint((width - 1) / 2 + np.clip(np.asarray(xs), -1, 1) * radius).astype(int)
    y = np.rint((height - 1) / 2 - np.clip(np.asarray(ys), -1, 1) * radius).astype(int)
    for i in range(1, len(x)):
        count = int(max(abs(x[i] - x[i - 1]), abs(y[i] - y[i - 1]))) + 1
        columns = np.rint(np.linspace(x[i - 1], x[i], count)).astype(int)
        rows = np.rint(np.linspace(y[i - 1], y[i], count)).astype(int)
        pixels[rows, columns] = 1
    return pixels


def _trace_pixels(
    values: list[float], width: int, height: int, spectrum: bool
) -> NDArray[np.float64]:
    pixels = np.zeros((height, width), dtype=np.float64)
    data = np.asarray(values, dtype=np.float64)
    if spectrum:
        scaled = np.clip((data + 240) / 240, 0, 1)
    else:
        peak = max(1.0, float(np.max(np.abs(data))))
        scaled = np.clip((data / peak + 1) / 2, 0, 1)
    columns = np.rint(np.linspace(0, width - 1, len(data))).astype(int)
    lower, upper = np.full(width, np.inf), np.full(width, -np.inf)
    np.minimum.at(lower, columns, scaled)
    np.maximum.at(upper, columns, scaled)
    populated = np.flatnonzero(np.isfinite(upper))
    last: tuple[int, int] | None = None
    for column in populated:
        top = int(round((1 - upper[column]) * (height - 1)))
        bottom = height - 1 if spectrum else int(round((1 - lower[column]) * (height - 1)))
        pixels[top : bottom + 1, column] = 1
        if last is not None and not spectrum:
            x0, y0 = last
            count = max(int(column) - x0, abs(top - y0)) + 1
            xx = np.rint(np.linspace(x0, column, count)).astype(int)
            yy = np.rint(np.linspace(y0, top, count)).astype(int)
            pixels[yy, xx] = 1
        last = (int(column), top)
    return pixels


def _chunk(kind: bytes, payload: bytes) -> bytes:
    return (
        struct.pack("!I", len(payload))
        + kind
        + payload
        + struct.pack("!I", zlib.crc32(kind + payload))
    )


def render_study(request: ImageRequest) -> RenderedImage:
    """Generate one real study and encode its opaque still image with replay controls.

    Parameters
    ----------
    request : ImageRequest
        Admitted model controls, palette and independently bounded dimensions.

    Returns
    -------
    RenderedImage
        Actual RGB PNG, exact input metadata and admitted implementation. Grid
        axes follow the numerical owner; Faraday is projected into a unit disc.
        Geometric studies retain equal axis scale and centre in a rectangle.
        Trace vertical scale fits at least [-1, 1]; spectra use [-240, 0] dB.

    Notes
    -----
    ``pydantic.ValidationError`` — If the numerical owner returns
    malformed/nonfinite model data.
    """
    from fluctara.cymatics.generator import CymaticsGenerator

    study = request.study
    width, height = request.width, request.height
    resolution = (
        study.resolution if isinstance(study, ChladniStudy | FaradayStudy | ScpnStudy) else 128
    )
    generator = CymaticsGenerator(resolution)
    if isinstance(study, ChladniStudy | FaradayStudy | ScpnStudy):
        if isinstance(study, ChladniStudy):
            result = generator.chladni(study.m, study.n, study.frequency)
        elif isinstance(study, FaradayStudy):
            result = generator.faraday(study.frequency, study.amplitude, study.viscosity)
        else:
            result = generator.scpn_mapped_pattern(study.layer, study.phase)
        grid = GridValues.model_validate(result)
        pixels = _grid_pixels(
            np.asarray(grid.data, dtype=np.float64), width, height, isinstance(study, FaradayStudy)
        )
        implementation = grid.implementation
    elif isinstance(study, LissajousStudy):
        curve = CurveValues.model_validate(
            generator.lissajous(study.freq_x, study.freq_y, study.phase, study.n_points)
        )
        pixels = _curve_pixels(curve.x, curve.y, width, height)
        implementation = curve.implementation
    elif isinstance(study, OscilloscopeStudy):
        trace = TraceValues.model_validate(
            generator.oscilloscope(
                study.frequencies, study.amplitudes, study.duration_ms, study.sample_rate
            )
        )
        pixels = _trace_pixels(trace.data, width, height, False)
        implementation = trace.implementation
    else:
        spectrum = SpectrumValues.model_validate(
            generator.spectrum(study.signal, study.frequencies, study.sample_rate)
        )
        pixels = _trace_pixels(spectrum.magnitude_db, width, height, True)
        implementation = spectrum.implementation
    stops = np.asarray(PALETTES[request.colour_scheme], dtype=np.float64)
    positions = np.linspace(0, 1, len(stops))
    rgb = np.stack(
        [np.interp(pixels, positions, stops[:, channel]) for channel in range(3)], axis=-1
    )
    scanlines = np.concatenate(
        (
            np.zeros((height, 1), dtype=np.uint8),
            np.rint(rgb).astype(np.uint8).reshape(height, width * 3),
        ),
        axis=1,
    )
    metadata = json.dumps(
        {
            "request": request.model_dump(mode="json"),
            "model_version": MODEL_VERSION,
            "implementation": implementation,
            "basis": "mathematical_study",
            "qualified_visual_output": False,
        },
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("ascii")
    png = b"\x89PNG\r\n\x1a\n" + _chunk(
        b"IHDR", struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0)
    )
    png += _chunk(b"tEXt", b"Fluctara study\x00" + metadata)
    png += _chunk(b"IDAT", zlib.compress(scanlines.tobytes())) + _chunk(b"IEND", b"")
    return RenderedImage(png, implementation)
