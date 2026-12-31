# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Native sample reader: byte order and strides give the same values
"""Byte-swapped and reversed float arrays reach the engine with their true values.

The engine copies a float64 or float32 buffer in its host's byte order straight through a
memory view. A buffer in the other byte order must not be copied that way: its bytes would
arrive unswapped. These tests compare each array form with the plain list of the same values,
for a float64 binding and a float32 binding.
"""

from __future__ import annotations

import hashlib
import math
from array import array
from pathlib import Path

import fluctara_engine
import numpy as np
import pytest

from tests.fixtures.generative_onnx_models import host_lacks_onnx_instructions

SAMPLES = 4_096


def _series() -> list[float]:
    """Return a deterministic tone whose float32 rounding is exact in float64."""
    return [
        float(np.float32(math.sin(2 * math.pi * 0.01 * index) + 0.25 * math.sin(index / 7)))
        for index in range(SAMPLES)
    ]


@pytest.mark.parametrize("dtype", ["<f8", ">f8", "<f4", ">f4"])
def test_cross_correlation_reads_each_byte_order_as_the_list(dtype: str) -> None:
    """A float64 binding gives the list's result for either byte order of either width."""
    values = _series()
    expected = fluctara_engine.py_cross_correlate(values, values, 8)
    array = np.asarray(values, dtype=dtype)
    assert fluctara_engine.py_cross_correlate(array, array, 8) == expected


@pytest.mark.parametrize("dtype", ["<f8", ">f8", "<f4", ">f4"])
def test_a_reversed_view_reads_as_the_reversed_list(dtype: str) -> None:
    """A negative-stride view gives the result of its values in view order."""
    values = _series()
    expected = fluctara_engine.py_cross_correlate(values[::-1], values[::-1], 8)
    view = np.asarray(values, dtype=dtype)[::-1]
    assert fluctara_engine.py_cross_correlate(view, view, 8) == expected


@pytest.mark.parametrize("dtype", ["<f4", ">f4", "<f8", ">f8"])
def test_a_float32_binding_reads_each_byte_order_as_the_list(dtype: str) -> None:
    """A float32 binding returns the list's samples for either byte order of either width."""
    values = _series()
    expected = fluctara_engine.RustSymmetricDcBlocker(48_000, 10.0).process_stereo(values, values)
    channel = np.asarray(values, dtype=dtype)
    actual = fluctara_engine.RustSymmetricDcBlocker(48_000, 10.0).process_stereo(channel, channel)
    assert actual == expected


def test_long_audio_bindings_return_native_double_buffers() -> None:
    """Expose the shared mono and stereo returns through the buffer protocol."""
    samples = np.asarray(_series(), dtype=np.float32)
    grain = fluctara_engine.py_render_grains(samples, [(0, SAMPLES)], (256, 2), 7, 0, SAMPLES)
    spatial = fluctara_engine.RustSpatialProcessor(48_000).spatialize(samples, 30, 10, 1.5, 440)
    am = fluctara_engine.RustSpatialAmProcessor().process_stereo(samples, samples)
    bass = fluctara_engine.RustVirtualBassProcessor().process_stereo(samples, samples)
    dc = fluctara_engine.RustSymmetricDcBlocker().process_stereo(samples, samples)
    peak = fluctara_engine.py_limit_stereo_true_peak(samples, samples)
    for channel in (grain, *spatial, *am, *bass, *dc, *peak):
        assert isinstance(channel, array)
        assert channel.typecode == "d"
        assert memoryview(channel).contiguous
        view = np.asarray(channel)
        assert view.dtype == np.float64
        assert view.shape == (SAMPLES,)


def test_native_audio_channels_own_independent_storage() -> None:
    """Retain float bits and allow one returned channel to change independently."""
    samples = np.asarray([-0.0, 0.0, 0.25, -0.125], dtype=np.float32)
    left, right = fluctara_engine.RustVirtualBassProcessor().process_stereo(samples, samples)
    expected = samples.astype(np.float64).tobytes()
    assert left.tobytes() == right.tobytes() == expected
    left[0] = 1.0
    assert right.tobytes() == expected


GENERATIVE_MODEL = Path(__file__).resolve().parents[1] / "fixtures/generative/tile_tanh.onnx"
"""The valid contract graph: 16 latent values in, 800 bounded samples out."""


def _generator_channels() -> list[array[float]]:
    """Render one short block from each output-only generator."""
    noise = fluctara_engine.RustNoiseGenerator(7, 48_000).generate("pink", 0.5, SAMPLES)
    left, right = fluctara_engine.RustBinauralGenerator(48_000).generate(
        200.0, 10.0, 0.5, 0.0, SAMPLES
    )
    tone = fluctara_engine.RustIsochronicGenerator(48_000).generate(
        200.0, 10.0, 0.5, 0.5, 64, SAMPLES
    )
    return [noise, left, right, tone]


def test_output_generators_return_native_double_buffers() -> None:
    """Noise, binaural and isochronic blocks come back as owned double-precision arrays."""
    for channel in _generator_channels():
        assert isinstance(channel, array)
        assert channel.typecode == "d"
        assert memoryview(channel).contiguous
        view = np.asarray(channel)
        assert view.dtype == np.float64
        assert view.shape == (SAMPLES,)


def test_output_generator_samples_are_exact_single_precision_values() -> None:
    """Each returned double is the engine's float32 sample, so narrowing it loses nothing."""
    for channel in _generator_channels():
        wide = np.asarray(channel)
        assert np.array_equal(wide, wide.astype(np.float32).astype(np.float64))
        assert list(channel) == wide.tolist()


def test_binaural_channels_own_independent_storage() -> None:
    """Writing into one returned ear leaves the other as rendered."""
    left, right = fluctara_engine.RustBinauralGenerator(48_000).generate(
        200.0, 0.0, 0.5, 0.0, SAMPLES
    )
    expected = right.tobytes()
    assert left.tobytes() == expected
    left[0] = 1.0
    assert right.tobytes() == expected


def test_the_generative_engine_returns_a_native_double_buffer() -> None:
    """The model output crosses the boundary as the same owned array type."""
    digest = hashlib.sha256(GENERATIVE_MODEL.read_bytes()).hexdigest()
    engine = fluctara_engine.RustGenerativeEngine(
        str(GENERATIVE_MODEL), 16, 48_000, expected_sha256=digest
    )
    if host_lacks_onnx_instructions():
        with pytest.raises(RuntimeError, match="Generative model is unavailable"):
            engine.generate(engine.create_latent(200.0, 10.0, 0.0))
        return
    rendered = engine.generate(engine.create_latent(200.0, 10.0, 0.0))
    assert isinstance(rendered, array)
    assert rendered.typecode == "d"
    wide = np.asarray(rendered)
    assert wide.shape == (800,)
    assert np.array_equal(wide, wide.astype(np.float32).astype(np.float64))


def test_generative_engine_refuses_unverified_digest_at_native_boundary() -> None:
    """Omitting or changing expected_sha256 refuses loading the valid ONNX fixture."""
    engine = fluctara_engine.RustGenerativeEngine(str(GENERATIVE_MODEL), 16, 48_000)
    with pytest.raises(RuntimeError, match="Generative model is unavailable"):
        engine.generate(engine.create_latent(200.0, 10.0, 0.0))
