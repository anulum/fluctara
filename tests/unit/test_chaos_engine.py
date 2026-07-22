# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Chaos Engine

import numpy as np
import pytest

from fluctara.audio.synthesizer import (
    _HAS_RUST,
    AudioSynthesizer,
    BinauralParams,
    ChaosParams,
    IsochronicParams,
)


def test_chaos_params_default() -> None:
    params = ChaosParams()
    assert params.attractor_type == "lorenz"
    assert params.dt == 0.01


@pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not available")
def test_audio_engine_generate_chaos() -> None:
    engine = AudioSynthesizer(44100)
    params = ChaosParams(attractor_type="lorenz", dt=0.01)
    duration = 0.1
    signal = engine.generate_chaos(params, duration)

    assert isinstance(signal, np.ndarray)
    assert len(signal) == int(44100 * duration)
    # Signal should be normalized to roughly [-1, 1]
    assert np.max(np.abs(signal)) <= 1.05


@pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not available")
def test_audio_engine_generate_chaos_all_types() -> None:
    engine = AudioSynthesizer(44100)
    duration = 0.01
    types = ["lorenz", "rossler", "chen", "sprott", "chua", "halvorsen", "thomas", "aizawa"]

    for t in types:
        params = ChaosParams(attractor_type=t)
        signal = engine.generate_chaos(params, duration)
        assert len(signal) == int(44100 * duration)


@pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not available")
def test_audio_engine_binaural_chaos() -> None:
    engine = AudioSynthesizer(44100)
    p = BinauralParams(400, 10, 0.8)
    c = ChaosParams("lorenz")
    left, right = engine.binaural_chaos(p, c, 0.5, 0.1)
    assert len(left) == 4410
    assert len(right) == 4410


@pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not available")
def test_audio_engine_isochronic_chaos() -> None:
    engine = AudioSynthesizer(44100)
    p = IsochronicParams(340, 40, 0.6)
    c = ChaosParams("rossler")
    mono = engine.isochronic_chaos(p, c, 0.5, 0.1)
    assert len(mono) == 4410


_ALL_ATTRACTORS = ["lorenz", "rossler", "chen", "sprott", "chua", "halvorsen", "thomas", "aizawa"]


def test_chaos_floor_runs_without_rust(monkeypatch: pytest.MonkeyPatch) -> None:
    # The chaos modulators have a NumPy floor; they no longer require Rust.
    import fluctara.audio.synthesizer as engine_module

    monkeypatch.setattr(engine_module, "_HAS_RUST", False)
    engine = AudioSynthesizer(8000)
    mod = engine.generate_chaos(ChaosParams("lorenz", 0.01, (1.0, 1.0, 1.0)), 0.5)
    assert len(mod) == 4000
    assert np.max(np.abs(mod)) == pytest.approx(1.0, abs=1e-3)  # min-max normalised
    left, right = engine.binaural_chaos(
        BinauralParams(200, 8, 0.8), ChaosParams("rossler"), 0.5, 0.5
    )
    assert len(left) == 4000 and np.any(left)
    mono = engine.isochronic_chaos(IsochronicParams(300, 10, 0.6), ChaosParams("aizawa"), 0.5, 0.5)
    assert len(mono) == 4000 and np.any(mono)


def test_chaos_floor_all_attractors_finite(monkeypatch: pytest.MonkeyPatch) -> None:
    import fluctara.audio.synthesizer as engine_module

    monkeypatch.setattr(engine_module, "_HAS_RUST", False)
    engine = AudioSynthesizer(8000)
    for attractor in _ALL_ATTRACTORS:
        signal = engine.generate_chaos(ChaosParams(attractor, 0.01, (0.1, 0.1, 0.1)), 0.1)
        assert len(signal) == 800
        assert np.all(np.isfinite(signal)), attractor


def test_chaos_floor_unknown_attractor_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    import fluctara.audio.synthesizer as engine_module

    monkeypatch.setattr(engine_module, "_HAS_RUST", False)
    with pytest.raises(ValueError, match="unknown attractor"):
        AudioSynthesizer(8000).generate_chaos(ChaosParams("not_an_attractor"), 0.1)


@pytest.mark.skipif(not _HAS_RUST, reason="parity needs both Rust and NumPy paths")
def test_chaos_floor_matches_rust(monkeypatch: pytest.MonkeyPatch) -> None:
    # The NumPy floor reproduces the Rust kernel's normalised modulation.
    import fluctara.audio.synthesizer as engine_module

    params = ChaosParams("lorenz", 0.01, (1.0, 1.0, 1.0))
    rust = AudioSynthesizer(8000).generate_chaos(params, 0.5)
    monkeypatch.setattr(engine_module, "_HAS_RUST", False)
    floor = AudioSynthesizer(8000).generate_chaos(params, 0.5)
    assert np.max(np.abs(rust - floor)) < 1e-4
