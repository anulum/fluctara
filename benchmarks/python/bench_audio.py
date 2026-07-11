# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Audio generation benchmarks via pytest-benchmark.

Run: pytest benchmarks/python/bench_audio.py --benchmark-only
"""

from __future__ import annotations

import pytest

try:
    from fluctara.audio.synthesizer import (
        AudioSynthesizer,
        BinauralParams,
        IsochronicParams,
        NoiseParams,
        stereo_to_wav_bytes,
    )

    HAS_RUST = True
except (ImportError, RuntimeError):
    HAS_RUST = False

pytestmark = pytest.mark.skipif(not HAS_RUST, reason="Rust engine not built")


@pytest.fixture(scope="module")
def engine():
    return AudioSynthesizer()


def test_bench_binaural_1s(benchmark, engine):
    benchmark(engine.binaural, BinauralParams(), 1.0)


def test_bench_binaural_10s(benchmark, engine):
    benchmark(engine.binaural, BinauralParams(), 10.0)


def test_bench_isochronic_1s(benchmark, engine):
    benchmark(engine.isochronic, IsochronicParams(), 1.0)


def test_bench_noise_pink_1s(benchmark, engine):
    benchmark(engine.noise, NoiseParams(color="pink"), 1.0)


def test_bench_noise_brown_1s(benchmark, engine):
    benchmark(engine.noise, NoiseParams(color="brown"), 1.0)


def test_bench_wav_encoding(benchmark, engine):
    left, right = engine.binaural(BinauralParams(), 1.0)
    benchmark(stereo_to_wav_bytes, left, right)
