# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Duration-balanced CI test module shards
"""Verify the CI shard planner: complete inventory, timed balance, growth warnings, records."""

from __future__ import annotations

import json
import math
import runpy
import sys
from pathlib import Path

import pytest
from tools import ci_test_shards as shards

REPO = Path(__file__).resolve().parents[2]


def _repo(tmp_path: Path, names: list[str]) -> Path:
    """Create a repository root whose ``tests/`` holds the given module paths."""
    for name in names:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
    return tmp_path


def _snapshot(path: Path, lane: str, durations: dict[str, object]) -> Path:
    """Write a timing snapshot for ``lane``."""
    payload = {"schema": shards.SCHEMA, "lane": lane, "durations": durations}
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _junit(path: Path, cases: list[tuple[str, str]]) -> Path:
    """Write a JUnit report holding ``(classname, time)`` cases."""
    body = "".join(f'<testcase classname="{cls}" name="t" time="{sec}"/>' for cls, sec in cases)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'<testsuites><testsuite name="pytest">{body}</testsuite></testsuites>')
    return path


MODULES = [
    "tests/unit/test_a.py",
    "tests/unit/test_b.py",
    "tests/integration/test_c.py",
    "tests/e2e/test_d.py",
    "tests/unit/e_test.py",
]


def test_discovery_finds_every_pytest_module_and_nothing_else(tmp_path: Path) -> None:
    """``test_*.py`` and ``*_test.py`` modules are found at any depth; helpers are not."""
    root = _repo(tmp_path, [*MODULES, "tests/unit/helper.py", "tests/conftest.py"])
    assert shards.discover(root) == sorted(MODULES)


def test_discovery_leaves_out_the_site_unittest_modules(tmp_path: Path) -> None:
    """``tests/website`` runs in pages.yml with the site lock, so no pytest shard gets it."""
    root = _repo(tmp_path, [*MODULES, "tests/website/test_editions.py"])
    assert shards.discover(root) == sorted(MODULES)
    assert shards.NON_PYTEST_TEST_DIRS == ("tests/website/",)


def test_the_repository_inventory_is_every_tracked_test_module() -> None:
    """On this repository the planner discovers more than a thousand modules, all under tests."""
    inventory = shards.discover(REPO)
    assert len(inventory) > 1000
    assert all(name.startswith("tests/") for name in inventory)


def test_a_missing_snapshot_is_a_cold_run(tmp_path: Path) -> None:
    """No path and an absent file both yield no timings."""
    assert shards.read_timings(None, "py311") == {}
    assert shards.read_timings(tmp_path / "absent.json", "py311") == {}


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (["not", "an", "object"], "unsupported"),
        ({"schema": "other", "lane": "py311", "durations": {}}, "unsupported"),
        ({"schema": shards.SCHEMA, "lane": "coverage", "durations": {}}, "belongs to lane"),
        ({"schema": shards.SCHEMA, "lane": "py311", "durations": []}, "must be an object"),
        ({"schema": shards.SCHEMA, "lane": "py311", "durations": {"m": True}}, "positive"),
        ({"schema": shards.SCHEMA, "lane": "py311", "durations": {"m": 0}}, "positive"),
        ({"schema": shards.SCHEMA, "lane": "py311", "durations": {"m": -1.0}}, "positive"),
        ({"schema": shards.SCHEMA, "lane": "py311", "durations": {"m": "1"}}, "positive"),
    ],
)
def test_a_malformed_snapshot_is_refused(tmp_path: Path, payload: object, message: str) -> None:
    """A wrong schema, lane, container or entry is refused before any test runs."""
    path = tmp_path / "timings.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        shards.read_timings(path, "py311")


def test_a_nonfinite_snapshot_entry_is_refused(tmp_path: Path) -> None:
    """``NaN`` and infinity are not durations."""
    path = tmp_path / "timings.json"
    path.write_text(f'{{"schema": "{shards.SCHEMA}", "lane": "py311", "durations": {{"m": NaN}}}}')
    with pytest.raises(ValueError, match="positive finite"):
        shards.read_timings(path, "py311")


