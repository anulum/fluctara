# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Scoped strict-import gate integration
"""Exercise missing-import rejection through the actual gate and mypy process."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_scoped_gate_refuses_an_unresolved_production_import(tmp_path: Path) -> None:
    """A missing application module must not inherit third-party exemptions."""
    source = tmp_path / "canonical.py"
    # Mutate a real production module: preserve its behavior and style, but add
    # one unavailable import. An alias prevents an unused-import lint failure
    # from substituting for the strict-import property under test.
    shutil.copy2(ROOT / "src/fluctara/canonical.py", source)
    content = source.read_text()
    content = content.replace(
        "from __future__ import annotations",
        "from __future__ import annotations\n\n"
        "import fluctara_missing_review_dependency as fluctara_missing_review_dependency",
    )
    source.write_text(content)
    result = subprocess.run(
        [sys.executable, str(ROOT / "tools/scoped_gate.py"), "--fix", str(source)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "FAIL  mypy" in result.stdout
    assert "fluctara_missing_review_dependency" in result.stdout
    assert "import-not-found" in result.stdout
