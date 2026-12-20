# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CI environment gate tests
"""Calibrate the gate against the faults it exists to catch.

A clean run from this gate is only evidence if the gate has been shown to report
the faults when they are present. Each contract is therefore exercised twice:
once against a workflow carrying the fault, and once against the repository's
real workflows, which must stay clean.

The false-positive cases are here for a reason of their own. An earlier version
recognised only an editable install as exposing the package and reported two
healthy jobs as broken, because this repository also exposes it by running from
the root, where the interpreter puts the working directory on the import path.
A gate that cries wolf is abandoned, so the shapes that are legitimate are
pinned as firmly as the shapes that are not.
"""

from __future__ import annotations

import runpy
import subprocess
import sys
from pathlib import Path

import pytest
from tools.ci_environment_gate import audit_ci_environment, main

WORKFLOW = """
name: probe
on:
  workflow_call:
permissions:
  contents: read
jobs:
{jobs}
"""


def workflow(tmp_path: Path, name: str, jobs: str) -> Path:
    """Write a probe workflow and return its path.

    Parameters
    ----------
    tmp_path:
        Directory to write into.
    name:
        File name for the workflow.
    jobs:
        The `jobs:` block, already indented.

    Returns
    -------
    pathlib.Path
        The written workflow.
    """
    path = tmp_path / name
    path.write_text(WORKFLOW.format(jobs=jobs))
    return path


def test_the_repository_workflows_pass(capsys: pytest.CaptureFixture[str]) -> None:
    """The live gate must be green, or a fault below cannot be distinguished."""
    assert audit_ci_environment() == []
    assert main([]) == 0
    assert "every job can run what it invokes" in capsys.readouterr().out


def test_a_module_no_installed_requirement_pins_is_reported(tmp_path: Path) -> None:
    """The fault that passes actionlint: install one tier, invoke another's module."""
    probe = workflow(
        tmp_path,
        "narrow.yml",
        "  narrow:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - run: pip install --require-hashes -r "
        "requirements/ci/requirements-ci-docs-py3.14.txt\n"
        "      - run: python -m playwright install chromium\n",
    )

    findings = audit_ci_environment((probe,))

    assert len(findings) == 1
    assert "python -m playwright" in findings[0]
    assert "installs no requirement file pinning it" in findings[0]


def test_a_module_the_installed_requirement_pins_is_accepted(tmp_path: Path) -> None:
    """The same shape passes once the tier that carries the module is installed."""
    probe = workflow(
        tmp_path,
        "pinned.yml",
        "  pinned:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - run: pip install --require-hashes -r requirements/ci/requirements-ci-py3.14.txt\n"
        "      - run: python -m coverage report\n",
    )

    assert audit_ci_environment((probe,)) == []


def test_tests_run_from_elsewhere_without_an_install_are_reported(tmp_path: Path) -> None:
    """Running the suite outside the root needs an explicit exposure."""
    probe = workflow(
        tmp_path,
        "elsewhere.yml",
        "  elsewhere:\n"
        "    runs-on: ubuntu-latest\n"
        "    defaults:\n"
        "      run:\n"
        "        working-directory: fluctara-rs\n"
        "    steps:\n"
        "      - run: pip install --require-hashes -r requirements/ci/requirements-ci-py3.14.txt\n"
        "      - run: pytest tests/unit\n",
    )

    findings = audit_ci_environment((probe,))

    assert any("without exposing the package" in finding for finding in findings)


@pytest.mark.parametrize(
    "exposure",
    [
        "pip install -e . --no-deps",
        "pip install dist/fluctara-0.2.0-py3-none-any.whl",
        'echo "PYTHONPATH=$PWD/src" >> "$GITHUB_ENV"',
    ],
)
def test_every_exposure_mechanism_in_use_is_accepted(tmp_path: Path, exposure: str) -> None:
    """Three mechanisms expose the package here and none may be reported as broken."""
    probe = workflow(
        tmp_path,
        "exposed.yml",
        "  exposed:\n"
        "    runs-on: ubuntu-latest\n"
        "    defaults:\n"
        "      run:\n"
        "        working-directory: fluctara-rs\n"
        "    steps:\n"
        "      - run: pip install --require-hashes -r requirements/ci/requirements-ci-py3.14.txt\n"
        f"      - run: {exposure}\n"
        "      - run: pytest tests/unit\n",
    )

    assert audit_ci_environment((probe,)) == []


def test_running_from_the_repository_root_is_an_exposure(tmp_path: Path) -> None:
    """The fourth mechanism: the root carries importable packages and steps run there."""
    probe = workflow(
        tmp_path,
        "root.yml",
        "  root:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - run: pip install --require-hashes -r requirements/ci/requirements-ci-py3.14.txt\n"
        "      - run: python -m tools.public_search_operations validate\n"
        "      - run: pytest tests/unit\n",
    )

    assert audit_ci_environment((probe,)) == []


