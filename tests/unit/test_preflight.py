# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Local CI Preflight
"""The preflight tool is the local mirror of the CI gate chain.

If its gate list drifts from ci.yml, or its fail-fast/flag logic breaks, a
push discovers in CI what should have been caught locally. These tests pin
the gate roster against the CI contract. Failure-order tests use controlled
subprocess results; environment sanitisation crosses a real subprocess boundary.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from coverage.results import should_fail_under

# The maintenance tools live at the repository root, outside the installed
# ``fluctara`` package; ``[tool.pytest.ini_options] pythonpath`` makes it importable.
from tools import preflight

_REPO_ROOT = Path(__file__).resolve().parents[2]
_COMBINED_GATE = re.compile(
    r"^\s*coverage report --show-missing --precision=(?P<precision>\d+) "
    r"--fail-under=(?P<floor>\d+\.\d+)\s*$",
    re.MULTILINE,
)
_UNIT_LANE_GATE = re.compile(
    r"^\s*coverage report --data-file=\.coverage-unit-lanes --format=total "
    r"--precision=(?P<precision>\d+) --fail-under=(?P<floor>\d+\.\d+)\s*$",
    re.MULTILINE,
)


def _fake_run(record: list[dict[str, Any]], returncodes: dict[str, int] | None = None) -> Any:
    """Build a subprocess.run stand-in that records calls and fakes exit codes.

    ``returncodes`` maps a substring of the joined command to the exit code it
    should produce; unmatched commands succeed.
    """

    def run(
        cmd: Any,
        cwd: Any = None,
        capture_output: Any = None,
        text: Any = None,
        env: Any = None,
        check: Any = None,
    ) -> Any:
        """Record the command and return the configured exit code."""
        joined = " ".join(str(part) for part in cmd)
        rc = 0
        for needle, code in (returncodes or {}).items():
            if needle in joined:
                rc = code
                break
        record.append({"cmd": joined, "cwd": cwd, "env": env, "rc": rc})
        return SimpleNamespace(returncode=rc, stdout="tail line\n", stderr="err line\n")

    return run


def test_atlas_builds_in_a_fresh_private_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run the real Pages gates twice without clobbering an existing ZIP."""
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    existing = tmp_path / "research-atlas.zip"
    existing.write_bytes(b"existing archive")
    gates = [gate for gate in preflight.STATIC_GATES if gate[0].startswith("Atlas ")]
    assert [name for name, _, _ in gates] == ["Atlas sections", "Atlas pages", "Atlas archive"]
    for gate in [*gates, gates[-1]]:
        assert preflight.run_gate(*gate)
    assert gates[-1][1][-1] == "${RUNNER_TEMP}/research-atlas.zip"
    assert list(tmp_path.iterdir()) == [existing]
    assert existing.read_bytes() == b"existing archive"


