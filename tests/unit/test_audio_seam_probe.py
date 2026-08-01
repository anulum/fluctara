# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
"""Regression tests for the deterministic seam diagnostic itself."""

from __future__ import annotations

from pathlib import Path

from tools.audio_seam_probe import (
    probe_noise_loop,
    probe_periodic_loop,
    probe_protocol_template,
    write_listening_artifacts,
)


def test_protocol_template_reproduces_zero_centred_boundary_notches() -> None:
    result = probe_protocol_template()
    assert result["status"] == "confirmed_render_mechanism"
    assert len(result["boundaries"]) == 2
    for boundary in result["boundaries"]:
        for channel in ("left", "right"):
            metrics = boundary[channel]
            assert metrics["center_pair_peak"] <= 1.0e-4
            assert metrics["edge_to_shoulder_rms"] < 0.75


def test_finite_noise_tile_has_repeat_and_endpoint_jump() -> None:
    first = probe_noise_loop()
    second = probe_noise_loop()
    assert first == second
    assert first["tile_repeat_correlation"] == 1.0
    assert abs(first["metrics"]["sample_jump"]) > 1.0e-3


def test_whole_cycle_binaural_control_has_no_outlier_jump() -> None:
    result = probe_periodic_loop()
    assert result["status"] == "control_not_a_confirmed_click"
    assert result["left"]["jump_over_local_derivative_rms"] < 2.0
    assert result["right"]["jump_over_local_derivative_rms"] < 2.0


def test_listening_artifacts_are_exact_wavs_with_manifest(tmp_path: Path) -> None:
    manifest = write_listening_artifacts(tmp_path)
    assert len(manifest["files"]) == 3
    for record in manifest["files"]:
        payload = (tmp_path / record["file"]).read_bytes()
        assert payload.startswith(b"RIFF")
        assert len(record["sha256"]) == 64
    assert (tmp_path / "manifest.json").is_file()
