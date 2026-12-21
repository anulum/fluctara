# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Every Rust crate forbids unsafe code or documents each unsafe block
"""Every Rust crate forbids unsafe code, or documents each unsafe block it needs.

A library crate either inherits the workspace lint table, which forbids unsafe code, or
carries ``#![forbid(unsafe_code)]`` itself. The one crate that exports a C ABI needs
unsafe code; it denies it crate-wide, allows it only in that module and its tests, and
makes Clippy refuse an unsafe block without a ``SAFETY`` comment and an unsafe function
without a ``# Safety`` section. A crate whose tests use unsafe code, such as an
allocation-counting test allocator, makes Clippy refuse the same omissions. Clippy runs
with warnings denied in CI, so these tables are what enforce the rule; this test keeps
them from being loosened unnoticed.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKSPACE = ROOT / "fluctara-rs"
UNSAFE_CRATES = {"fluctara-host-core"}
"""Crates that need unsafe code in their library, with the reason recorded in their lint table."""
DOCUMENTED = {"undocumented_unsafe_blocks": "deny", "missing_safety_doc": "deny"}
UNSAFE_USE = re.compile(r"\bunsafe\s*(?:\{|impl\b|fn\b|extern\b)")


def _members() -> list[Path]:
    """Return the directory of every workspace member crate."""
    manifest = tomllib.loads((WORKSPACE / "Cargo.toml").read_text(encoding="utf-8"))
    return [WORKSPACE / member for member in manifest["workspace"]["members"]]


def _manifest(crate: Path) -> dict[str, object]:
    """Return one crate's parsed manifest."""
    return tomllib.loads((crate / "Cargo.toml").read_text(encoding="utf-8"))


def _clippy(manifest: dict[str, object]) -> dict[str, object]:
    """Return the crate's own Clippy lint levels."""
    lints = manifest.get("lints", {})
    assert isinstance(lints, dict)
    clippy = lints.get("clippy", {})
    assert isinstance(clippy, dict)
    return clippy


def _uses_unsafe(directory: Path) -> bool:
    """Report whether any Rust source below ``directory`` writes unsafe code."""
    return any(
        UNSAFE_USE.search(path.read_text(encoding="utf-8")) for path in directory.rglob("*.rs")
    )


def test_the_workspace_forbids_unsafe_code() -> None:
    """The shared lint table that most crates inherit forbids unsafe code."""
    manifest = tomllib.loads((WORKSPACE / "Cargo.toml").read_text(encoding="utf-8"))
    assert manifest["workspace"]["lints"]["rust"]["unsafe_code"] == "forbid"


def test_every_library_forbids_unsafe_code_or_is_a_named_exception() -> None:
    """A library without the workspace table carries the attribute itself."""
    for crate in _members():
        manifest = _manifest(crate)
        inherits = manifest.get("lints") == {"workspace": True}
        attribute = "#![forbid(unsafe_code)]" in (crate / "src" / "lib.rs").read_text(
            encoding="utf-8"
        )
        if crate.name in UNSAFE_CRATES:
            assert not inherits and not attribute, crate.name
            lints = manifest["lints"]
            assert isinstance(lints, dict)
            assert lints["rust"]["unsafe_code"] == "deny", crate.name
            assert lints["rust"]["unsafe_op_in_unsafe_fn"] == "deny", crate.name
        else:
            assert inherits or attribute, f"{crate.name} does not forbid unsafe code"
            assert not _uses_unsafe(crate / "src"), crate.name


def test_every_crate_with_unsafe_code_documents_each_block() -> None:
    """Clippy refuses an undocumented unsafe block wherever a crate writes one."""
    users = [crate for crate in _members() if _uses_unsafe(crate)]
    assert {crate.name for crate in users} >= UNSAFE_CRATES
    for crate in users:
        clippy = _clippy(_manifest(crate))
        for lint, level in DOCUMENTED.items():
            assert clippy.get(lint) == level, f"{crate.name} lacks clippy::{lint} = {level}"


def test_the_pattern_finds_every_form_of_unsafe_code() -> None:
    """The source scan recognises blocks, impls, functions and extern blocks."""
    for source in (
        "unsafe { f() }",
        "unsafe impl Send for T {}",
        "unsafe fn f() {}",
        'unsafe extern "C" fn f() {}',
    ):
        assert UNSAFE_USE.search(source), source
    for source in ("#![forbid(unsafe_code)]", "// unsafe code is forbidden", "unsafe_op"):
        assert not UNSAFE_USE.search(source), source
