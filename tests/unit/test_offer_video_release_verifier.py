# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Paid audiovisual release verifier tests
"""Current-input and executable verification evidence for the paid MP4 release."""

from __future__ import annotations

import runpy
import sys
from dataclasses import asdict
from pathlib import Path

import pytest
from tools import build_offer_videos as videos
from tools import offer_video_catalogue as catalogue
from tools import verify_offer_video_release as release_verifier

from fluctara.audiovisual.programme_video_manifest import (
    programme_video_identity,
)
from fluctara.audiovisual.programme_video_plan import (
    ProgrammeVideoPlan,
)
from tests.unit._programme_video_samples import (
    sample_plan,
    sample_release,
    sample_wav,
)


def current_identity_manifest(
    plan: ProgrammeVideoPlan,
    release: dict[str, object],
    *,
    safety_sha256: str,
    source_sha256s: dict[str, str],
) -> dict[str, object]:
    """Return one release entry derived from the exact supplied identity inputs."""

    formats = release["formats"]
    assert isinstance(formats, dict)
    wav = formats["wav_48000_24"]
    assert isinstance(wav, dict)
    audio_sha256 = str(wav["sha256"])
    return {
        "release_date": "2026-08-30",
        "safety_report_sha256": safety_sha256,
        "videos": [
            {
                "slug": plan.slug,
                "template_id": plan.template_id,
                "minutes": plan.minutes,
                "figure": plan.figure,
                "width": plan.width,
                "height": plan.height,
                "frame_rate": plan.frame_rate,
                "frame_count": plan.frame_count,
                "phases": [asdict(phase) for phase in plan.phases],
                "audio_source_sha256": audio_sha256,
                "build_sha256": programme_video_identity(
                    plan,
                    audio_sha256=audio_sha256,
                    safety_report_sha256=safety_sha256,
                    source_sha256s=source_sha256s,
                ),
            }
        ],
    }


def test_release_verifier_accepts_only_the_current_complete_identity(tmp_path: Path) -> None:
    plan = sample_plan()
    release = sample_release(sample_wav(tmp_path / "audio.wav"))
    sources = {"renderer.py": "a" * 64}
    safety = "b" * 64
    manifest = current_identity_manifest(
        plan,
        release,
        safety_sha256=safety,
        source_sha256s=sources,
    )

    release_verifier.verify_current_identities(
        manifest,
        [(plan, release)],
        release_date="2026-08-30",
        safety_report_sha256=safety,
        renderer_source_sha256s=sources,
    )


def test_release_verifier_refuses_stale_release_and_safety_inputs(tmp_path: Path) -> None:
    plan = sample_plan()
    release = sample_release(sample_wav(tmp_path / "audio.wav"))
    sources = {"renderer.py": "a" * 64}
    manifest = current_identity_manifest(
        plan,
        release,
        safety_sha256="b" * 64,
        source_sha256s=sources,
    )
    with pytest.raises(release_verifier.OfferVideoReleaseError, match="release date"):
        release_verifier.verify_current_identities(
            manifest,
            [(plan, release)],
            release_date="later",
            safety_report_sha256="b" * 64,
            renderer_source_sha256s=sources,
        )
    with pytest.raises(release_verifier.OfferVideoReleaseError, match="safety report"):
        release_verifier.verify_current_identities(
            manifest,
            [(plan, release)],
            release_date="2026-08-30",
            safety_report_sha256="c" * 64,
            renderer_source_sha256s=sources,
        )