class TestGateRoster:
    """The static gate list must mirror the ci.yml gate chain."""

    def test_static_gates_cover_the_ci_chain(self) -> None:
        """Every static CI gate has a local counterpart, including actionlint with ShellCheck."""
        names = {name for name, _, _ in preflight.STATIC_GATES}
        assert {
            "CI workflow modularity",
            "CI command parity",
            "actionlint",
            "ruff check",
            "ruff format",
            "mypy (whole tree)",
            "bandit (medium+)",
        } <= names
        actionlint = next(cmd for name, cmd, _ in preflight.STATIC_GATES if name == "actionlint")
        assert actionlint == ["actionlint"]

    def test_pytest_gate_matches_ci_flags(self) -> None:
        """The suite gate runs every test file, TestClient e2e included, except browser files."""
        _, cmd, _ = preflight.PYTEST_GATE
        joined = " ".join(cmd)
        assert "tests/" in cmd
        assert "--ignore=tests/e2e/" not in cmd
        assert "--timeout=600" in joined
        for gate in (preflight.PYTEST_GATE, preflight.COVERAGE_GATE):
            ignored = [
                part.removeprefix("--ignore=") for part in gate[1] if part.startswith("--ignore=")
            ]
            assert ignored == list(preflight.BROWSER_TEST_FILES)

    def test_browser_files_are_the_files_the_ci_browser_job_runs(self) -> None:
        """The browser gate runs exactly the CI browser-smoke command's files and flags."""
        workflow = (_REPO_ROOT / ".github" / "workflows" / "ci-product-validation.yml").read_text()
        # Join backslash continuations first, as the shell (and the command-parity audit) does.
        joined = re.sub(r"\\\n\s*", " ", workflow)
        command = next(line for line in joined.splitlines() if "pytest tests/e2e/" in line)
        files = [
            *preflight.BROWSER_TEST_FILES,
            *preflight.BROWSER_QUALIFICATION_FILES,
            *preflight.NIFTI_TEST_FILES,
        ]
        assert re.findall(r"tests/(?:e2e|unit)/\w+\.py", command) == files
        _, cmd, _ = preflight.BROWSER_GATE
        assert cmd[3:] == [*files, "-q", "-rs", "--timeout=600"]
        assert "--timeout=600" in command and "-rs" in command

    def test_browser_files_are_the_e2e_files_that_drive_a_browser(self) -> None:
        """A new browser test must join the list; a TestClient e2e file must not."""
        driving = sorted(
            f"tests/e2e/{path.name}"
            for path in (_REPO_ROOT / "tests" / "e2e").glob("test_*.py")
            if "playwright" in path.read_text()
        )
        assert driving == sorted(preflight.BROWSER_TEST_FILES)

    def test_coverage_gate_carries_the_ci_floor(self) -> None:
        """The coverage gate enforces the CI unit-lane floor at two decimals."""
        _, cmd, _ = preflight.COVERAGE_GATE
        assert "--cov-fail-under=99.81" in cmd
        assert "--cov-precision=2" in cmd


class TestCoverageFloorAgreement:
    """Local and hosted coverage floors must compare the same number the same way."""

    @staticmethod
    def _combined_ci_gate() -> tuple[int, float]:
        """Return the precision and floor of the whole-package CI coverage report."""
        workflow = (_REPO_ROOT / ".github" / "workflows" / "ci-coverage-evidence.yml").read_text()
        matches = list(_COMBINED_GATE.finditer(workflow))
        assert len(matches) == 1, "expected exactly one whole-package coverage report"
        return int(matches[0]["precision"]), float(matches[0]["floor"])

    @staticmethod
    def _unit_lane_ci_gate() -> tuple[int, float]:
        """Return the precision and floor of the CI report on the unit shards alone."""
        workflow = (_REPO_ROOT / ".github" / "workflows" / "ci-coverage-evidence.yml").read_text()
        matches = list(_UNIT_LANE_GATE.finditer(workflow))
        assert len(matches) == 1, "expected exactly one unit-lane coverage report"
        return int(matches[0]["precision"]), float(matches[0]["floor"])

    @staticmethod
    def _project_report_config() -> dict[str, Any]:
        """Return ``[tool.coverage.report]`` from ``pyproject.toml``."""
        with (_REPO_ROOT / "pyproject.toml").open("rb") as handle:
            report: dict[str, Any] = tomllib.load(handle)["tool"]["coverage"]["report"]
        return report

    def test_project_config_matches_the_combined_ci_gate(self) -> None:
        """The coverage precision and floor in pyproject equal the combined CI report's."""
        precision, floor = self._combined_ci_gate()
        report = self._project_report_config()
        assert report["precision"] == precision
        assert report["fail_under"] == floor

    def test_preflight_flags_match_the_unit_lane_ci_gate(self) -> None:
        """The preflight coverage flags equal the CI unit-lane report's precision and floor.

        The local run is the suite of the fourteen unit shards; the combined floor
        also counts the PostgreSQL, Studio and Rust runtime lanes, so it can only
        be equal or higher.
        """
        precision, floor = self._unit_lane_ci_gate()
        _, cmd, _ = preflight.COVERAGE_GATE
        assert f"--cov-precision={precision}" in cmd
        assert f"--cov-fail-under={floor:.2f}" in cmd
        assert floor <= self._combined_ci_gate()[1]

    def test_configured_precision_compares_the_exact_total(self) -> None:
        """The configured precision gives the exact verdict at every total near the floor.

        Before coverage.py 7.17.1, precision 0 rounded the total before comparing:
        under the former 97.00 floor 96.97 % rounded up to 97 and passed locally
        while CI rejected it. The locked version compares at no fewer decimals than
        the floor carries, so the verdict no longer hangs on that rounding; the
        configured precision must still carry every decimal of the floor, because
        it is also the precision the report prints the total at.
        """
        report = self._project_report_config()
        floor = report["fail_under"]
        precision = report["precision"]
        floor_decimals = -int(Decimal(str(floor)).as_tuple().exponent)
        assert precision >= floor_decimals
        assert should_fail_under(floor - 0.01, floor, precision)
        assert not should_fail_under(floor, floor, precision)
        # A floor of 100 leaves no total above it.
        near = [round(floor + step / 100, 2) for step in range(-50, 51)]
        near = [total for total in near if total <= 100]
        assert all(should_fail_under(total, floor, precision) == (total < floor) for total in near)

    def test_rust_gates_run_in_the_workspace(self) -> None:
        """Cargo gates run inside the Rust workspace."""
        for _, _, cwd in preflight.RUST_GATES:
            assert cwd == preflight._RUST_WORKSPACE


