# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Paid audiovisual builder tests
"""Catalogue resolution, measurement, build and CLI evidence for paid MP4 files."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

import numpy as np
import pytest
from tools import build_offer_videos as videos
from tools.offer_video_catalogue import OfferVideoError

from fluctara.audio.tagging import SessionTags
from fluctara.audiovisual.film_manifest import VisualEnvelope
from fluctara.audiovisual.programme_video_plan import (
    ProgrammeVideoPlan,
)
from tests.unit._programme_video_samples import (
    passing_envelope,
    sample_plan,
    sample_release,
    sample_wav,
)


def test_build_one_binds_audio_renders_probes_and_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    audio = sample_wav(tmp_path / "audio.wav")
    release = sample_release(audio)
    release_manifest = tmp_path / "audio_manifest.json"
    release_manifest.write_text('{"release_date":"2026-08-30"}', encoding="utf-8")
    monkeypatch.setattr(videos, "AUDIO_RELEASE_DIR", tmp_path)
    monkeypatch.setattr(videos, "AUDIO_MANIFEST_PATH", release_manifest)

    def render(
        plan: ProgrammeVideoPlan,
        source: Path,
        destination: Path,
        tags: SessionTags,
        *,
        ffmpeg: str,
    ) -> VisualEnvelope:
        assert source == audio
        assert tags.build_sha256
        assert ffmpeg == "encoder"
        destination.write_bytes(b"video")
        return passing_envelope()

    monkeypatch.setattr(videos, "render_programme_video", render)
    monkeypatch.setattr(videos, "probe_programme_video", lambda *args, **kwargs: {})
    monkeypatch.setattr(videos, "_measure_video", lambda *args: (10.0, 0.2))
    entry = videos.build_one(
        sample_plan(),
        release,
        output_dir=tmp_path,
        safety_report_sha256="c" * 64,
        renderer_sha256s={"source": "d" * 64},
        ffmpeg="encoder",
        ffprobe="probe",
    )
    assert entry["measured_audio_beat_hz"] == 10.0
    assert entry["decoded_audio_peak"] == 0.2

    broken = dict(release)
    broken["formats"] = {}
    with pytest.raises(OfferVideoError, match="reviewed WAV is missing"):
        videos.build_one(
            sample_plan(),
            broken,
            output_dir=tmp_path,
            safety_report_sha256="c" * 64,
            renderer_sha256s={},
            ffmpeg="encoder",
            ffprobe="probe",
        )
    audio.write_bytes(b"changed")
    with pytest.raises(OfferVideoError, match="no longer matches"):
        videos.build_one(
            sample_plan(),
            release,
            output_dir=tmp_path,
            safety_report_sha256="c" * 64,
            renderer_sha256s={},
            ffmpeg="encoder",
            ffprobe="probe",
        )


def test_video_measurement_refuses_short_wrong_beat_and_clipping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release = {"slug": "x", "main_phase_starts_at_minute": 0, "beat_hz": 10.0}
    short = np.zeros((1, 2), dtype=np.float64)
    monkeypatch.setattr(videos, "decode_audio_window", lambda *args: short)
    with pytest.raises(OfferVideoError, match="too short"):
        videos._measure_video(Path("x.mp4"), release)

    enough = np.zeros((48_000 * 5, 2), dtype=np.float64)
    monkeypatch.setattr(videos, "decode_audio_window", lambda *args: enough)
    monkeypatch.setattr(videos, "measure_interchannel_beat", lambda *args: 9.0)
    with pytest.raises(OfferVideoError, match="expected 10"):
        videos._measure_video(Path("x.mp4"), release)
    enough[0, 0] = 1.0
    monkeypatch.setattr(videos, "measure_interchannel_beat", lambda *args: 10.0)
    with pytest.raises(OfferVideoError, match="would clip"):
        videos._measure_video(Path("x.mp4"), release)
    enough[0, 0] = 0.2
    assert videos._measure_video(Path("x.mp4"), release) == (10.0, 0.2)


def test_verify_all_checks_catalogue_shape_probe_and_audio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = sample_plan()
    release = {"slug": plan.slug}
    entry: dict[str, object] = {
        "slug": plan.slug,
        "formats": {"mp4_1080p30": {"file": "video.mp4"}},
    }
    monkeypatch.setattr(videos, "verify_video_manifest", lambda *args: {"videos": [entry]})
    monkeypatch.setattr(videos, "plans", lambda: [(plan, release)])
    seen: list[str] = []
    monkeypatch.setattr(
        videos, "probe_programme_video", lambda *args, **kwargs: seen.append("probe")
    )
    monkeypatch.setattr(videos, "_measure_video", lambda *args: seen.append("audio"))
    videos.verify_all(manifest_path=tmp_path / "m.json", output_dir=tmp_path, ffprobe="probe")
    assert seen == ["probe", "audio"]
    monkeypatch.setattr(videos, "verify_video_manifest", lambda *args: {"videos": []})
    with pytest.raises(OfferVideoError, match="different slugs"):
        videos.verify_all(manifest_path=tmp_path / "m.json", output_dir=tmp_path, ffprobe="probe")


def test_cli_refusals_are_exit_codes_not_tracebacks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(videos, "plans", lambda: [])
    monkeypatch.setattr(sys, "argv", ["build_offer_videos.py", "--only", "absent"])
    assert videos.main() == 1
    monkeypatch.setattr(sys, "argv", ["build_offer_videos.py", "--only", "absent", "--check"])
    assert videos.main() == 1


def test_cli_check_and_build_success_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(videos, "verify_all", lambda **kwargs: None)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "build_offer_videos.py",
            "--check",
            "--manifest",
            str(tmp_path / "manifest.json"),
            "--output-dir",
            str(tmp_path),
        ],
    )
    assert videos.main() == 0
    assert "15 audiovisual" in capsys.readouterr().out

    plan = sample_plan()
    release: dict[str, object] = {}
    monkeypatch.setattr(videos, "plans", lambda: [(plan, release)])
    monkeypatch.setattr(videos, "source_sha256s", lambda: {"source": "a" * 64})
    monkeypatch.setattr(videos, "sha256_file", lambda path: "b" * 64)
    monkeypatch.setattr(
        videos,
        "build_one",
        lambda *args, **kwargs: {
            "slug": plan.slug,
            "minutes": plan.minutes,
            "formats": {"mp4_1080p30": {"bytes": 123}},
        },
    )
    manifest = tmp_path / "written.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "build_offer_videos.py",
            "--manifest",
            str(manifest),
            "--output-dir",
            str(tmp_path / "output"),
        ],
    )
    assert videos.main() == 0
    assert manifest.is_file()
    assert "1 programmes" in capsys.readouterr().out

    manifest.unlink()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "build_offer_videos.py",
            "--only",
            plan.slug,
            "--manifest",
            str(manifest),
            "--output-dir",
            str(tmp_path / "output"),
        ],
    )
    assert videos.main() == 0
    assert not manifest.exists()


def test_executable_tool_returns_a_bounded_exit_code(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["build_offer_videos.py", "--only", "not-an-offer"])
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(str(videos.REPO / "tools/build_offer_videos.py"), run_name="__main__")
    assert stopped.value.code == 1
