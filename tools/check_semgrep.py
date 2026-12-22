# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Compare a Semgrep scan with the reviewed findings
"""Fail when a Semgrep scan holds a finding that nobody has reviewed.

The public rule packs also match code that is safe for a reason the rule cannot see.
``tools/semgrep_reviewed.json`` lists each such match with its rule, file, number and reason.
The check fails on a finding outside that list, on one more match than was reviewed, and on an
entry that no longer matches, so the list can only follow the code. A rule for something this
repository does not use, such as Python 3.6 support, is named once with its reason.

Usage: ``python tools/check_semgrep.py SCAN.json``, where the file is the ``--json`` output.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

REVIEWED = Path(__file__).resolve().with_name("semgrep_reviewed.json")
"""The findings that were read and accepted, each with its reason."""


def problems(scan: dict[str, Any], reviewed: dict[str, Any]) -> list[str]:
    """Return one line for each difference between a scan and the reviewed findings.

    Parameters
    ----------
    scan : dict[str, Any]
        The engine's JSON report.
    reviewed : dict[str, Any]
        The content of ``tools/semgrep_reviewed.json``.

    Returns
    -------
    list[str]
        The differences, or an empty list when every finding is reviewed.
    """
    if not scan["paths"]["scanned"]:
        return ["the scan covered no file"]
    found: Counter[tuple[str, str]] = Counter()
    lines: dict[tuple[str, str], list[int]] = {}
    for result in scan["results"]:
        key = (result["check_id"], result["path"])
        if key[0] not in reviewed["rules_that_do_not_apply"]:
            found[key] += 1
            lines.setdefault(key, []).append(result["start"]["line"])
    accepted = {(entry["rule"], entry["path"]): entry["count"] for entry in reviewed["findings"]}
    report = [
        f"{path}:{lines[rule, path]}: {rule} matches {count} times, "
        f"{accepted.get((rule, path), 0)} reviewed"
        for (rule, path), count in sorted(found.items())
        if count > accepted.get((rule, path), 0)
    ]
    # The engine stops a rule that takes too long on a file, so a missing match there says nothing.
    unfinished = {error.get("path") for error in scan["errors"]}
    report += [
        f"{path}: {rule} matches {found[rule, path]} times, but {count} are listed as reviewed"
        for (rule, path), count in sorted(accepted.items())
        if found[rule, path] < count and path not in unfinished
    ]
    return report


def main(argv: list[str] | None = None) -> int:
    """Compare the scan named on the command line with the reviewed findings.

    Parameters
    ----------
    argv : list[str] | None
        Command-line arguments, or ``None`` for those of the process.

    Returns
    -------
    int
        1 when a difference is reported, otherwise 0.
    """
    parser = argparse.ArgumentParser(description="Compare a Semgrep scan with its review.")
    parser.add_argument("scan", type=Path, help="the engine's JSON report")
    scan = json.loads(parser.parse_args(argv).scan.read_text(encoding="utf-8"))
    report = problems(scan, json.loads(REVIEWED.read_text(encoding="utf-8")))
    for error in scan["errors"]:
        print(f"note: {error.get('path')}: {str(error.get('message', '')).strip()[:200]}")
    for line in report:
        print(line, file=sys.stderr)
    print(f"{len(scan['paths']['scanned'])} files, {len(scan['results'])} findings")
    return 1 if report else 0


if __name__ == "__main__":
    raise SystemExit(main())
