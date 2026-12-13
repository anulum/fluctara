# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sacred Geometry Visualizer Tests
"""Named public visualizer contracts across compiled and Python-only runtimes."""

from __future__ import annotations

import math

import numpy as np
import pytest

from fluctara.sacredgeometry.visualizer import (
    BEAT_CEILING_HZ,
    CARRIER_BAND_HZ,
    MODE_FREQUENCIES,
    GeometryPattern,
    ModeSignal,
    SacredGeometryMode,
    SacredGeometryVisualizer,
    mode_signal,
    octave_carrier_hz,
)


def _visualizer() -> SacredGeometryVisualizer:
    """Create an independent visual session."""
    return SacredGeometryVisualizer()


def test_default_state_is_inactive_thirteen_fold_meditation() -> None:
    """Default visualiser state starts inactive in thirteen-fold meditation mode."""
    state = _visualizer().state

    assert state.mode is SacredGeometryMode.MEDITATION
    assert state.pattern is GeometryPattern.THIRTEEN_FOLD
    assert state.is_active is False
    assert state.active_petals == list(range(13))


def test_configure_mode_updates_mode_frequency_only() -> None:
    """Configuring mode updates sync frequency, folded below 3 Hz, and keeps the pattern."""
    visualizer = _visualizer()
    original_pattern = visualizer.state.pattern

    state = visualizer.configure(mode="theurgic")

    assert state.mode is SacredGeometryMode.THEURGIC
    # 7.83 Hz folds by two octaves to 1.9575 Hz, under the BT.1702-3 3 Hz ceiling.
    assert state.sync_frequency == 7.83 / 4
    assert state.pattern is original_pattern


def test_configure_pattern_updates_pattern_only() -> None:
    """Configuring pattern updates geometry while keeping the active mode."""
    visualizer = _visualizer()
    original_mode = visualizer.state.mode

    state = visualizer.configure(pattern="flower_of_life")

    assert state.pattern is GeometryPattern.FLOWER_OF_LIFE
    assert state.mode is original_mode


def test_configure_without_changes_returns_current_state() -> None:
    """Calling configure without arguments returns the current state instance."""
    visualizer = _visualizer()

    assert visualizer.configure() is visualizer.state


def test_start_session_activates_monotonic_timer() -> None:
    """Starting a session marks the visualiser active with a positive timestamp."""
    state = _visualizer().start_session()

    assert state.is_active is True
    assert state.session_start > 0.0


def test_stop_without_start_reports_zero_duration() -> None:
    """Stopping before starting reports zero duration and zero peak coherence."""
    visualizer = _visualizer()

    summary = visualizer.stop_session()

    assert summary["duration_s"] == 0
    assert summary["peak_coherence"] == 0.0
    assert visualizer.state.is_active is False


def test_stop_started_session_resets_timer() -> None:
    """Stopping an active session deactivates state and clears session_start."""
    visualizer = _visualizer()
    visualizer.start_session()

    summary = visualizer.stop_session()

    assert summary["duration_s"] >= 0.0
    assert visualizer.state.is_active is False
    assert visualizer.state.session_start == 0.0


def test_safe_entrainment_sync_preserves_frequency() -> None:
    """Frequencies at or below 3 Hz pass unclamped with identical Rust/Python outputs."""
    visualizer = _visualizer()
    result = visualizer.sync_with_entrainment(2.5, 0.8)

    assert result["visual_frequency"] == 2.5
    assert result["clamped"] is False
    assert visualizer.state.sync_frequency == 2.5
    assert visualizer.state.coherence == 0.8

    assert result["field_strength"] == 0.3 + 0.7 * 0.8
    assert result["particle_density"] == 0.2 + 0.8 * 0.8
    assert result["rotation_speed"] == 0.5 + 2.5 / 30.0
    assert result["pulse_rate"] == 2.5


def test_entrainment_sync_clamps_photosensitive_frequency() -> None:
    """Frequencies above 3 Hz fold by power-of-two subharmonics into <= 3 Hz."""
    visualizer = _visualizer()
    result = visualizer.sync_with_entrainment(40.0, 0.25)

    assert result["visual_frequency"] == 2.5
    assert result["clamped"] is True
    assert visualizer.state.pulse_rate == 2.5
    assert 0.0 <= visualizer.state.particle_density <= 1.0

    r10 = visualizer.sync_with_entrainment(10.0, 0.5)
    assert r10["visual_frequency"] == 2.5
    assert r10["clamped"] is True

    assert result["field_strength"] == 0.3 + 0.7 * 0.25
    assert result["particle_density"] == 0.2 + 0.8 * 0.25
    assert result["rotation_speed"] == 0.5 + 2.5 / 30.0
    assert result["pulse_rate"] == 2.5


