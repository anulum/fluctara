# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Every Rust library refuses an undocumented public item
"""Every Rust library refuses an undocumented public item, and CI builds Rustdoc strictly.

Each workspace library carries ``#![deny(missing_docs)]`` at its crate root, so a public
item without documentation fails the build of that library. CI then builds the whole
workspace's Rustdoc and runs its doctests with ``RUSTDOCFLAGS=-D warnings``, so a broken
intra-doc link or another Rustdoc warning fails as well. Integration tests and binaries
are separate crates and are not held to the attribute.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKSPACE = ROOT / "fluctara-rs"
WORKFLOW = ROOT / ".github" / "workflows" / "ci-documentation.yml"


def _libraries() -> list[Path]:
    """Return the crate root of every workspace member library."""
    manifest = tomllib.loads((WORKSPACE / "Cargo.toml").read_text(encoding="utf-8"))
    return [WORKSPACE / member / "src" / "lib.rs" for member in manifest["workspace"]["members"]]


def test_every_library_denies_missing_documentation() -> None:
    """A library without the attribute could publish an undocumented item unnoticed."""
    libraries = _libraries()
    assert len(libraries) == 20
    missing = [
        path.parent.parent.name
        for path in libraries
        if "#![deny(missing_docs)]" not in path.read_text(encoding="utf-8")
    ]
    assert missing == []


def test_ci_builds_rustdoc_and_doctests_with_warnings_denied() -> None:
    """The documentation workflow turns every Rustdoc warning into a failure."""
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = [step for job in workflow["jobs"].values() for step in job.get("steps", [])]
    rustdoc = {
        step["run"]: step.get("env", {}).get("RUSTDOCFLAGS")
        for step in steps
        if step.get("working-directory") == "fluctara-rs"
    }
    assert rustdoc["cargo doc --workspace --no-deps"] == "-D warnings"
    assert rustdoc["cargo test --doc --workspace"] == "-D warnings"
