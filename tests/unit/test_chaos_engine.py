# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Chaos Engine

import numpy as np
import pytest

from fluctara.audio.engine import (
    _HAS_RUST,
    AudioEngine,
    BinauralParams,
    ChaosParams,
    IsochronicParams,
)


def test_chaos_params_default():
    params = ChaosParams()
    assert params.attractor_type == "lorenz"
    assert params.dt == 0.01


@pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not available")
def test_audio_engine_generate_chaos():
    engine = AudioEngine(44100)
    params = ChaosParams(attractor_type="lorenz", dt=0.01)
    duration = 0.1
    signal = engine.generate_chaos(params, duration)

    assert isinstance(signal, np.ndarray)
    assert len(signal) == int(44100 * duration)
    # Signal should be normalized to roughly [-1, 1]
    assert np.max(np.abs(signal)) <= 1.05


@pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not available")
def test_audio_engine_generate_chaos_all_types():
    engine = AudioEngine(44100)
    duration = 0.01
    types = ["lorenz", "rossler", "chen", "sprott", "chua", "halvorsen", "thomas", "aizawa"]

    for t in types:
        params = ChaosParams(attractor_type=t)
        signal = engine.generate_chaos(params, duration)
        assert len(signal) == int(44100 * duration)


@pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not available")
def test_audio_engine_binaural_chaos():
    engine = AudioEngine(44100)
    p = BinauralParams(400, 10, 0.8)
    c = ChaosParams("lorenz")
    left, right = engine.binaural_chaos(p, c, 0.5, 0.1)
    assert len(left) == 4410
    assert len(right) == 4410


@pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not available")
def test_audio_engine_isochronic_chaos():
    engine = AudioEngine(44100)
    p = IsochronicParams(340, 40, 0.6)
    c = ChaosParams("rossler")
    mono = engine.isochronic_chaos(p, c, 0.5, 0.1)
    assert len(mono) == 4410
