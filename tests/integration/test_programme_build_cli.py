# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme Build CLI Integration Tests
"""Exercise build, verification and public projection through the real CLI."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from tests.fixtures.programme_build_test_support import create_programme_build_fixture

REPOSITORY_ROOT = Path(__file__).parents[2]
CLI = REPOSITORY_ROOT / "tools" / "programme_build.py"


def _run(*arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(REPOSITORY_ROOT / "src")
    return subprocess.run(
        [sys.executable, str(CLI), *arguments],
        cwd=REPOSITORY_ROOT,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
    )


def test_cli_build_verify_and_public_projection(tmp_path: Path) -> None:
    fixture = create_programme_build_fixture(tmp_path)
    passport_path = tmp_path / "passport.json"
    passport_path.write_text(fixture.passport.model_dump_json(by_alias=True))
    gates_path = tmp_path / "gates.json"
    gates_path.write_text(json.dumps([gate.model_dump(mode="json") for gate in fixture.gates]))

    command = [
        "build",
        "--build-id",
        "build.cli.1",
        "--built-at",
        "2026-08-26T00:00:00+00:00",
        "--passport",
        str(passport_path),
        "--primary-root",
        str(fixture.primary_root),
        "--confirmation-root",
        str(fixture.confirmation_root),
        "--release-root",
        str(fixture.release_root),
        "--gates",
        str(gates_path),
        "--output-root",
        str(fixture.output_root),
        "--claim-lifecycle-db",
        str(tmp_path / "claims.db"),
    ]
    built = _run(*command)
    assert built.returncode == 0, built.stderr
    manifest = json.loads(built.stdout)
    candidate = fixture.output_root / "build.cli.1"

    verified = _run("verify", "--candidate", str(candidate))
    assert verified.returncode == 0, verified.stderr
    assert json.loads(verified.stdout) == manifest

    projected = _run("project-public", "--candidate", str(candidate))
    assert projected.returncode == 0, projected.stderr
    assert json.loads(projected.stdout) == manifest["public_projection"]
    assert manifest["build_state"] == "candidate_not_published"


def test_cli_rejects_non_array_gate_input(tmp_path: Path) -> None:
    fixture = create_programme_build_fixture(tmp_path)
    passport_path = tmp_path / "passport.json"
    passport_path.write_text(fixture.passport.model_dump_json(by_alias=True))
    gates_path = tmp_path / "gates.json"
    gates_path.write_text("{}")
    result = _run(
        "build",
        "--build-id",
        "build.invalid.1",
        "--built-at",
        "2026-08-26T00:00:00+00:00",
        "--passport",
        str(passport_path),
        "--primary-root",
        str(fixture.primary_root),
        "--release-root",
        str(fixture.release_root),
        "--gates",
        str(gates_path),
        "--output-root",
        str(tmp_path / "output"),
    )
    assert result.returncode != 0
    assert "gate results must be a JSON array" in result.stderr
