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
the store it exercises reported 28 % coverage.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _shard_roots() -> list[str]:
    """Return the directories every shard selection searches for test modules.

    The workflow selects modules in several places (the shard verifier, the plain
    suite shards and the coverage shards); all of them must search the same roots.
    """
    workflow = (ROOT / ".github" / "workflows" / "ci-unit-quality.yml").read_text(encoding="utf-8")
    found: list[str] = re.findall(r"find (.+?) -name 'test_\*\.py'", workflow)
    assert found, "no shard module selection found"
    assert len(set(found)) == 1, found
    return found[0].split()


def _tracked_test_modules() -> list[str]:
    """Return every tracked ``test_*.py`` module under ``tests/``."""
    listed = subprocess.run(
        ["git", "ls-files", "tests"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    return [path for path in listed if Path(path).name.startswith("test_") and path.endswith(".py")]


def test_the_shards_select_every_test_module() -> None:
    """Each tracked test module lies under a directory the shards search."""
    roots = _shard_roots()
    modules = _tracked_test_modules()
    assert len(modules) > 1000
    unmeasured = [
        path for path in modules if not any(path.startswith(f"{root}/") for root in roots)
    ]
    assert unmeasured == []


def test_test_modules_live_in_their_kind_directories() -> None:
    """Test modules sit in unit, integration or e2e, not loose at the top of tests/."""
    loose = [path for path in _tracked_test_modules() if path.count("/") == 1]
    assert loose == []