def test_a_valid_snapshot_reads_as_floats(tmp_path: Path) -> None:
    """Integer and float seconds both read as floats."""
    path = _snapshot(tmp_path / "t.json", "py311", {"a": 2, "b": 0.5})
    assert shards.read_timings(path, "py311") == {"a": 2.0, "b": 0.5}


@pytest.mark.parametrize("count", [0, 6, shards.MAXIMUM_SHARDS + 1])
def test_a_shard_count_that_does_not_fit_is_refused(count: int) -> None:
    """Zero shards, more shards than modules and more than the maximum are refused."""
    with pytest.raises(ValueError, match="shard count"):
        shards.partition(list(MODULES), count, {})


def test_duplicate_modules_are_refused() -> None:
    """The discovery list must be unique."""
    with pytest.raises(ValueError, match="shard count"):
        shards.partition([MODULES[0], MODULES[0]], 1, {})


def test_the_cold_plan_is_a_deterministic_round_robin() -> None:
    """Without timings the sorted list is dealt round robin, identically every time."""
    modules = sorted(MODULES)
    first = shards.partition(modules, 2, {})
    assert first == [modules[0::2], modules[1::2]]
    assert shards.partition(modules, 2, {}) == first


def test_the_timed_plan_balances_longest_first_and_weighs_unknown_modules_by_median() -> None:
    """The longest module gets a shard of its own; an unmeasured module weighs the median."""
    modules = ["m1", "m2", "m3", "m4", "new"]
    timings = {"m1": 200.0, "m2": 40.0, "m3": 30.0, "m4": 30.0, "gone": 1.0}
    planned = shards.partition(modules, 2, timings)
    assert planned == [["m1"], ["m2", "m3", "m4", "new"]]
    assert sorted(name for shard in planned for name in shard) == modules
    assert "gone" not in {name for shard in planned for name in shard}


def test_a_cold_summary_projects_nothing() -> None:
    """A cold plan has no projected loads and no findings."""
    summary = shards.summarise([["a"], ["b"]], {}, 60.0)
    assert summary == {
        "projected_seconds": None,
        "recommended_shards": None,
        "dominant_modules": [],
    }


def test_a_balanced_summary_recommends_nothing() -> None:
    """Loads under the target need no more shards."""
    summary = shards.summarise([["a"], ["b"]], {"a": 10.0, "b": 20.0}, 60.0)
    assert summary["projected_seconds"] == [10.0, 20.0]
    assert summary["recommended_shards"] is None
    assert summary["dominant_modules"] == []


def test_an_outgrown_summary_recommends_more_shards_and_names_dominant_modules() -> None:
    """Over the target the summary asks for enough shards and names a module above it."""
    summary = shards.summarise([["big", "a"], ["b"]], {"big": 90.0, "a": 30.0, "b": 30.0}, 60.0)
    assert summary["projected_seconds"] == [120.0, 30.0]
    assert summary["recommended_shards"] == 3
    assert summary["dominant_modules"] == ["big"]


def test_the_recommendation_never_exceeds_the_maximum() -> None:
    """Even a huge suite is never told to use more shards than the planner accepts."""
    summary = shards.summarise([["a"]], {"a": 1e9}, 1.0)
    assert summary["recommended_shards"] == shards.MAXIMUM_SHARDS


def test_plan_writes_inventory_shards_snapshot_and_summary(tmp_path: Path) -> None:
    """The plan directory holds everything a shard and the recorder need."""
    root = _repo(tmp_path / "repo", MODULES)
    timings = _snapshot(tmp_path / "t.json", "coverage", {MODULES[0]: 5.0, "tests/gone.py": 1.0})
    output = tmp_path / "plan"
    summary = shards.plan(root, "coverage", 2, timings, output, target_seconds=60.0)
    assert (output / "inventory.txt").read_text().splitlines() == sorted(MODULES)
    lists = [(output / f"shard-{k}.txt").read_text().splitlines() for k in range(2)]
    assert sorted(lists[0] + lists[1]) == sorted(MODULES)
    used = json.loads((output / "timings.json").read_text())
    assert used == {
        "schema": shards.SCHEMA,
        "lane": "coverage",
        "durations": {MODULES[0]: 5.0, "tests/gone.py": 1.0},
    }
    assert json.loads((output / "summary.json").read_text()) == summary
    assert summary["modules"] == 5 and summary["measured_modules"] == 1


