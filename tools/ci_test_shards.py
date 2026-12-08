#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Duration-balanced CI test module shards
"""Plan, verify and time the CI test module shards of one suite lane.

Every test module pytest discovers under ``tests/`` runs in exactly one shard.
Measured durations only order the assignment; they never add, drop or select a
module. A lane (``py311``, ``py313``, ``coverage``, ``rust``) keeps its own
timings because tracing and the compiled extension change relative costs.

The plan is built once per CI run from one immutable timing snapshot and handed
to every shard as an artifact, so all shards share the same baseline:

- without a snapshot the plan is a deterministic round robin over the sorted
  module list (the cold plan);
- with one, the longest module goes first to the least-loaded shard; a module
  the snapshot does not know weighs the median, so new tests enter at once, and
  a module that no longer exists is ignored, never resurrected.

The suite will keep growing, so the plan reports when it outgrows its shards: a
GitHub warning names the projected longest shard when it exceeds the target
duration, with the shard count that would meet it, and names every module whose
own duration exceeds the target (more shards cannot divide one module).

Commands
--------
``plan``
    For each ``--lane``, read ``<timings-dir>/<lane>.json`` and write the inventory,
    one module list per shard, the snapshot used and a summary to ``<output>/<lane>``,
    then verify that plan.
``verify``
    Require exactly the planned shards, nonempty, disjoint and covering the current
    inventory; with ``--executed``, also require each shard to have run its list.
``verify-matrix``
    Require each ``--job``'s ``shard`` matrix to be exactly ``0 .. count - 1``.
``record``
    For each ``--lane``, require every shard to have run its planned list
    (``<reports-dir>/<lane>/shard-<k>.txt``), then fold the lane's JUnit case
    durations into ``<output-dir>/<lane>.json``.
"""

from __future__ import annotations

import argparse
import heapq
import json
import math
import re
import statistics
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

SCHEMA = "fluctara.ci-test-timings.v1"
"""Schema identifier of a lane's timing snapshot."""

MAXIMUM_SHARDS = 32
"""Largest shard count a plan accepts (room to grow from the current eight)."""

DEFAULT_TARGET_SECONDS = 900.0
"""Projected shard duration above which a plan warns that the lane needs more shards."""

DEFAULT_SMOOTHING = 0.5
"""Weight of a new measurement against the previous value of the same module."""

STRUCTURAL_CHANGE_FACTOR = 2.0
"""Ratio between a module's new and previous duration beyond which smoothing is skipped."""

STRUCTURAL_CHANGE_SECONDS = 30.0
"""Smallest change in seconds that counts as structural; smaller moves are runner jitter."""

_LANE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")


#: Test directories that pytest does not run. ``tests/website`` holds the public site's
#: ``unittest`` modules; they need the site lock (``beautifulsoup4``) and run in ``pages.yml``
#: as ``python -m unittest discover -s tests/website`` in the site environment.
NON_PYTEST_TEST_DIRS: tuple[str, ...] = ("tests/website/",)


def discover(root: Path) -> list[str]:
    """Return every test module pytest collects under ``tests/``, sorted.

    Modules under :data:`NON_PYTEST_TEST_DIRS` are left out: another workflow runs them.

    Parameters
    ----------
    root
        Repository root holding the ``tests`` directory.

    Returns
    -------
    list[str]
        Repository-relative POSIX paths of ``test_*.py`` and ``*_test.py`` modules.
    """
    return sorted(
        name
        for path in (root / "tests").rglob("*.py")
        if path.name.startswith("test_") or path.name.endswith("_test.py")
        if not (name := path.relative_to(root).as_posix()).startswith(NON_PYTEST_TEST_DIRS)
    )


def _require_lane(lane: str) -> str:
    """Return ``lane`` when it is a short lowercase identifier, else raise ``ValueError``."""
    if not _LANE.match(lane):
        raise ValueError(f"lane must be a short lowercase identifier, not {lane!r}")
    return lane


def read_timings(path: Path | None, lane: str) -> dict[str, float]:
    """Read a lane's timing snapshot; a missing file is a cold run.

    Parameters
    ----------
    path
        Snapshot file, or ``None``.
    lane
        Lane the snapshot must belong to.

    Returns
    -------
    dict[str, float]
        Positive finite seconds per module path.

    Raises
    ------
    ValueError
        If the snapshot is malformed, belongs to another lane, or holds a value that
        is not a positive finite number.
    """
    if path is None or not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise ValueError("unsupported test timing snapshot")
    if data.get("lane") != lane:
        raise ValueError(f"snapshot belongs to lane {data.get('lane')!r}, not {lane!r}")
    durations = data.get("durations")
    if not isinstance(durations, dict):
        raise ValueError("snapshot durations must be an object")
    result: dict[str, float] = {}
    for name, seconds in durations.items():
        if type(seconds) not in {int, float} or not math.isfinite(seconds) or seconds <= 0:
            raise ValueError(f"snapshot entry {name!r} must be positive finite seconds")
        result[str(name)] = float(seconds)
    return result


