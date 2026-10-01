# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cymatic raster and lossless PNG fidelity
"""Decode actual generated PNGs independently and assert model-to-pixel behaviour."""

from __future__ import annotations

import json
import math
import struct
import zlib

import numpy as np
import pytest
from numpy.typing import NDArray

from fluctara.cymatics.catalogue import PALETTES
from fluctara.cymatics.images import render_study
from fluctara.cymatics.studies import ColourScheme, ImageRequest


def decode_png(png: bytes) -> tuple[NDArray[np.uint8], dict[str, object]]:
    """Independently check PNG chunks, CRCs, dimensions, filter and frozen metadata."""
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    offset = 8
    stream = bytearray()
    metadata: dict[str, object] = {}
    width = height = 0
    while offset < len(png):
        length = struct.unpack("!I", png[offset : offset + 4])[0]
        kind = png[offset + 4 : offset + 8]
        data = png[offset + 8 : offset + 8 + length]
        crc = struct.unpack("!I", png[offset + 8 + length : offset + 12 + length])[0]
        assert zlib.crc32(kind + data) == crc
        if kind == b"IHDR":
            width, height, depth, colour, compression, filtering, interlace = struct.unpack(
                "!IIBBBBB", data
            )
            assert (depth, colour, compression, filtering, interlace) == (8, 2, 0, 0, 0)
        elif kind == b"IDAT":
            stream.extend(data)
        elif kind == b"tEXt":
            key, value = data.split(b"\x00", 1)
            assert key == b"Fluctara study"
            metadata = json.loads(value)
        else:
            assert kind == b"IEND" and not data
        offset += length + 12
    assert offset == len(png)
    rows = np.frombuffer(zlib.decompress(stream), dtype=np.uint8).reshape(height, width * 3 + 1)
    assert np.all(rows[:, 0] == 0)
    return rows[:, 1:].reshape(height, width, 3), metadata


def image(
    study: dict[str, object],
    width: int = 9,
    height: int = 9,
    colour: ColourScheme = ColourScheme.CLASSIC,
) -> tuple[NDArray[np.uint8], dict[str, object]]:
    """Exercise public admission and rendering using exact current controls."""
    request = ImageRequest.model_validate(
        {
            "schema_version": "fluctara.cymatics-image.v1",
            "study": study,
            "width": width,
            "height": height,
            "colour_scheme": colour,
        }
    )
    result = render_study(request)
    pixels, metadata = decode_png(result.png)
    assert metadata["model_version"] == "fluctara.cymatics.v2"
    assert metadata["implementation"] == result.implementation
    assert metadata["request"] == request.model_dump(mode="json")
    assert metadata["qualified_visual_output"] is False
    assert pixels.shape == (height, width, 3)
    return pixels, metadata


@pytest.mark.parametrize("colour", list(ColourScheme))
def test_signed_chladni_pixels_use_the_declared_palette(colour: ColourScheme) -> None:
    """Opposite signed modal corners use the first/last exact catalogue stops."""
    pixels, _ = image({"kind": "chladni", "m": 2, "n": 3, "resolution": 9}, colour=colour)
    assert tuple(pixels[0, -1]) == PALETTES[colour][-1]
    assert tuple(pixels[-1, 0]) == PALETTES[colour][0]


def test_chladni_frequency_is_only_annotation_and_equal_modes_are_zero() -> None:
    """Frequency changes cannot fabricate a mode change or turn a zero field into texture."""
    first, _ = image({"kind": "chladni", "m": 2, "n": 3, "frequency": 7.83})
    second, _ = image({"kind": "chladni", "m": 2, "n": 3, "frequency": 528.0})
    assert np.array_equal(first, second)
    equal, _ = image({"kind": "chladni", "m": 3, "n": 3})
    assert np.all(equal == 128)


@pytest.mark.parametrize(("amplitude", "grey"), [(0.0, 128), (0.25, 159), (1.0, 255)])
def test_faraday_is_projected_into_a_disc_with_real_amplitude(amplitude: float, grey: int) -> None:
    """A frequency-zero field has exact radial multiplier and no painted square corners."""
    pixels, _ = image(
        {
            "kind": "faraday",
            "frequency": 0.0,
            "amplitude": amplitude,
            "viscosity": 0.0,
            "resolution": 9,
        }
    )
    assert np.all(pixels[4, 4] == grey)
    assert np.all(pixels[4, -1] == grey)
    assert np.all(pixels[4, 0] == round((1 - amplitude) * 255 / 2))
    assert np.all(pixels[0, 0] == 0)


def test_faraday_damping_changes_the_actual_radial_field() -> None:
    """The renderer follows nonzero dimensionless damping without renormalising it away."""
    undamped, _ = image(
        {"kind": "faraday", "frequency": 0.0, "amplitude": 1.0, "viscosity": 0.0, "resolution": 9}
    )
    damped, _ = image(
        {"kind": "faraday", "frequency": 0.0, "amplitude": 1.0, "viscosity": 1.0, "resolution": 9}
    )
    assert np.all(damped[4, -1] < undamped[4, -1])


