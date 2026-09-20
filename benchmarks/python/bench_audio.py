# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audio generation benchmarks
"""Audio generation benchmarks via pytest-benchmark.

Run: pytest benchmarks/python/bench_audio.py --benchmark-only
"""

from __future__ import annotations

from typing import Any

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
def engine() -> AudioSynthesizer:
    return AudioSynthesizer()


def test_bench_binaural_1s(benchmark: Any, engine: AudioSynthesizer) -> None:
    benchmark(engine.binaural, BinauralParams(), 1.0)


def test_bench_binaural_10s(benchmark: Any, engine: AudioSynthesizer) -> None:
    benchmark(engine.binaural, BinauralParams(), 10.0)


def test_bench_isochronic_1s(benchmark: Any, engine: AudioSynthesizer) -> None:
    benchmark(engine.isochronic, IsochronicParams(), 1.0)


def test_bench_noise_pink_1s(benchmark: Any, engine: AudioSynthesizer) -> None:
    benchmark(engine.noise, NoiseParams(color="pink"), 1.0)


def test_bench_noise_brown_1s(benchmark: Any, engine: AudioSynthesizer) -> None:
    benchmark(engine.noise, NoiseParams(color="brown"), 1.0)


def test_bench_wav_encoding(benchmark: Any, engine: AudioSynthesizer) -> None:
    left, right = engine.binaural(BinauralParams(), 1.0)
    benchmark(stereo_to_wav_bytes, left, right)
