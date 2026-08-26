# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme Authenticity CLI Integration Tests
"""Exercise reference issuance and offline verification through the real CLI."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

from fluctara.audio.quality import decode_wav
from fluctara.audio.synthesizer import stereo_to_wav_bytes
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


def test_cli_issues_reference_and_verifies_exact_and_codec_like_audio(tmp_path: Path) -> None:
    fixture = create_programme_build_fixture(tmp_path, audio_duration_seconds=2.0)
    passport_path = tmp_path / "passport.json"
    passport_path.write_text(fixture.passport.model_dump_json(by_alias=True))
    gates_path = tmp_path / "gates.json"
    gates_path.write_text(json.dumps([gate.model_dump(mode="json") for gate in fixture.gates]))
    built = _run(
        "build",
        "--build-id",
        "build.authenticity.1",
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
    )
    assert built.returncode == 0, built.stderr
    candidate = fixture.output_root / "build.authenticity.1"
    master = candidate / "media/master.wav"

    issued = _run(
        "issue-authenticity-reference",
        "--candidate",
        str(candidate),
        "--asset-id",
        "asset.alpha-focus.master",
    )
    assert issued.returncode == 0, issued.stderr
    reference = json.loads(issued.stdout)
    reference_path = tmp_path / "reference.json"
    reference_path.write_text(issued.stdout)

    exact = _run(
        "verify-authenticity",
        "--reference",
        str(reference_path),
        "--audio",
        str(master),
    )
    assert exact.returncode == 0, exact.stderr
    assert json.loads(exact.stdout)["result"] == "exact_candidate_match"

    revocations = {
        "schema_id": "fluctara.programme-authenticity-report.v1",
        "record_type": "revocation_list",
        "revision": 1,
        "revoked_references": [
            {
                "reference_sha256": reference["report_sha256"],
                "disposition": "withdrawn",
                "replacement_reference_sha256": None,
            }
        ],
        "limitations": [
            "Use only a revocation list obtained through an authenticated FLUCTARA "
            "publication channel.",
            "A self-hash detects list changes but does not establish issuer identity or "
            "publication authority.",
        ],
    }
    revocation_bytes = json.dumps(
        revocations, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()
    revocations["report_sha256"] = hashlib.sha256(revocation_bytes).hexdigest()
    revocations_path = tmp_path / "revocations.json"
    revocations_path.write_text(json.dumps(revocations))
    revoked = _run(
        "verify-authenticity",
        "--reference",
        str(reference_path),
        "--audio",
        str(master),
        "--revocations",
        str(revocations_path),
    )
    assert revoked.returncode == 0, revoked.stderr
    assert json.loads(revoked.stdout)["result"] == "inactive_reference"

    samples, metadata = decode_wav(master.read_bytes())
    codec_like = np.round(samples * 0.4 * 32_767) / 32_767
    codec_path = tmp_path / "codec-like.wav"
    codec_path.write_bytes(
        stereo_to_wav_bytes(
            codec_like[:, 0].astype(np.float32),
            codec_like[:, 1].astype(np.float32),
            metadata["sample_rate"],
            16,
        )
    )
    perceptual = _run(
        "verify-authenticity",
        "--reference",
        str(reference_path),
        "--audio",
        str(codec_path),
    )
    assert perceptual.returncode == 0, perceptual.stderr
    result = json.loads(perceptual.stdout)
    assert result["result"] == "perceptual_candidate"
    assert result["reference_sha256"] == reference["report_sha256"]

    invalid_reference = tmp_path / "invalid-reference.json"
    invalid_reference.write_text("[]")
    rejected = _run(
        "verify-authenticity",
        "--reference",
        str(invalid_reference),
        "--audio",
        str(master),
    )
    assert rejected.returncode != 0
    assert "must contain a JSON object" in rejected.stderr
