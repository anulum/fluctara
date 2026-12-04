# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests for the non-compliant files list
"""``tools/non_compliant_files.py`` against real git, coverage.py and ruff runs.

Every fixture repository is a real git work tree, every coverage report is
written by coverage.py measuring real code, and the docstring count comes from
the ruff the project pins. The marker fixtures assemble each marker from a
comment sign and its text at run time, so this test file is not itself a
carrier of the markers the tool counts.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import runpy
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest
from tools import non_compliant_files as ncf

RUFF = shutil.which("ruff") or str(Path(sys.executable).with_name("ruff"))
HASH = "#"
SLASHES = "/" + "/"
ROWS = {
    "coverage": "ROW-COV",
    "end_to_end": "ROW-E2E",
    "docstrings": "ROW-DOC",
    "markers": "ROW-MARK",
}


def _git(root: Path, *args: str) -> None:
    """Run one git command in ``root`` with a fixed identity."""
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=root,
        check=True,
        capture_output=True,
    )


def _repo(root: Path, files: dict[str, str]) -> Path:
    """Create a committed git repository holding ``files``."""
    root.mkdir(parents=True)
    _git(root, "init", "-q")
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "fixture")
    return root


DRIVER = (
    "import runpy, sys\n"
    "namespace = runpy.run_path(sys.argv[1], run_name='fixture')\n"
    "if len(sys.argv) > 2:\n"
    "    namespace[sys.argv[2]]()\n"
)


def _measure(root: Path, script: str, function: str | None, output: Path) -> Path:
    """Run one fixture file under coverage.py in its own process and write the JSON report.

    A separate process keeps this measurement apart from the one that measures
    the test run itself. The file runs by path, never by import, and the run
    starts in ``root``, so the reported paths are repository-relative, as in
    the project's own runs.
    """
    driver = output.with_suffix(".driver.py")
    driver.write_text(DRIVER, encoding="utf-8")
    data = output.with_suffix(".data")
    env = {**os.environ, "COVERAGE_FILE": str(data)}
    env.pop("COVERAGE_PROCESS_START", None)
    command = [sys.executable, "-m", "coverage"]
    extra = [function] if function is not None else []
    for args in (
        ["run", "--branch", "--source=src/fluctara", str(driver), script, *extra],
        ["json", "-o", str(output)],
    ):
        subprocess.run([*command, *args], cwd=root, env=env, check=True, capture_output=True)
    return output


SOURCE = {
    "src/fluctara/__init__.py": "",
    "src/fluctara/half.py": (
        '"""Half covered."""\n\n\ndef both(flag: bool) -> int:\n    """Branch."""\n'
        "    if flag:\n        return 1\n    return 0\n\n\ndef run() -> int:\n"
        '    """Take one side."""\n    return both(True)\n'
    ),
    "src/fluctara/never.py": '"""Never imported."""\n\nVALUE = 1\n',
}


@pytest.fixture
def measured(tmp_path: Path) -> tuple[Path, Path]:
    """A repository whose ``half`` module is partly covered and ``never`` is not imported."""
    root = _repo(tmp_path / "repo", SOURCE)
    report = _measure(root, "src/fluctara/half.py", "run", tmp_path / "combined.json")
    return root, report


def test_load_coverage_reads_every_measured_file(measured: tuple[Path, Path]) -> None:
    """Statements, branches and the percentage come from coverage.py's own summary."""
    _, report = measured
    gaps = ncf.load_coverage(report)
    names = {Path(name).name: gap for name, gap in gaps.items()}
    assert set(names) == {"__init__.py", "half.py", "never.py"}
    half = names["half.py"]
    assert (half.statements, half.missing_statements) == (6, 1)
    assert (half.branches, half.missing_branches) == (2, 1)
    assert 0 < half.percent < 100
    assert (half.functions, half.functions_run) == (2, 2)
    never = names["never.py"]
    assert never.statements > 0 and never.missing_statements == never.statements
    assert never.functions == 0


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"totals": {}}, "no files table"),
        ({"files": []}, "no files table"),
        ({"files": {"a.py": {"executed_lines": []}}}, "a.py has no summary"),
        ({"files": {"a.py": []}}, "a.py has no summary"),
    ],
)
def test_load_coverage_refuses_a_file_that_is_no_report(
    tmp_path: Path, payload: object, message: str
) -> None:
    """A JSON file without the report's structure is refused, never read as complete."""
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        ncf.load_coverage(path)


