# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public Python documentation and signature checks
"""Require NumPy docstrings and verify documented signatures against Python definitions."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory


def _measure(label: str, command: list[str], pattern: str) -> int:
    """Report each finding and reject tool failures even without recognisable output."""
    with TemporaryDirectory() as isolated:
        result = subprocess.run(command, cwd=isolated, text=True, capture_output=True, check=False)
    output = result.stdout + result.stderr
    count = len(re.findall(pattern, output, flags=re.MULTILINE))
    print(f"{label} = {count}")
    if result.returncode or count:
        print(output.strip())
        return 1
    return 0


def check(source: Path) -> int:
    """Check every Python module, including files hidden by local ignore settings."""
    modules = sorted(source.resolve().rglob("*.py"))
    if not modules:
        raise ValueError(f"No Python modules under {source}")
    for module in modules:
        if re.search(r"(?im)#.*\bnoqa\s*:.*\bDOC\d", module.read_text(encoding="utf-8")):
            raise ValueError(f"Suppressed pydoclint check in {module}")
    paths = [str(module) for module in modules]
    ruff = [
        "ruff",
        "check",
        "--isolated",
        "--ignore-noqa",
        "--no-cache",
        "--target-version",
        "py314",
        "--output-format",
        "concise",
        "--select",
    ]
    missing = _measure("Missing public docstrings", [*ruff, "D1", *paths], r": D1\d\d ")
    style = _measure(
        "NumPy style",
        [*ruff, "D2,D3,D4", "--config", 'lint.pydocstyle.convention="numpy"', *paths],
        r": D[234]\d\d ",
    )
    # Interrogate counts constructors separately. Check their own documentation
    # when supplied, otherwise pydoclint checks the class against __init__.
    signatures = _measure(
        "Signature and contract mismatches",
        [
            "pydoclint",
            "--quiet",
            "--style",
            "numpy",
            "--allow-init-docstring",
            "True",
            "--show-filenames-in-every-violation-message",
            "True",
            *paths,
        ],
        r"^.+:\d+: DOC\d{3}:",
    )
    return max(missing, style, signatures)


if __name__ == "__main__":
    raise SystemExit(check(Path(__file__).resolve().parents[1] / "src/fluctara"))
