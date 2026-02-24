# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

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