def partition(modules: list[str], count: int, timings: dict[str, float]) -> list[list[str]]:
    """Assign every module once, longest first, to the least-loaded shard.

    Parameters
    ----------
    modules
        Complete unique discovery list.
    count
        Number of nonempty shards.
    timings
        Historical durations; a module they do not hold weighs their median.

    Returns
    -------
    list[list[str]]
        Sorted module lists, one per shard.

    Raises
    ------
    ValueError
        If the count does not fit the unique module list.
    """
    if not 1 <= count <= min(len(modules), MAXIMUM_SHARDS) or len(set(modules)) != len(modules):
        raise ValueError("shard count must fit the unique discovered module list")
    if not timings:
        return [modules[index::count] for index in range(count)]
    default = statistics.median(timings.values())
    shards: list[list[str]] = [[] for _ in range(count)]
    loads = [(0.0, index) for index in range(count)]
    for name in sorted(modules, key=lambda item: (-timings.get(item, default), item)):
        load, index = heapq.heappop(loads)
        shards[index].append(name)
        heapq.heappush(loads, (load + timings.get(name, default), index))
    return [sorted(shard) for shard in shards]


def summarise(
    shards: list[list[str]], timings: dict[str, float], target_seconds: float
) -> dict[str, Any]:
    """Return projected shard loads and the growth findings of a plan.

    Parameters
    ----------
    shards
        Planned module lists.
    timings
        Snapshot the plan used; unknown modules weigh its median.
    target_seconds
        Projected shard duration the lane should stay under.

    Returns
    -------
    dict[str, Any]
        ``projected_seconds`` per shard (``None`` for a cold plan),
        ``recommended_shards`` when the target is exceeded, and
        ``dominant_modules`` whose own duration exceeds the target.
    """
    if not timings:
        return {"projected_seconds": None, "recommended_shards": None, "dominant_modules": []}
    default = statistics.median(timings.values())
    loads = [round(sum(timings.get(name, default) for name in shard), 1) for shard in shards]
    total = sum(loads)
    recommended = None
    if max(loads) > target_seconds:
        recommended = min(MAXIMUM_SHARDS, max(len(shards) + 1, math.ceil(total / target_seconds)))
    dominant = sorted(
        name for shard in shards for name in shard if timings.get(name, default) > target_seconds
    )
    return {
        "projected_seconds": loads,
        "recommended_shards": recommended,
        "dominant_modules": dominant,
    }


def _write_lines(path: Path, names: Sequence[str]) -> None:
    """Write one module path per line."""
    path.write_text("".join(f"{name}\n" for name in names), encoding="utf-8")


def _lines(path: Path) -> list[str]:
    """Read one module path per line."""
    return path.read_text(encoding="utf-8").splitlines()


def plan(
    root: Path,
    lane: str,
    count: int,
    timings: Path | None,
    output: Path,
    target_seconds: float = DEFAULT_TARGET_SECONDS,
) -> dict[str, Any]:
    """Write the inventory, shard lists, the snapshot used and the plan summary.

    Parameters
    ----------
    root
        Repository root.
    lane
        Suite lane being planned.
    count
        Number of shards.
    timings
        Optional previous snapshot of this lane.
    output
        New directory for the plan.
    target_seconds
        Projected shard duration the lane should stay under.

    Returns
    -------
    dict[str, Any]
        The summary also written to ``summary.json``.

    Raises
    ------
    ValueError
        If the lane, target, snapshot or count is invalid.
    """
    _require_lane(lane)
    if not math.isfinite(target_seconds) or target_seconds <= 0:
        raise ValueError("target seconds must be positive and finite")
    modules = discover(root)
    durations = read_timings(timings, lane)
    shards = partition(modules, count, durations)
    output.mkdir(parents=True)
    _write_lines(output / "inventory.txt", modules)
    for index, shard in enumerate(shards):
        _write_lines(output / f"shard-{index}.txt", shard)
    snapshot = {"schema": SCHEMA, "lane": lane, "durations": durations}
    (output / "timings.json").write_text(json.dumps(snapshot, sort_keys=True) + "\n")
    summary = {
        "lane": lane,
        "shards": count,
        "modules": len(modules),
        "measured_modules": sum(name in durations for name in modules),
        "target_seconds": target_seconds,
        **summarise(shards, durations, target_seconds),
    }
    (output / "summary.json").write_text(json.dumps(summary, sort_keys=True, indent=2) + "\n")
    return summary