class TestRunGate:
    """One gate command: its result, printed output and environment."""

    def test_pass_returns_true_and_prints_pass(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A zero exit is a pass."""
        record: list[dict[str, Any]] = []
        monkeypatch.setattr(subprocess, "run", _fake_run(record))
        assert preflight.run_gate("demo", ["true"], preflight.ROOT) is True
        assert "PASS  demo" in capsys.readouterr().out

    def test_fail_returns_false_and_prints_output_tail(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A non-zero exit fails and prints the tail of both streams."""
        record: list[dict[str, Any]] = []
        monkeypatch.setattr(subprocess, "run", _fake_run(record, {"false": 1}))
        assert preflight.run_gate("demo", ["false"], preflight.ROOT) is False
        out = capsys.readouterr().out
        assert "FAIL  demo" in out
        assert "tail line" in out
        assert "err line" in out

    def test_forbidden_skips_fail_a_passing_run(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A browser run that passes with skipped tests fails, as in CI."""

        def skipping_run(cmd: Any, **_: Any) -> Any:
            """Return a passing pytest result that reports a skip."""
            return SimpleNamespace(returncode=0, stdout="84 passed, 1 skipped in 70s\n", stderr="")

        monkeypatch.setattr(subprocess, "run", skipping_run)
        assert preflight.run_gate("browser", ["pytest"], preflight.ROOT, forbid_skips=True) is False
        assert "FAIL  browser" in capsys.readouterr().out
        assert preflight.run_gate("plain", ["pytest"], preflight.ROOT) is True
        assert "tests were skipped" not in capsys.readouterr().out

    def test_forbidden_skips_pass_a_run_without_skips(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Only the word skipped in the pytest output counts."""

        def clean_run(cmd: Any, **_: Any) -> Any:
            """Return a passing pytest result without skips."""
            return SimpleNamespace(returncode=0, stdout="85 passed in 71s\n", stderr="")

        monkeypatch.setattr(subprocess, "run", clean_run)
        assert preflight.run_gate("browser", ["pytest"], preflight.ROOT, forbid_skips=True) is True
        assert "PASS  browser" in capsys.readouterr().out

    def test_fail_with_silent_command_prints_no_tail(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A failing command without output prints only the verdict."""

        def silent_run(
            cmd: Any,
            cwd: Any = None,
            capture_output: Any = None,
            text: Any = None,
            env: Any = None,
            check: Any = None,
        ) -> Any:
            """Return a failing result with no output."""
            return SimpleNamespace(returncode=1, stdout="  \n", stderr="")

        monkeypatch.setattr(subprocess, "run", silent_run)
        assert preflight.run_gate("demo", ["false"], preflight.ROOT) is False
        out = capsys.readouterr().out
        assert "FAIL  demo" in out
        assert "tail line" not in out

    def test_session_vars_are_stripped_from_a_real_gate_subprocess(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        """Host database and signing variables never reach a gate subprocess."""
        for var in preflight._SESSION_VARS:
            monkeypatch.setenv(var, "/tmp/leaked.db")
        monkeypatch.setenv("UNRELATED_VAR", "kept")
        report = tmp_path / "subprocess-env.json"
        script = (
            "import json, os, pathlib, sys; "
            "pathlib.Path(sys.argv[1]).write_text(json.dumps(dict(os.environ)))"
        )

        assert preflight.run_gate(
            "environment sanitisation",
            [sys.executable, "-c", script, str(report)],
            preflight.ROOT,
        )
        env = json.loads(report.read_text())

        for var in preflight._SESSION_VARS:
            assert var not in env
        assert env["UNRELATED_VAR"] == "kept"


class TestMain:
    """The gate chain: order, fail-fast, flags and optional Rust gates."""

    @pytest.fixture(autouse=True)
    def _no_cargo(self, monkeypatch: Any) -> Any:
        """Default each test to a cargo-less host; tests opt back in."""
        monkeypatch.setattr(shutil, "which", lambda _: None)

    def _run(
        self, monkeypatch: Any, argv: list[str], returncodes: dict[str, int] | None = None
    ) -> Any:
        record: list[dict[str, Any]] = []
        monkeypatch.setattr(subprocess, "run", _fake_run(record, returncodes))
        monkeypatch.setattr(sys, "argv", ["tools/preflight.py", *argv])
        return preflight.main(), record

    def test_all_pass_returns_zero_and_reports_all_clear(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """With every gate passing the chain exits zero and ends with the browser gate."""
        rc, record = self._run(monkeypatch, [])
        assert rc == 0
        assert "ALL CLEAR" in capsys.readouterr().out
        # Static and focused gates followed by the plain pytest and browser gates.
        assert len(record) == len(preflight.STATIC_GATES) + len(preflight.PYTHON_RIGOUR_GATES) + 2
        assert record[-1]["cmd"].endswith("--timeout=600")

    def test_first_failure_blocks_and_stops_the_chain(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The first failing gate stops the chain."""
        # Nothing after the selected failing gate may run.
        rc, record = self._run(monkeypatch, [], {"ruff check": 1})
        assert rc == 1
        assert "BLOCKED: ruff check" in capsys.readouterr().out
        expected = [name for name, _, _ in preflight.STATIC_GATES]
        assert len(record) == expected.index("ruff check") + 1

    def test_no_tests_flag_skips_the_pytest_gate(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """--no-tests runs no pytest gate."""
        rc, record = self._run(monkeypatch, ["--no-tests"])
        assert rc == 0
        assert not any("pytest" in call["cmd"] for call in record)
        assert not any("run_notebook_examples.py" in call["cmd"] for call in record)

    def test_coverage_flag_swaps_in_the_coverage_gate(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """--coverage replaces the suite gate and keeps the browser gate."""
        rc, record = self._run(monkeypatch, ["--coverage"])
        assert rc == 0
        pytest_calls = [call["cmd"] for call in record if "pytest" in call["cmd"]]
        assert len(pytest_calls) == 4
        assert "--randomly-seed=default" in pytest_calls[0]
        assert "--doctest-modules" in pytest_calls[1]
        assert "--cov-fail-under=99.81" in pytest_calls[2]
        assert pytest_calls[3].endswith("--timeout=600")

    def test_cargo_present_appends_the_rust_gates(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """With cargo on PATH the fmt and clippy gates run; tests stay skipped with --no-tests."""
        monkeypatch.setattr(shutil, "which", lambda _: "/usr/bin/cargo")
        rc, record = self._run(monkeypatch, ["--no-tests"])
        assert rc == 0
        joined = [call["cmd"] for call in record]
        assert any("cargo fmt" in cmd for cmd in joined)
        assert any("cargo clippy" in cmd for cmd in joined)
        assert not any("cargo test" in cmd for cmd in joined)
        assert "no cargo" not in capsys.readouterr().out
