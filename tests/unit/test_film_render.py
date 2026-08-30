# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Channel film renderer tests
"""Real FFV1, H.264, PCM, capture, probe and visual-scan production paths."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from fluctara.audio.quality import decode_wav
from fluctara.audiovisual.film_manifest import VisualEnvelope, verify_film_manifest
from fluctara.audiovisual.film_render import (
    AMBER,
    BACKGROUND,
    CYAN,
    FilmRenderError,
    build_app_trailer,
    build_oscillator_film,
    encode_platform_derivative,
    enforce_visual_envelope,
    probe_media,
    render_mathematical_frame,
    scan_visual_envelope,
    soundtrack_wav,
)
from fluctara.audiovisual.film_timeline import (
    FilmProfile,
    app_trailer_profile,
    four_oscillator_profile,
)

ROOT = Path(__file__).resolve().parents[2]
COMMIT = "2a86b701ffddec852f7a809f16e9b3d3960c42be"


def _oscillator_profile() -> FilmProfile:
    return four_oscillator_profile(
        width=160,
        height=90,
        frame_rate=24,
        duration_s=2.0,
    )


def _trailer_profile(*, vertical: bool = False) -> FilmProfile:
    original = app_trailer_profile(vertical=vertical, frame_rate=24, duration_s=2.0)
    return replace(
        original,
        width=90 if vertical else 160,
        height=160 if vertical else 90,
    )


def _capture(path: Path, *, vertical: bool = False) -> None:
    width, height = (90, 160) if vertical else (160, 90)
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
            f"testsrc2=size={width}x{height}:rate=24:duration=2",
            "-c:v",
            "libvpx-vp9",
            "-an",
            str(path),
        ],
        check=True,
    )


def _master(package: Path) -> Path:
    return next((package / "masters").glob("*.mkv"))


def _derivative(package: Path) -> Path:
    return next((package / "derivatives" / "youtube").glob("*.mp4"))


def _last_rgb_frame(video: Path, width: int, height: int) -> np.ndarray:
    result = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-sseof",
            "-0.1",
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "pipe:1",
        ],
        check=True,
        capture_output=True,
    )
    return np.frombuffer(result.stdout, dtype=np.uint8).reshape(height, width, 3)


def _rgb_image(path: Path, width: int, height: int) -> np.ndarray:
    result = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(path),
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "pipe:1",
        ],
        check=True,
        capture_output=True,
    )
    return np.frombuffer(result.stdout, dtype=np.uint8).reshape(height, width, 3)


def test_frame_renderer_preserves_background_signal_and_both_layouts() -> None:
    """Horizontal and vertical frames retain the mineral/cyan signal grammar."""

    horizontal = _oscillator_profile()
    vertical = _trailer_profile(vertical=True)
    first = render_mathematical_frame(horizontal, 0)
    last = render_mathematical_frame(horizontal, horizontal.frame_count - 1)
    portrait = render_mathematical_frame(vertical, 0)
    assert first.shape == (90, 160, 3)
    assert portrait.shape == (160, 90, 3)
    assert np.any(np.all(first == CYAN, axis=2))
    assert np.any(np.all(first == BACKGROUND, axis=2))
    assert not np.array_equal(first, last)


def test_soundtrack_is_48_khz_dual_mono_with_headroom() -> None:
    """The owned procedural soundtrack has no hidden channel-only information."""

    profile = four_oscillator_profile(
        width=160,
        height=90,
        frame_rate=24,
        duration_s=8.0,
    )
    wav = soundtrack_wav(profile)
    samples, info = decode_wav(wav)
    assert info["sample_rate"] == 48_000
    assert samples.shape == (384_000, 2)
    assert np.array_equal(samples[:, 0], samples[:, 1])
    peak = float(np.max(np.abs(samples)))
    sustained_rms = float(np.sqrt(np.mean(samples[144_000:240_000] ** 2)))
    assert 0.02 < peak < 0.2
    assert sustained_rms > 0.01
    with pytest.raises(FilmRenderError):
        soundtrack_wav(profile, sample_rate=44_100)


#: The three tests below drive a real encoder. The rest of this module tests the
#: pure construction and the refusals — including the one for a missing binary —
#: so a module-level skip would silently stop exercising the error path this
#: module exists to prove. CI runners carry no ffmpeg, which is why these must
#: skip rather than fail: an absent tool is not a defect in the code under test.
needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None, reason="ffmpeg is required to render a film"
)


@needs_ffmpeg
def test_real_oscillator_build_verifies_every_asset_and_media_stream(
    tmp_path: Path,
) -> None:
    """The complete public build surface emits exact master, derivative and manifest."""

    profile = _oscillator_profile()
    package = build_oscillator_film(
        tmp_path,
        profile,
        repository_root=ROOT,
        repository_commit=COMMIT,
        release_date="2026-08-30",
        publication_state="verification_draft_not_releasable",
    )
    manifest = verify_film_manifest(package / "manifests" / "film-manifest.json")
    assert manifest["publication_state"] == "verification_draft_not_releasable"
    master_probe = probe_media(_master(package))
    derivative_probe = probe_media(_derivative(package))
    assert isinstance(master_probe["streams"], list)
    assert isinstance(derivative_probe["streams"], list)
    envelope = scan_visual_envelope(_derivative(package))
    assert envelope.passed
    assert envelope.frames_scanned == profile.frame_count
    with pytest.raises(FilmRenderError):
        build_oscillator_film(
            tmp_path,
            profile,
            repository_root=ROOT,
            repository_commit=COMMIT,
            release_date="2026-08-30",
        )


@needs_ffmpeg
@pytest.mark.parametrize("vertical", [False, True])
def test_real_app_capture_is_composited_into_each_trailer_layout(
    tmp_path: Path,
    vertical: bool,
) -> None:
    """Both aspect ratios use a real video input and remain unpublished drafts."""

    capture = tmp_path / f"capture-{vertical}.webm"
    _capture(capture, vertical=vertical)
    profile = _trailer_profile(vertical=vertical)
    package = build_app_trailer(
        tmp_path / f"output-{vertical}",
        profile,
        capture,
        repository_root=ROOT,
        repository_commit=COMMIT,
        app_commit="8ac721cdd9901563425b8a9ebe5123680229811a",
        release_date="2026-08-30",
        publication_state="verification_draft_not_releasable",
    )
    manifest = verify_film_manifest(package / "manifests" / "film-manifest.json")
    sources = manifest["sources"]
    assert isinstance(sources, list)
    assert any(
        isinstance(source, dict) and source.get("source_class") == "application_capture"
        for source in sources
    )
    assert scan_visual_envelope(_derivative(package)).passed
    if vertical:
        final_frame = _last_rgb_frame(_derivative(package), profile.width, profile.height)
        amber = np.asarray(AMBER, dtype=np.int16)
        distance = np.abs(final_frame.astype(np.int16) - amber)
        assert not np.any(np.all(distance[:, -2:, :] <= 48, axis=2))
        static = next((package / "review").glob("*.png"))
        static_frame = _rgb_image(static, profile.width, profile.height)
        bright_or_cyan = np.max(static_frame[: profile.height // 3, -2:, :], axis=2) > 150
        assert not np.any(bright_or_cyan)


def test_app_builder_refuses_bad_commit_and_missing_capture(tmp_path: Path) -> None:
    """Capture provenance is checked before a trailer is represented as the app."""

    profile = _trailer_profile()
    with pytest.raises(FilmRenderError):
        build_app_trailer(
            tmp_path,
            profile,
            tmp_path / "missing.webm",
            repository_root=ROOT,
            repository_commit=COMMIT,
            app_commit="bad",
            release_date="2026-08-30",
        )
    with pytest.raises(FilmRenderError):
        build_app_trailer(
            tmp_path,
            profile,
            tmp_path / "missing.webm",
            repository_root=ROOT,
            repository_commit=COMMIT,
            app_commit="8ac721cdd9901563425b8a9ebe5123680229811a",
            release_date="2026-08-30",
        )


def test_public_encoder_probe_and_scan_report_boundary_failures(tmp_path: Path) -> None:
    """Missing tools and invalid media fail through the same public operations."""

    missing = tmp_path / "missing.mkv"
    with pytest.raises(FilmRenderError):
        encode_platform_derivative(missing, tmp_path / "out.mp4", ffmpeg="not-a-tool")
    with pytest.raises(FilmRenderError):
        encode_platform_derivative(missing, tmp_path / "out.mp4")
    with pytest.raises(FilmRenderError):
        probe_media(missing, ffprobe="not-a-tool")
    with pytest.raises(FilmRenderError):
        scan_visual_envelope(missing, ffmpeg="not-a-tool")


def test_public_builder_reports_encoder_start_pipe_and_exit_failures(tmp_path: Path) -> None:
    """The build surface preserves distinct raw-video process failure boundaries."""

    drain_then_fail = tmp_path / "drain-then-fail"
    drain_then_fail.write_text(
        "#!/bin/sh\ndd of=/dev/null bs=65536 2>/dev/null\nexit 1\n",
        encoding="utf-8",
    )
    drain_then_fail.chmod(0o755)
    for index, executable in enumerate(("not-a-tool", "/bin/false", str(drain_then_fail))):
        with pytest.raises(FilmRenderError):
            build_oscillator_film(
                tmp_path / str(index),
                _oscillator_profile(),
                repository_root=ROOT,
                repository_commit=COMMIT,
                release_date="2026-08-30",
                ffmpeg=executable,
            )


def test_visual_envelope_gate_accepts_measured_pass_and_rejects_failure() -> None:
    """The release gate is a public fail-closed operation over measured evidence."""

    passing = VisualEnvelope(1, 0.0, 0.0, 0.0, True)
    enforce_visual_envelope(passing)
    with pytest.raises(FilmRenderError):
        enforce_visual_envelope(VisualEnvelope(1, 0.2, 0.2, 0.1, False))


def test_probe_refuses_non_json_and_non_object_results(tmp_path: Path) -> None:
    """Successful probe processes still must return the declared JSON object."""

    media = tmp_path / "media.bin"
    media.write_bytes(b"x")
    for name, output in (("invalid", "{"), ("array", "[]")):
        probe = tmp_path / name
        probe.write_text(f"#!/bin/sh\nprintf '%s' '{output}'\n", encoding="utf-8")
        probe.chmod(0o755)
        with pytest.raises(FilmRenderError):
            probe_media(media, ffprobe=str(probe))


def test_visual_scan_refuses_empty_partial_and_failing_decoders(tmp_path: Path) -> None:
    """A decoder must return complete RGB frames and a successful exit status."""

    video = tmp_path / "placeholder.bin"
    video.write_bytes(b"x")
    empty = tmp_path / "empty"
    empty.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    empty.chmod(0o755)
    partial = tmp_path / "partial"
    partial.write_text("#!/bin/sh\nprintf x\nexit 0\n", encoding="utf-8")
    partial.chmod(0o755)
    failing = tmp_path / "failing"
    failing.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    failing.chmod(0o755)
    for executable in (empty, partial, failing):
        with pytest.raises(FilmRenderError):
            scan_visual_envelope(video, ffmpeg=str(executable))