def test_a_standard_library_module_needs_no_pin(tmp_path: Path) -> None:
    """`python -m json.tool` is not a missing dependency."""
    probe = workflow(
        tmp_path,
        "stdlib.yml",
        "  stdlib:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - run: python -m json.tool schemas/example.json\n"
        "      - run: python -m venv .venv\n",
    )

    assert audit_ci_environment((probe,)) == []


def test_an_action_pinned_twice_to_different_revisions_is_reported(tmp_path: Path) -> None:
    """Two jobs that look identical are not, when their pins disagree."""
    first = workflow(
        tmp_path,
        "first.yml",
        "  first:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        f"      - uses: actions/checkout@{'a' * 40}\n",
    )
    second = workflow(
        tmp_path,
        "second.yml",
        "  second:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        f"      - uses: actions/checkout@{'b' * 40}\n",
    )

    findings = audit_ci_environment((first, second))

    assert len(findings) == 1
    assert "actions/checkout is pinned to 2 different revisions" in findings[0]


def test_the_same_action_pinned_once_everywhere_is_accepted(tmp_path: Path) -> None:
    """Agreement across workflows is the ordinary case and must stay silent."""
    revision = "c" * 40
    body = "    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@{revision}\n"
    first = workflow(tmp_path, "first.yml", "  first:\n" + body.format(revision=revision))
    second = workflow(tmp_path, "second.yml", "  second:\n" + body.format(revision=revision))

    assert audit_ci_environment((first, second)) == []


def test_a_workflow_that_cannot_be_read_refuses_rather_than_passes(tmp_path: Path) -> None:
    """Skipping an unreadable workflow would report a clean result for a file never examined."""
    broken = tmp_path / "broken.yml"
    broken.write_text("jobs: [unbalanced\n")

    with pytest.raises(SystemExit, match="could not be parsed"):
        audit_ci_environment((broken,))


def test_a_workflow_without_a_jobs_mapping_refuses(tmp_path: Path) -> None:
    """A workflow declaring no jobs is a malformed input, not an empty result."""
    empty = tmp_path / "empty.yml"
    empty.write_text("name: nothing\non:\n  workflow_call:\n")

    with pytest.raises(SystemExit, match="declares no jobs mapping"):
        audit_ci_environment((empty,))


def test_the_command_reports_findings_and_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A broken contract exits non-zero, so the gate can sit in a pipeline."""
    probe = workflow(
        tmp_path,
        "narrow.yml",
        "  narrow:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - run: pip install --require-hashes -r "
        "requirements/ci/requirements-ci-docs-py3.14.txt\n"
        "      - run: python -m playwright install chromium\n",
    )
    monkeypatch.setattr(
        "tools.ci_environment_gate.governed_workflow_paths", lambda *args, **kwargs: (probe,)
    )

    assert main([]) == 1
    assert "contracts broken" in capsys.readouterr().out


def test_a_repository_module_invoked_from_elsewhere_is_reported(tmp_path: Path) -> None:
    """A local module is importable from the root and nowhere else by default."""
    probe = workflow(
        tmp_path,
        "elsewhere-module.yml",
        "  elsewhere:\n"
        "    runs-on: ubuntu-latest\n"
        "    defaults:\n"
        "      run:\n"
        "        working-directory: fluctara-rs\n"
        "    steps:\n"
        "      - run: python -m tools.public_search_operations validate\n",
    )

    findings = audit_ci_environment((probe,))

    assert len(findings) == 1
    assert "python -m tools" in findings[0]
    assert "without exposing the package" in findings[0]


def test_a_job_that_is_not_a_mapping_is_skipped(tmp_path: Path) -> None:
    """A malformed job entry is not a contract to check, and must not crash the gate."""
    probe = workflow(tmp_path, "odd.yml", "  odd: not-a-mapping\n")

    assert audit_ci_environment((probe,)) == []


def test_the_gate_runs_as_a_script() -> None:
    """The gate is reachable the way a pipeline reaches it, not only by import."""
    root = Path(__file__).resolve().parents[2]

    result = subprocess.run(
        [sys.executable, str(root / "tools/ci_environment_gate.py")],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "every job can run what it invokes" in result.stdout


@pytest.mark.parametrize("arguments,expected", [([], 0), (["--unknown-option"], 2)])
def test_script_entrypoint_enforces_cli_arguments(
    monkeypatch: pytest.MonkeyPatch, arguments: list[str], expected: int
) -> None:
    """The actual script validates arguments before reporting repository contracts."""
    script = Path(__file__).resolve().parents[2] / "tools/ci_environment_gate.py"
    monkeypatch.setattr(sys, "argv", [str(script), *arguments])
    monkeypatch.setattr(sys, "path", list(sys.path))
    with pytest.raises(SystemExit) as result:
        runpy.run_path(str(script), run_name="__main__")
    assert result.value.code == expected
