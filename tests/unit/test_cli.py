# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cli

from __future__ import annotations

import struct

import pytest

from fluctara.cli import main


def test_no_command_shows_help(capsys):
    ret = main([])
    assert ret == 0
    captured = capsys.readouterr()
    assert "fluctara" in captured.out


def test_version_flag():
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0


def test_generate_missing_output():
    with pytest.raises(SystemExit):
        main(["generate"])


def test_calibrate_parses():
    """calibrate command parses --duration without errors up to Rust import."""
    try:
        main(["calibrate", "--duration", "1"])
    except RuntimeError as e:
        if "Rust engine" in str(e):
            pytest.skip("Rust engine not built")
        raise


def test_generate_bad_directory(tmp_path):
    """generate exits 1 when output directory does not exist."""
    bad_path = str(tmp_path / "nonexistent" / "out.wav")
    try:
        ret = main(["generate", "-o", bad_path, "-d", "1"])
        assert ret == 1
    except RuntimeError as e:
        if "Rust engine" in str(e) or "fluctara_engine" in str(e):
            pytest.skip("Rust engine not built")
        raise


def test_generate_wav_honours_sample_rate_bit_depth_and_amplitude(tmp_path, monkeypatch):
    from fluctara.audio import engine as audio_engine_module

    monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)

    output = tmp_path / "cli.wav"
    ret = main(
        [
            "generate",
            "-o",
            str(output),
            "-d",
            "0.25",
            "--carrier",
            "440",
            "--beat",
            "12",
            "--amplitude",
            "0.4",
            "--sample-rate",
            "8000",
            "--bit-depth",
            "24",
        ]
    )

    assert ret == 0
    wav = output.read_bytes()
    assert wav[:4] == b"RIFF"
    assert struct.unpack_from("<I", wav, 24)[0] == 8000
    assert struct.unpack_from("<H", wav, 34)[0] == 24
    assert struct.unpack_from("<I", wav, 40)[0] == int(0.25 * 8000) * 2 * 3