def test_activate_petals_rejects_out_of_range_indices() -> None:
    """Petal activation filters indices outside the valid [0, 12] range."""
    visualizer = _visualizer()

    active = visualizer.activate_petals([-1, 0, 6, 12, 13])

    assert active == [0, 6, 12]
    assert visualizer.state.active_petals == [0, 6, 12]


def test_default_geometry_is_complete_thirteen_fold() -> None:
    """Default thirteen-fold geometry emits thirteen unit-circle vertices."""
    geometry = _visualizer().calculate_geometry()

    assert geometry["pattern"] == "thirteen_fold"
    assert geometry["symmetry"] == 13
    assert len(geometry["points"]) == 13
    assert geometry["points"][0] == {"x": 1.0, "y": 0.0, "petal": 0}


def test_flower_of_life_geometry_has_centre_and_six_neighbors() -> None:
    """Flower-of-life geometry emits one central circle and six surrounding circles."""
    geometry = _visualizer().calculate_geometry("flower_of_life")

    assert geometry["pattern"] == "flower_of_life"
    assert geometry["symmetry"] == 6
    assert len(geometry["circles"]) == 7
    assert geometry["circles"][0] == {"cx": 0.0, "cy": 0.0, "r": 1.0}


def test_torus_geometry_has_expected_mesh_dimensions() -> None:
    """Torus geometry emits a 36x18 surface vertex grid."""
    geometry = _visualizer().calculate_geometry("torus")

    assert geometry["pattern"] == "torus"
    assert geometry["major_r"] == 2.0
    assert geometry["minor_r"] == 1.0
    assert len(geometry["points"]) == 36 * 18


def test_metatron_cube_geometry_has_two_hexagonal_rings() -> None:
    """Metatron cube geometry emits centre plus inner and outer hexagonal rings."""
    geometry = _visualizer().calculate_geometry("metatron_cube")

    assert geometry["pattern"] == "metatron_cube"
    assert geometry["symmetry"] == 6
    assert len(geometry["vertices"]) == 13
    assert geometry["vertices"][0] == {"x": 0.0, "y": 0.0}


def test_merkaba_geometry_has_opposed_triangles() -> None:
    """Merkaba geometry emits vertically mirrored upward and downward triangles."""
    geometry = _visualizer().calculate_geometry("merkaba")

    assert geometry["pattern"] == "merkaba"
    assert len(geometry["up_triangle"]) == 3
    assert len(geometry["down_triangle"]) == 3
    assert geometry["down_triangle"][0]["y"] == -geometry["up_triangle"][0]["y"]


def test_sri_yantra_geometry_alternates_triangle_direction() -> None:
    """Sri Yantra geometry alternates upward and downward interlocking triangles."""
    geometry = _visualizer().calculate_geometry("sri_yantra")

    assert geometry["pattern"] == "sri_yantra"
    assert geometry["symmetry"] == 9
    assert len(geometry["triangles"]) == 9
    assert [item["direction"] for item in geometry["triangles"][:2]] == ["up", "down"]


def test_binaural_mode_generates_finite_stereo_audio() -> None:
    """Meditation binaural mode renders finite non-zero float32 stereo buffers."""
    visualizer = _visualizer()
    visualizer.configure(mode="meditation")

    left, right = visualizer.generate_audio(0.001, sample_rate=8000)

    assert left.shape == right.shape == (8,)
    assert left.dtype == right.dtype == np.float32
    assert np.isfinite(left).all()
    assert np.isfinite(right).all()
    assert np.any(left)


def test_multicarrier_mode_generates_finite_stereo_audio() -> None:
    """Healing multicarrier mode renders finite non-zero float32 stereo buffers."""
    visualizer = _visualizer()
    visualizer.configure(mode="healing")

    left, right = visualizer.generate_audio(0.001, sample_rate=8000)

    assert left.shape == right.shape == (8,)
    assert left.dtype == right.dtype == np.float32
    assert np.isfinite(left).all()
    assert np.isfinite(right).all()
    assert np.any(left)


def test_python_geometry_fallbacks_match_rust_shapes() -> None:
    """Pure-Python sacred-geometry fallbacks match compiled Rust mesh structures."""
    vis = _visualizer()
    for pattern, field, size in (
        ("thirteen_fold", "points", 13),
        ("flower_of_life", "circles", 7),
        ("torus", "points", 648),
        ("metatron_cube", "vertices", 13),
    ):
        shape = vis.calculate_geometry(pattern)
        assert shape["pattern"] == pattern
        assert len(shape[field]) == size


