# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Measured floor proposals
"""Verify real log parsing and patch application without editing the checkout."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from tools.coverage_ratchet import ROOT, evidence, measurements, proposal

# Exact local interrogate -v output at faf0a02a, and local SQLite coverage.py reports.
DOCS = "| TOTAL  | 17653 | 1917 | 15736 |  89.1% |"
COUNTS = "FLUCTARA_COVERAGE unit 481/2424\nFLUCTARA_COVERAGE combined 800/3068\n"


def test_exact_counts_and_legacy_rounded_github_logs() -> None:
    """The two-decimal and one-decimal totals of CI 50547752870 cannot prove a raise."""
    assert measurements(COUNTS, DOCS) == {"unit": "19.84", "combined": "26.07", "docs": "89.140655"}
    old_coverage = """2026-12-19T23:03:06.1123282Z 99.77
2026-12-19T23:04:15.1455451Z TOTAL  132669     42  30656     36  99.95%"""
    old_lint = "2026-12-19T22:28:06.6574797Z RESULT: PASSED (minimum: 88.982712%, actual: 89.1%)"
    for coverage, lint in [
        (old_coverage, DOCS),
        (COUNTS, old_lint),
        (COUNTS * 2, DOCS),
        (COUNTS, DOCS.replace("1917", "1918")),
        (COUNTS.replace("481", "3000"), DOCS),
    ]:
        with pytest.raises(ValueError):
            measurements(coverage, lint)


def test_count_report_matches_real_coverage(tmp_path: Path) -> None:
    """Run the installed coverage tool on real comparisons with one untaken branch."""
    source = tmp_path / "sample.py"
    source.write_text("import sys\nif len(sys.argv) > 1:\n    print(sys.argv[1])\n")

    for args in (["run", "--branch", "sample.py"], ["json"]):
        subprocess.run([sys.executable, "-m", "coverage", *args], cwd=tmp_path, check=True)
    report = tmp_path / "coverage.json"
    assert evidence(report, "combined") == "FLUCTARA_COVERAGE combined 3/5"
    data = json.loads(report.read_text())
    data["totals"]["covered_branches"] = -1
    report.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="invalid coverage totals"):
        evidence(report, "unit")


def test_proposed_patch_applies_without_editing_sources() -> None:
    """Allow a future perfect checkout and reject every proposed decrease."""
    assert proposal(ROOT, dict.fromkeys(("docs", "combined", "unit"), "0.00")) == ""
    patch = proposal(ROOT, {"docs": "100.000000", "combined": "100.00", "unit": "100.00"})
    if patch:
        subprocess.run(
            ["git", "apply", "--check", "-"], input=patch, text=True, cwd=ROOT, check=True
        )
        assert "fail-under=0 " not in "\n".join(
            line for line in patch.splitlines() if line.startswith("+")
        )