@pytest.mark.parametrize("target", [0.0, -1.0, math.inf, math.nan])
def test_plan_refuses_an_invalid_target(tmp_path: Path, target: float) -> None:
    """The target duration must be positive and finite."""
    with pytest.raises(ValueError, match="target"):
        shards.plan(_repo(tmp_path, MODULES), "py311", 2, None, tmp_path / "p", target)


def test_plan_refuses_an_invalid_lane(tmp_path: Path) -> None:
    """A lane is a short lowercase identifier."""
    with pytest.raises(ValueError, match="lane"):
        shards.plan(_repo(tmp_path, MODULES), "Py 3.11", 2, None, tmp_path / "p")


def _planned(tmp_path: Path, count: int = 2) -> tuple[Path, Path]:
    """Return a repository and a cold plan of it."""
    root = _repo(tmp_path / "repo", MODULES)
    output = tmp_path / "plan"
    shards.plan(root, "py313", count, None, output)
    return root, output


def test_verify_accepts_a_complete_plan_and_matching_executed_lists(tmp_path: Path) -> None:
    """A plan whose shards ran exactly their lists passes."""
    root, output = _planned(tmp_path)
    executed = tmp_path / "executed"
    executed.mkdir()
    for k in range(2):
        (executed / f"shard-{k}.txt").write_text((output / f"shard-{k}.txt").read_text())
    shards.verify(root, output, 2)
    shards.verify(root, output, 2, executed)


def test_verify_refuses_a_missing_or_extra_shard(tmp_path: Path) -> None:
    """The plan must hold exactly the expected shard lists."""
    root, output = _planned(tmp_path)
    with pytest.raises(ValueError, match="expected exactly 3"):
        shards.verify(root, output, 3)
    (output / "shard-1.txt").unlink()
    with pytest.raises(ValueError, match="expected exactly 2"):
        shards.verify(root, output, 2)


def test_verify_refuses_an_empty_or_duplicated_shard(tmp_path: Path) -> None:
    """Shard lists are nonempty and disjoint."""
    root, output = _planned(tmp_path)
    first = (output / "shard-0.txt").read_text()
    (output / "shard-1.txt").write_text(first)
    with pytest.raises(ValueError, match="disjoint"):
        shards.verify(root, output, 2)
    (output / "shard-1.txt").write_text("")
    with pytest.raises(ValueError, match="nonempty"):
        shards.verify(root, output, 2)


def test_verify_refuses_a_plan_that_no_longer_matches_the_inventory(tmp_path: Path) -> None:
    """A module added after planning, or a stale inventory file, fails the check."""
    root, output = _planned(tmp_path)
    _repo(root, ["tests/unit/test_new.py"])
    with pytest.raises(ValueError, match="inventory"):
        shards.verify(root, output, 2)
    (root / "tests/unit/test_new.py").unlink()
    (output / "inventory.txt").write_text("tests/other.py\n")
    with pytest.raises(ValueError, match="inventory"):
        shards.verify(root, output, 2)


def test_verify_refuses_a_shard_that_ran_another_list(tmp_path: Path) -> None:
    """A missing or different executed list means a shard did not run its plan."""
    root, output = _planned(tmp_path)
    executed = tmp_path / "executed"
    executed.mkdir()
    (executed / "shard-0.txt").write_text((output / "shard-0.txt").read_text())
    with pytest.raises(ValueError, match="shard 1 did not run"):
        shards.verify(root, output, 2, executed)
    (executed / "shard-1.txt").write_text("tests/unit/test_a.py\n")
    with pytest.raises(ValueError, match="shard 1 did not run"):
        shards.verify(root, output, 2, executed)


def test_verify_matrix_checks_the_shard_list(tmp_path: Path) -> None:
    """The job's matrix must be exactly ``0 .. count - 1``; a missing job fails."""
    workflow = tmp_path / "ci.yml"
    workflow.write_text("jobs:\n  suite:\n    strategy:\n      matrix:\n        shard: [0, 1]\n")
    shards.verify_matrix(workflow, "suite", 2)
    with pytest.raises(ValueError, match="must run shards 0..2"):
        shards.verify_matrix(workflow, "suite", 3)
    with pytest.raises(ValueError, match="other"):
        shards.verify_matrix(workflow, "other", 2)