def test_load_coverage_reads_a_report_without_function_regions(tmp_path: Path) -> None:
    """A report without per-function regions gives no function counts, never an error.

    The module-level region, reported under the empty name, is not a function.
    """
    summary = {"num_statements": 4, "missing_lines": 1, "percent_covered": 75.0}
    path = tmp_path / "plain.json"
    path.write_text(json.dumps({"files": {"a.py": {"summary": summary}}}), encoding="utf-8")
    assert (
        ncf.load_coverage(path)["a.py"].functions,
        ncf.load_coverage(path)["a.py"].branches,
    ) == (0, 0)
    regions = {
        "": {"summary": {"covered_lines": 3}},
        "f": {"summary": {"covered_lines": 0}},
        "g": {"summary": {"covered_lines": 2}},
    }
    path.write_text(
        json.dumps({"files": {"a.py": {"summary": summary, "functions": regions}}}),
        encoding="utf-8",
    )
    gap = ncf.load_coverage(path)["a.py"]
    assert (gap.functions, gap.functions_run) == (2, 1)


def _gap(
    path: str, statements: int, missing: int, branches: int = 0, missed: int = 0
) -> ncf.CoverageGap:
    """Build one measured file."""
    covered = statements - missing + branches - missed
    total = statements + branches
    percent = 100.0 * covered / total if total else 100.0
    return ncf.CoverageGap(path, statements, missing, branches, missed, percent)


def test_incomplete_lists_only_short_files_worst_first() -> None:
    """Complete files drop out; the lowest coverage leads, ties by path."""
    gaps = {
        "full.py": _gap("full.py", 4, 0, 2, 0),
        "b.py": _gap("b.py", 4, 2),
        "a.py": _gap("a.py", 4, 2),
        "branch.py": _gap("branch.py", 4, 0, 2, 1),
    }
    assert [gap.path for gap in ncf.incomplete(gaps)] == ["a.py", "b.py", "branch.py"]


def test_unexecuted_sources_tells_exercised_from_merely_imported_modules() -> None:
    """A function body must run; a module without functions needs only the import."""
    report = {
        "src/run.py": _gap("src/run.py", 5, 4),
        "src/dead.py": _gap("src/dead.py", 3, 3),
        "src/empty.py": _gap("src/empty.py", 0, 0),
        "src/called.py": dataclasses.replace(
            _gap("src/called.py", 6, 2), functions=2, functions_run=1
        ),
        "src/imported.py": dataclasses.replace(
            _gap("src/imported.py", 6, 3), functions=2, functions_run=0
        ),
    }
    sources = [*report, "src/absent.py"]
    assert ncf.unexecuted_sources(sources, report) == [
        "src/absent.py",
        "src/dead.py",
        "src/imported.py",
    ]


def test_tracked_files_reads_git_and_refuses_a_plain_directory(tmp_path: Path) -> None:
    """Only committed or staged files count, and a directory outside git is refused."""
    root = _repo(tmp_path / "repo", {"b.py": "", "a/c.py": ""})
    (root / "untracked.py").write_text("", encoding="utf-8")
    assert ncf.tracked_files(root) == ["a/c.py", "b.py"]
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(RuntimeError, match="git ls-files failed"):
        ncf.tracked_files(plain)


