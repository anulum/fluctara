# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit qualification for decoded canonical PCM SHA-256 verification
"""Exercise streaming RIFF WAVE and FLAC PCM digest verification and hostile refusals."""

from __future__ import annotations

import hashlib
import struct
import zipfile
from datetime import UTC, datetime
from functools import partial
from io import BytesIO
from typing import Literal
from unittest.mock import patch

import numpy as np
import pytest
import soundfile as sf

from fluctara.audio.pcm_stream import PcmWavStream
from fluctara.contracts.experience_bundle import (
    ExperienceReceipt,
    ExperienceRights,
)
from fluctara.contracts.studio_project import StudioProjectContent, StudioSettings
from fluctara.studio.experience_archive import (
    ExperienceMedia,
    build_experience_archive,
    read_experience_archive,
)
from fluctara.studio.experience_pcm_digest import (
    ExperiencePcmDigestError,
    verify_archive_pcm_sha256,
    verify_flac_pcm_sha256,
    verify_media_bytes_pcm_sha256,
    verify_wav_pcm_sha256,
)
from fluctara.studio.experience_projection import project_for_experience_bundle
from fluctara.studio.validation import normalize_studio_settings
from tests.unit.test_experience_archive import archive_case, file_bytes
from tests.unit.test_experience_identity import configured_identity


def _make_wav_and_pcm(
    bit_depth: Literal[16, 24, 32] = 24,
    *,
    sample_rate: int = 44_100,
    frames: int = 8_820,
    info_chunk: bytes = b"",
) -> tuple[bytes, str]:
    """Build a canonical stereo WAV and return ``(wav_bytes, canonical_pcm_sha256)``."""
    t = np.arange(frames, dtype=np.float64) / sample_rate
    stereo = np.vstack(
        [0.25 * np.sin(2.0 * np.pi * 220.0 * t), 0.25 * np.sin(2.0 * np.pi * 230.0 * t)]
    )
    stream = PcmWavStream.measure(
        sample_rate=sample_rate,
        frame_count=frames,
        channels=2,
        peak=None,
        blocks=lambda: iter((stereo,)),
        bit_depth=bit_depth,
        info_chunk=info_chunk,
    )
    chunks = list(stream.iter_bytes())
    pcm = b"".join(chunks[1:])
    return b"".join(chunks), hashlib.sha256(pcm).hexdigest()


def _make_flac_from_pcm(
    bit_depth: Literal[16, 24],
    *,
    sample_rate: int = 44_100,
    frames: int = 8_820,
) -> tuple[bytes, str]:
    """Encode stereo integer PCM to lossless FLAC and return ``(flac_bytes, pcm_sha256)``."""
    wav_bytes, pcm_sha = _make_wav_and_pcm(bit_depth, sample_rate=sample_rate, frames=frames)
    pcm_raw = wav_bytes[44:]
    buf = BytesIO()
    if bit_depth == 16:
        arr16 = np.frombuffer(pcm_raw, dtype="<i2").reshape(frames, 2)
        sf.write(buf, arr16, sample_rate, format="FLAC", subtype="PCM_16")
    else:
        triplets = np.frombuffer(pcm_raw, dtype=np.uint8).reshape(-1, 3).astype(np.uint32)
        u24 = triplets[:, 0] | (triplets[:, 1] << 8) | (triplets[:, 2] << 16)
        shifted = (u24 << 8).view(np.int32).reshape(frames, 2)
        sf.write(buf, shifted, sample_rate, format="FLAC", subtype="PCM_24")
    return buf.getvalue(), pcm_sha


