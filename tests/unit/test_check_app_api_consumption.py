# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — App API Consumption Copy Check Tests
"""Prove the copy check fails closed on absence, drift and missing copies, and updates cleanly."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

import pytest
from tools.check_app_api_consumption import APP_SNAPSHOT, compare, main


def _app(root: Path, text: str) -> Path:
    snapshot = root / APP_SNAPSHOT
    snapshot.parent.mkdir(parents=True)
    snapshot.write_text(text)
    return snapshot


def test_absent_app_checkout_fails_closed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Exit 1 to stderr for both check and ``--update`` when the sibling repo is absent."""

    copy = tmp_path / "c.json"
    copy.write_text('{"schema": 1}\n')
    arguments = ["--app-root", str(tmp_path / "missing"), "--copy", str(copy)]
    assert main(arguments) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "is absent from this checkout" in captured.err
    assert "--app-root" in captured.err

    assert main([*arguments, "--update"]) == 1
    captured_update = capsys.readouterr()
    assert captured_update.out == ""
    assert "is absent from this checkout" in captured_update.err
    assert copy.read_text() == '{"schema": 1}\n'


def test_matching_copy_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Exit 0 when the copy holds the app snapshot's bytes."""

    _app(tmp_path / "app", '{"schema": 1}\n')
    copy = tmp_path / "copy.json"
    copy.write_text('{"schema": 1}\n')
    assert main(["--app-root", str(tmp_path / "app"), "--copy", str(copy)]) == 0
    assert "matches" in capsys.readouterr().out


def test_stale_or_missing_copy_fails_and_update_repairs_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Exit 1 for drift or a missing copy, then 0 after ``--update``."""

    source = _app(tmp_path / "app", '{"schema": 1, "operations": []}\n')
    copy = tmp_path / "copy.json"
    arguments = ["--app-root", str(tmp_path / "app"), "--copy", str(copy)]
    assert compare(copy, source) == f"{copy} is missing"
    assert main(arguments) == 1
    assert "is missing" in capsys.readouterr().err
    copy.write_text("{}\n")
    assert main(arguments) == 1
    assert "differs from" in capsys.readouterr().err
    assert main([*arguments, "--update"]) == 0
    assert "record the app commit" in capsys.readouterr().out
    assert copy.read_bytes() == source.read_bytes()
    assert compare(copy, source) is None


def test_script_entrypoint_exits_with_the_check_status(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Running the file as a script exits with the status ``main`` returns."""

    script = Path(__file__).resolve().parents[2] / "tools/check_app_api_consumption.py"
    monkeypatch.setattr(sys, "argv", [str(script), "--app-root", str(tmp_path / "absent")])
    with pytest.raises(SystemExit) as result:
        runpy.run_path(str(script), run_name="__main__")
    assert result.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "is absent from this checkout" in captured.err