def test_scan_markers_counts_every_kind_by_language(tmp_path: Path) -> None:
    """Each marker is counted in the language it belongs to, and clean files drop out."""
    python = "\n".join(
        [
            f"x = 1  {HASH} type: " + "ignore[assignment]",
            f"y = 2  {HASH} noqa: E501",
            f"z = 3  {HASH}noqa",
            f"if x:  {HASH} pragma: " + "no cover",
            f"import os  {HASH} nosec B404",
            f"w = 4  {HASH} nosemgrep",
            "@pytest.mark." + "skip(reason='r')",
            "pytest.importor" + "skip('m')",
            "@pytest.mark." + "xfail",
            "@unittest." + "skipIf(True, 'r')",
            "self." + "skipTest('r')",
            "",
        ]
    )
    files = {
        "src/a.py": python,
        "src/clean.py": "VALUE = 'type: " + "ignore in a string is not a comment'\n",
        "crates/lib.rs": "#!"
        + "[allow(dead_code)]\n#"
        + "[allow(clippy::x)]\n#"
        + "[expect(unused)]\nfn f() {}\n",
        "web/a.ts": f"{SLASHES} eslint-"
        + f"disable-next-line\nconst a = 1; {SLASHES} @ts-"
        + "ignore\n",
        "web/b.mjs": "/* istan" + "bul ignore next */\n/* c8 ig" + "nore start */\n",
        "notes.md": f"{HASH} type: " + "ignore is only text here\n",
    }
    root = _repo(tmp_path / "repo", files)
    found = ncf.scan_markers(root, ncf.tracked_files(root))
    assert set(found) == {"src/a.py", "crates/lib.rs", "web/a.ts", "web/b.mjs"}
    assert found["src/a.py"] == Counter(
        {
            "type-check suppression": 1,
            "lint suppression": 2,
            "coverage exclusion": 1,
            "security-scan suppression": 2,
            "skipped or expected-failure test": 5,
        }
    )
    assert found["crates/lib.rs"] == Counter({"Rust lint allowance or expectation": 3})
    assert found["web/a.ts"] == Counter({"JavaScript lint or type suppression": 2})
    assert found["web/b.mjs"] == Counter({"JavaScript coverage exclusion": 2})


def test_docstring_debt_counts_per_file_with_ruff(tmp_path: Path) -> None:
    """Ruff's D1 rules count each undocumented public item in its own file."""
    root = _repo(
        tmp_path / "repo",
        {
            "src/m.py": (
                "def f():\n    return 1\n\n\nclass C:\n    def g(self):\n        return 2\n"
            ),
            "tools/ok.py": '"""Documented."""\n',
            "tests/t.py": '"""Tests."""\n\n\ndef test_x():\n    pass\n',
        },
    )
    assert ncf.docstring_debt(root, [RUFF]) == {"src/m.py": 4, "tests/t.py": 1}


def test_docstring_debt_without_buckets_and_on_a_ruff_failure(tmp_path: Path) -> None:
    """No measured directory gives no count; a failing ruff is an error, not a zero."""
    empty = _repo(tmp_path / "empty", {"README.md": "x\n"})
    assert ncf.docstring_debt(empty, [RUFF]) == {}
    root = _repo(tmp_path / "repo", {"src/m.py": "X = 1\n"})
    with pytest.raises(RuntimeError, match="ruff failed"):
        ncf.docstring_debt(root, [RUFF, "--no-such-option"])


def test_render_names_inputs_rows_and_numbers() -> None:
    """Every heading carries its row and its numbers; the inputs are named."""
    document = ncf.render(
        inputs=ncf.Inputs("abc", "sha256:1", "sha256:2"),
        coverage=[_gap("src/a.py", 10, 3, 4, 1)],
        end_to_end=["src/never.py"],
        docstrings={"src/a.py": 2},
        markers={"src/a.py": Counter({"lint suppression": 2, "coverage exclusion": 1})},
        rows=ROWS,
    )
    assert "`abc`" in document and "`sha256:1`" in document and "`sha256:2`" in document
    assert "## Coverage below 100 % (1 files) — tracked in `ROW-COV`" in document
    assert "| `src/a.py` | 71.43 % | 3 of 10 | 1 of 4 |" in document
    assert "1 source modules." in document and "Tracked in `ROW-E2E`." in document
    assert "- `src/never.py`" in document
    assert "(2 in 1 files) — tracked in `ROW-DOC`" in document
    assert "| `src/a.py` | coverage exclusion ×1, lint suppression ×2 |" in document
    assert "(3 in 1 files) — tracked in `ROW-MARK`" in document
    assert document.endswith("\n")


