#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Local CI preflight

"""Local mirror of the CI gate chain.

Runs the lint/type/security/test gates in CI order with fail-fast
semantics, so a push never discovers locally-reproducible breakage in
CI. Fast static gates always run; ``--no-tests`` skips Python and Rust test gates
(the full suite is long — run it before version or facade pushes);
``--coverage`` runs pytest with the CI coverage floor instead of the
plain suite. Rust gates run whenever ``cargo`` is on PATH.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_PY = sys.executable
_RUST_WORKSPACE = ROOT / "fluctara-rs"

# Host database and token-signing settings leaking from an interactive service
# shell make suite runs stateful or silently change the token format; CI runners
# never have them set.
_SESSION_VARS = (
    "FLUCTARA_AUTH_DB_PATH",
    "FLUCTARA_RIGHTS_DB_PATH",
    "FLUCTARA_PRIVACY_HMAC_KEY",
    "FLUCTARA_ORM_DB_PATH",
    "FLUCTARA_MAIL_DB_PATH",
    "FLUCTARA_DB_PATH",
    # Token-format tests pin both migration branches. An operator's active
    # signing environment must not silently switch the whole local suite to
    # Ed25519 or close the legacy window underneath legacy-format fixtures.
    "FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY",
    "FLUCTARA_TOKEN_SIGNING_KID",
    "FLUCTARA_TOKEN_VERIFY_KEYS",
    "FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC",
)

STATIC_GATES: list[tuple[str, list[str], Path]] = [
    (
        "CI workflow modularity",
        [_PY, "tools/audit_ci_workflow_modularity.py"],
        ROOT,
    ),
    ("actionlint", ["actionlint", "-shellcheck="], ROOT),
    ("pre-commit", ["pre-commit", "run", "--all-files"], ROOT),
    ("ruff check", [_PY, "-m", "ruff", "check", "src/", "tests/"], ROOT),
    (
        "ruff format",
        [_PY, "-m", "ruff", "format", "--check", "src/", "tests/"],
        ROOT,
    ),
    (
        "mypy (src)",
        [_PY, "-m", "mypy", "src/fluctara/", "--strict"],
        ROOT,
    ),
    (
        "bandit (medium+)",
        [_PY, "-m", "bandit", "-r", "src", "--severity-level", "medium", "-q"],
        ROOT,
    ),
]

PYTEST_GATE: tuple[str, list[str], Path] = (
    "pytest",
    [
        _PY,
        "-m",
        "pytest",
        "tests/",
        "-x",
        "--tb=short",
        "-q",
        "--timeout=30",
        "--ignore=tests/e2e/",
    ],
    ROOT,
)

COVERAGE_GATE: tuple[str, list[str], Path] = (
    "pytest (coverage floor)",
    [
        _PY,
        "-m",
        "pytest",
        "tests/",
        "--tb=short",
        "-q",
        "--timeout=30",
        "--cov=src/fluctara",
        "--cov-report=term-missing",
        "--cov-fail-under=97.00",
        "--cov-precision=2",
        "--ignore=tests/e2e/",
    ],
    ROOT,
)

RUST_GATES: list[tuple[str, list[str], Path]] = [
    ("cargo fmt", ["cargo", "fmt", "--all", "--", "--check"], _RUST_WORKSPACE),
    (
        "cargo clippy",
        ["cargo", "clippy", "--all-targets", "--", "-D", "warnings"],
        _RUST_WORKSPACE,
    ),
    ("cargo test", ["cargo", "test", "--all"], _RUST_WORKSPACE),
]


def run_gate(name: str, cmd: list[str], cwd: Path) -> bool:
    """Run one gate command, print PASS/FAIL with timing, return success."""
    env = os.environ.copy()
    for var in _SESSION_VARS:
        env.pop(var, None)

    t0 = time.monotonic()
    result = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    elapsed = time.monotonic() - t0
    if result.returncode == 0:
        print(f"  PASS  {name} ({elapsed:.1f}s)")
        return True
    print(f"  FAIL  {name} ({elapsed:.1f}s)")
    if result.stdout.strip():
        for line in result.stdout.strip().splitlines()[-15:]:
            print(f"        {line}")
    if result.stderr.strip():
        for line in result.stderr.strip().splitlines()[-15:]:
            print(f"        {line}")
    return False


def main() -> int:
    """Run the selected preflight gates; return the process exit code."""
    coverage = "--coverage" in sys.argv
    skip_tests = "--no-tests" in sys.argv
    has_cargo = shutil.which("cargo") is not None

    gates: list[tuple[str, list[str], Path]] = list(STATIC_GATES)
    if not skip_tests:
        gates.append(COVERAGE_GATE if coverage else PYTEST_GATE)
    if has_cargo:
        gates.extend(gate for gate in RUST_GATES if not skip_tests or gate[0] != "cargo test")

    parts = [f"{len(gates)} gates"]
    if skip_tests:
        parts.append("tests skipped")
    if coverage:
        parts.append("coverage floor")
    if not has_cargo:
        parts.append("no cargo")
    print(f"preflight: {', '.join(parts)}")
    print()

    t_start = time.monotonic()
    failed: list[str] = []
    for name, cmd, cwd in gates:
        if not run_gate(name, cmd, cwd):
            failed.append(name)
            break  # fail fast

    elapsed = time.monotonic() - t_start
    print()
    if failed:
        print(f"BLOCKED: {', '.join(failed)} ({elapsed:.1f}s)")
        return 1
    print(f"ALL CLEAR: local gates passed ({elapsed:.1f}s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