def test_the_real_workflows_run_their_planned_shard_counts() -> None:
    """Every sharded CI job runs its planned count: eight per leg, fourteen for coverage."""
    workflows = REPO / ".github" / "workflows"
    shards.verify_matrix(workflows / "ci-unit-quality.yml", "python", 8)
    shards.verify_matrix(workflows / "ci-unit-quality.yml", "coverage", 14)
    shards.verify_matrix(workflows / "ci-compiler-ffi.yml", "python-with-rust-suite", 8)


def test_record_folds_new_measurements_and_keeps_only_live_modules(tmp_path: Path) -> None:
    """Measured modules are smoothed, unmeasured live ones kept, removed ones dropped."""
    root = _repo(tmp_path / "repo", MODULES)
    previous = _snapshot(
        tmp_path / "old.json",
        "py311",
        {"tests/unit/test_a.py": 10.0, "tests/unit/test_b.py": 4.0, "tests/gone.py": 9.0},
    )
    reports = tmp_path / "reports"
    _junit(
        reports / "shard-0" / "junit.xml",
        [
            ("tests.unit.test_a", "2.0"),
            ("tests.unit.test_a.TestCase", "4.0"),
            ("tests.integration.test_c", "0.0"),
            ("unrelated.module", "7.0"),
        ],
    )
    output = tmp_path / "out" / "next.json"
    assert shards.record(root, "py311", reports, previous, output, smoothing=0.5) == 2
    written = json.loads(output.read_text())
    assert written["schema"] == shards.SCHEMA and written["lane"] == "py311"
    assert written["durations"] == {
        "tests/integration/test_c.py": 0.001,
        "tests/unit/test_a.py": 8.0,
        "tests/unit/test_b.py": 4.0,
    }


def test_record_takes_a_structural_change_unsmoothed(tmp_path: Path) -> None:
    """A module that was split or rewritten takes its new cost at once; jitter is smoothed.

    The 2026-12-04 figure-sweep split left ``test_figure_sweep.py`` at 759 s in the
    snapshot while it measured 24 s; smoothing halved the ghost once per run.
    """
    modules = [
        "tests/unit/test_split.py",
        "tests/unit/test_grown.py",
        "tests/unit/test_jitter.py",
        "tests/unit/test_small.py",
    ]
    root = _repo(tmp_path / "repo", modules)
    previous = _snapshot(
        tmp_path / "old.json",
        "coverage",
        {
            "tests/unit/test_split.py": 759.0,
            "tests/unit/test_grown.py": 20.0,
            "tests/unit/test_jitter.py": 100.0,
            "tests/unit/test_small.py": 10.0,
        },
    )
    reports = tmp_path / "reports"
    _junit(
        reports / "junit.xml",
        [
            ("tests.unit.test_split", "24.0"),
            ("tests.unit.test_grown", "140.0"),
            ("tests.unit.test_jitter", "60.0"),
            ("tests.unit.test_small", "30.0"),
        ],
    )
    output = tmp_path / "next.json"
    assert shards.record(root, "coverage", reports, previous, output, smoothing=0.5) == 4
    assert json.loads(output.read_text())["durations"] == {
        # 759 -> 24 and 20 -> 140: a factor above two and over 30 s apart, taken as measured.
        "tests/unit/test_split.py": 24.0,
        "tests/unit/test_grown.py": 140.0,
        # 100 -> 60 is under a factor of two, and 10 -> 30 only 20 s apart: smoothed.
        "tests/unit/test_jitter.py": 80.0,
        "tests/unit/test_small.py": 20.0,
    }


def test_record_without_a_previous_snapshot_takes_the_measurement(tmp_path: Path) -> None:
    """A cold run records the measured durations as they are."""
    root = _repo(tmp_path / "repo", MODULES)
    reports = tmp_path / "reports"
    _junit(reports / "r.xml", [("tests.e2e.test_d", "3.5")])
    output = tmp_path / "next.json"
    assert shards.record(root, "rust", reports, None, output) == 1
    assert json.loads(output.read_text())["durations"] == {"tests/e2e/test_d.py": 3.5}


