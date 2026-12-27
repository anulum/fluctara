# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Minimal frame installation
"""Run device checks in a child with just the frame schema and its dependencies."""

from __future__ import annotations

import os
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path


def run_frame_script(tmp_path: Path, script: str, *args: str) -> None:
    """Expose installed schema packages without inheriting optional drivers or engines."""
    import coverage

    for name in (
        "pydantic",
        "pydantic_core",
        "typing_extensions",
        "typing_inspection",
        "annotated_types",
    ):
        spec = find_spec(name)
        assert spec is not None and spec.origin is not None
        source = Path(spec.origin)
        if source.name == "__init__.py":
            source = source.parent
        (tmp_path / source.name).symlink_to(source, target_is_directory=source.is_dir())

    source_root = Path(__file__).resolve().parents[1] / "src"
    env = {**os.environ, "PYTHONPATH": os.pathsep.join((str(source_root), str(tmp_path)))}
    command = [sys.executable, "-B", "-P", "-S"]
    measured = coverage.Coverage.current()
    if measured is not None:
        (tmp_path / "coverage").symlink_to(Path(coverage.__file__).parent, target_is_directory=True)
        env["COVERAGE_FILE"] = str(measured.get_option("run:data_file"))
        command.extend(["-m", "coverage", "run", "--parallel-mode"])
    result = subprocess.run(
        [*command, script, *args], env=env, capture_output=True, text=True, timeout=120
    )
    assert result.returncode == 0, result.stderr
    assert not result.stderr
