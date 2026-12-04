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
    # The NumPy floor reproduces the Rust kernel's normalised modulation across all attractors.
    import fluctara.audio.synthesizer as engine_module

    for attractor in _ALL_ATTRACTORS:
        params = ChaosParams(attractor, 0.01, None)
        rust = AudioSynthesizer(8000).generate_chaos(params, 0.5)
        monkeypatch.setattr(engine_module, "_HAS_RUST", False)
        floor = AudioSynthesizer(8000).generate_chaos(params, 0.5)
        monkeypatch.setattr(engine_module, "_HAS_RUST", True)
        assert np.max(np.abs(rust - floor)) < 1e-4, attractor


def test_chaos_defaults_and_ceilings_parity(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rust and NumPy chaos defaults and stability ceilings stay identical."""
    import fluctara.audio.synthesizer as engine_module
    from fluctara.audio import chaos as chaos_floor

    for attractor in _ALL_ATTRACTORS:
        if _HAS_RUST:
            assert (
                chaos_floor.default_initial_state(attractor)
                == chaos_floor.DEFAULT_INITIAL_STATES[attractor]
            )
            assert chaos_floor.max_stable_dt(attractor) == chaos_floor.MAX_STABLE_DT[attractor]
        monkeypatch.setattr(engine_module, "_HAS_RUST", False)
        assert (
            chaos_floor.default_initial_state(attractor)
            == chaos_floor.DEFAULT_INITIAL_STATES[attractor]
        )
        assert chaos_floor.max_stable_dt(attractor) == chaos_floor.MAX_STABLE_DT[attractor]
        monkeypatch.setattr(engine_module, "_HAS_RUST", _HAS_RUST)


def test_all_default_attractors_bounded_and_non_degenerate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every attractor default starts inside its chaotic basin without decaying or blowing up."""
    import fluctara.audio.synthesizer as engine_module
    from fluctara.audio import chaos as chaos_floor

    for attractor in _ALL_ATTRACTORS:
        monkeypatch.setattr(engine_module, "_HAS_RUST", False)
        raw_py = chaos_floor.ChaosTrajectory(attractor, 0.01, None).take(4000)
        assert np.isfinite(raw_py).all(), attractor
        assert float(np.max(np.abs(raw_py))) < 100.0, attractor
        assert float(np.var(raw_py[2000:])) > 0.01, attractor
        if _HAS_RUST:
            monkeypatch.setattr(engine_module, "_HAS_RUST", True)
            rust_cls = engine_module.engine_class("RustChaosEngine")
            assert rust_cls is not None
            rust_engine = rust_cls(attractor, 0.01)
            raw_rs = np.asarray(rust_engine.raw_modulation(4000), dtype=np.float64)
            assert not rust_engine.has_diverged()
            assert np.max(np.abs(raw_rs - raw_py)) < 1e-6, attractor


def test_chaos_stability_ceiling_and_non_finite_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Over-ceiling dt fails closed with ChaosDivergence and modulation never emits NaN."""
    import fluctara.audio.synthesizer as engine_module
    from fluctara.audio import chaos as chaos_floor

    for attractor in _ALL_ATTRACTORS:
        limit = chaos_floor.MAX_STABLE_DT[attractor]
        monkeypatch.setattr(engine_module, "_HAS_RUST", False)
        with pytest.raises(
            chaos_floor.ChaosDivergence,
            match=rf"the {attractor} attractor diverges at dt=",
        ):
            chaos_floor.ChaosTrajectory(attractor, limit * 1.1, None)
        for bad_dt in (0.0, -0.01, float("nan"), float("inf")):
            with pytest.raises(chaos_floor.ChaosDivergence):
                chaos_floor.ChaosTrajectory(attractor, bad_dt, None)

        if _HAS_RUST:
            monkeypatch.setattr(engine_module, "_HAS_RUST", True)
            rust_cls = engine_module.engine_class("RustChaosEngine")
            assert rust_cls is not None
            with pytest.raises(ValueError, match=rf"the {attractor} attractor diverges at dt="):
                rust_cls(attractor, limit * 1.1)

    # Zero-length and runtime-diverging extreme initial states fail closed cleanly.
    monkeypatch.setattr(engine_module, "_HAS_RUST", False)
    assert len(chaos_floor.chaos_modulation("lorenz", 0.01, None, 0)) == 0
    with pytest.raises(chaos_floor.ChaosDivergence):
        chaos_floor.ChaosTrajectory("lorenz", 0.01, (float("nan"), 0.0, 0.0))
    with pytest.raises(chaos_floor.ChaosDivergence):
        chaos_floor.ChaosTrajectory("chen", 0.01, (1e5, 1e5, 1e5)).take(128)
    guarded_py = chaos_floor.chaos_modulation("chen", 0.01, (1e5, 1e5, 1e5), 128)
    assert len(guarded_py) == 128
    assert np.isfinite(guarded_py).all()
    assert float(np.max(np.abs(guarded_py))) == 0.0

    if _HAS_RUST:
        monkeypatch.setattr(engine_module, "_HAS_RUST", True)
        guarded_rs = AudioSynthesizer(8000).generate_chaos(
            ChaosParams("chen", 0.01, (1e5, 1e5, 1e5)), 128 / 8000
        )
        assert len(guarded_rs) == 128
        assert np.isfinite(guarded_rs).all()
        assert float(np.max(np.abs(guarded_rs))) == 0.0