class TestCarrierRule:
    """One carrier rule for every mode: audible octave carriers, the beat at the base."""

    def test_every_mode_is_audible_and_beats_at_its_base(self) -> None:
        """Each carrier lies in the octave band; a sub-20 Hz base is the beat, a tone base mixes."""
        low, high = CARRIER_BAND_HZ
        for mode in SacredGeometryMode:
            signal = mode_signal(mode)
            base = MODE_FREQUENCIES[mode]["base"]
            assert all(low <= c <= high for c in signal.carriers_hz), mode
            if base < BEAT_CEILING_HZ:
                assert signal.beat_hz == base and len(signal.carriers_hz) == 1, mode
                assert signal.carriers_hz[0] / base == 2 ** round(
                    math.log2(signal.carriers_hz[0] / base)
                )
            else:
                assert signal.beat_hz is None, mode
                harmonic = MODE_FREQUENCIES[mode]["harmonic"]
                assert signal.carriers_hz == (octave_carrier_hz(base), octave_carrier_hz(harmonic))
        assert mode_signal(SacredGeometryMode.FOCUS) == ModeSignal((112.0,), 14.0)
        assert mode_signal(SacredGeometryMode.HEALING) == ModeSignal((528.0, 432.0), None)

    def test_octave_transposition(self) -> None:
        """Whole octaves only, band edges kept, invalid frequencies refused."""
        assert octave_carrier_hz(100.0) == 100.0 and octave_carrier_hz(1000.0) == 1000.0
        assert octave_carrier_hz(50.0) == 100.0 and octave_carrier_hz(1000.5) == 500.25
        assert octave_carrier_hz(0.5) == 128.0 and octave_carrier_hz(4000.0) == 1000.0
        for bad in (0.0, -1.0, math.nan, math.inf):
            with pytest.raises(ValueError, match="positive finite"):
                octave_carrier_hz(bad)

    def test_the_band_is_the_cosmic_octave_band(self) -> None:
        """The band is the one fluctara.cosmic.cgp documents for its octave transposition."""
        from fluctara.cosmic.cgp import AUDIBLE_CEILING_HZ, AUDIBLE_FLOOR_HZ

        assert CARRIER_BAND_HZ == (AUDIBLE_FLOOR_HZ, AUDIBLE_CEILING_HZ)

    def test_a_carrier_outside_the_audible_range_is_refused(self) -> None:
        """Refuse inaudible frequencies when constructing the signal used for playback."""
        for carrier in (10.0, 30_000.0, math.nan):
            with pytest.raises(ValueError, match="carrier .* outside 20.0-20000.0 Hz"):
                ModeSignal((carrier,), None)

    def test_focus_audio_is_an_audible_beat(self) -> None:
        """Focus renders its 112 Hz carrier in one ear and 126 Hz in the other (a 14 Hz beat)."""
        visualizer = _visualizer()
        visualizer.configure(mode="focus")
        left, right = visualizer.generate_audio(1.0, sample_rate=8000)
        frequencies = np.fft.rfftfreq(left.shape[0], d=1 / 8000)
        peaks = [
            float(frequencies[int(np.argmax(np.abs(np.fft.rfft(ear))))]) for ear in (left, right)
        ]
        assert peaks == [112.0, 126.0]


def test_configuration_failure_is_atomic() -> None:
    """Reject an unknown pattern without changing mode or visual rate."""
    visualizer = _visualizer()
    before = (visualizer.state.mode, visualizer.state.sync_frequency)
    with pytest.raises(ValueError):
        visualizer.configure("focus", "missing")
    assert (visualizer.state.mode, visualizer.state.sync_frequency) == before


def test_session_peak_survives_lower_values_and_clears_on_reset() -> None:
    """Track the maximum only for the active session and erase it on reset."""
    visualizer = _visualizer()
    visualizer.sync_with_entrainment(10.0, 1.0)
    visualizer.start_session()
    for coherence in (0.2, 0.9, 0.3):
        visualizer.sync_with_entrainment(10.0, coherence)
    assert visualizer.stop_session()["peak_coherence"] == 0.9
    visualizer.start_session()
    visualizer.sync_with_entrainment(2.0, 0.8)
    visualizer.reset()
    assert visualizer.stop_session()["peak_coherence"] == 0.0


def test_invalid_coherence_preserves_peak_and_display() -> None:
    """Refuse an invalid reading before it reaches either engine or the session."""
    visualizer = _visualizer()
    visualizer.start_session()
    visualizer.sync_with_entrainment(2.0, 0.7)
    for value in (-0.1, 1.1, math.nan, math.inf):
        with pytest.raises(ValueError, match="Coherence"):
            visualizer.sync_with_entrainment(10.0, value)
    assert visualizer.state.sync_frequency == 2.0
    assert visualizer.stop_session()["peak_coherence"] == 0.7