def test_release_verifier_refuses_malformed_duplicate_and_incomplete_shelves(
    tmp_path: Path,
) -> None:
    plan = sample_plan()
    release = sample_release(sample_wav(tmp_path / "audio.wav"))
    sources = {"renderer.py": "a" * 64}
    with pytest.raises(release_verifier.OfferVideoReleaseError, match="not objects"):
        release_verifier.verify_current_identities(
            {"release_date": "2026-08-30", "safety_report_sha256": "b" * 64},
            [(plan, release)],
            release_date="2026-08-30",
            safety_report_sha256="b" * 64,
            renderer_source_sha256s=sources,
        )
    duplicate: dict[str, object] = {
        "release_date": "2026-08-30",
        "safety_report_sha256": "b" * 64,
        "videos": [{"slug": plan.slug}, {"slug": plan.slug}],
    }
    with pytest.raises(release_verifier.OfferVideoReleaseError, match="duplicate"):
        release_verifier.verify_current_identities(
            duplicate,
            [(plan, release)],
            release_date="2026-08-30",
            safety_report_sha256="b" * 64,
            renderer_source_sha256s=sources,
        )
    incomplete: dict[str, object] = {
        "release_date": "2026-08-30",
        "safety_report_sha256": "b" * 64,
        "videos": [],
    }
    with pytest.raises(release_verifier.OfferVideoReleaseError, match="offer shelf"):
        release_verifier.verify_current_identities(
            incomplete,
            [(plan, release)],
            release_date="2026-08-30",
            safety_report_sha256="b" * 64,
            renderer_source_sha256s=sources,
        )


def test_release_verifier_refuses_missing_wav_identity_and_stale_entry(
    tmp_path: Path,
) -> None:
    plan = sample_plan()
    release = sample_release(sample_wav(tmp_path / "audio.wav"))
    sources = {"renderer.py": "a" * 64}
    safety = "b" * 64
    manifest = current_identity_manifest(
        plan,
        release,
        safety_sha256=safety,
        source_sha256s=sources,
    )
    broken_release = dict(release)
    broken_release["formats"] = None
    with pytest.raises(release_verifier.OfferVideoReleaseError, match="formats are missing"):
        release_verifier.verify_current_identities(
            manifest,
            [(plan, broken_release)],
            release_date="2026-08-30",
            safety_report_sha256=safety,
            renderer_source_sha256s=sources,
        )
    broken_release["formats"] = {"wav_48000_24": {}}
    with pytest.raises(release_verifier.OfferVideoReleaseError, match="digest is missing"):
        release_verifier.verify_current_identities(
            manifest,
            [(plan, broken_release)],
            release_date="2026-08-30",
            safety_report_sha256=safety,
            renderer_source_sha256s=sources,
        )
    entries = manifest["videos"]
    assert isinstance(entries, list)
    entry = entries[0]
    assert isinstance(entry, dict)
    entry["build_sha256"] = "stale"
    with pytest.raises(release_verifier.OfferVideoReleaseError, match="build_sha256 is stale"):
        release_verifier.verify_current_identities(
            manifest,
            [(plan, release)],
            release_date="2026-08-30",
            safety_report_sha256=safety,
            renderer_source_sha256s=sources,
        )


def test_release_verifier_cli_reports_success_and_bounded_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    plan = sample_plan()
    release = sample_release(sample_wav(tmp_path / "audio.wav"))
    sources = {"renderer.py": "a" * 64}
    safety = "b" * 64
    manifest = current_identity_manifest(
        plan,
        release,
        safety_sha256=safety,
        source_sha256s=sources,
    )
    monkeypatch.setattr(videos, "verify_all", lambda **kwargs: None)
    monkeypatch.setattr(release_verifier, "verify_video_manifest", lambda *args: manifest)
    monkeypatch.setattr(catalogue, "load_mapping", lambda path: {"release_date": "2026-08-30"})
    monkeypatch.setattr(catalogue, "plans", lambda: [(plan, release)])
    monkeypatch.setattr(release_verifier, "sha256_file", lambda path: safety)
    monkeypatch.setattr(catalogue, "source_sha256s", lambda: sources)
    monkeypatch.setattr(sys, "argv", ["verify_offer_video_release.py"])
    assert release_verifier.main() == 0
    assert "15 audiovisual" in capsys.readouterr().out

    def fail_media(**kwargs: object) -> None:
        raise catalogue.OfferVideoError("broken media")

    monkeypatch.setattr(videos, "verify_all", fail_media)
    assert release_verifier.main() == 1
    assert "broken media" in capsys.readouterr().err


def test_release_verifier_executable_refuses_a_missing_manifest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    missing = tmp_path / "missing.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "verify_offer_video_release.py",
            "--manifest",
            str(missing),
            "--output-dir",
            str(tmp_path),
        ],
    )
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(
            str(release_verifier.REPO / "tools/verify_offer_video_release.py"),
            run_name="__main__",
        )
    assert stopped.value.code == 1
