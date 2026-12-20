# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Environment report tests
"""Calibrate the report against every drift it exists to name.

A report that has never been shown to notice a difference is not evidence when
it reports none. Each axis is therefore drifted deliberately — a wrong
interpreter, a package held at another version, a distribution absent
altogether, a missing toolchain — and the report is required to name it.

The report stays a report: it returns zero whatever it finds, because a
workstation legitimately differs from a runner on the optional tiers and a push
must not be blocked by that. The test pins that too, since turning a report into
a gate by accident is a one-character change.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from tools.environment_report import (
    compare_distributions,
    interpreter_version,
    main,
    parse_pins,
    report,
    toolchain_versions,
)


def test_pins_are_read_with_their_extras_and_normalised() -> None:
    """A lockfile writes names three ways and all three name one distribution."""
    pins = parse_pins("ruff==0.16.0\nboto3[s3]==1.43.80\nPy_Yaml==6.0.3 \\\n    --hash=sha256:x\n")

    assert pins == {"ruff": "0.16.0", "boto3": "1.43.80", "py-yaml": "6.0.3"}


def test_an_absent_distribution_is_named() -> None:
    """The drift that breaks a job: the remote installs it, the local does not."""
    differences = compare_distributions({"coverage": "7.15.2"}, {})

    assert len(differences) == 1
    assert "coverage 7.15.2 is not installed" in differences[0].detail


def test_a_version_that_differs_is_named_with_both_versions() -> None:
    """Knowing which side is which is what makes the row actionable."""
    differences = compare_distributions({"ruff": "0.16.0"}, {"ruff": "0.15.9"})

    assert len(differences) == 1
    assert differences[0].detail == "ruff is 0.15.9 locally and 0.16.0 remotely"


def test_an_extra_local_distribution_is_not_named() -> None:
    """A workstation carrying more than a runner is expected, not a difference."""
    assert compare_distributions({"ruff": "0.16.0"}, {"ruff": "0.16.0", "ipython": "9.0.0"}) == []


def test_a_wrong_interpreter_is_named(tmp_path: Path) -> None:
    """The drift that produced a suite run under the wrong Python."""
    wrong_version = "3.11" if sys.version_info[:2] != (3, 11) else "3.13"
    lockfile = tmp_path / f"requirements-ci-py{wrong_version}.txt"
    lockfile.write_text("ruff==0.16.0\n")

    differences = report(Path(sys.executable), lockfile)

    assert any(difference.axis == "interpreter" for difference in differences)


def test_an_interpreter_that_does_not_run_is_reported_rather_than_assumed() -> None:
    """An unreadable environment is unknown, never treated as matching."""
    assert interpreter_version(Path("/nonexistent/python")) == "unavailable"


def test_an_absent_lockfile_stops_the_comparison(tmp_path: Path) -> None:
    """Nothing can be compared against a lockfile that is not there, and it says so."""
    differences = report(Path(sys.executable), tmp_path / "absent.txt")

    assert len(differences) == 1
    assert differences[0].axis == "lockfile"


def test_the_toolchain_is_reported_for_every_tool() -> None:
    """A missing toolchain component is named rather than omitted."""
    versions = toolchain_versions()

    assert set(versions) == {"rustc", "cargo"}
    assert all(version for version in versions.values())


def test_the_report_names_unmeasured_boundaries_and_never_fails(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Unmeasured axes must not be presented as confirmed differences."""
    assert main([]) == 0

    printed = capsys.readouterr().out
    assert "unmeasured boundaries (not evidence of agreement or difference)" in printed
    assert "no configuration closes" not in printed
    assert "interpreter build" in printed
    assert "native extension" in printed
    assert "This is a report, not a gate." in printed


def test_the_report_still_returns_zero_when_everything_drifts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Turning the report into a gate would be a one-character change; it is not one."""
    lockfile = tmp_path / "requirements-ci-py9.9.txt"
    lockfile.write_text("nonexistent-distribution==1.2.3\nruff==0.0.1\n")

    assert main(["--lockfile", str(lockfile)]) == 0
    assert "difference(s)" in capsys.readouterr().out


def test_a_missing_toolchain_component_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    """The drift the report would have crashed on before it could name it."""
    monkeypatch.setattr("tools.environment_report._output", lambda argv: None)
    lockfile = Path(__file__).resolve().parents[2] / "requirements/ci/requirements-ci-py3.14.txt"

    differences = report(Path(sys.executable), lockfile)

    named = {difference.detail for difference in differences if difference.axis == "toolchain"}
    assert named == {"rustc is not installed locally", "cargo is not installed locally"}


def test_an_environment_that_agrees_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Agreement is stated rather than left as an empty list for a reader to interpret."""
    lockfile = tmp_path / "requirements-ci-py3.14.txt"
    lockfile.write_text("ruff==0.16.0\n")
    monkeypatch.setattr(
        "tools.environment_report.installed_distributions", lambda path: {"ruff": "0.16.0"}
    )
    monkeypatch.setattr("tools.environment_report.interpreter_version", lambda path: "3.14.10")
    monkeypatch.setattr(
        "tools.environment_report.toolchain_versions", lambda: {"rustc": "x", "cargo": "y"}
    )

    assert main(["--lockfile", str(lockfile)]) == 0
    assert "every compared axis agrees" in capsys.readouterr().out


def test_the_report_runs_as_a_script() -> None:
    """Reachable the way an operator reaches it, not only by import."""
    root = Path(__file__).resolve().parents[2]

    result = subprocess.run(
        [sys.executable, str(root / "tools/environment_report.py")],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "This is a report, not a gate." in result.stdout
