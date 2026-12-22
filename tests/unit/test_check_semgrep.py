# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The Semgrep comparison accepts only reviewed findings
"""The Semgrep comparison refuses a new finding, one match too many and a stale entry."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from tools import check_semgrep

ROOT = Path(__file__).resolve().parents[2]
REVIEWED: dict[str, Any] = json.loads(check_semgrep.REVIEWED.read_text(encoding="utf-8"))


def _scan(*matches: tuple[str, str, int], errors: tuple[str, ...] = ()) -> dict[str, Any]:
    """Build a report in the engine's form from ``(rule, path, line)`` matches."""
    return {
        "results": [
            {"check_id": rule, "path": path, "start": {"line": line}}
            for rule, path, line in matches
        ],
        "errors": [{"path": path, "message": f"Timeout on {path}\n"} for path in errors],
        "paths": {"scanned": ["a.py"]},
    }


def _reviewed_scan() -> dict[str, Any]:
    """Return a report that holds exactly the reviewed findings of this repository."""
    return _scan(
        *(
            (entry["rule"], entry["path"], line)
            for entry in REVIEWED["findings"]
            for line in range(entry["count"])
        )
    )


def test_exactly_the_reviewed_findings_pass() -> None:
    """A rule that does not apply here is left out of the comparison."""
    scan = _reviewed_scan()
    for rule in REVIEWED["rules_that_do_not_apply"]:
        scan["results"].append({"check_id": rule, "path": "src/new.py", "start": {"line": 1}})
    assert check_semgrep.problems(scan, REVIEWED) == []


def test_a_new_finding_and_one_match_too_many_are_named_with_their_lines() -> None:
    """The report says where to look and how many matches were reviewed."""
    entry = REVIEWED["findings"][0]
    scan = _reviewed_scan()
    scan["results"] += _scan(("new.rule", "src/x.py", 7), (entry["rule"], entry["path"], 99))[
        "results"
    ]
    lines = [*range(entry["count"]), 99]
    assert sorted(check_semgrep.problems(scan, REVIEWED)) == sorted(
        [
            "src/x.py:[7]: new.rule matches 1 times, 0 reviewed",
            f"{entry['path']}:{lines}: {entry['rule']} matches {entry['count'] + 1} times, "
            f"{entry['count']} reviewed",
        ]
    )


def test_an_entry_that_no_longer_matches_is_refused_unless_the_file_was_unfinished() -> None:
    """The list follows the code, but a rule that ran out of time proves nothing."""
    reviewed = {
        "rules_that_do_not_apply": {},
        "findings": [{"rule": "r", "path": "a.py", "count": 2, "reason": "x"}],
    }
    assert check_semgrep.problems(_scan(("r", "a.py", 1)), reviewed) == [
        "a.py: r matches 1 times, but 2 are listed as reviewed"
    ]
    assert check_semgrep.problems(_scan(("r", "a.py", 1), errors=("a.py",)), reviewed) == []


def test_a_scan_of_nothing_is_refused() -> None:
    """A wrong folder name must not look like clean code."""
    scan = _scan()
    scan["paths"]["scanned"] = []
    assert check_semgrep.problems(scan, REVIEWED) == ["the scan covered no file"]


def _command(report: Path) -> subprocess.CompletedProcess[str]:
    """Run the command as the workflow does."""
    return subprocess.run(
        [sys.executable, str(ROOT / "tools" / "check_semgrep.py"), str(report)],
        capture_output=True,
        text=True,
        check=False,
    )


def test_the_command_reports_and_fails(tmp_path: Path) -> None:
    """The exit status follows the comparison, and engine errors are shown."""
    scan = _reviewed_scan()
    report = tmp_path / "scan.json"
    report.write_bytes(json.dumps(scan).encode())
    clean = _command(report)
    assert (clean.returncode, clean.stderr) == (0, "")
    assert clean.stdout == f"1 files, {len(scan['results'])} findings\n"
    report.write_bytes(json.dumps(_scan(("r", "b.py", 3), errors=("a.py",))).encode())
    refused = _command(report)
    assert refused.returncode == 1
    assert "note: a.py: Timeout on a.py\n" in refused.stdout
    assert "b.py:[3]: r matches 1 times, 0 reviewed" in refused.stderr


def test_every_entry_has_a_reason_and_names_a_file_once() -> None:
    """A reviewed finding without a reason, or listed twice, was not reviewed."""
    keys = [(entry["rule"], entry["path"]) for entry in REVIEWED["findings"]]
    assert len(keys) == len(set(keys))
    for entry in REVIEWED["findings"]:
        assert (ROOT / entry["path"]).is_file(), entry["path"]
        assert entry["count"] > 0
        assert entry["reason"].endswith("."), entry
    assert all(reason.endswith(".") for reason in REVIEWED["rules_that_do_not_apply"].values())
