#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Exact coverage evidence and local floor proposals
"""Run python tools/coverage_ratchet.py from a clean checkout of the latest green main.

The command reads GitHub Actions via authenticated gh and prints a unified diff.
Review with git apply --check before applying. No commits or pushes are made.
The CI-only counts command emits exact coverage.py totals without rounded percentages.
"""

from __future__ import annotations

import difflib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO = "anulum/fluctara"
ROOT = Path(__file__).resolve().parents[1]
GATE = ".github/workflows/ci-coverage-evidence.yml"
NUMBER = r"[0-9]{1,3}\.[0-9]{2}"


def _percentage(covered: int, total: int, digits: int) -> str:
    """Truncate the exact fraction to the gate precision with integer arithmetic."""
    if not 0 <= covered <= total or total == 0:
        raise ValueError("invalid coverage counts")
    scale = 10**digits
    whole, fraction = divmod(covered * 100 * scale // total, scale)
    return f"{whole}.{fraction:0{digits}d}"


def evidence(report: Path, lane: str) -> str:
    """Encode coverage.py statement and branch counts from a single lane."""
    totals = json.loads(report.read_text(encoding="utf-8"))["totals"]
    covered = total = 0
    for hit, size in (("covered_lines", "num_statements"), ("covered_branches", "num_branches")):
        n, d = totals[hit], totals[size]
        if type(n) is not int or type(d) is not int or not 0 <= n <= d:
            raise ValueError("invalid coverage totals")
        covered += n
        total += d
    if not total:
        raise ValueError("empty coverage report")
    return f"FLUCTARA_COVERAGE {lane} {covered}/{total}"


def _single(pattern: str, text: str) -> re.Match[str]:
    """Reject missing, stale or ambiguous evidence."""
    matches = list(re.finditer(pattern, text, re.MULTILINE))
    if len(matches) != 1:
        raise ValueError(f"expected one match for {pattern}, got {len(matches)}")
    return matches[0]


def measurements(coverage_log: str, lint_log: str) -> dict[str, str]:
    """Read the two exact CI totals and the package-wide Interrogate table."""
    values = {}
    for lane in ("combined", "unit"):
        match = _single(rf"(?:^| )FLUCTARA_COVERAGE {lane} (\d+)/(\d+) *$", coverage_log)
        values[lane] = _percentage(int(match[1]), int(match[2]), 2)
    total, missing, documented = map(
        int,
        _single(
            r"\| TOTAL +\| +(\d+) +\| +(\d+) +\| +(\d+) +\| +[\d.]+% +\| *$",
            lint_log,
        ).groups(),
    )
    if missing + documented != total:
        raise ValueError("inconsistent Interrogate counts")
    values["docs"] = _percentage(documented, total, 6)
    return values


def _replace(text: str, pattern: str, old: str, new: str, count: int) -> str:
    """Require all dependent gates to agree before producing any patch."""
    result, changed = re.subn(
        pattern.replace("VALUE", re.escape(old)), lambda m: m[0].replace(old, new), text
    )
    if changed != count:
        raise ValueError(f"expected {count} occurrences of {pattern}, found {changed}")
    return result


def proposal(root: Path, values: dict[str, str]) -> str:
    """Return a patch for the measured gates, their parity checks and published metrics."""
    project = (root / "pyproject.toml").read_text(encoding="utf-8")
    workflow = (root / GATE).read_text(encoding="utf-8")
    old = {
        "docs": _single(r"^fail_under = (\d{1,3}\.\d{6})$", project)[1],
        "combined": _single(rf"^fail_under = ({NUMBER})$", project)[1],
        "unit": _single(
            rf"^ +coverage report --data-file=\.coverage-unit-lanes .*--fail-under=({NUMBER})$",
            workflow,
        )[1],
    }
    edits = [
        ("docs", "pyproject.toml", r"(?m)^fail_under = VALUE$", 1),
        ("docs", "CONTRIBUTING.md", r"\(VALUE%\)", 1),
        ("combined", "pyproject.toml", r"(?m)^fail_under = VALUE$", 1),
        ("combined", GATE, r"enforce the VALUE% floor", 1),
        ("combined", GATE, r"show-missing --precision=2 --fail-under=VALUE\b", 1),
        ("combined", ".github/workflows/ci-unit-quality.yml", r"VALUE %|fail_under=VALUE\b", 3),
        ("combined", "tools/ci_command_parity.json", r"VALUE combined", 1),
        ("combined", "docs/sphinx/index.rst", r"metric:coverage_floor\| replace:: VALUE %", 1),
        ("unit", GATE, r"format=total --precision=2 --fail-under=VALUE\b", 1),
        ("unit", "tools/preflight.py", r"--cov-fail-under=VALUE\b", 1),
        ("unit", "tests/unit/test_preflight.py", r"--cov-fail-under=VALUE\b", 2),
        ("unit", "tools/ci_command_parity.json", r"--cov-fail-under=VALUE\b|VALUE unit-lane", 2),
        ("unit", "README.md", r"unit shards to VALUE %", 1),
        ("unit", "CONTRIBUTING.md", r"VALUE % unit-lane", 1),
    ]
    for path, count in (("README.md", 5), ("VALIDATION.md", 1), ("docs/manual/index.md", 1)):
        edits.append(("combined", path, r"metric:coverage_floor -->VALUE %", count))
    original: dict[str, str] = {}
    proposed: dict[str, str] = {}
    for lane, name, pattern, count in edits:
        if name not in original:
            original[name] = proposed[name] = (root / name).read_text(encoding="utf-8")
        value = max(old[lane], values[lane], key=float)
        proposed[name] = _replace(proposed[name], pattern, old[lane], value, count)
    return "".join(
        line
        for name, before in original.items()
        for line in difflib.unified_diff(
            before.splitlines(True), proposed[name].splitlines(True), f"a/{name}", f"b/{name}"
        )
    )


def _gh(*args: str) -> str:
    """Read run metadata or logs without changing the remote."""
    return subprocess.check_output(["gh", *args], cwd=ROOT, text=True)


def _job_log(jobs: list[dict[str, Any]], name: str) -> str:
    """Download exactly one successful job from the selected run."""
    (job,) = [item for item in jobs if item["name"] == name and item["conclusion"] == "success"]
    return _gh(
        "api",
        "--allow-escape-sequences",
        f"repos/{REPO}/actions/jobs/{int(job['databaseId'])}/logs",
    )


def main() -> None:
    """Emit evidence in CI or propose local changes for the latest green main commit."""
    if sys.argv[1:] == ["counts"]:
        for lane in ("unit", "combined"):
            print(evidence(Path(f"coverage-{lane}.json"), lane))
        return
    if sys.argv[1:]:
        raise SystemExit("usage: coverage_ratchet.py [counts]")
    (run,) = json.loads(
        _gh(
            "run",
            "list",
            "-R",
            REPO,
            "-w",
            "ci.yml",
            "-b",
            "main",
            "-e",
            "push",
            "-s",
            "success",
            "-L",
            "1",
            "--json",
            "databaseId,headSha",
        )
    )
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if run["headSha"] != sha or subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT):
        raise SystemExit(f"require clean green main at {run['headSha']}")
    run_id = str(int(run["databaseId"]))
    data = json.loads(_gh("run", "view", run_id, "-R", REPO, "--json", "jobs,headSha,conclusion"))
    if data["headSha"] != sha or data["conclusion"] != "success":
        raise SystemExit("run changed while retrieving evidence")
    values = measurements(
        _job_log(data["jobs"], "coverage-evidence / coverage-gate"),
        _job_log(data["jobs"], "static-analysis / python-lint"),
    )
    print(f"CI {run_id} {sha} {values}", file=sys.stderr)
    sys.stdout.write(proposal(ROOT, values))


if __name__ == "__main__":
    main()
