# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sacred Geometry Visualizer Tests
"""Named public visualizer contracts across compiled and Python-only runtimes."""

from __future__ import annotations

import numpy as np

from fluctara.sacredgeometry.visualizer import (
    GeometryPattern,
    SacredGeometryMode,
    SacredGeometryVisualizer,
)


def _visualizer() -> SacredGeometryVisualizer:
    return SacredGeometryVisualizer()


def test_default_state_is_inactive_thirteen_fold_meditation() -> None:
    state = _visualizer().state

    assert state.mode is SacredGeometryMode.MEDITATION
    assert state.pattern is GeometryPattern.THIRTEEN_FOLD
    assert state.is_active is False
    assert state.active_petals == list(range(13))


def test_configure_mode_updates_mode_frequency_only() -> None:
    visualizer = _visualizer()
    original_pattern = visualizer.state.pattern

    state = visualizer.configure(mode="theurgic")

    assert state.mode is SacredGeometryMode.THEURGIC
    assert state.sync_frequency == 7.83
    assert state.pattern is original_pattern


def test_configure_pattern_updates_pattern_only() -> None:
    visualizer = _visualizer()
    original_mode = visualizer.state.mode

    state = visualizer.configure(pattern="flower_of_life")

    assert state.pattern is GeometryPattern.FLOWER_OF_LIFE
    assert state.mode is original_mode


def test_configure_without_changes_returns_current_state() -> None:
    visualizer = _visualizer()

    assert visualizer.configure() is visualizer.state


def test_start_session_activates_monotonic_timer() -> None:
    state = _visualizer().start_session()

    assert state.is_active is True
    assert state.session_start > 0.0


def test_stop_without_start_reports_zero_duration() -> None:
    visualizer = _visualizer()

    summary = visualizer.stop_session()

    assert summary["duration_s"] == 0
    assert summary["peak_coherence"] == 0.0
    assert visualizer.state.is_active is False


def test_stop_started_session_resets_timer() -> None:
    visualizer = _visualizer()
    visualizer.start_session()

    summary = visualizer.stop_session()

    assert summary["duration_s"] >= 0.0
    assert visualizer.state.is_active is False
    assert visualizer.state.session_start == 0.0


def test_safe_entrainment_sync_preserves_frequency() -> None:
    visualizer = _visualizer()

    result = visualizer.sync_with_entrainment(10.0, 0.8)

    assert result["visual_frequency"] == 10.0
    assert result["clamped"] is False
    assert visualizer.state.sync_frequency == 10.0
    assert visualizer.state.coherence == 0.8


def test_entrainment_sync_clamps_photosensitive_frequency() -> None:
    visualizer = _visualizer()

    result = visualizer.sync_with_entrainment(40.0, 0.25)

    assert result["visual_frequency"] == 15.0
    assert result["clamped"] is True
    assert visualizer.state.pulse_rate == 15.0
    assert 0.0 <= visualizer.state.particle_density <= 1.0


def test_activate_petals_rejects_out_of_range_indices() -> None:
    visualizer = _visualizer()

    active = visualizer.activate_petals([-1, 0, 6, 12, 13])

    assert active == [0, 6, 12]
    assert visualizer.state.active_petals == [0, 6, 12]


def test_default_geometry_is_complete_thirteen_fold() -> None:
    geometry = _visualizer().calculate_geometry()

    assert geometry["pattern"] == "thirteen_fold"
    assert geometry["symmetry"] == 13
    assert len(geometry["points"]) == 13
    assert geometry["points"][0] == {"x": 1.0, "y": 0.0, "petal": 0}


def test_flower_of_life_geometry_has_centre_and_six_neighbors() -> None:
    geometry = _visualizer().calculate_geometry("flower_of_life")

    assert geometry["pattern"] == "flower_of_life"
    assert geometry["symmetry"] == 6
    assert len(geometry["circles"]) == 7
    assert geometry["circles"][0] == {"cx": 0.0, "cy": 0.0, "r": 1.0}


def test_torus_geometry_has_expected_mesh_dimensions() -> None:
    geometry = _visualizer().calculate_geometry("torus")

    assert geometry["pattern"] == "torus"
    assert geometry["major_r"] == 2.0
    assert geometry["minor_r"] == 1.0
    assert len(geometry["points"]) == 36 * 18


def test_metatron_cube_geometry_has_two_hexagonal_rings() -> None:
    geometry = _visualizer().calculate_geometry("metatron_cube")

    assert geometry["pattern"] == "metatron_cube"
    assert geometry["symmetry"] == 6
    assert len(geometry["vertices"]) == 13
    assert geometry["vertices"][0] == {"x": 0.0, "y": 0.0}


def test_merkaba_geometry_has_opposed_triangles() -> None:
    geometry = _visualizer().calculate_geometry("merkaba")

    assert geometry["pattern"] == "merkaba"
    assert len(geometry["up_triangle"]) == 3
    assert len(geometry["down_triangle"]) == 3
    assert geometry["down_triangle"][0]["y"] == -geometry["up_triangle"][0]["y"]


def test_sri_yantra_geometry_alternates_triangle_direction() -> None:
    geometry = _visualizer().calculate_geometry("sri_yantra")

    assert geometry["pattern"] == "sri_yantra"
    assert geometry["symmetry"] == 9
    assert len(geometry["triangles"]) == 9
    assert [item["direction"] for item in geometry["triangles"][:2]] == ["up", "down"]


def test_binaural_mode_generates_finite_stereo_audio() -> None:
    visualizer = _visualizer()
    visualizer.configure(mode="meditation")

    left, right = visualizer.generate_audio(0.001, sample_rate=8000)

    assert left.shape == right.shape == (8,)
    assert left.dtype == right.dtype == np.float32
    assert np.isfinite(left).all()
    assert np.isfinite(right).all()
    assert np.any(left)


def test_multicarrier_mode_generates_finite_stereo_audio() -> None:
    visualizer = _visualizer()
    visualizer.configure(mode="healing")

    left, right = visualizer.generate_audio(0.001, sample_rate=8000)

    assert left.shape == right.shape == (8,)
    assert left.dtype == right.dtype == np.float32
    assert np.isfinite(left).all()
    assert np.isfinite(right).all()
    assert np.any(left)
