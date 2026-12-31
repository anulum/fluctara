# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Pytest module isolation
"""Exercise the optional state report through complete, isolated pytest runs."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from textwrap import dedent

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_TITLE = "Fluctara module state"


def _run(directory: Path, *args: str, report: bool = True) -> subprocess.CompletedProcess[str]:
    """Run the given files in order outside the repository's own fixture tree."""
    env = os.environ.copy()
    env.pop("PYTEST_ADDOPTS", None)
    env.pop("PYTEST_PLUGINS", None)
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    search = (str(_ROOT / "src"), str(_ROOT), env.get("PYTHONPATH"))
    env["PYTHONPATH"] = os.pathsep.join(filter(None, search))
    plugins = ["-p", "no:cacheprovider"]
    if report:
        plugins.extend(["-p", "tests.module_state"])
    return subprocess.run(
        [sys.executable, "-m", "pytest", *plugins, "-q", "--tb=no", *args],
        cwd=directory,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


@pytest.fixture
def ordered_tests(tmp_path: Path) -> Path:
    """Write a pair whose classification depends on which file runs first."""
    (tmp_path / "test_writer.py").write_text(
        dedent(
            """
            from fluctara.protocols import chronotype

            def test_remove_range():
                chronotype.MEQ_RANGES.pop(0)
            """
        ),
        encoding="utf-8",
    )
    (tmp_path / "test_reader.py").write_text(
        dedent(
            """
            from fluctara.protocols import chronotype

            def test_morning():
                assert chronotype.classify_meq(74) is chronotype.Chronotype.DEFINITE_MORNING
            """
        ),
        encoding="utf-8",
    )
    return tmp_path


def test_report_finds_writer_without_changing_outcome(ordered_tests: Path) -> None:
    """The reader fails only after the writer, with the diagnostic on or off."""
    paths = ("test_writer.py", "test_reader.py")
    ordinary = _run(ordered_tests, *paths, report=False)
    assert ordinary.returncode == pytest.ExitCode.TESTS_FAILED, ordinary
    assert "FAILED test_reader.py::test_morning" in ordinary.stdout
    assert _TITLE not in ordinary.stdout
    alone = _run(ordered_tests, "test_reader.py")
    assert alone.returncode == pytest.ExitCode.OK, alone
    assert _TITLE not in alone.stdout
    for order, expected in [
        (paths, pytest.ExitCode.TESTS_FAILED),
        (paths[::-1], pytest.ExitCode.OK),
    ]:
        run = _run(ordered_tests, *order)
        assert run.returncode == expected, run
        assert ("FAILED test_reader.py::test_morning" in run.stdout) == (order == paths)
        assert run.stdout.count(_TITLE) == 1
        assert "test_writer.py  mutated fluctara.protocols.chronotype.MEQ_RANGES" in run.stdout
        assert "test_reader.py  mutated" not in run.stdout


def test_fixture_restoration_and_imports_are_quiet(tmp_path: Path) -> None:
    """One baseline covers setup, multiple items and the last module finaliser."""
    (tmp_path / "test_restored.py").write_text(
        dedent(
            """
            import pytest
            from fluctara.protocols import chronotype

            @pytest.fixture(scope="module", autouse=True)
            def remove_range():
                first = chronotype.MEQ_RANGES.pop(0)
                yield
                chronotype.MEQ_RANGES.insert(0, first)

            def test_first():
                from fluctara import size_limits
                assert size_limits.MAX_EXPERIENCE_BYTES > 0

            def test_second():
                assert chronotype.classify_meq(74) is chronotype.Chronotype.NEITHER
            """
        ),
        encoding="utf-8",
    )
    run = _run(tmp_path, "test_restored.py")
    assert run.returncode == pytest.ExitCode.OK, run
    assert "2 passed" in run.stdout
    assert _TITLE not in run.stdout


def test_finaliser_changes_on_early_stop(tmp_path: Path) -> None:
    """Even with another item queued, -x still reports the first item's teardown."""
    (tmp_path / "test_stop.py").write_text(
        dedent(
            """
            import pytest
            from fluctara import size_limits
            from fluctara.protocols import chronotype

            @pytest.fixture
            def change_on_exit():
                yield
                size_limits.MAX_EXPERIENCE_BYTES = 1
                del chronotype.WAKE_OFFSETS
                chronotype._observation = "value hidden from the report"
                chronotype.PHASE_FREQUENCIES[chronotype.CircadianPhase.WAKE_TRANSITION][2].append(5)

            def test_stop(change_on_exit):
                pytest.fail("stop here")

            def test_later():
                pytest.fail("should not run")
            """
        ),
        encoding="utf-8",
    )
    run = _run(tmp_path, "-x", "test_stop.py")
    assert run.returncode == pytest.ExitCode.TESTS_FAILED, run
    assert "1 failed" in run.stdout
    assert "value hidden from the report" not in run.stdout
    assert [line for line in run.stdout.splitlines() if line.startswith("test_stop.py  ")] == [
        "test_stop.py  mutated fluctara.protocols.chronotype.PHASE_FREQUENCIES",
        "test_stop.py  removed fluctara.protocols.chronotype.WAKE_OFFSETS",
        "test_stop.py  added fluctara.protocols.chronotype._observation",
        "test_stop.py  rebound fluctara.size_limits.MAX_EXPERIENCE_BYTES",
    ]


def test_cycles_and_set_membership(tmp_path: Path) -> None:
    """Compare member identities without inspecting or formatting a custom value."""
    (tmp_path / "test_cycle.py").write_text(
        dedent(
            """
            import sys

            import fluctara
            from fluctara import size_limits

            class Reading:
                def __repr__(self):
                    raise AssertionError("unexpected repr")

                def __eq__(self, other):
                    raise AssertionError("unexpected comparison")

            fluctara.readings = [Reading(), {"a", "b"}]
            fluctara.readings.append(fluctara.readings)

            def test_replace_one():
                fluctara.readings[1].remove("a")
                fluctara.readings[1].add("c")
                del sys.modules[size_limits.__name__]
            """
        ),
        encoding="utf-8",
    )
    run = _run(tmp_path, "test_cycle.py")
    assert run.returncode == pytest.ExitCode.OK, run
    assert "test_cycle.py  mutated fluctara.readings" in run.stdout
    assert "test_cycle.py  unloaded fluctara.size_limits" in run.stdout


def test_catalogue_leaves_the_rest_manager_initialised(tmp_path: Path) -> None:
    """Outside the suite's restoring fixture, a catalogue read binds the real manager."""
    (tmp_path / "test_catalogue.py").write_text(
        dedent(
            """
            from fluctara.api.v1.devices import get_catalog

            def test_read_catalogue():
                assert get_catalog()["devices"]
            """
        ),
        encoding="utf-8",
    )
    run = _run(tmp_path, "test_catalogue.py")
    assert run.returncode == pytest.ExitCode.OK, run
    assert "test_catalogue.py  rebound fluctara.api.v1.devices._manager" in run.stdout
