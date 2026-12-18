# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Rust public API comparison gate tests
"""The Rust API gate names every library crate and refuses a report that checked nothing.

:func:`decide` is fed report text that the pinned ``cargo-semver-checks`` 0.52.0 printed
for this workspace, real crate lists and real exit statuses. The baseline reader runs real
``git`` and ``cargo metadata`` on a small workspace committed in the test's directory,
with a binary-only member and a member outside ``crates/``, and on this checkout.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from tools.check_rust_semver import (
    Verdict,
    baseline_libraries,
    checked_crates,
    compared_crates,
    decide,
    library_crates,
    workspace_metadata,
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

# The first crate's check never reported a result; the second one did.
UNPAIRED_THEN_PAIRED = """\
    Checking fluctara-closedloop v0.1.0 -> v0.1.0 (no change; assume minor)
    Checking fluctara-types v0.1.0 -> v0.1.0 (no change; assume minor)
     Checked [   0.247s] 208 checks: 208 pass, 71 skip
     Summary no semver update required
    Finished [  10.585s] fluctara-types
"""

# A removed public function, as the tool reported it with exit status 100.
BREAK_REPORT = """\
--- failure function_missing: pub fn removed or renamed ---

Failed in:
  function fluctara_dsp_core::fft::radix2_twiddle_len, previously in file src/fft.rs:34
  function fluctara_dsp_core::radix2_twiddle_len, previously in file src/fft.rs:34
    Checking fluctara-dsp-core v0.1.0 -> v0.1.0 (no change; assume minor)
     Checked [   0.107s] 208 checks: 207 pass, 1 fail, 0 warn, 71 skip

     Summary semver requires new major version: 1 major and 0 minor checks failed
    Finished [   2.198s] fluctara-dsp-core
"""

BOTH = ["fluctara-closedloop", "fluctara-types"]


def test_the_report_parser_counts_only_crates_whose_checks_ran() -> None:
    """A crate counts once its Checking line has a Checked result; a bare clone counts none."""
    assert checked_crates(CHECKED_REPORT) == BOTH
    assert checked_crates(VACUOUS_REPORT) == []
    interrupted = CHECKED_REPORT.split("     Checked [   0.247s]")[0]
    assert checked_crates(interrupted) == ["fluctara-closedloop"]


def test_a_result_line_counts_only_for_the_crate_it_follows() -> None:
    """An unpaired crate followed by a paired one leaves the first one unchecked."""
    assert checked_crates(UNPAIRED_THEN_PAIRED) == ["fluctara-types"]


def test_every_compared_crate_reported_checked_passes() -> None:
    """Both crates checked: exit 0, the new crate listed and the count reported."""
    current = [*BOTH, "fluctara-worklet-wasm"]
    verdict = decide(current, BOTH, 0, CHECKED_REPORT)
    assert verdict == Verdict(
        0,
        (
            "new since the baseline, nothing to compare: fluctara-worklet-wasm",
            "checked 2 of 3 library crates",
        ),
        (),
    )


def test_a_report_that_checked_nothing_fails() -> None:
    """The workspace command's silent success, exit 0, fails and names both crates."""
    verdict = decide(BOTH, BOTH, 0, VACUOUS_REPORT)
    assert verdict.exit_code == 1
    assert verdict.errors == ("not checked: fluctara-closedloop, fluctara-types",)


def test_a_crate_whose_result_belongs_to_the_next_one_fails() -> None:
    """Exit 0 with one crate unpaired still fails for that crate."""
    verdict = decide(BOTH, BOTH, 0, UNPAIRED_THEN_PAIRED)
    assert verdict.exit_code == 1
    assert verdict.errors == ("not checked: fluctara-closedloop",)


def test_a_breaking_change_keeps_the_tools_exit_status() -> None:
    """A failed comparison returns the tool's own status even though its crate was checked."""
    crates = ["fluctara-dsp-core"]
    verdict = decide(crates, crates, 100, BREAK_REPORT)
    assert verdict.exit_code == 100
    assert verdict.errors == ("cargo semver-checks exited 100",)
    assert decide(crates, crates, -9, BREAK_REPORT).exit_code == 1


