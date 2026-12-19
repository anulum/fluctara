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
from fluctara.db.engine import sqlite_url_for_path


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


def test_calibrate_parses(capsys: pytest.CaptureFixture[str]) -> None:
    """The CLI completes its synthetic one-window calibration and reports actual band powers."""
    try:
        result = main(["calibrate", "--duration", "1"])
        assert result == 0
        output = capsys.readouterr().out
        assert "Calibration complete" in output
        assert "1 windows" in output
        assert "Baseline band powers (uV^2):" in output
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

    monkeypatch.setenv("FLUCTARA_TEST_SET_EVIDENCE_URL", sqlite_url_for_path(tmp_path / "ev.db"))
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
        isolated.delitem(sys.modules, "fluctara.cli.__main__", raising=False)
        isolated.setattr(sys, "argv", ["fluctara"])
        with pytest.raises(SystemExit) as exc_info:
            runpy.run_module("fluctara.cli", run_name="__main__")
        assert exc_info.value.code == 0


#: Each ops command that writes an evidence artefact, with arguments whose other
#: inputs do not exist: work started before the artefact check would fail with
#: a different message.
_ARTEFACT_COMMANDS: dict[str, list[str]] = {
    "recovery-drill": [
        "--plan",
        "{missing}",
        "--manifest",
        "{missing}",
        "--drill-root",
        "{missing}",
        "--report",
        "{artefact}",
    ],
    "audio-routing-inventory": ["--plan", "{missing}", "--output", "{artefact}"],
    "audio-routing-probe": ["--plan", "{missing}", "--receipt", "{artefact}"],
    "evidence-migrate": [
        "--migration-id",
        "migration-1",
        "--source-url-env",
        "FLUCTARA_TEST_UNSET_SOURCE_URL",
        "--target-url-env",
        "FLUCTARA_TEST_UNSET_TARGET_URL",
        "--receipt",
        "{artefact}",
    ],
    "evidence-rollback": [
        "--migration-id",
        "migration-1",
        "--target-url-env",
        "FLUCTARA_TEST_UNSET_TARGET_URL",
        "--receipt",
        "{artefact}",
    ],
    "evidence-export": [
        "--owner-id",
        "owner-a",
        "--database-url-env",
        "FLUCTARA_TEST_UNSET_DATABASE_URL",
        "--output",
        "{artefact}",
    ],
    "phi-reseal": ["--apply", "--receipt", "{artefact}"],
    "partner-keys-migrate": ["--apply", "--receipt", "{artefact}"],
}


@pytest.mark.parametrize(
    "taken",
    ["artefact", "temporary file", "dangling artefact link", "dangling temporary link"],
)
@pytest.mark.parametrize("command", sorted(_ARTEFACT_COMMANDS))
def test_an_ops_command_refuses_an_existing_artefact_before_any_work(
    command: str, taken: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An existing artefact, or its temporary file, is refused before the command works.

    A symbolic link counts as existing even when it points nowhere: the final hard link
    could not replace it, so it must be refused before the work, not after it. The
    refusal names the artefact, the existing entry is untouched and nothing else is
    created, so a migration, rollback, drill, probe or re-seal never runs only to be
    refused at the end.
    """
    artefact = tmp_path / "artefact.json"
    existing = artefact if "artefact" in taken else tmp_path / ".artefact.json.tmp"
    if taken.startswith("dangling"):
        existing.symlink_to(tmp_path / "nowhere")
    else:
        existing.write_text("kept\n", encoding="utf-8")
    argv = [
        value.format(artefact=artefact, missing=tmp_path / "missing.json")
        for value in _ARTEFACT_COMMANDS[command]
    ]
    assert main(["ops", command, *argv]) == 1
    assert f"refusing to overwrite evidence artefact: {artefact}" in capsys.readouterr().err
    if taken.startswith("dangling"):
        assert existing.is_symlink() and existing.readlink() == tmp_path / "nowhere"
    else:
        assert existing.read_text(encoding="utf-8") == "kept\n"
    assert [path.name for path in tmp_path.iterdir()] == [existing.name]


def test_device_bench_acquisition_choices_follow_the_contract() -> None:
    """Device bench acquisition choices follow the contract."""
    from fluctara.cli import _BENCH_ACQUISITIONS
    from fluctara.contracts.device_bench import UnitAcquisition

    assert set(_BENCH_ACQUISITIONS) == {kind.value for kind in UnitAcquisition}


def test_device_bench_subcommands_reject_missing_arguments() -> None:
    """Device bench subcommands reject missing arguments."""
    for command in ("inventory", "capture", "replay", "evaluate", "verify"):
        with pytest.raises(SystemExit) as exc:
            main(["device-bench", command])
        assert exc.value.code == 2
