# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit tests for the native Rust and WebAssembly validation runner
"""Verify argument validation, workflow mode parity and WebAssembly artefact checks."""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
from pathlib import Path
from typing import Any

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[2]
_RUNNER = _REPO_ROOT / "tools/run_rust_validation.sh"
_WORKFLOW = _REPO_ROOT / ".github/workflows/rust-validation.yml"


def _write_fake_cargo(bin_dir: Path, payload_hex: str) -> None:
    """Create an executable stub ``cargo`` that emits two deterministic ``.wasm`` files."""
    script = bin_dir / "cargo"
    script.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        'if [[ "${1:-}" == "build" ]]; then\n'
        '  out="${CARGO_TARGET_DIR}/wasm32-unknown-unknown/release"\n'
        '  mkdir -p "$out"\n'
        f'  python3 - "$out" "{payload_hex}" <<\'PY\'\n'
        "from pathlib import Path\n"
        "import sys\n"
        "out = Path(sys.argv[1])\n"
        "raw = bytes.fromhex(sys.argv[2])\n"
        'for name in ("fluctara_wasm.wasm", "fluctara_worklet_wasm.wasm"):\n'
        "    (out / name).write_bytes(raw)\n"
        "PY\n"
        "fi\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)


def test_run_rust_validation_rejects_missing_args_and_unknown_mode(tmp_path: Path) -> None:
    """The validation runner fails closed with exit status 2 on bad invocations."""
    missing = subprocess.run(
        ["bash", str(_RUNNER)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert missing.returncode == 2
    assert "Usage:" in missing.stderr

    unknown = subprocess.run(
        ["bash", str(_RUNNER), "unsupported-mode", str(tmp_path / "out")],
        check=False,
        capture_output=True,
        text=True,
    )
    assert unknown.returncode == 2
    assert "Unknown Rust validation mode unsupported-mode" in unknown.stderr


def test_rust_validation_workflow_modes_match_runner_script() -> None:
    """Every workflow mode including ``wasm32`` has a matching branch in the runner script."""
    loader = yaml.BaseLoader(_WORKFLOW.read_text(encoding="utf-8"))
    try:
        workflow: dict[str, Any] = loader.get_single_data()
    finally:
        loader.dispose()

    jobs = workflow["jobs"]
    native_job = jobs["native-checks"]
    native_modes = native_job["strategy"]["matrix"]["mode"]
    assert "wasm32" in native_modes

    toolchain_steps = [
        step
        for step in native_job["steps"]
        if isinstance(step.get("uses"), str) and step["uses"].startswith("dtolnay/rust-toolchain@")
    ]
    assert len(toolchain_steps) == 1
    assert toolchain_steps[0]["with"]["targets"] == "wasm32-unknown-unknown"

    runner_modes = set(
        re.findall(r"^\s{4}([a-z0-9_-]+)\)\s*$", _RUNNER.read_text(encoding="utf-8"), re.MULTILINE)
    )
    expected_modes = (
        set(jobs["dynamic-checks"]["strategy"]["matrix"]["mode"])
        | set(native_modes)
        | {"msrv", "careful", "kani", "coverage"}
    )
    assert expected_modes <= runner_modes


def test_run_rust_validation_wasm32_verifies_magic_header_and_rejects_corrupt_wasm(
    tmp_path: Path,
) -> None:
    """``wasm32`` mode records valid WebAssembly v1 outputs and rejects corrupt headers."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _write_fake_cargo(fake_bin, "0061736d01000000")

    env = dict(os.environ)
    env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"
    env["CARGO_TARGET_DIR"] = str(tmp_path / "target-ok")
    ok_out = tmp_path / "out-ok"

    valid = subprocess.run(
        ["bash", str(_RUNNER), "wasm32", str(ok_out)],
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    assert valid.returncode == 0, valid.stderr
    report = json.loads((ok_out / "wasm32-validation.json").read_text(encoding="utf-8"))
    assert report["schema_version"] == 1
    assert report["target"] == "wasm32-unknown-unknown"
    assert [entry["artifact"] for entry in report["artifacts"]] == [
        "fluctara_wasm.wasm",
        "fluctara_worklet_wasm.wasm",
    ]
    assert all(entry["bytes"] == 8 and len(entry["sha256"]) == 64 for entry in report["artifacts"])

    _write_fake_cargo(fake_bin, "4241445741534d21")
    env["CARGO_TARGET_DIR"] = str(tmp_path / "target-bad")
    bad_out = tmp_path / "out-bad"
    corrupt = subprocess.run(
        ["bash", str(_RUNNER), "wasm32", str(bad_out)],
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    assert corrupt.returncode != 0
    assert "Invalid WebAssembly v1 header" in corrupt.stderr
