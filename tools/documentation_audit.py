# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Documentation coverage audit across every language in the project
"""Measure the standing undocumented public surface per language, and ratchet it.

`native_doc_gate.py` already stops new debt: it is diff-aware, runs in the
documentation workflow, and refuses newly added or materially changed public
signatures that carry no native documentation. That is the primary mechanism and
this does not replace it.

What no tool measured is how much undocumented surface already exists. A
diff-aware gate cannot say, because it never looks at a file nobody touched, and
neither language reports it by default here: ruff's `D` rules are outside the
project's select list and no crate sets `missing_docs`. Turning either on
outright fails on roughly twenty thousand items, so the standing debt stayed
invisible rather than becoming either fixed or formally accepted.

This measures it and holds it. It implements no checker of its own — it runs the
native one for each language and reads its output, because a hand-rolled
documentation checker would disagree with the tool the language actually ships.
What it adds is a **ratchet** on the totals: the measured count per bucket is
recorded, and the audit fails when any bucket rises.

Buckets are whole directories and whole crates rather than lists of files. A
list-scoped gate is silent about what never entered the list, so a new module
with no documentation would pass one. A total cannot be fooled that way.

`--update` lowers a ceiling to what was measured and never raises one. Raising a
ceiling is a deliberate edit to the recorded file, visible in a diff, and not
something a flag does on the way past.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

#: Repository root, one level above `tools/`.
ROOT: Final = Path(__file__).resolve().parents[1]

#: Where the measured ceilings live, tracked so a change shows in a diff.
CEILING_PATH: Final = ROOT / "tools" / "documentation-ceiling.json"

#: Python directories audited, each its own bucket.
PYTHON_BUCKETS: Final = ("src", "tools", "tests", "benchmarks")

#: Ceiling-file keys `--update` rewrites; every other key is carried over unchanged.
_OWNED_CEILING_KEYS: Final = frozenset({"note", "measured_with", "buckets"})
#: Provenance keys each language's measurement owns inside `measured_with`.
_LANGUAGE_PROVENANCE_KEYS: Final = {
    "python": ("python", "ruff", "python_argv", "python_source_revision"),
    "rust": ("cargo", "rustc", "rust_argv", "rust_source_revision"),
}

#: Ruff rules that mean "this public thing has no documentation at all".
#:
#: The `D1` group only. Style rules about blank lines and imperative mood are a
#: separate question from whether documentation exists, and mixing them would
#: make the number mean two things at once.
PYTHON_RULE_SELECTOR: Final = "D1"

#: Rust workspace directory.
RUST_WORKSPACE: Final = ROOT / "fluctara-rs"

#: Matches the file a `missing documentation` warning points at.
RUST_LOCATION: Final = re.compile(r"crates/([a-z0-9-]+)/src/")


@dataclass(frozen=True)
class Measurement:
    """What one language reported.

    Attributes
    ----------
    language:
        Which language was measured.
    counts:
        Undocumented public items per bucket.
    available:
        Whether the native checker could be run at all. A missing toolchain is
        reported as unmeasured rather than as zero.
    """

    language: str
    counts: dict[str, int]
    available: bool


def _python_tool() -> list[str] | None:
    """Return the command that runs ruff, preferring the project environment.

    Returns
    -------
    list of str or None
        Argument prefix for ruff, or ``None`` when no ruff is reachable.
    """
    venv = ROOT / ".venv" / "bin" / "ruff"
    if venv.is_file():
        return [str(venv)]
    found = shutil.which("ruff")
    return [found] if found else None


def measure_python() -> Measurement:
    """Count undocumented public Python items per directory.

    Returns
    -------
    Measurement
        One count per directory in `PYTHON_BUCKETS` that exists.
    """
    tool = _python_tool()
    if tool is None:
        return Measurement("python", {}, available=False)
    counts: dict[str, int] = {}
    for bucket in PYTHON_BUCKETS:
        directory = ROOT / bucket
        if not directory.is_dir():
            continue
        result = subprocess.run(  # noqa: S603 — fixed argv, no shell
            [*tool, "check", "--select", PYTHON_RULE_SELECTOR, "--statistics", str(directory)],
            capture_output=True,
            text=True,
            cwd=ROOT,
            check=False,
        )
        if result.returncode not in (0, 1):
            raise SystemExit(
                f"python documentation measurement failed for {bucket}: {result.stderr.strip()}"
            )
        total = 0
        for line in result.stdout.splitlines():
            head = line.split(maxsplit=1)
            if head and head[0].isdigit():
                total += int(head[0])
        counts[bucket] = total
    return Measurement("python", counts, available=True)


def measure_rust() -> Measurement:
    """Count undocumented public Rust items per crate.

    Warnings are attributed by the file each one names. Counting every warning
    line in a single-crate build instead attributes a crate's dependencies to it,
    which overstates small crates by orders of magnitude.

    Returns
    -------
    Measurement
        One count per crate that produced at least one warning, plus a zero for
        every crate directory that produced none.
    """
    if shutil.which("cargo") is None or not RUST_WORKSPACE.is_dir():
        return Measurement("rust", {}, available=False)
    members = [
        path.name
        for path in sorted((RUST_WORKSPACE / "crates").iterdir())
        if (path / "Cargo.toml").is_file()
    ]
    # Toolchain actions may force ANSI colours even with captured output. Native
    # diagnostic/status parsing requires uncoloured records on every host.
    environment = {**_environment(), "RUSTFLAGS": "-W missing_docs", "CARGO_TERM_COLOR": "never"}

    # A cached crate emits no warnings, so a warm build reports zero problems
    # whatever its documentation looks like. Discarding just the workspace's own
    # artefacts forces them to compile again while their dependencies stay cached.
    for member in members:
        cleaned = subprocess.run(  # noqa: S603 — fixed argv, no shell
            ["cargo", "clean", "-p", member],
            capture_output=True,
            text=True,
            cwd=RUST_WORKSPACE,
            env=environment,
            check=False,
        )
        if cleaned.returncode != 0:
            raise SystemExit(
                f"rust documentation measurement could not clean {member}: {cleaned.stderr.strip()}"
            )
    result = subprocess.run(  # noqa: S603 — fixed argv, no shell
        ["cargo", "build", "--workspace", "--message-format", "short"],
        capture_output=True,
        text=True,
        cwd=RUST_WORKSPACE,
        env=environment,
        check=False,
    )
    if result.returncode != 0:
        raise SystemExit(
            f"rust documentation measurement did not build successfully: {result.stderr.strip()}"
        )

    compiled = {
        line.split()[1]
        for line in result.stderr.splitlines()
        if line.strip().startswith("Compiling ") and len(line.split()) > 1
    }
    unbuilt = [member for member in members if member not in compiled]
    if unbuilt:
        # Reporting zero for a crate that never compiled would record an absence
        # of output as an absence of debt.
        raise SystemExit(
            "rust measurement is not trustworthy: these crates did not compile, "
            f"so no warning could have been emitted for them: {', '.join(unbuilt)}"
        )

    counts = dict.fromkeys(members, 0)
    for line in result.stderr.splitlines():
        if "missing documentation" not in line:
            continue
        found = RUST_LOCATION.search(line)
        if found is not None:
            counts[found.group(1)] = counts.get(found.group(1), 0) + 1
    return Measurement("rust", counts, available=True)


def _environment() -> dict[str, str]:
    """Return the current environment as a plain mapping.

    Returns
    -------
    dict
        A copy of `os.environ`, so a subprocess override cannot leak back.
    """
    import os  # noqa: PLC0415 — kept local so the module imports nothing it need not

    return dict(os.environ)


def provenance(
    measured: Collection[str], previous: Mapping[str, object] | None = None
) -> dict[str, str | list[str]]:
    """Return what a re-taking of these figures would have to match.

    A figure that cannot be re-taken is an anecdote, so the ceiling records the
    tool and language versions that produced it, the source it was measured at,
    and the exact argv, per the cross-language documentation standard.

    Parameters
    ----------
    measured:
        Languages this run measured; only their provenance is taken anew.
    previous:
        The `measured_with` recorded before. A language not measured now keeps
        its provenance from it, so a Python-only update never claims Rust tool
        versions for Rust figures it did not re-take. A record from before the
        per-language revisions gives its `source_revision` to such a language.

    Returns
    -------
    dict
        `measured_languages`, the run's `source_revision`, and per language its
        versions, argv and the source revision its figures were measured at.
    """

    def first_line(argv: list[str]) -> str:
        result = subprocess.run(  # noqa: S603 — fixed argv, no shell
            argv, capture_output=True, text=True, cwd=ROOT, check=False
        )
        return (
            (result.stdout or result.stderr).strip().splitlines()[0]
            if result.stdout or result.stderr
            else "unavailable"
        )

    def taken_now(language: str, revision: str) -> dict[str, str]:
        if language == "python":
            tool = _python_tool()
            interpreter = ROOT / ".venv" / "bin" / "python"
            return {
                "python": first_line([str(interpreter), "--version"])
                if interpreter.is_file()
                else "unavailable",
                "ruff": first_line([*tool, "--version"]) if tool else "unavailable",
                "python_argv": f"ruff check --select {PYTHON_RULE_SELECTOR} --statistics <bucket>",
                "python_source_revision": revision,
            }
        return {
            "cargo": first_line(["cargo", "--version"]) if shutil.which("cargo") else "unavailable",
            "rustc": first_line(["rustc", "--version"]) if shutil.which("rustc") else "unavailable",
            "rust_argv": (
                "cargo clean -p <member> for every member, then "
                "RUSTFLAGS='-W missing_docs' cargo build --workspace --message-format short"
            ),
            "rust_source_revision": revision,
        }

    earlier = previous or {}
    revision = first_line(["git", "rev-parse", "HEAD"])
    record: dict[str, str | list[str]] = {
        "source_revision": revision,
        "measured_languages": sorted(measured),
    }
    for language, keys in _LANGUAGE_PROVENANCE_KEYS.items():
        if language in measured:
            record.update(taken_now(language, revision))
            continue
        kept = {key: str(earlier[key]) for key in keys if key in earlier}
        revision_key = f"{language}_source_revision"
        if kept and revision_key not in kept and "source_revision" in earlier:
            kept[revision_key] = str(earlier["source_revision"])
        record.update(kept)
    return record


def read_ceiling() -> dict[str, dict[str, int]]:
    """Read the recorded ceilings.

    Returns
    -------
    dict
        Ceilings per language and bucket; empty when none has been recorded.
    """
    if not CEILING_PATH.is_file():
        return {}
    document = json.loads(CEILING_PATH.read_text())
    buckets = document.get("buckets", {})
    return {
        language: {name: int(count) for name, count in counts.items()}
        for language, counts in buckets.items()
    }


def write_ceiling(measurements: list[Measurement], ceiling: dict[str, dict[str, int]]) -> None:
    """Record measured counts, lowering ceilings and never raising them.

    Parameters
    ----------
    measurements:
        What was measured this run.
    ceiling:
        What was recorded before.

    Raises
    ------
    SystemExit
        If a language was not measured or any bucket measured above its ceiling.
        A ratchet that could be reset
        by the flag that reads it would not be a ratchet.

    Notes
    -----
    The command owns only `note`, `measured_with` and `buckets`. Every other key
    already in the file is carried over unchanged, among them `bucket_measured_with`,
    the hand-recorded evidence of how individual buckets were first measured;
    lowering a ceiling must not erase how its earlier value was established.
    """
    previous = json.loads(CEILING_PATH.read_text()) if CEILING_PATH.is_file() else {}
    document = {key: value for key, value in previous.items() if key not in _OWNED_CEILING_KEYS}
    updated = {language: dict(counts) for language, counts in ceiling.items()}
    for measurement in measurements:
        if not measurement.available:
            raise SystemExit(f"refusing to update: {measurement.language} was not measured")
        bucket_ceiling = updated.setdefault(measurement.language, {})
        for name, count in measurement.counts.items():
            recorded = bucket_ceiling.get(name)
            if recorded is not None and count > recorded:
                raise SystemExit(
                    f"refusing to update: {measurement.language}/{name} measured {count}, "
                    f"above its ceiling of {recorded}"
                )
            bucket_ceiling[name] = count
    document.update(
        {
            "note": (
                "Measured counts of undocumented public items. Lowered by "
                "`fluctara-doc-audit --update`; raising one is a deliberate edit."
            ),
            "measured_with": provenance(
                {measurement.language for measurement in measurements},
                previous.get("measured_with")
                if isinstance(previous.get("measured_with"), dict)
                else None,
            ),
            "buckets": {
                language: dict(sorted(counts.items())) for language, counts in updated.items()
            },
        }
    )
    CEILING_PATH.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n")


def report(measurements: list[Measurement], ceiling: dict[str, dict[str, int]]) -> int:
    """Print the table and count breached buckets and unmeasured languages.

    Parameters
    ----------
    measurements:
        What was measured this run.
    ceiling:
        What was recorded before.

    Returns
    -------
    int
        Buckets above their ceiling or unrecorded, plus unmeasured languages.
    """
    breaches = 0
    for measurement in measurements:
        if not measurement.available:
            print(f"{measurement.language}: not measured, its toolchain is unavailable")
            breaches += 1
            continue
        recorded = ceiling.get(measurement.language, {})
        total = sum(measurement.counts.values())
        print(f"\n{measurement.language} — {total} undocumented public items")
        for name, count in sorted(measurement.counts.items(), key=lambda row: -row[1]):
            limit = recorded.get(name)
            if limit is None:
                verdict = "NEW BUCKET — not recorded"
                breaches += 1
            elif count > limit:
                verdict = f"ABOVE its ceiling of {limit}"
                breaches += 1
            elif count < limit:
                verdict = f"below its ceiling of {limit}"
            else:
                verdict = "at its ceiling"
            print(f"  {name:28s} {count:6d}  {verdict}")
    return breaches


def main() -> int:
    """Measure, compare against the recorded ceilings, and report.

    Returns
    -------
    int
        Zero when every requested language was measured and no bucket grew.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--languages",
        default="python,rust",
        help="comma-separated subset to measure; the Rust pass builds the workspace",
    )
    parser.add_argument(
        "--update",
        action="store_true",
        help="lower the recorded ceilings to what was measured; never raises one",
    )
    args = parser.parse_args()

    wanted = {name.strip() for name in args.languages.split(",") if name.strip()}
    if not wanted:
        parser.error("at least one language must be measured")
    unknown = wanted - {"python", "rust"}
    if unknown:
        parser.error(f"unknown language: {', '.join(sorted(unknown))}")

    measurements: list[Measurement] = []
    if "python" in wanted:
        measurements.append(measure_python())
    if "rust" in wanted:
        measurements.append(measure_rust())

    ceiling = read_ceiling()
    breaches = report(measurements, ceiling)
    if args.update:
        write_ceiling(measurements, ceiling)
        print(f"\nrecorded to {CEILING_PATH.relative_to(ROOT)}")
        return 0
    print(f"\n{breaches} bucket(s) above ceiling")
    return 1 if breaches else 0


if __name__ == "__main__":
    sys.exit(main())
