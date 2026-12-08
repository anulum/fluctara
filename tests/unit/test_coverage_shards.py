# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The coverage shards measure every test module
"""Keep every repository test module inside the coverage shards' file selection.

The shards used to select ``tests/unit``, ``tests/integration`` and ``tests/e2e`` only,
so ``tests/test_cosmic_lab.py`` ran in the plain suite but never in a measured run, and
the store it exercises reported 28 % coverage. The shards now run the module lists
that ``tools/ci_test_shards.py`` plans from one inventory, so the inventory must hold
every tracked test module and no shard may select modules on its own.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from tools.ci_test_shards import NON_PYTEST_TEST_DIRS, discover

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"


def _tracked_test_files() -> list[str]:
    """Return every tracked ``tests/`` file named like a test module."""
    listed = subprocess.run(
        ["git", "ls-files", "tests"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    return [
        path
        for path in listed
        if path.endswith(".py")
        and (Path(path).name.startswith("test_") or Path(path).name.endswith("_test.py"))
    ]


def _tracked_test_modules() -> list[str]:
    """Return every tracked module under ``tests/`` that pytest collects by name.

    Modules under :data:`tools.ci_test_shards.NON_PYTEST_TEST_DIRS` run in another workflow.
    """
    return [path for path in _tracked_test_files() if not path.startswith(NON_PYTEST_TEST_DIRS)]


def test_the_shards_select_every_test_module() -> None:
    """Each tracked test module is in the inventory the shard planner divides."""
    modules = _tracked_test_modules()
    assert len(modules) > 1000
    assert sorted(set(modules) - set(discover(ROOT))) == []


def test_only_the_site_unittest_modules_stay_outside_the_shards() -> None:
    """The tracked modules the planner leaves out are exactly the site's unittest modules."""
    left_out = sorted(set(_tracked_test_files()) - set(discover(ROOT)))
    assert left_out
    assert all(path.startswith(NON_PYTEST_TEST_DIRS) for path in left_out)
    assert NON_PYTEST_TEST_DIRS == ("tests/website/",)


def test_every_suite_shard_runs_the_planned_module_list() -> None:
    """The suite and coverage shards read their modules from the plan, not from a search.

    A second selection beside the planner could drift from it and leave a module
    unmeasured, so no shard job may search the test tree itself.
    """
    for name in ("ci-unit-quality.yml", "ci-compiler-ffi.yml"):
        workflow = (WORKFLOWS / name).read_text(encoding="utf-8")
        assert "find tests" not in workflow, name
        assert "python tools/ci_test_shards.py plan " in workflow, name
        assert 'mapfile -t FILES < "shard-plan/$LANE/shard-$SHARD.txt"' in workflow, name


def test_test_modules_live_in_their_kind_directories() -> None:
    """Test modules sit in unit, integration or e2e, not loose at the top of tests/."""
    loose = [path for path in _tracked_test_modules() if path.count("/") == 1]
    assert loose == []