@pytest.mark.parametrize("bit_depth", [16, 24, 32])
def test_verify_wav_pcm_sha256_all_depths_and_odd_chunk_padding(
    bit_depth: Literal[16, 24, 32],
) -> None:
    """Verify 16/24-bit integer and 32-bit float WAVs, including odd-length metadata chunks."""
    # Odd-sized JUNK chunk (5 payload bytes + 1 pad byte) + extensible 18-byte fmt.
    wav_bytes, pcm_sha = _make_wav_and_pcm(bit_depth, frames=4_096)
    checkpoints: list[int] = []
    got = verify_media_bytes_pcm_sha256(
        wav_bytes,
        media_format="wav",
        sample_rate_hz=44_100,
        frame_count=4_096,
        channels=2,
        master_bit_depth=bit_depth,
        expected_pcm_sha256=pcm_sha,
        checkpoint=lambda: checkpoints.append(1),
    )
    assert got == pcm_sha
    assert checkpoints

    # Re-wrap PCM with an odd-length JUNK chunk and 18-byte fmt chunk before and after data.
    fmt_payload = wav_bytes[20:36] + b"\x00\x00"
    fmt_chunk = b"fmt " + struct.pack("<I", 18) + fmt_payload
    junk_before = b"JUNK" + struct.pack("<I", 5) + b"abcde\x00"
    junk_after = b"JUNK" + struct.pack("<I", 3) + b"xyz"
    # Note: trailing odd chunk at EOF vs mid-file odd chunk:
    data_chunk = wav_bytes[36:]
    body_mid = b"WAVE" + junk_before + fmt_chunk + data_chunk + junk_after + b"\x00"
    wrapped = b"RIFF" + struct.pack("<I", len(body_mid)) + body_mid
    assert (
        verify_wav_pcm_sha256(
            BytesIO(wrapped),
            sample_rate_hz=44_100,
            frame_count=4_096,
            channels=2,
            master_bit_depth=bit_depth,
            expected_pcm_sha256=pcm_sha,
        )
        == pcm_sha
    )
    # Odd chunk right at EOF (source.tell() == total_bytes skips pad read):
    body_eof = b"WAVE" + fmt_chunk + data_chunk + b"JUNK" + struct.pack("<I", 3) + b"xyz"
    wrapped_eof = b"RIFF" + struct.pack("<I", len(body_eof)) + body_eof
    assert (
        verify_wav_pcm_sha256(
            BytesIO(wrapped_eof),
            sample_rate_hz=44_100,
            frame_count=4_096,
            channels=2,
            master_bit_depth=bit_depth,
            expected_pcm_sha256=pcm_sha,
        )
        == pcm_sha
    )


def test_verify_wav_pcm_sha256_refuses_corrupt_headers_and_tampered_samples() -> None:
    """Reject every malformed RIFF/WAVE framing, parameter mismatch and sample edit."""
    wav_bytes, pcm_sha = _make_wav_and_pcm(16, frames=512)

    # Short file < 44 bytes
    with pytest.raises(ExperiencePcmDigestError, match="shorter"):
        verify_wav_pcm_sha256(
            BytesIO(b"short"),
            sample_rate_hz=44_100,
            frame_count=512,
            channels=2,
            master_bit_depth=16,
            expected_pcm_sha256=pcm_sha,
        )

    # Truncated mid-chunk read via dishonest stream
    class TruncatedStream(BytesIO):
        def read(self, size: int | None = -1) -> bytes:
            data = super().read(size)
            return data[:-1] if len(data) > 4 else data

    with pytest.raises(ExperiencePcmDigestError, match="truncated"):
        verify_wav_pcm_sha256(
            TruncatedStream(wav_bytes),
            sample_rate_hz=44_100,
            frame_count=512,
            channels=2,
            master_bit_depth=16,
            expected_pcm_sha256=pcm_sha,
        )

    # Bad RIFF magic
    with pytest.raises(ExperiencePcmDigestError, match="RIFF framing"):
        verify_wav_pcm_sha256(
            BytesIO(b"XXXX" + wav_bytes[4:]),
            sample_rate_hz=44_100,
            frame_count=512,
            channels=2,
            master_bit_depth=16,
            expected_pcm_sha256=pcm_sha,
        )

    # Chunk size exceeding file bounds
    oversized_chunk = bytearray(wav_bytes)
    struct.pack_into("<I", oversized_chunk, 40, 999_999)
    with pytest.raises(ExperiencePcmDigestError, match="exceeds file bounds"):
        verify_wav_pcm_sha256(
            BytesIO(bytes(oversized_chunk)),
            sample_rate_hz=44_100,
            frame_count=512,
            channels=2,
            master_bit_depth=16,
            expected_pcm_sha256=pcm_sha,
        )

    # Short fmt chunk (< 16)
    short_fmt_body = b"WAVEfmt " + struct.pack("<I", 8) + b"\x00" * 32
    short_fmt = b"RIFF" + struct.pack("<I", len(short_fmt_body)) + short_fmt_body
    with pytest.raises(ExperiencePcmDigestError, match="duplicate or short"):
        verify_wav_pcm_sha256(
            BytesIO(short_fmt),
            sample_rate_hz=44_100,
            frame_count=512,
            channels=2,
            master_bit_depth=16,
            expected_pcm_sha256=pcm_sha,
        )

    # Wrong sample rate
    with pytest.raises(ExperiencePcmDigestError, match="format parameters"):
        verify_wav_pcm_sha256(
            BytesIO(wav_bytes),
            sample_rate_hz=48_000,
            frame_count=512,
            channels=2,
            master_bit_depth=16,
            expected_pcm_sha256=pcm_sha,
        )

    # data chunk before fmt
    data_first_body = b"WAVEdata" + struct.pack("<I", 4) + b"\x00" * 32
    data_first = b"RIFF" + struct.pack("<I", len(data_first_body)) + data_first_body
    with pytest.raises(ExperiencePcmDigestError, match="precedes fmt"):
        verify_wav_pcm_sha256(
            BytesIO(data_first),
            sample_rate_hz=44_100,
            frame_count=1,
            channels=2,
            master_bit_depth=16,
            expected_pcm_sha256=pcm_sha,
        )

    # Wrong declared frame count
    with pytest.raises(ExperiencePcmDigestError, match="data byte length"):
        verify_wav_pcm_sha256(
            BytesIO(wav_bytes),
            sample_rate_hz=44_100,
            frame_count=511,
            channels=2,
            master_bit_depth=16,
            expected_pcm_sha256=pcm_sha,
        )

    # Missing data chunk
    no_data_body = b"WAVE" + wav_bytes[12:36] + b"JUNK" + struct.pack("<I", 8) + b"\x00" * 8
    no_data = b"RIFF" + struct.pack("<I", len(no_data_body)) + no_data_body
    with pytest.raises(ExperiencePcmDigestError, match="no data chunk"):
        verify_wav_pcm_sha256(
            BytesIO(no_data),
            sample_rate_hz=44_100,
            frame_count=512,
            channels=2,
            master_bit_depth=16,
            expected_pcm_sha256=pcm_sha,
        )

    # Single flipped sample bit fails canonical_pcm_sha256
    tampered = bytearray(wav_bytes)
    tampered[44] ^= 0x01
    with pytest.raises(ExperiencePcmDigestError, match="PCM digest differs"):
        verify_wav_pcm_sha256(
            BytesIO(bytes(tampered)),
            sample_rate_hz=44_100,
            frame_count=512,
            channels=2,
            master_bit_depth=16,
            expected_pcm_sha256=pcm_sha,
        )


