# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — List of the files that do not yet meet the quality requirements
"""Write the list of files that do not yet meet the repository's quality requirements.

Every publication refreshes this list, so the quality ratchet works from
measurements rather than from memory. One file can appear under several
headings, each with its own numbers:

- **coverage**: statements or branches that the combined test run does not
  reach, read from a ``coverage json`` report of that run;
- **end-to-end**: source modules that no end-to-end run exercises, read from a
  ``coverage json`` report of the end-to-end suite alone. A module is exercised
  when the run executed the body of at least one of its functions, or, for a
  module without functions, when the run imported it; without that report
  the heading says it was not measured;
- **docstrings**: undocumented public items, counted per file by ruff's native
  ``D1`` rules, as ``tools/documentation_audit.py`` counts them per bucket;
- **markers**: exclusion and suppression markers still present in tracked
  source, tests and tooling.

Each heading carries the tracking-row identifier the caller maps to it, so a
reader goes from a file to the work that will fix it. The mapping is passed in
because tracking identifiers are private. The tool only measures and reports;
it never edits a gate.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

ROOT: Final = Path(__file__).resolve().parents[1]

#: Directories whose Python files carry the ``D1`` docstring count.
DOCSTRING_BUCKETS: Final = ("src", "tools", "tests", "benchmarks")

#: Source tree whose modules the end-to-end heading accounts for.
SOURCE_PREFIX: Final = "src/fluctara/"

#: Headings in report order, each with the key its tracking row is mapped under.
CATEGORIES: Final = ("coverage", "end_to_end", "docstrings", "markers")

#: Suppression and exclusion markers, by the file suffixes they are written in. Each
#: pattern is written so that it does not itself spell a marker, so this file never
#: trips a plain-text marker scan.
MARKERS: Final[tuple[tuple[str, tuple[str, ...], re.Pattern[str]], ...]] = (
    ("coverage exclusion", (".py",), re.compile(r"#\s*pragma:\s*no\s*(?:cover|branch)\b")),
    ("type-check suppression", (".py",), re.compile(r"#\s*type:\s*ignore\b")),
    ("lint suppression", (".py",), re.compile(r"#\s*noqa\b")),
    ("security-scan suppression", (".py",), re.compile(r"#\s*(?:nosec|nosemgrep)\b")),
    (
        "skipped or expected-failure test",
        (".py",),
        re.compile(
            r"pytest\.mark\.(?:skip|skipif|xfail)\b|pytest\.(?:skip|xfail)\(|importor(?:skip)\("
            r"|unittest\.skip(?:If|Unless)?\b|\.skipTest\("
        ),
    ),
    ("Rust lint allowance or expectation", (".rs",), re.compile(r"#!?\[(?:allow|expect)\(")),
    (
        "JavaScript lint or type suppression",
        (".js", ".mjs", ".cjs", ".ts", ".tsx"),
        re.compile(r"(?://|/\*)\s*(?:eslint-(?:disable)|@ts-(?:ignore|expect-error|nocheck))"),
    ),
    (
        "JavaScript coverage exclusion",
        (".js", ".mjs", ".cjs", ".ts", ".tsx"),
        re.compile(r"/\*\s*(?:istanbul|c8|v8)\s+ignore\b"),
    ),
)


@dataclass(frozen=True)
class CoverageGap:
    """Statements and branches of one file that a coverage run did not reach."""

    path: str
    statements: int
    missing_statements: int
    branches: int
    missing_branches: int
    percent: float
    functions: int = 0
    functions_run: int = 0


@dataclass(frozen=True)
class Inputs:
    """Identity of every measurement a report was built from."""

    revision: str
    coverage: str
    end_to_end: str | None


def file_digest(path: Path) -> str:
    """Return ``sha256:<hex>`` of a file, so a report names the exact input it read.

    Parameters
    ----------
    path
        File to hash.

    Returns
    -------
    str
        The digest with its algorithm prefix.
    """
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def load_coverage(path: Path) -> dict[str, CoverageGap]:
    """Read a ``coverage json`` report into one entry per measured file.

    Parameters
    ----------
    path
        Report written by ``coverage json``.

    Returns
    -------
    dict of str to CoverageGap
        Every measured file, complete or not, keyed by its repository path.

    Raises
    ------
    ValueError
        When the report has no ``files`` table or a file has no ``summary``.
    """
    report = json.loads(path.read_text(encoding="utf-8"))
    files = report.get("files")
    if not isinstance(files, dict):
        raise ValueError(f"{path}: not a coverage json report (no files table)")
    gaps: dict[str, CoverageGap] = {}
    for name, entry in files.items():
        summary = entry.get("summary") if isinstance(entry, dict) else None
        if not isinstance(summary, dict):
            raise ValueError(f"{path}: {name} has no summary")
        gaps[name] = CoverageGap(
            path=name,
            statements=int(summary["num_statements"]),
            missing_statements=int(summary["missing_lines"]),
            branches=int(summary.get("num_branches", 0)),
            missing_branches=int(summary.get("missing_branches", 0)),
            percent=float(summary["percent_covered"]),
            functions=len(bodies := _function_bodies(entry)),
            functions_run=sum(1 for covered in bodies if covered),
        )
    return gaps


def _function_bodies(entry: Mapping[str, object]) -> list[bool]:
    """Return, per function of a measured file, whether any line of its body ran.

    Parameters
    ----------
    entry
        One file of a ``coverage json`` report.

    Returns
    -------
    list of bool
        One flag per named function; module-level code, reported under the
        empty name, is not a function.
    """
    functions = entry.get("functions")
    if not isinstance(functions, dict):
        return []
    return [
        int(region["summary"]["covered_lines"]) > 0
        for name, region in functions.items()
        if name and isinstance(region, dict)
    ]


def incomplete(gaps: Mapping[str, CoverageGap]) -> list[CoverageGap]:
    """Return the files with at least one unreached statement or branch.

    Parameters
    ----------
    gaps
        Measured files.

    Returns
    -------
    list of CoverageGap
        Lowest coverage first, then by path, so the worst files lead the list.
    """
    short = [gap for gap in gaps.values() if gap.missing_statements or gap.missing_branches]
    return sorted(short, key=lambda gap: (gap.percent, gap.path))


def unexecuted_sources(sources: Iterable[str], end_to_end: Mapping[str, CoverageGap]) -> list[str]:
    """Return the source modules that the end-to-end run never exercised.

    Importing a module runs its ``def`` statements, so a reached statement
    proves only the import. A module with functions counts as exercised when
    the body of at least one of them ran; a module without functions, when
    the run imported it. A module absent from the report was not imported.

    Parameters
    ----------
    sources
        Tracked source modules.
    end_to_end
        Files measured by the end-to-end run alone.

    Returns
    -------
    list of str
        Sorted repository paths.
    """
    missed = []
    for source in sources:
        gap = end_to_end.get(source)
        if gap is None:
            missed.append(source)
        elif gap.functions:
            if not gap.functions_run:
                missed.append(source)
        elif gap.statements > 0 and gap.missing_statements >= gap.statements:
            missed.append(source)
    return sorted(missed)


def tracked_files(root: Path) -> list[str]:
    """Return every file git tracks under ``root``.

    Parameters
    ----------
    root
        Repository work tree.

    Returns
    -------
    list of str
        Repository-relative POSIX paths, sorted.

    Raises
    ------
    RuntimeError
        When ``git ls-files`` fails.
    """
    result = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"git ls-files failed: {result.stderr.decode(errors='replace').strip()}")
    return sorted(name for name in result.stdout.decode().split("\0") if name)


def scan_markers(root: Path, files: Iterable[str]) -> dict[str, Counter[str]]:
    """Count the suppression and exclusion markers in each tracked file.

    Parameters
    ----------
    root
        Repository work tree.
    files
        Repository-relative paths to read.

    Returns
    -------
    dict of str to Counter
        Marker kind counts for every file that has at least one marker.
    """
    found: dict[str, Counter[str]] = {}
    for name in files:
        kinds = [(kind, pattern) for kind, suffixes, pattern in MARKERS if name.endswith(suffixes)]
        if not kinds:
            continue
        text = (root / name).read_text(encoding="utf-8", errors="replace")
        counts: Counter[str] = Counter()
        for kind, pattern in kinds:
            hits = len(pattern.findall(text))
            if hits:
                counts[kind] = hits
        if counts:
            found[name] = counts
    return found


def docstring_debt(root: Path, ruff: Sequence[str]) -> dict[str, int]:
    """Count undocumented public items per Python file with ruff's ``D1`` rules.

    Parameters
    ----------
    root
        Repository work tree.
    ruff
        Argument prefix that runs ruff.

    Returns
    -------
    dict of str to int
        Undocumented items per repository-relative file, for files with any.

    Raises
    ------
    RuntimeError
        When ruff fails for a reason other than reporting findings.
    """
    buckets = [bucket for bucket in DOCSTRING_BUCKETS if (root / bucket).is_dir()]
    if not buckets:
        return {}
    result = subprocess.run(
        [*ruff, "check", "--select", "D1", "--output-format", "json", "--exit-zero", *buckets],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"ruff failed: {result.stderr.strip()}")
    counts: Counter[str] = Counter()
    for finding in json.loads(result.stdout or "[]"):
        counts[Path(finding["filename"]).resolve().relative_to(root.resolve()).as_posix()] += 1
    return dict(sorted(counts.items()))


def render(
    *,
    inputs: Inputs,
    coverage: Sequence[CoverageGap],
    end_to_end: Sequence[str] | None,
    docstrings: Mapping[str, int],
    markers: Mapping[str, Counter[str]],
    rows: Mapping[str, str],
) -> str:
    """Render the report as Markdown.

    Parameters
    ----------
    inputs
        Identity of the measurements.
    coverage
        Files the combined run did not fully cover.
    end_to_end
        Source modules no end-to-end run executed, or ``None`` when not measured.
    docstrings
        Undocumented public items per file.
    markers
        Marker counts per file.
    rows
        Tracking-row identifier for each heading in `CATEGORIES`.

    Returns
    -------
    str
        The complete document, ending with a newline.
    """
    lines = [
        "# Files that do not yet meet the quality requirements",
        "",
        f"- **Source revision:** `{inputs.revision}`",
        f"- **Combined coverage report:** `{inputs.coverage}`",
        f"- **End-to-end coverage report:** `{inputs.end_to_end or 'not supplied'}`",
        "",
        f"## Coverage below 100 % ({len(coverage)} files) — tracked in `{rows['coverage']}`",
        "",
    ]
    if coverage:
        lines += [
            "| File | Covered | Missing statements | Missing branches |",
            "|---|---:|---:|---:|",
        ]
        lines += [
            f"| `{gap.path}` | {gap.percent:.2f} % | {gap.missing_statements} of {gap.statements}"
            f" | {gap.missing_branches} of {gap.branches} |"
            for gap in coverage
        ]
    else:
        lines.append("Every measured file is fully covered.")
    lines += ["", "## Not exercised by any end-to-end run", ""]
    if end_to_end is None:
        lines.append(
            "Not measured: no end-to-end coverage report was supplied."
            f" Tracked in `{rows['end_to_end']}`."
        )
    else:
        lines.append(
            f"{len(end_to_end)} source modules. A module counts as exercised when the run executed"
            " the body of one of its functions, or imported a module without functions."
            f" Tracked in `{rows['end_to_end']}`."
        )
        lines += ["", *(f"- `{name}`" for name in end_to_end)]
    total_docs = sum(docstrings.values())
    lines += [
        "",
        f"## Undocumented public items ({total_docs} in {len(docstrings)} files)"
        f" — tracked in `{rows['docstrings']}`",
        "",
    ]
    if docstrings:
        lines += ["| File | Items |", "|---|---:|"]
        lines += [f"| `{name}` | {count} |" for name, count in docstrings.items()]
    else:
        lines.append("No undocumented public item.")
    total_markers = sum(sum(counts.values()) for counts in markers.values())
    lines += [
        "",
        f"## Suppression and exclusion markers ({total_markers} in {len(markers)} files)"
        f" — tracked in `{rows['markers']}`",
        "",
    ]
    if markers:
        lines += ["| File | Markers |", "|---|---|"]
        lines += [
            f"| `{name}` | "
            + ", ".join(f"{kind} ×{count}" for kind, count in sorted(counts.items()))
            + " |"
            for name, counts in sorted(markers.items())
        ]
    else:
        lines.append("No marker.")
    return "\n".join(lines) + "\n"


def read_rows(path: Path) -> dict[str, str]:
    """Read the tracking-row identifier of every heading.

    Parameters
    ----------
    path
        JSON object mapping each key of `CATEGORIES` to an identifier.

    Returns
    -------
    dict of str to str
        The mapping, complete.

    Raises
    ------
    ValueError
        When a heading has no identifier.
    """
    rows = json.loads(path.read_text(encoding="utf-8"))
    missing = [key for key in CATEGORIES if not isinstance(rows.get(key), str) or not rows[key]]
    if missing:
        raise ValueError(f"{path}: no tracking row for {', '.join(missing)}")
    return {key: rows[key] for key in CATEGORIES}


def revision(root: Path) -> str:
    """Return the commit the work tree is at, marked when it has local changes.

    Parameters
    ----------
    root
        Repository work tree.

    Returns
    -------
    str
        The full commit id, with ``+changes`` appended for a dirty tree.

    Raises
    ------
    RuntimeError
        When git cannot name the commit.
    """
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=False
    )
    if head.returncode != 0:
        raise RuntimeError(f"git rev-parse failed: {head.stderr.strip()}")
    status = subprocess.run(
        ["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, check=True
    )
    return head.stdout.strip() + ("+changes" if status.stdout.strip() else "")


def main(argv: Sequence[str] | None = None, root: Path = ROOT) -> int:
    """Measure the repository and write the list.

    Parameters
    ----------
    argv
        Command-line arguments; ``None`` reads ``sys.argv``.
    root
        Repository work tree to measure.

    Returns
    -------
    int
        Zero once the list is written.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--coverage-json", type=Path, required=True, help="coverage json of the combined run"
    )
    parser.add_argument(
        "--e2e-coverage-json", type=Path, help="coverage json of the end-to-end suite alone"
    )
    parser.add_argument(
        "--rows", type=Path, required=True, help="JSON: heading key -> tracking row"
    )
    parser.add_argument("--ruff", default="ruff", help="ruff executable")
    parser.add_argument("--output", type=Path, required=True, help="Markdown file to write")
    args = parser.parse_args(argv)

    rows = read_rows(args.rows)
    combined = load_coverage(args.coverage_json)
    files = tracked_files(root)
    end_to_end: list[str] | None = None
    if args.e2e_coverage_json is not None:
        sources = [
            name for name in files if name.startswith(SOURCE_PREFIX) and name.endswith(".py")
        ]
        end_to_end = unexecuted_sources(sources, load_coverage(args.e2e_coverage_json))
    document = render(
        inputs=Inputs(
            revision=revision(root),
            coverage=file_digest(args.coverage_json),
            end_to_end=file_digest(args.e2e_coverage_json) if args.e2e_coverage_json else None,
        ),
        coverage=incomplete(combined),
        end_to_end=end_to_end,
        docstrings=docstring_debt(root, [args.ruff]),
        markers=scan_markers(root, files),
        rows=rows,
    )
    args.output.write_text(document, encoding="utf-8")
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