@pytest.mark.parametrize("seconds", ["-1", "nan", "inf"])
def test_record_refuses_an_invalid_junit_duration(tmp_path: Path, seconds: str) -> None:
    """Negative or nonfinite JUnit durations are refused."""
    root = _repo(tmp_path / "repo", MODULES)
    _junit(tmp_path / "reports" / "r.xml", [("tests.unit.test_a", seconds)])
    with pytest.raises(ValueError, match="nonnegative and finite"):
        shards.record(root, "py311", tmp_path / "reports", None, tmp_path / "n.json")


def test_record_refuses_reports_without_a_live_module(tmp_path: Path) -> None:
    """Reports that measure no live module cannot become a snapshot."""
    root = _repo(tmp_path / "repo", MODULES)
    _junit(tmp_path / "reports" / "r.xml", [("other.module", "1.0")])
    with pytest.raises(ValueError, match="no live module"):
        shards.record(root, "py311", tmp_path / "reports", None, tmp_path / "n.json")


@pytest.mark.parametrize("smoothing", [0.0, 1.5, -0.1])
def test_record_refuses_invalid_smoothing(tmp_path: Path, smoothing: float) -> None:
    """Smoothing is a weight in ``(0, 1]``."""
    with pytest.raises(ValueError, match="smoothing"):
        shards.record(tmp_path, "py311", tmp_path, None, tmp_path / "n.json", smoothing)


def test_record_refuses_an_invalid_lane(tmp_path: Path) -> None:
    """The recorded lane must be a short lowercase identifier."""
    with pytest.raises(ValueError, match="lane"):
        shards.record(tmp_path, "", tmp_path, None, tmp_path / "n.json")