def test_render_states_empty_headings_and_an_unmeasured_suite() -> None:
    """An empty heading says so, and a missing end-to-end report is never shown as clean."""
    document = ncf.render(
        inputs=ncf.Inputs("abc", "sha256:1", None),
        coverage=[],
        end_to_end=None,
        docstrings={},
        markers={},
        rows=ROWS,
    )
    assert "Every measured file is fully covered." in document
    assert "`not supplied`" in document
    assert (
        "Not measured: no end-to-end coverage report was supplied. Tracked in `ROW-E2E`."
        in document
    )
    assert "No undocumented public item." in document and "No marker." in document


def test_read_rows_requires_a_row_for_every_heading(tmp_path: Path) -> None:
    """Rows are returned in heading order; a missing or empty row is refused."""
    path = tmp_path / "rows.json"
    path.write_text(json.dumps({**ROWS, "extra": "ignored"}), encoding="utf-8")
    assert ncf.read_rows(path) == ROWS
    path.write_text(
        json.dumps({"coverage": "R", "end_to_end": "", "docstrings": 3}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="no tracking row for end_to_end, docstrings, markers"):
        ncf.read_rows(path)


def test_revision_marks_local_changes_and_refuses_a_plain_directory(tmp_path: Path) -> None:
    """A clean tree gives its commit; local changes are marked; outside git is an error."""
    root = _repo(tmp_path / "repo", {"a.py": ""})
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True
    ).stdout.strip()
    assert ncf.revision(root) == head
    (root / "a.py").write_text("X = 1\n", encoding="utf-8")
    assert ncf.revision(root) == head + "+changes"
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(RuntimeError, match="git rev-parse failed"):
        ncf.revision(plain)


def test_file_digest_names_the_exact_bytes(tmp_path: Path) -> None:
    """The digest changes with the content, so a report names the input it read."""
    path = tmp_path / "x.json"
    path.write_bytes(b"{}")
    first = ncf.file_digest(path)
    assert first == "sha256:" + hashlib.sha256(b"{}").hexdigest()
    path.write_bytes(b"{} ")
    assert first != ncf.file_digest(path)


def test_main_writes_the_list_for_a_real_repository(
    measured: tuple[Path, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The command measures a repository end to end, with and without the E2E report."""
    root, combined = measured
    rows = tmp_path / "rows.json"
    rows.write_text(json.dumps(ROWS), encoding="utf-8")
    output = tmp_path / "list.md"
    argv = ["--coverage-json", str(combined), "--rows", str(rows), "--ruff", RUFF]
    assert ncf.main([*argv, "--output", str(output)], root=root) == 0
    first = output.read_text(encoding="utf-8")
    assert "Not measured" in first
    assert "| `src/fluctara/half.py` |" in first and "| `src/fluctara/never.py` |" in first
    assert capsys.readouterr().out.strip() == f"wrote {output}"

    imported = _measure(root, "src/fluctara/half.py", None, tmp_path / "imported.json")
    e2e_argv = [*argv, "--e2e-coverage-json", str(imported), "--output", str(output)]
    assert ncf.main(e2e_argv, root=root) == 0
    second = output.read_text(encoding="utf-8")
    assert "2 source modules." in second and "- `src/fluctara/half.py`" in second

    called = _measure(root, "src/fluctara/half.py", "run", tmp_path / "called.json")
    e2e_argv = [*argv, "--e2e-coverage-json", str(called), "--output", str(output)]
    assert ncf.main(e2e_argv, root=root) == 0
    third = output.read_text(encoding="utf-8")
    assert "1 source modules." in third
    assert "- `src/fluctara/never.py`" in third and "- `src/fluctara/half.py`" not in third


def test_running_the_file_parses_the_command_line(tmp_path: Path) -> None:
    """``python tools/non_compliant_files.py`` reaches the same parser."""
    with pytest.raises(SystemExit) as exit_info:
        sys_argv = sys.argv
        sys.argv = [ncf.__file__, "--help"]
        try:
            runpy.run_path(ncf.__file__, run_name="__main__")
        finally:
            sys.argv = sys_argv
    assert exit_info.value.code == 0
