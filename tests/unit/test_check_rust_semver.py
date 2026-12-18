# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Rust public API comparison gate tests
"""The Rust API gate names every library crate and refuses a report that checked nothing.

The baseline reader runs real ``git`` commands, both in a small repository built in
the test's directory and in this checkout. The report parser reads the text that the
pinned ``cargo-semver-checks`` 0.52.0 printed for this workspace.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from tools.check_rust_semver import (
    baseline_packages,
    checked_crates,
    library_crates,
    plan,
    unchecked_crates,
)

REPO = Path(__file__).resolve().parents[2]
WORKSPACE = REPO / "fluctara-rs"

# Two crates as cargo-semver-checks 0.52.0 reported them for this workspace.
CHECKED_REPORT = """\
     Cloning be2dfc9e
    Building fluctara-closedloop v0.1.0 (current)
       Built [  14.902s] (current)
     Parsing fluctara-closedloop v0.1.0 (current)
      Parsed [   0.023s] (current)
    Building fluctara-closedloop v0.1.0 (baseline)
       Built [  15.519s] (baseline)
     Parsing fluctara-closedloop v0.1.0 (baseline)
      Parsed [   0.022s] (baseline)
    Checking fluctara-closedloop v0.1.0 -> v0.1.0 (no change; assume minor)
     Checked [   0.115s] 208 checks: 208 pass, 71 skip
     Summary no semver update required
    Finished [  50.795s] fluctara-closedloop
    Checking fluctara-types v0.1.0 -> v0.1.0 (no change; assume minor)
     Checked [   0.247s] 208 checks: 208 pass, 71 skip
     Summary no semver update required
    Finished [  10.585s] fluctara-types
"""

# All that `cargo semver-checks --workspace` printed: every crate is publish = false.
VACUOUS_REPORT = "     Cloning be2dfc9e\n"


def test_the_report_parser_counts_only_crates_whose_checks_ran() -> None:
    """A crate counts once its Checking line has a Checked result; a bare clone counts none."""
    assert checked_crates(CHECKED_REPORT) == ["fluctara-closedloop", "fluctara-types"]
    assert checked_crates(VACUOUS_REPORT) == []
    interrupted = CHECKED_REPORT.split("     Checked [   0.247s]")[0]
    assert checked_crates(interrupted) == ["fluctara-closedloop"]


def test_a_report_that_checked_nothing_leaves_every_crate_unchecked() -> None:
    """The workspace command's silent success names both crates as unchecked."""
    compared = ["fluctara-types", "fluctara-closedloop"]
    assert unchecked_crates(compared, VACUOUS_REPORT) == ["fluctara-closedloop", "fluctara-types"]
    assert unchecked_crates(compared, CHECKED_REPORT) == []
    assert unchecked_crates([*compared, "fluctara-audio"], CHECKED_REPORT) == ["fluctara-audio"]


def test_only_packages_that_build_a_library_are_named() -> None:
    """Packages with a library-kind target are named, sorted; a binary-only package is not."""
    metadata = {
        "packages": [
            {"name": "fluctara-wasm", "targets": [{"kind": ["cdylib", "rlib"]}]},
            {"name": "fluctara-tool", "targets": [{"kind": ["bin"]}]},
            {"name": "fluctara-types", "targets": [{"kind": ["lib"]}, {"kind": ["test"]}]},
        ]
    }
    assert library_crates(metadata) == ["fluctara-types", "fluctara-wasm"]


def test_the_plan_compares_shared_crates_and_reports_added_and_removed_ones() -> None:
    """A crate only in the current tree is added; one only at the baseline is removed."""
    compared, added, removed = plan(["c", "a", "new"], {"a", "c", "gone"})
    assert compared == ["a", "c"]
    assert added == ["new"]
    assert removed == ["gone"]
    assert plan(["a"], {"a"}) == (["a"], [], [])


def _git(repo: Path, *args: str) -> str:
    """Run one real git command in ``repo`` without the user's or system's git config."""
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=repo,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _write_manifest(path: Path, name: str) -> None:
    """Write a minimal Cargo manifest for package ``name`` at ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'[package]\nname = "{name}"\n', encoding="utf-8")


def test_a_crate_added_after_the_baseline_is_absent_from_it(tmp_path: Path) -> None:
    """In a real repository the baseline revision lists only the crates it already had."""
    repo = tmp_path / "repo"
    crates = repo / "fluctara-rs" / "crates"
    _write_manifest(crates / "first" / "Cargo.toml", "first")
    _git(tmp_path, "init", "-q", str(repo))
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "one")
    baseline = _git(repo, "rev-parse", "HEAD")
    _write_manifest(crates / "second-dir" / "Cargo.toml", "second")
    _write_manifest(crates / "second-dir" / "fuzz" / "Cargo.toml", "second-fuzz")
    (crates / "README.md").write_text("Crates.\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "two")

    workspace = repo / "fluctara-rs"
    assert baseline_packages(baseline, workspace) == {"first"}
    assert baseline_packages("HEAD", workspace) == {"first", "second"}


def test_the_checked_out_workspace_lists_its_own_crates() -> None:
    """At HEAD the baseline reader finds every crate whose manifest is in this checkout."""
    names = baseline_packages("HEAD", WORKSPACE)
    on_disk = {path.parent.name for path in (WORKSPACE / "crates").glob("*/Cargo.toml")}
    assert names == on_disk
    assert {"fluctara-closedloop", "fluctara-types", "fluctara-worklet-wasm"} <= names
