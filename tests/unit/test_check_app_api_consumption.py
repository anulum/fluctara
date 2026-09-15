# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — App API Consumption Copy Check Tests
"""Prove the copy check reports absence, drift and missing copies, and updates on request."""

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


def test_absent_app_checkout_is_reported_not_failed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Exit 0 and say the check did not run when the sibling repository is missing."""

    assert main(["--app-root", str(tmp_path / "missing"), "--copy", str(tmp_path / "c.json")]) == 0
    assert "not checked" in capsys.readouterr().out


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
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Running the file as a script exits with the status ``main`` returns."""

    script = Path(__file__).resolve().parents[2] / "tools/check_app_api_consumption.py"
    monkeypatch.setattr(sys, "argv", [str(script), "--app-root", str(tmp_path / "absent")])
    with pytest.raises(SystemExit) as result:
        runpy.run_path(str(script), run_name="__main__")
    assert result.value.code == 0