def test_annotations_report_cold_outgrown_and_dominant_plans(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Cold plans get a notice; outgrown plans and dominant modules get warnings."""
    shards._annotate(
        {
            "lane": "py311",
            "projected_seconds": None,
            "recommended_shards": None,
            "dominant_modules": [],
            "target_seconds": 900.0,
        }
    )
    shards._annotate(
        {
            "lane": "coverage",
            "projected_seconds": [1200.0, 300.0],
            "recommended_shards": 3,
            "dominant_modules": ["tests/unit/test_big.py"],
            "target_seconds": 900.0,
        }
    )
    shards._annotate(
        {
            "lane": "rust",
            "projected_seconds": [300.0],
            "recommended_shards": None,
            "dominant_modules": [],
            "target_seconds": 900.0,
        }
    )
    out = capsys.readouterr().out.splitlines()
    assert out == [
        "::notice title=Cold shard plan::py311: no timing snapshot, round robin",
        "::warning title=Shards outgrown::coverage: projected longest shard 20.0 min exceeds "
        "the 15 min target; 3 shards would meet it",
        "::warning title=Dominant test module::coverage: tests/unit/test_big.py alone exceeds "
        "the 15 min shard target; split it",
    ]


def _ran_plan(plan_dir: Path, reports: Path, lane: str, count: int) -> None:
    """Copy each planned list into ``reports/<lane>`` with one JUnit report per shard."""
    target = reports / lane
    target.mkdir(parents=True, exist_ok=True)
    for k in range(count):
        listed = (plan_dir / lane / f"shard-{k}.txt").read_text()
        (target / f"shard-{k}.txt").write_text(listed)
        cases = [(name.removesuffix(".py").replace("/", "."), "1.5") for name in listed.split()]
        _junit(target / f"junit-{k}.xml", cases)


def test_the_command_line_plans_verifies_and_records_several_lanes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Plan, verify, verify-matrix and record report PASS through the real parser."""
    root = _repo(tmp_path / "repo", MODULES)
    timings = tmp_path / "timings"
    timings.mkdir()
    _snapshot(timings / "coverage.json", "coverage", {MODULES[0]: 9.0})
    base = ["--root", str(root)]
    plan_dir = tmp_path / "plan"
    assert (
        shards.main(
            [
                *base,
                "plan",
                "--lane",
                "py311",
                "--lane",
                "coverage",
                "--count",
                "2",
                "--timings-dir",
                str(timings),
                "--output",
                str(plan_dir),
            ]
        )
        == 0
    )
    assert shards.main([*base, "verify", "--plan", str(plan_dir / "py311"), "--count", "2"]) == 0
    workflow = tmp_path / "ci.yml"
    workflow.write_text(
        "jobs:\n  s:\n    strategy:\n      matrix:\n        shard: [0, 1]\n"
        "  t:\n    strategy:\n      matrix:\n        shard: [0, 1]\n"
    )
    assert (
        shards.main(
            [
                "verify-matrix",
                "--workflow",
                str(workflow),
                "--job",
                "s",
                "--job",
                "t",
                "--count",
                "2",
            ]
        )
        == 0
    )
    reports = tmp_path / "reports"
    _ran_plan(plan_dir, reports, "py311", 2)
    _ran_plan(plan_dir, reports, "coverage", 2)
    out_dir = tmp_path / "next"
    assert (
        shards.main(
            [
                *base,
                "record",
                "--lane",
                "py311",
                "--lane",
                "coverage",
                "--count",
                "2",
                "--plan-dir",
                str(plan_dir),
                "--reports-dir",
                str(reports),
                "--output-dir",
                str(out_dir),
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "PASS plan: py311 5 modules, 0 measured; coverage 5 modules, 1 measured" in out
    assert "::notice title=Cold shard plan::py311" in out
    assert "PASS verify: 2 shards cover the inventory" in out
    assert "PASS verify-matrix: s runs shards 0..1; t runs shards 0..1" in out
    assert "PASS record: py311 5 modules measured; coverage 5 modules measured" in out
    coverage = json.loads((out_dir / "coverage.json").read_text())["durations"]
    assert coverage[MODULES[0]] == 5.25 and coverage[MODULES[1]] == 1.5


def test_the_command_line_fails_closed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A failed check, an unreadable report, a shard off plan and an existing plan exit 2."""
    root = _repo(tmp_path / "repo", MODULES)
    base = ["--root", str(root)]
    assert shards.main([*base, "verify", "--plan", str(tmp_path / "none"), "--count", "2"]) == 2
    plan_dir = tmp_path / "plan"
    plan_args = [
        *base,
        "plan",
        "--lane",
        "py311",
        "--count",
        "2",
        "--timings-dir",
        str(tmp_path / "none"),
        "--output",
        str(plan_dir),
    ]
    assert shards.main(plan_args) == 0
    assert shards.main(plan_args) == 2
    reports = tmp_path / "reports"
    _ran_plan(plan_dir, reports, "py311", 2)
    record_args = [
        *base,
        "record",
        "--lane",
        "py311",
        "--count",
        "2",
        "--plan-dir",
        str(plan_dir),
        "--reports-dir",
        str(reports),
        "--output-dir",
        str(tmp_path / "next"),
    ]
    (reports / "py311" / "junit-0.xml").write_text("<testsuite>")
    assert shards.main(record_args) == 2
    (reports / "py311" / "shard-1.txt").write_text("tests/unit/test_a.py\n")
    assert shards.main(record_args) == 2
    assert (
        shards.main(
            [
                "verify-matrix",
                "--workflow",
                str(tmp_path / "absent.yml"),
                "--job",
                "s",
                "--count",
                "2",
            ]
        )
        == 2
    )
    err = capsys.readouterr().err
    assert err.count("ci-test-shards: FAIL") == 5
    assert "shard 1 did not run its planned module list" in err


def test_the_script_entry_runs_main(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Running the file as a script exits with the command's status."""
    root = _repo(tmp_path / "repo", MODULES)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "ci_test_shards.py",
            "--root",
            str(root),
            "plan",
            "--lane",
            "py311",
            "--count",
            "2",
            "--timings-dir",
            str(tmp_path / "none"),
            "--output",
            str(tmp_path / "plan"),
        ],
    )
    with pytest.raises(SystemExit) as raised:
        runpy.run_path(str(REPO / "tools" / "ci_test_shards.py"), run_name="__main__")
    assert raised.value.code == 0
