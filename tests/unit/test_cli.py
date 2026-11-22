# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cli

from __future__ import annotations

import runpy
import struct
import sys
from pathlib import Path
from typing import Any

import pytest

from fluctara.cli import main


def test_no_command_shows_help(capsys: pytest.CaptureFixture[str]) -> None:
    ret = main([])
    assert ret == 0
    captured = capsys.readouterr()
    assert "fluctara" in captured.out
    assert "Rust-first SCPN audio engine" in captured.out


def test_version_flag() -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0


def test_generate_missing_output() -> None:
    with pytest.raises(SystemExit):
        main(["generate"])


def test_calibrate_parses() -> None:
    """calibrate command parses --duration without errors up to Rust import."""
    try:
        main(["calibrate", "--duration", "1"])
    except RuntimeError as e:
        if "Rust engine" in str(e):
            pytest.skip("Rust engine not built")
        raise


def test_generate_bad_directory(tmp_path: Path) -> None:
    """generate exits 1 when output directory does not exist."""
    bad_path = str(tmp_path / "nonexistent" / "out.wav")
    try:
        ret = main(["generate", "-o", bad_path, "-d", "1"])
        assert ret == 1
    except RuntimeError as e:
        if "Rust engine" in str(e) or "fluctara_engine" in str(e):
            pytest.skip("Rust engine not built")
        raise


def test_generate_wav_honours_sample_rate_bit_depth_and_amplitude(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fluctara.audio import synthesizer as audio_engine_module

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


def test_serve_builds_app_and_starts_uvicorn(monkeypatch: pytest.MonkeyPatch) -> None:
    """serve constructs the app and hands it to uvicorn (run is stubbed)."""
    import uvicorn

    captured: dict[str, object] = {}

    def _fake_run(app: Any, **kwargs: object) -> Any:
        captured["app"] = app
        captured.update(kwargs)

    monkeypatch.setattr(uvicorn, "run", _fake_run)
    ret = main(["serve"])
    assert ret == 0
    assert captured["app"] is not None
    assert "host" in captured
    assert "port" in captured


def test_generate_mixes_background_noise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """generate --noise adds a coloured-noise buffer to both channels."""
    from fluctara.audio import synthesizer as audio_engine_module

    monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)

    output = tmp_path / "noise.wav"
    ret = main(
        ["generate", "-o", str(output), "-d", "0.25", "--noise", "pink", "--noise-amp", "0.2"]
    )
    assert ret == 0
    assert output.read_bytes()[:4] == b"RIFF"
    assert "pink noise" in capsys.readouterr().out


def test_ops_missing_subcommand_evidence_export_validation_and_mail_intake_gate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Missing ops subcommand, bad evidence-export env/time and ungated mail intake fail closed."""
    assert main(["ops"]) == 1
    assert "missing ops subcommand" in capsys.readouterr().err

    monkeypatch.delenv("FLUCTARA_TEST_MISSING_EVIDENCE_URL", raising=False)
    assert (
        main(
            [
                "ops",
                "evidence-export",
                "--owner-id",
                "owner-1",
                "--database-url-env",
                "FLUCTARA_TEST_MISSING_EVIDENCE_URL",
                "--output",
                str(tmp_path / "missing-url.json"),
            ]
        )
        == 1
    )

    monkeypatch.setenv("FLUCTARA_TEST_SET_EVIDENCE_URL", f"sqlite:///{tmp_path / 'ev.db'}")
    assert (
        main(
            [
                "ops",
                "evidence-export",
                "--owner-id",
                "owner-1",
                "--database-url-env",
                "FLUCTARA_TEST_SET_EVIDENCE_URL",
                "--start",
                "2026-01-01T00:00:00",
                "--output",
                str(tmp_path / "naive-start.json"),
            ]
        )
        == 1
    )

    assert (
        main(
            [
                "ops",
                "mail-intake-once",
                "--role",
                "support",
                "--readiness-report",
                str(tmp_path / "absent-readiness.json"),
            ]
        )
        == 1
    )


def test_conformance_and_edge_sync_stdout_mode_non_suite_rejection_and_module_main(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Conformance/edge-sync work without --output, reject receipts as suites and run via -m."""
    conformance_fixture = Path("tests/fixtures/conformance_suite_v1.json")
    assert main(["conformance", "--fixture", str(conformance_fixture)]) == 0
    out = capsys.readouterr().out
    assert "Replay conformance passed:" in out
    assert "Receipt:" not in out

    receipt_path = tmp_path / "conformance-receipt.json"
    assert (
        main(
            [
                "conformance",
                "--fixture",
                str(conformance_fixture),
                "--output",
                str(receipt_path),
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert main(["conformance", "--fixture", str(receipt_path)]) == 1
    assert "fixture must contain a conformance suite" in capsys.readouterr().err

    edge_fixture = Path("tests/fixtures/edge_sync_suite_v1.json")
    assert main(["edge-sync", "--fixture", str(edge_fixture)]) == 0
    edge_out = capsys.readouterr().out
    assert "Edge-sync replay passed:" in edge_out
    assert "Receipt:" not in edge_out

    with monkeypatch.context() as isolated:
        isolated.delitem(sys.modules, "fluctara.cli", raising=False)
        isolated.setattr(sys, "argv", ["fluctara"])
        with pytest.raises(SystemExit) as exc_info:
            runpy.run_module("fluctara.cli", run_name="__main__")
        assert exc_info.value.code == 0