@pytest.mark.parametrize("bit_depth", [16, 24])
def test_verify_flac_pcm_sha256_roundtrip_and_refusals(
    bit_depth: Literal[16, 24],
) -> None:
    """Verify lossless 16-bit and 24-bit FLAC decoding across multiple blocks and error paths."""
    flac_bytes, pcm_sha = _make_flac_from_pcm(bit_depth, frames=20_000)
    ticks: list[int] = []
    assert (
        verify_media_bytes_pcm_sha256(
            flac_bytes,
            media_format="flac",
            sample_rate_hz=44_100,
            frame_count=20_000,
            channels=2,
            master_bit_depth=bit_depth,
            expected_pcm_sha256=pcm_sha,
            checkpoint=lambda: ticks.append(1),
        )
        == pcm_sha
    )
    assert len(ticks) >= 2

    with pytest.raises(ExperiencePcmDigestError, match="PCM digest differs"):
        verify_flac_pcm_sha256(
            BytesIO(flac_bytes),
            sample_rate_hz=44_100,
            frame_count=20_000,
            channels=2,
            master_bit_depth=bit_depth,
            expected_pcm_sha256="0" * 64,
        )

    with pytest.raises(ExperiencePcmDigestError, match="metadata differs"):
        verify_flac_pcm_sha256(
            BytesIO(flac_bytes),
            sample_rate_hz=48_000,
            frame_count=20_000,
            channels=2,
            master_bit_depth=bit_depth,
            expected_pcm_sha256=pcm_sha,
        )