def test_a_library_crate_removed_since_the_baseline_fails() -> None:
    """A complete, passing report cannot hide a library crate that has gone."""
    verdict = decide(["fluctara-closedloop"], BOTH, 0, CHECKED_REPORT)
    assert verdict.exit_code == 1
    assert verdict.errors == ("library crates removed since the baseline: fluctara-types",)


def test_nothing_to_compare_fails() -> None:
    """When no crate existed at the baseline, the gate fails instead of passing empty."""
    verdict = decide(["fluctara-worklet-wasm"], [], 0, CHECKED_REPORT)
    assert verdict.exit_code == 1
    assert verdict.errors == ("no library crate exists at the baseline to compare",)
    assert verdict.notes == ("new since the baseline, nothing to compare: fluctara-worklet-wasm",)


def test_a_comparison_that_did_not_run_fails() -> None:
    """Crates to compare but no run fails, and so does a workspace without libraries."""
    assert decide(BOTH, BOTH, None, "") == Verdict(1, (), ("cargo semver-checks did not run",))
    assert decide([], [], 0, CHECKED_REPORT).errors == ("no library crate found in the workspace",)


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
    assert compared_crates(["c", "a", "new"], ["a", "c", "gone"]) == ["a", "c"]


def test_each_library_target_kind_counts_alone_and_no_other_kind_does() -> None:
    """Every library kind makes a package a library on its own; tools and tests never do."""
    kinds = ["lib", "rlib", "cdylib", "staticlib", "proc-macro"]
    others = ["bin", "test", "bench", "example", "custom-build"]
    metadata = {
        "packages": [{"name": kind, "targets": [{"kind": [kind]}]} for kind in kinds + others]
    }
    assert library_crates(metadata) == sorted(kinds)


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


def _member(workspace: Path, path: str, name: str, source: str) -> None:
    """Write a minimal member package at ``path`` whose only target is ``source``."""
    root = workspace / path
    (root / "src").mkdir(parents=True)
    (root / "Cargo.toml").write_text(
        f'[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2021"\n', encoding="utf-8"
    )
    body = "fn main() {}\n" if source == "main.rs" else "pub fn value() -> u8 { 1 }\n"
    (root / "src" / source).write_text(body, encoding="utf-8")


def _workspace(workspace: Path, members: list[str]) -> None:
    """Write the workspace root manifest listing ``members``."""
    listed = ", ".join(f'"{member}"' for member in members)
    (workspace / "Cargo.toml").write_text(
        f'[workspace]\nresolver = "2"\nmembers = [{listed}]\n', encoding="utf-8"
    )


def test_the_baseline_is_read_from_its_own_workspace_members(tmp_path: Path) -> None:
    """Members anywhere count; a binary-only member is no library on either side."""
    repo = tmp_path / "repo"
    workspace = repo / "rust"
    workspace.mkdir(parents=True)
    _member(workspace, "crates/alpha", "alpha", "lib.rs")
    _member(workspace, "tools/runner", "runner", "main.rs")
    _member(workspace, "extra/beta", "beta", "lib.rs")
    _workspace(workspace, ["crates/alpha", "tools/runner", "extra/beta"])
    _git(tmp_path, "init", "-q", str(repo))
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "one")
    baseline = _git(repo, "rev-parse", "HEAD")
    _member(workspace, "crates/gamma", "gamma", "lib.rs")
    _workspace(workspace, ["crates/alpha", "tools/runner", "extra/beta", "crates/gamma"])
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "two")

    then = baseline_libraries(baseline, workspace)
    now = library_crates(workspace_metadata(workspace))
    assert then == ["alpha", "beta"]
    assert now == ["alpha", "beta", "gamma"]
    assert baseline_libraries("HEAD", workspace) == now
    assert decide(now, then, None, "") == Verdict(
        1,
        ("new since the baseline, nothing to compare: gamma",),
        ("cargo semver-checks did not run",),
    )


def test_this_checkout_reads_the_same_crates_from_git_and_from_cargo() -> None:
    """At HEAD the baseline reader finds exactly the workspace's own library crates."""
    now = library_crates(workspace_metadata(WORKSPACE))
    assert baseline_libraries("HEAD", WORKSPACE) == now
    assert {"fluctara-closedloop", "fluctara-types", "fluctara-worklet-wasm"} <= set(now)
