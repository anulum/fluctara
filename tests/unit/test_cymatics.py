# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cymatics

from __future__ import annotations

import pytest

from fluctara.cymatics.fields import FieldError
from fluctara.cymatics.generator import CymaticsGenerator


def test_chladni_default() -> None:
    eng = CymaticsGenerator(resolution=32)
    result = eng.chladni(3, 5, 440.0)
    assert result["type"] == "chladni"
    assert result["m"] == 3
    assert result["n"] == 5
    assert result["resolution"] == 32
    assert len(result["data"]) == 32
    assert 0 < result["nodal_fraction"] < 1


def test_chladni_normalized() -> None:
    eng = CymaticsGenerator(resolution=16)
    result = eng.chladni(2, 3)
    for row in result["data"]:
        for val in row:
            assert -1.0 <= val <= 1.0


def test_faraday() -> None:
    eng = CymaticsGenerator(resolution=32)
    result = eng.faraday(80.0, 0.8, 0.1)
    assert result["type"] == "faraday"
    assert result["frequency"] == 80.0
    assert len(result["data"]) == 32


def test_lissajous() -> None:
    eng = CymaticsGenerator()
    result = eng.lissajous(3.0, 4.0, phase=0.5, n_points=500)
    assert result["type"] == "lissajous"
    assert result["freq_x"] == 3.0
    assert result["freq_y"] == 4.0
    assert len(result["x"]) == 500
    assert len(result["y"]) == 500


def test_oscilloscope() -> None:
    eng = CymaticsGenerator()
    result = eng.oscilloscope([440.0, 880.0], duration_ms=10.0)
    assert result["type"] == "oscilloscope"
    assert result["samples"] > 0
    assert result["peak"] > 0
    assert result["rms"] > 0


def test_oscilloscope_custom_amplitudes() -> None:
    eng = CymaticsGenerator()
    result = eng.oscilloscope([440.0], amplitudes=[0.5])
    assert result["peak"] <= 0.5 + 1e-6


def test_spectrum_from_frequencies() -> None:
    eng = CymaticsGenerator()
    result = eng.spectrum(frequencies=[440.0])
    assert result["type"] == "spectrum"
    assert 400 < result["peak_frequency"] < 480
    assert result["peak_magnitude_db"] == 0.0


def test_spectrum_from_signal() -> None:
    eng = CymaticsGenerator()
    import numpy as np

    t = np.linspace(0, 1, 44100)
    sig = np.sin(2 * np.pi * 1000 * t)
    result = eng.spectrum(signal=sig.tolist(), sample_rate=44100)
    assert 950 < result["peak_frequency"] < 1050


def test_scpn_mapped_pattern() -> None:
    eng = CymaticsGenerator(resolution=16)
    result = eng.scpn_mapped_pattern(7, phase=1.5)
    assert result["type"] == "chladni"
    assert result["scpn_layer"] == 7
    assert result["phase"] == 1.5


def test_scpn_all_layers() -> None:
    eng = CymaticsGenerator(resolution=8)
    for layer in range(1, 17):
        result = eng.scpn_mapped_pattern(layer)
        assert result["scpn_layer"] == layer
        assert len(result["data"]) == 8


def test_direct_generator_refuses_unknown_static_mapping_and_signal_field() -> None:
    """Public requests cannot acquire a substituted layer or a fabricated field pair."""
    generator = CymaticsGenerator(resolution=8)
    with pytest.raises(ValueError, match="SCPN layer must be an integer from 1 to 16"):
        generator.scpn_mapped_pattern(99)
    with pytest.raises(ValueError, match="SCPN layer must be an integer from 1 to 16"):
        generator.scpn_mapped_pattern(True)
    with pytest.raises(FieldError, match="is not drawn as a field"):
        generator.field_pair("spectrum")
    zero = generator.chladni(3, 3)
    assert zero["nodal_fraction"] == 1.0
    assert all(v == 0.0 for row in zero["data"] for v in row)