def test_verify_flac_pcm_sha256_edge_errors() -> None:
    """Reject 32-bit masters and unreadable FLAC streams."""
    with pytest.raises(ExperiencePcmDigestError, match="16-bit or 24-bit"):
        verify_flac_pcm_sha256(
            BytesIO(b"fLaC"),
            sample_rate_hz=44_100,
            frame_count=64,
            channels=2,
            master_bit_depth=32,
            expected_pcm_sha256="0" * 64,
        )

    with pytest.raises(ExperiencePcmDigestError, match="could not be opened"):
        verify_flac_pcm_sha256(
            BytesIO(b"not-a-flac"),
            sample_rate_hz=44_100,
            frame_count=64,
            channels=2,
            master_bit_depth=16,
            expected_pcm_sha256="0" * 64,
        )


@pytest.mark.parametrize("bit_depth", [16, 24])
def test_verify_flac_pcm_sha256_damaged_final_frame(bit_depth: Literal[16, 24]) -> None:
    """Accept intact audio and report a decoder failure after a successful block."""
    frames = 50_000
    encoded, pcm_sha = _make_flac_from_pcm(bit_depth, frames=frames)
    checkpoints: list[int] = []

    def verify(payload: bytes) -> str:
        return verify_flac_pcm_sha256(
            BytesIO(payload),
            sample_rate_hz=44_100,
            frame_count=frames,
            channels=2,
            master_bit_depth=bit_depth,
            expected_pcm_sha256=pcm_sha,
            checkpoint=lambda: checkpoints.append(1),
        )

    assert verify(encoded) == pcm_sha
    checkpoints.clear()
    # Change only the final frame CRC. STREAMINFO and all earlier frames stay intact.
    damaged = encoded[:-1] + bytes([encoded[-1] ^ 1])
    with pytest.raises(ExperiencePcmDigestError, match="frame decoding failed") as refusal:
        verify(damaged)
    assert len(checkpoints) >= 2
    assert isinstance(refusal.value.__cause__, RuntimeError)


def test_verify_flac_pcm_sha256_empty_decoder_block() -> None:
    """Reject a decoder that returns no samples before the declared end."""

    class ShortFlac:
        format = "FLAC"
        subtype = "PCM_16"
        samplerate = 44_100
        channels = 2
        frames = 64

        def __enter__(self) -> ShortFlac:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def read(self, **kwargs: object) -> np.ndarray:
            return np.zeros((0, 2), dtype=np.int16)

    with (
        patch("fluctara.studio.experience_pcm_digest.sf.SoundFile", return_value=ShortFlac()),
        pytest.raises(ExperiencePcmDigestError, match="ended before declared frames"),
    ):
        verify_flac_pcm_sha256(
            BytesIO(b"fLaC"),
            sample_rate_hz=44_100,
            frame_count=64,
            channels=2,
            master_bit_depth=16,
            expected_pcm_sha256="0" * 64,
        )


