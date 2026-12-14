# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Guard measured Python and Rust mutation coverage
"""Require complete mutation reports and compare their scores with a measured baseline."""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class MutationScore:
    """Count caught mutants and all viable candidates in one run."""

    caught: int
    viable: int

    def __post_init__(self) -> None:
        """Reject empty runs and invalid count relationships."""
        if not 0 <= self.caught <= self.viable or self.viable == 0:
            raise ValueError(f"Invalid mutation totals: {self.caught}/{self.viable}")

    def meets(self, baseline: MutationScore) -> bool:
        """Compare exact scores without rounding either percentage."""
        return self.caught * baseline.viable >= baseline.caught * self.viable


def _read_report(path: Path) -> dict[str, object]:
    """Read an object-valued JSON report from a mutation tool or the baseline."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return data


def _count(report: Mapping[str, object], key: str) -> int:
    """Read one nonnegative integer field without accepting Boolean counts."""
    value = report.get(key)
    if type(value) is not int or value < 0:
        raise ValueError(f"Missing or invalid mutation count {key}: {value!r}")
    return value


def _python_score(report: Mapping[str, object]) -> MutationScore:
    """Score Mutmut results and count untested mutants among the viable candidates."""
    for key in ("skipped", "suspicious", "timeout", "segfault", "check_was_interrupted_by_user"):
        if _count(report, key):
            raise ValueError(f"Python mutation run reported {key}")
    caught = _count(report, "killed")
    viable = caught + _count(report, "survived") + _count(report, "no_tests")
    if viable != _count(report, "total"):
        raise ValueError("Python mutation report has unclassified results")
    return MutationScore(caught, viable)


def _rust_score(report: Mapping[str, object]) -> MutationScore:
    """Score Cargo Mutants results after checking the unmutated test run."""
    outcomes = report.get("outcomes")
    if not isinstance(outcomes, list) or not any(
        isinstance(row, dict)
        and row.get("scenario") == "Baseline"
        and row.get("summary") == "Success"
        for row in outcomes
    ):
        raise ValueError("Rust mutation report lacks a successful unmutated baseline")
    if _count(report, "timeout"):
        raise ValueError("Rust mutation run timed out")
    caught = _count(report, "caught")
    viable = caught + _count(report, "missed")
    if viable + _count(report, "unviable") != _count(report, "total_mutants"):
        raise ValueError("Rust mutation report has unclassified results")
    return MutationScore(caught, viable)


def _baseline_score(report: Mapping[str, object], language: str) -> MutationScore:
    """Read the committed observed counts for one qualified target."""
    counts = report.get(language)
    if not isinstance(counts, dict):
        raise ValueError(f"No mutation baseline for {language}")
    return MutationScore(_count(counts, "caught"), _count(counts, "viable"))


def _default_safety_rust_path(rust_outcomes: Path) -> Path:
    """Locate the sibling safety-supervisor Cargo Mutants outcomes report."""
    return rust_outcomes.parent.parent / "safety-mutants" / "mutants.out" / "outcomes.json"


def _collect_observed(
    baseline: Mapping[str, object],
    python_report: Path,
    rust_report: Path,
    safety_rust_report: Path | None,
) -> dict[str, MutationScore]:
    """Read and score every mutation report required by the baseline."""
    observed = {
        "python": _python_score(_read_report(python_report)),
        "rust": _rust_score(_read_report(rust_report)),
    }
    if "safety_rust" in baseline or safety_rust_report is not None:
        safety_path = (
            _default_safety_rust_path(rust_report)
            if safety_rust_report is None
            else safety_rust_report
        )
        observed["safety_rust"] = _rust_score(_read_report(safety_path))
    return observed


def main(argv: Sequence[str] | None = None) -> None:
    """Enforce all mutation baselines and return a failing status on regression."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, help="committed mutation counts")
    parser.add_argument("python", type=Path, help="Mutmut statistics JSON")
    parser.add_argument("rust", type=Path, help="Cargo Mutants outcomes JSON")
    parser.add_argument(
        "--safety-rust",
        type=Path,
        default=None,
        help="Optional path to safety-supervisor Cargo Mutants outcomes JSON",
    )
    args = parser.parse_args(argv)
    try:
        baseline = _read_report(args.baseline)
        observed = _collect_observed(baseline, args.python, args.rust, args.safety_rust)
        for target, score in observed.items():
            previous = _baseline_score(baseline, target)
            if not score.meets(previous):
                raise ValueError(
                    f"{target} mutation score {score.caught}/{score.viable} is below "
                    f"the measured baseline {previous.caught}/{previous.viable}"
                )
            print(f"{target}: caught {score.caught}/{score.viable} viable mutants")
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main()
