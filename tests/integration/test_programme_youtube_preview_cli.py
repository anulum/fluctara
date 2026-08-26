# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Governed YouTube Preview CLI Integration Tests
"""Exercise package creation and verification through the real offline CLI."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from fluctara.programmes.build import build_programme_candidate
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


def test_cli_builds_and_verifies_a_not_uploaded_package(tmp_path: Path) -> None:
    fixture = create_programme_build_fixture(tmp_path, include_youtube=True)
    candidate = build_programme_candidate(
        build_id="build.cli.youtube.1",
        built_at=datetime(2026, 8, 26, tzinfo=UTC),
        passport=fixture.passport,
        primary_root=fixture.primary_root,
        confirmation_root=fixture.confirmation_root,
        release_root=fixture.release_root,
        gate_results=fixture.gates,
        output_root=fixture.output_root,
    )
    output_root = tmp_path / "youtube-packages"

    built = _run(
        "package-youtube",
        "--package-id",
        "youtube.cli.1",
        "--candidate",
        str(candidate),
        "--upload-asset-id",
        "asset.alpha-focus.youtube",
        "--output-root",
        str(output_root),
    )
    assert built.returncode == 0, built.stderr
    package = output_root / "youtube.cli.1"
    manifest = json.loads(built.stdout)
    assert manifest["package_state"] == "not_uploaded"
    assert manifest["authority"].startswith("local upload evidence only")

    verified = _run("verify-youtube-package", "--package", str(package))
    assert verified.returncode == 0, verified.stderr
    assert json.loads(verified.stdout) == manifest