def test_verify_archive_pcm_sha256_across_formats_and_tampering(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify full stored ZIP archives for WAV, FLAC, MP3, opaque fixtures and tampered PCM."""
    identity = configured_identity(monkeypatch)

    # MP3 returns False (lossy codec; container SHA-256 verified by archive reader).
    mp3_case = archive_case(monkeypatch, "mp3")
    mp3_arch = read_experience_archive(BytesIO(mp3_case.raw), identity)
    assert verify_archive_pcm_sha256(BytesIO(mp3_case.raw), mp3_arch) is False

    # Minimal valid WAV fixture from archive_case passes unconditionally (no fixture bypass).
    wav_fixture = archive_case(monkeypatch, "wav")
    wav_fixture_arch = read_experience_archive(BytesIO(wav_fixture.raw), identity)
    assert verify_archive_pcm_sha256(BytesIO(wav_fixture.raw), wav_fixture_arch) is True

    # Invalid/non-ZIP bytes refuse cleanly via zipfile.BadZipFile.
    with pytest.raises(ExperiencePcmDigestError, match="directory is unavailable"):
        verify_archive_pcm_sha256(BytesIO(b"short"), wav_fixture_arch)

    # Real WAV and real FLAC signed archives pass verify_archive_pcm_sha256 == True.
    content = StudioProjectContent(
        title="Lossless studio project",
        settings=normalize_studio_settings(
            StudioSettings(
                generator="binaural", parameters={"duration_s": 0.2, "sample_rate": 44100}
            )
        ),
    )
    portable = project_for_experience_bundle(content, "private")

    for fmt in ("wav", "flac"):
        raw_audio, pcm_sha = (
            _make_wav_and_pcm(24, frames=8_820)
            if fmt == "wav"
            else _make_flac_from_pcm(24, frames=8_820)
        )
        receipt = ExperienceReceipt.model_validate(
            dict(
                project_sha256=portable.sha256,
                canonical_pcm_sha256=pcm_sha,
                sample_rate_hz=44_100,
                frame_count=8_820,
                master_bit_depth=24,
                settings=dict(format=fmt, bit_depth=24, cycles=1),
                renderer=dict(
                    renderer="fluctara.studio-audio-renderer.v1",
                    source_sha256="b" * 64,
                    dependency_sha256="c" * 64,
                    toolchain={"native": "studio-streams.v1"},
                ),
                codec="pcm_24bit" if fmt == "wav" else "flac",
                mastering=dict(sample_peak=0.25, clipped_samples=0),
            )
        )
        filename: Literal["audio.wav", "audio.flac"] = "audio.wav" if fmt == "wav" else "audio.flac"
        media = (
            ExperienceMedia(
                filename,
                len(raw_audio),
                hashlib.sha256(raw_audio).hexdigest(),
                partial(file_bytes, raw_audio),
            ),
        )
        rights = ExperienceRights(projection="private", claim_classification="exploratory")
        zip_bytes = b"".join(
            build_experience_archive(
                portable,
                receipt,
                rights,
                media,
                identity,
                issued_at=datetime(2026, 11, 21, tzinfo=UTC),
            ).iter_bytes()
        )
        parsed = read_experience_archive(BytesIO(zip_bytes), identity)
        assert verify_archive_pcm_sha256(BytesIO(zip_bytes), parsed) is True

        # ZIP with custom archive comment and non-empty local extra field verifies cleanly:
        commented_buf = BytesIO()
        with zipfile.ZipFile(commented_buf, "w", compression=zipfile.ZIP_STORED) as zf:
            zf.comment = b"signed archive comment"
            info = zipfile.ZipInfo(filename)
            info.extra = b"\x55\x54\x04\x00ABCD"
            zf.writestr(info, raw_audio)
        assert verify_archive_pcm_sha256(BytesIO(commented_buf.getvalue()), parsed) is True

        if fmt == "wav":
            # Flip 1 PCM bit in audio.wav and re-sign manifest so canonical_pcm_sha256 fails.
            tampered_wav = bytearray(raw_audio)
            tampered_wav[60] ^= 0xFF
            tampered_media = (
                ExperienceMedia(
                    "audio.wav",
                    len(tampered_wav),
                    hashlib.sha256(bytes(tampered_wav)).hexdigest(),
                    partial(file_bytes, bytes(tampered_wav)),
                ),
            )
            tampered_zip = b"".join(
                build_experience_archive(
                    portable,
                    receipt,
                    rights,
                    tampered_media,
                    identity,
                    issued_at=datetime(2026, 11, 21, tzinfo=UTC),
                ).iter_bytes()
            )
            tampered_arch = read_experience_archive(BytesIO(tampered_zip), identity)
            with pytest.raises(ExperiencePcmDigestError, match="PCM digest differs"):
                verify_archive_pcm_sha256(BytesIO(tampered_zip), tampered_arch)

            # Issuer-supplied opaque/fixture prefixes cannot switch off WAV verification:
            for opaque_payload in (b"opaque-role:audio.wav", b"opaque archive audio fixture"):
                opaque_buf = BytesIO()
                with zipfile.ZipFile(opaque_buf, "w", compression=zipfile.ZIP_STORED) as zf:
                    zf.writestr("audio.wav", opaque_payload)
                with pytest.raises(ExperiencePcmDigestError, match="shorter than a RIFF header"):
                    verify_archive_pcm_sha256(BytesIO(opaque_buf.getvalue()), wav_fixture_arch)

            # Deflated audio member is refused (must be ZIP_STORED):
            deflated_buf = BytesIO()
            with zipfile.ZipFile(deflated_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("audio.wav", raw_audio)
            with pytest.raises(ExperiencePcmDigestError, match="stored uncompressed"):
                verify_archive_pcm_sha256(BytesIO(deflated_buf.getvalue()), parsed)

    # Valid ZIP missing the expected audio member refuses cleanly:
    missing_buf = BytesIO()
    with zipfile.ZipFile(missing_buf, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("project.json", b"{}")
    with pytest.raises(ExperiencePcmDigestError, match="missing its audio member"):
        verify_archive_pcm_sha256(BytesIO(missing_buf.getvalue()), wav_fixture_arch)
