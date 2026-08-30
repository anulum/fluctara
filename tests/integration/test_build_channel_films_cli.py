# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Channel film CLI integration tests
"""Build and verify real unpublished film packages through the operator CLI."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from fluctara.audiovisual.film_manifest import verify_film_manifest

#: The CLI this exercises shells out to a real encoder end to end, and CI
#: runners carry no ffmpeg. Skipping is the established convention here — the
#: preview and release builders' tests do the same — because a missing external
#: tool is a fact about the runner, not a defect in the code being tested.
pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None, reason="ffmpeg is required to build a film"
)

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "tools" / "build_channel_films.py"
REPOSITORY_COMMIT = subprocess.check_output(
    ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
).strip()
APP_COMMIT = "8ac721cdd9901563425b8a9ebe5123680229811a"


def _run(*arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    return subprocess.run(
        [sys.executable, str(CLI), *arguments],
        cwd=ROOT,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
    )


def _capture(path: Path) -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=90x160:rate=24:duration=2",
            "-c:v",
            "libvpx-vp9",
            "-an",
            str(path),
        ],
        check=True,
    )


def _common(output_root: Path) -> tuple[str, ...]:
    return (
        "--output-root",
        str(output_root),
        "--repository-root",
        str(ROOT),
        "--repository-commit",
        REPOSITORY_COMMIT,
        "--release-date",
        "2026-08-30",
        "--verification-profile",
    )


def test_cli_builds_verifies_and_keeps_both_film_families_offline(tmp_path: Path) -> None:
    """The process boundary emits real media and explicit non-release manifests."""

    oscillator_root = tmp_path / "oscillator"
    oscillator = _run("four-oscillators", *_common(oscillator_root))
    assert oscillator.returncode == 0, oscillator.stderr
    oscillator_package = Path(oscillator.stdout.strip())
    oscillator_manifest = oscillator_package / "manifests" / "film-manifest.json"
    verified = _run("verify", "--manifest", str(oscillator_manifest))
    assert verified.returncode == 0, verified.stderr
    assert verified.stdout.strip() == "verified four-oscillators-one-order-parameter"

    capture = tmp_path / "app-capture.webm"
    _capture(capture)
    trailer_root = tmp_path / "vertical-trailer"
    trailer = _run(
        "app-trailer",
        *_common(trailer_root),
        "--capture",
        str(capture),
        "--app-commit",
        APP_COMMIT,
        "--vertical",
    )
    assert trailer.returncode == 0, trailer.stderr
    trailer_package = Path(trailer.stdout.strip())
    manifest = verify_film_manifest(trailer_package / "manifests" / "film-manifest.json")
    film = manifest["film"]
    assert isinstance(film, dict)
    assert film["vertical"] is True
    assert manifest["publication_state"] == "verification_draft_not_releasable"