def test_lissajous_phase_is_on_x_and_segments_connect_exact_extrema() -> None:
    """Five inclusive-turn points make a closed diamond with the expected x phase."""
    pixels, _ = image(
        {"kind": "lissajous", "freq_x": 1.0, "freq_y": 1.0, "phase": math.pi / 2, "n_points": 5}
    )
    for y, x in [(4, 8), (0, 4), (4, 0), (8, 4), (2, 6)]:
        assert np.all(pixels[y, x] == 255)
    assert np.all(pixels[4, 4] == 0)


@pytest.mark.parametrize("points", [2, 4096])
def test_curve_point_bounds_still_produce_real_images(points: int) -> None:
    """Both admitted point-count endpoints remain finite, bounded and decodable."""
    pixels, _ = image({"kind": "lissajous", "n_points": points}, width=8, height=13)
    assert np.any(pixels == 255)


def test_oscilloscope_preserves_exact_sample_extrema_and_silence() -> None:
    """At eight samples per second, the one-hertz example reaches the expected rows."""
    pixels, _ = image(
        {"kind": "oscilloscope", "frequencies": [1.0], "sample_rate": 8, "duration_ms": 1000.0},
        width=8,
    )
    for y, x in [(4, 0), (0, 2), (8, 6)]:
        assert np.all(pixels[y, x] == 255)
    silent, _ = image(
        {
            "kind": "oscilloscope",
            "frequencies": [1.0],
            "amplitudes": [0.0],
            "sample_rate": 8,
            "duration_ms": 1000.0,
        },
        width=33,
    )
    assert np.all(silent[4] == 255)
    assert np.count_nonzero(silent) == 33 * 3


def test_dense_trace_preserves_per_column_extrema() -> None:
    """Dense samples remain an envelope instead of hiding peaks behind point decimation."""
    pixels, _ = image(
        {"kind": "oscilloscope", "frequencies": [25.0], "sample_rate": 1000, "duration_ms": 1000.0},
        width=8,
    )
    assert np.all(pixels[0] == 255) and np.all(pixels[-1] == 255)


def test_spectrum_preserves_silence_and_tone_peak_column() -> None:
    """Zero PCM paints only the floor; the exact one-hertz FFT paints its own column."""
    silence, _ = image({"kind": "spectrum", "signal": [0.0] * 8, "sample_rate": 8}, width=9)
    assert np.all(silence[-1, ::2] == 255)
    assert np.count_nonzero(silence[:-1]) == 0
    tone, _ = image({"kind": "spectrum", "frequencies": [1.0], "sample_rate": 8}, width=9)
    assert np.all(tone[:, 2] == 255)
    assert np.all(tone[0, 0] == 0)


def test_scpn_mapping_retains_unapplied_phase() -> None:
    """SCPN output matches its actual modes, irrespective of the phase annotation."""
    scpn, _ = image({"kind": "scpn", "layer": 1, "phase": 1.0, "resolution": 9})
    changed, _ = image({"kind": "scpn", "layer": 1, "phase": 2.0, "resolution": 9})
    modal, _ = image({"kind": "chladni", "m": 2, "n": 3, "resolution": 9})
    assert np.array_equal(scpn, changed) and np.array_equal(scpn, modal)


def test_maximum_image_dimensions_and_grid_width() -> None:
    """The declared allocation endpoint produces the exact real opaque raster."""
    pixels, _ = image(
        {"kind": "chladni", "m": 20, "n": 19, "resolution": 256}, width=1024, height=1024
    )
    assert pixels.nbytes == 1024 * 1024 * 3


@pytest.mark.parametrize(("width", "height"), [(33, 17), (17, 33)])
def test_rectangular_geometric_images_preserve_equal_axis_scale(width: int, height: int) -> None:
    """Disc diameter, modal-square extent and curve diameter keep equal pixel scales."""
    disc, _ = image({"kind": "faraday", "frequency": 0.0, "amplitude": 0.0}, width, height)
    curve, _ = image(
        {"kind": "lissajous", "freq_x": 1.0, "freq_y": 1.0, "phase": math.pi / 2, "n_points": 5},
        width,
        height,
    )
    field, _ = image({"kind": "chladni", "m": 3, "n": 3}, width, height)
    for pixels in (disc, curve, field):
        yy, xx = np.nonzero(np.any(pixels > 0, axis=-1))
        assert int(xx.max() - xx.min()) == int(yy.max() - yy.min()) == min(width, height) - 1
        assert int(xx.max() + xx.min()) == width - 1
        assert int(yy.max() + yy.min()) == height - 1
