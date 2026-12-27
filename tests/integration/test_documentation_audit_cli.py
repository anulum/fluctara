# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Documentation audit command failure boundaries
"""Run the real audit command and native checker against invalid inputs."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    """Copy the actual audit and one production source into an isolated checkout."""
    (tmp_path / "tools").mkdir()
    shutil.copy2(ROOT / "tools/_process.py", tmp_path / "tools/_process.py")
    (tmp_path / "src").mkdir()
    shutil.copy2(ROOT / "tools/documentation_audit.py", tmp_path / "tools/documentation_audit.py")
    shutil.copy2(ROOT / "src/fluctara/canonical.py", tmp_path / "src/canonical.py")
    (tmp_path / ".venv/bin").mkdir(parents=True)
    ruff = ROOT / ".venv/bin/ruff"
    if not ruff.is_file():
        executable = shutil.which("ruff")
        assert executable is not None, "the CI requirements must provide Ruff"
        ruff = Path(executable)
    (tmp_path / ".venv/bin/ruff").symlink_to(ruff)
    return tmp_path


def invoke(checkout: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Invoke the isolated copy with real subprocesses and return its report."""
    return subprocess.run(
        [sys.executable, str(checkout / "tools/documentation_audit.py"), *args],
        cwd=checkout,
        capture_output=True,
        text=True,
        check=False,
    )


def test_bad_native_configuration_cannot_lower_the_ceiling(checkout: Path) -> None:
    """Ruff's configuration failure must not masquerade as zero undocumented items."""
    ceiling = checkout / "tools/documentation-ceiling.json"
    before = json.dumps({"buckets": {"python": {"src": 100, "tools": 100}}})
    ceiling.write_text(before)
    (checkout / "pyproject.toml").write_text("[tool.ruff]\nline-length = 'invalid'\n")
    result = invoke(checkout, "--languages", "python", "--update")
    assert result.returncode != 0
    assert "measurement failed" in result.stderr
    assert ceiling.read_text() == before


def test_update_keeps_recorded_bucket_provenance(checkout: Path) -> None:
    """Lowering a ceiling keeps every key the command does not own, byte for byte."""
    ceiling = checkout / "tools/documentation-ceiling.json"
    evidence = {
        "rust/fluctara-core": {
            "baseline_missing_docs": 92,
            "negative_control": "actual crate rejects a newly appended undocumented constant",
            "source_revision": "6bc26628c38b73f91ea5cf0c601489de2551ddea",
        }
    }
    ceiling.write_text(
        json.dumps(
            {
                "bucket_measured_with": evidence,
                "buckets": {"python": {"src": 100, "tools": 100}, "rust": {"fluctara-core": 0}},
                "measured_with": {"source_revision": "earlier"},
                "note": "earlier note",
            }
        )
    )
    result = invoke(checkout, "--languages", "python", "--update")
    assert result.returncode == 0, result.stdout + result.stderr
    recorded = json.loads(ceiling.read_text())
    assert recorded["bucket_measured_with"] == evidence
    assert recorded["buckets"]["rust"] == {"fluctara-core": 0}
    assert recorded["buckets"]["python"]["src"] < 100
    assert recorded["buckets"]["python"]["tools"] < 100
    assert recorded["measured_with"]["source_revision"] != "earlier"
    assert recorded["note"].startswith("Measured counts of undocumented public items.")


def test_first_update_records_a_ceiling_file(checkout: Path) -> None:
    """Without a ceiling file the update writes one holding only what it owns."""
    ceiling = checkout / "tools/documentation-ceiling.json"
    assert not ceiling.exists()
    result = invoke(checkout, "--languages", "python", "--update")
    assert result.returncode == 0, result.stdout + result.stderr
    recorded = json.loads(ceiling.read_text())
    assert set(recorded) == {"buckets", "measured_with", "note"}
    assert set(recorded["buckets"]["python"]) == {"src", "tools"}
    assert recorded["measured_with"]["measured_languages"] == ["python"]
    assert not {"cargo", "rustc", "rust_argv", "rust_source_revision"} & set(
        recorded["measured_with"]
    )


@pytest.mark.parametrize(
    ("earlier_rust", "expected_revision"),
    [
        ({"source_revision": "earlier"}, "earlier"),
        ({"source_revision": "later", "rust_source_revision": "rust-run"}, "rust-run"),
    ],
)
def test_a_python_only_update_keeps_the_rust_provenance(
    checkout: Path, earlier_rust: dict[str, str], expected_revision: str
) -> None:
    """A run re-records only what it measured; Rust keeps the record of its own run."""
    ceiling = checkout / "tools/documentation-ceiling.json"
    rust = {"cargo": "cargo 1.0.0", "rustc": "rustc 1.0.0", "rust_argv": "earlier argv"}
    ceiling.write_text(
        json.dumps(
            {
                "buckets": {"python": {"src": 100, "tools": 100}, "rust": {"fluctara-core": 0}},
                "measured_with": {**rust, **earlier_rust, "python": "Python 0"},
            }
        )
    )
    result = invoke(checkout, "--languages", "python", "--update")
    assert result.returncode == 0, result.stdout + result.stderr
    recorded = json.loads(ceiling.read_text())["measured_with"]
    assert recorded["measured_languages"] == ["python"]
    assert {key: recorded[key] for key in rust} == rust
    assert recorded["rust_source_revision"] == expected_revision
    assert recorded["python_source_revision"] == recorded["source_revision"]
    assert recorded["python"] != "Python 0"
    assert recorded["python_argv"].startswith("ruff check --select")


def test_empty_language_selection_is_not_a_success(checkout: Path) -> None:
    """An audit of nothing is rejected at the command boundary."""
    result = invoke(checkout, "--languages", "")
    assert result.returncode != 0
    assert "at least one language" in result.stderr


def test_missing_requested_toolchain_is_not_a_success(checkout: Path) -> None:
    """Explicitly requested Rust cannot silently disappear from a green audit."""
    (checkout / "fluctara-rs").mkdir()
    result = subprocess.run(
        [sys.executable, str(checkout / "tools/documentation_audit.py"), "--languages", "rust"],
        cwd=checkout,
        env={**os.environ, "PATH": str(checkout)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "not measured" in result.stdout


def test_forced_cargo_colour_does_not_hide_compiled_crates(checkout: Path) -> None:
    """Measure the real NLI module with the colour setting used by hosted CI."""
    rust = checkout / "fluctara-rs"
    source = rust / "crates/fluctara-core/src"
    source.mkdir(parents=True)
    (rust / "Cargo.toml").write_text(
        '[workspace]\nmembers = ["crates/fluctara-core"]\nresolver = "2"\n'
    )
    (source.parent / "Cargo.toml").write_text(
        '[package]\nname = "fluctara-core"\nversion = "0.1.0"\nedition = "2024"\n'
    )
    shutil.copyfile(ROOT / "fluctara-rs/crates/fluctara-core/src/nli.rs", source / "lib.rs")
    (checkout / "tools/documentation-ceiling.json").write_text(
        json.dumps({"buckets": {"rust": {"fluctara-core": 0}}})
    )
    result = subprocess.run(
        [sys.executable, str(checkout / "tools/documentation_audit.py"), "--languages", "rust"],
        cwd=checkout,
        env={**os.environ, "CARGO_TERM_COLOR": "always"},
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "fluctara-core" in result.stdout
    assert "0 bucket(s) above ceiling" in result.stdout