def verify(root: Path, directory: Path, count: int, executed: Path | None = None) -> None:
    """Require exactly ``count`` disjoint shards covering the current inventory.

    Parameters
    ----------
    root
        Repository root whose discovery is authoritative.
    directory
        Plan directory.
    count
        Expected number of shards.
    executed
        Optional directory holding ``shard-<k>.txt`` lists the shards actually ran.

    Raises
    ------
    ValueError
        If a shard list is missing, extra, empty or duplicated, the union differs
        from the inventory, or a shard ran another list than planned.
    """
    expected = sorted(f"shard-{index}.txt" for index in range(count))
    present = sorted(path.name for path in directory.glob("shard-*.txt"))
    if present != expected:
        raise ValueError(f"expected exactly {count} shard lists, found {present}")
    listed = [_lines(directory / f"shard-{index}.txt") for index in range(count)]
    union = [name for shard in listed for name in shard]
    if not all(listed) or len(set(union)) != len(union):
        raise ValueError("shard lists must be nonempty and disjoint")
    inventory = discover(root)
    if sorted(union) != inventory or _lines(directory / "inventory.txt") != inventory:
        raise ValueError("shard lists differ from the discovered test inventory")
    if executed is not None:
        for index in range(count):
            ran = executed / f"shard-{index}.txt"
            if not ran.is_file() or _lines(ran) != listed[index]:
                raise ValueError(f"shard {index} did not run its planned module list")


def verify_matrix(workflow: Path, job: str, count: int) -> None:
    """Require the ``shard`` matrix of ``job`` in ``workflow`` to be ``0 .. count - 1``.

    Parameters
    ----------
    workflow
        GitHub Actions workflow file.
    job
        Job identifier whose matrix is checked.
    count
        Expected number of shards.

    Raises
    ------
    ValueError
        If the job or its shard matrix is missing or differs.
    """
    # Imported here so the recording job needs only the standard library.
    import yaml

    jobs = yaml.safe_load(workflow.read_text(encoding="utf-8")).get("jobs", {})
    shards = jobs.get(job, {}).get("strategy", {}).get("matrix", {}).get("shard")
    if shards != list(range(count)):
        raise ValueError(f"{workflow.name}#{job} must run shards 0..{count - 1}, found {shards}")


def _case_seconds(case: ElementTree.Element) -> float:
    """Return a JUnit case duration, refusing a negative or nonfinite value."""
    seconds = float(case.get("time", "0"))
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError("JUnit durations must be nonnegative and finite")
    return seconds


def _changed_structurally(previous: float, measured: float) -> bool:
    """Whether a module's duration moved by far more than hosted-runner jitter."""
    low, high = sorted((previous, measured))
    return high - low >= STRUCTURAL_CHANGE_SECONDS and high >= STRUCTURAL_CHANGE_FACTOR * low


def record(
    root: Path,
    lane: str,
    reports: Path,
    previous: Path | None,
    output: Path,
    smoothing: float = DEFAULT_SMOOTHING,
) -> int:
    """Write the lane's next snapshot from the JUnit case durations of live modules.

    A measured module's new value is ``smoothing`` times the measurement plus the
    rest of its previous value, which damps one noisy hosted run. A measurement that
    differs from the previous value by :data:`STRUCTURAL_CHANGE_FACTOR` or more, and by
    at least :data:`STRUCTURAL_CHANGE_SECONDS`, replaces it unsmoothed: the module was
    split, merged or rewritten, and smoothing would carry its old cost for runs, halving
    it each time. A live module this run did not measure keeps its previous value; a
    module that no longer exists is dropped.

    Parameters
    ----------
    root
        Repository root whose discovery defines the live modules.
    lane
        Lane the snapshot belongs to.
    reports
        Directory holding the shards' JUnit XML reports (searched recursively).
    previous
        Snapshot the run planned with, if any.
    output
        Destination of the next snapshot.
    smoothing
        Weight of the new measurement, in ``(0, 1]``.

    Returns
    -------
    int
        Number of modules measured in this run.

    Raises
    ------
    ValueError
        If the lane or smoothing is invalid, a duration is negative or nonfinite,
        or no live module was measured.
    """
    _require_lane(lane)
    if not 0 < smoothing <= 1:
        raise ValueError("smoothing must lie in (0, 1]")
    live = {name.removesuffix(".py").replace("/", "."): name for name in discover(root)}
    durations = {
        name: seconds
        for name, seconds in read_timings(previous, lane).items()
        if name in live.values()
    }
    measured: dict[str, float] = {}
    for report in sorted(reports.rglob("*.xml")):
        for case in ElementTree.parse(report).iter("testcase"):
            dotted = case.get("classname", "")
            while dotted and dotted not in live:
                dotted = dotted.rpartition(".")[0]
            seconds = _case_seconds(case)
            if dotted:
                module = live[dotted]
                measured[module] = measured.get(module, 0.0) + seconds
    if not measured:
        raise ValueError("no live module durations were found in the JUnit reports")
    for module, seconds in measured.items():
        value = max(seconds, 0.001)
        old = durations.get(module)
        durations[module] = (
            value
            if old is None or _changed_structurally(old, value)
            else smoothing * value + (1 - smoothing) * old
        )
    snapshot = {
        "schema": SCHEMA,
        "lane": lane,
        "durations": {name: round(seconds, 3) for name, seconds in sorted(durations.items())},
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(snapshot, sort_keys=True) + "\n", encoding="utf-8")
    return len(measured)


def _annotate(summary: dict[str, Any]) -> None:
    """Print GitHub warnings when a plan outgrows its shards or one module dominates."""
    lane = summary["lane"]
    loads = summary["projected_seconds"]
    if loads is None:
        print(f"::notice title=Cold shard plan::{lane}: no timing snapshot, round robin")
        return
    if summary["recommended_shards"] is not None:
        print(
            f"::warning title=Shards outgrown::{lane}: projected longest shard "
            f"{max(loads) / 60:.1f} min exceeds the {summary['target_seconds'] / 60:.0f} min "
            f"target; {summary['recommended_shards']} shards would meet it"
        )
    for module in summary["dominant_modules"]:
        print(
            f"::warning title=Dominant test module::{lane}: {module} alone exceeds the "
            f"{summary['target_seconds'] / 60:.0f} min shard target; split it"
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Run one shard command and return its exit status.

    Parameters
    ----------
    argv
        Command arguments; defaults to this process's arguments.

    Returns
    -------
    int
        Zero on success, two for invalid inputs or a failed check.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path())
    commands = parser.add_subparsers(dest="command", required=True)
    planning = commands.add_parser("plan")
    planning.add_argument("--lane", action="append", required=True)
    planning.add_argument("--count", type=int, required=True)
    planning.add_argument("--timings-dir", type=Path, required=True)
    planning.add_argument("--output", type=Path, required=True)
    planning.add_argument("--target-seconds", type=float, default=DEFAULT_TARGET_SECONDS)
    checking = commands.add_parser("verify")
    checking.add_argument("--plan", type=Path, required=True)
    checking.add_argument("--count", type=int, required=True)
    checking.add_argument("--executed", type=Path)
    matrix = commands.add_parser("verify-matrix")
    matrix.add_argument("--workflow", type=Path, required=True)
    matrix.add_argument("--job", action="append", required=True)
    matrix.add_argument("--count", type=int, required=True)
    recording = commands.add_parser("record")
    recording.add_argument("--lane", action="append", required=True)
    recording.add_argument("--count", type=int, required=True)
    recording.add_argument("--plan-dir", type=Path, required=True)
    recording.add_argument("--reports-dir", type=Path, required=True)
    recording.add_argument("--output-dir", type=Path, required=True)
    recording.add_argument("--smoothing", type=float, default=DEFAULT_SMOOTHING)
    args = parser.parse_args(argv)
    try:
        details: list[str] = []
        if args.command == "plan":
            for lane in args.lane:
                output = args.output / _require_lane(lane)
                summary = plan(
                    args.root,
                    lane,
                    args.count,
                    args.timings_dir / f"{lane}.json",
                    output,
                    args.target_seconds,
                )
                verify(args.root, output, args.count)
                _annotate(summary)
                details.append(
                    f"{lane} {summary['modules']} modules, {summary['measured_modules']} measured"
                )
        elif args.command == "verify":
            verify(args.root, args.plan, args.count, args.executed)
            details.append(f"{args.count} shards cover the inventory")
        elif args.command == "verify-matrix":
            for job in args.job:
                verify_matrix(args.workflow, job, args.count)
                details.append(f"{job} runs shards 0..{args.count - 1}")
        else:
            for lane in args.lane:
                planned = args.plan_dir / _require_lane(lane)
                reports = args.reports_dir / lane
                verify(args.root, planned, args.count, reports)
                measured = record(
                    args.root,
                    lane,
                    reports,
                    planned / "timings.json",
                    args.output_dir / f"{lane}.json",
                    args.smoothing,
                )
                details.append(f"{lane} {measured} modules measured")
    except (OSError, ValueError, ElementTree.ParseError) as exc:
        print(f"ci-test-shards: FAIL {args.command}: {exc}", file=sys.stderr)
        return 2
    print(f"ci-test-shards: PASS {args.command}: {'; '.join(details)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
