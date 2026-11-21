# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Genuine streamed archives and hostile file refusals
"""Exercise public archive production/reading; role byte fixtures do not qualify codecs."""

import hashlib
import json
import struct
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from io import BytesIO
from typing import Literal
from zipfile import ZipFile

import numpy as np
import pytest
import soundfile as sf
from pydantic import TypeAdapter

from fluctara.audio.zip_stream import ArchiveEntry, StoredZipStream
from fluctara.contracts.experience_bundle import (
    AUDIOVISUAL_FILES,
    BundleFilename,
    BundleProjection,
    ExperienceFile,
    ExperienceManifest,
    ExperienceReceipt,
    ExperienceRights,
    SignedExperienceManifest,
)
from fluctara.contracts.programme_passport import canonical_programme_build_json
from fluctara.contracts.studio_project import (
    PortableStudioDocument,
    StudioProjectContent,
    StudioSettings,
)
from fluctara.contracts.studio_timeline import StudioTimelineContent
from fluctara.studio.experience_archive import (
    ExperienceMedia,
    build_experience_archive,
    read_experience_archive,
)
from fluctara.studio.experience_identity import ExperienceIdentity
from fluctara.studio.experience_projection import project_for_experience_bundle
from fluctara.studio.validation import normalize_studio_settings
from tests.unit.test_experience_identity import configured_identity


@dataclass(frozen=True)
class ArchiveCase:
    """Complete independently inspectable archive and its original metadata."""

    raw: bytes
    portable: PortableStudioDocument
    receipt: ExperienceReceipt
    rights: ExperienceRights
    identity: ExperienceIdentity
    media: tuple[ExperienceMedia, ...]


def role_bytes(name: str) -> tuple[bytes]:
    """Keep opaque archive-profile byte fixtures separate from codec qualification."""
    return (name.encode() * 7000,)


def file_bytes(data: bytes) -> tuple[bytes]:
    """Return exact test-file bytes without closing over a changing loop variable."""
    return (data,)


def _minimal_pcm_media(
    format_name: Literal["wav", "flac", "mp3", "audiovisual"],
    frame_count: int,
    sample_rate_hz: int,
) -> tuple[str, dict[str, bytes]]:
    """Build real minimal 24-bit stereo WAV/FLAC members matching ``canonical_pcm_sha256``."""
    pcm_bytes = b"\x00" * (frame_count * 2 * 3)
    pcm_sha256 = hashlib.sha256(pcm_bytes).hexdigest()
    media_map: dict[str, bytes] = {}
    if format_name in {"wav", "audiovisual"}:
        byte_rate = sample_rate_hz * 6
        fmt_chunk = struct.pack("<4sIHHIIHH", b"fmt ", 16, 1, 2, sample_rate_hz, byte_rate, 6, 24)
        data_chunk = struct.pack("<4sI", b"data", len(pcm_bytes)) + pcm_bytes
        wav_bytes = (
            struct.pack("<4sI4s", b"RIFF", 4 + len(fmt_chunk) + len(data_chunk), b"WAVE")
            + fmt_chunk
            + data_chunk
        )
        media_map["audio.wav"] = wav_bytes
    elif format_name == "flac":
        buf = BytesIO()
        sf.write(
            buf,
            np.zeros((frame_count, 2), dtype=np.int32),
            sample_rate_hz,
            format="FLAC",
            subtype="PCM_24",
        )
        media_map["audio.flac"] = buf.getvalue()
    return pcm_sha256, media_map


def archive_case(
    monkeypatch: pytest.MonkeyPatch,
    format_name: Literal["wav", "flac", "mp3", "audiovisual"] = "wav",
    projection: BundleProjection = "private",
    timeline: bool = False,
) -> ArchiveCase:
    """Build real signed ZIP bytes from strict project and valid minimal lossless media."""
    identity = configured_identity(monkeypatch)
    content = StudioProjectContent(
        title="Private title",
        settings=normalize_studio_settings(
            StudioSettings(
                generator="binaural", parameters={"duration_s": 0.2, "sample_rate": 44100}
            )
        ),
    )
    source = (
        StudioTimelineContent.model_validate(
            dict(
                schema_version="fluctara.studio-project.v2",
                title="Private timeline",
                sample_rate_hz=44100,
                master_volume=0.5,
                loop=True,
                scenes=[
                    dict(
                        id="private-scene",
                        label="Private label",
                        duration_frames=8820,
                        transition_frames=882,
                        transition_curve="linear",
                        body=dict(type="binaural", carrier_hz=220.0, beat_hz=10.0, amplitude=0.2),
                        muted=False,
                        solo=False,
                        volume=[dict(frame=0, value=1.0, rule="step")],
                    )
                ],
                markers=[],
            )
        )
        if timeline
        else content
    )
    portable = project_for_experience_bundle(source, projection)
    frame_count = 17640 if timeline else 8820
    pcm_sha256, real_audio = _minimal_pcm_media(format_name, frame_count, 44100)
    receipt = ExperienceReceipt.model_validate_json(
        json.dumps(
            dict(
                project_sha256=portable.sha256,
                canonical_pcm_sha256=pcm_sha256,
                sample_rate_hz=44100,
                frame_count=frame_count,
                master_bit_depth=24,
                settings=dict(format=format_name, bit_depth=24, cycles=2 if timeline else 1),
                renderer=dict(
                    renderer="fluctara.studio-audiovisual-renderer.v1"
                    if format_name == "audiovisual"
                    else "fluctara.studio-audio-renderer.v1",
                    source_sha256="b" * 64,
                    dependency_sha256="c" * 64,
                    toolchain={"fixture": "archive-structure-only"},
                ),
                codec={
                    "wav": "pcm_24bit",
                    "flac": "flac",
                    "mp3": "libmp3lame-320k",
                    "audiovisual": "ffv1-pcm+h264-aac-review-package",
                }[format_name],
                mastering=dict(sample_peak=0.2, clipped_samples=0),
            )
        )
    )
    names = (
        tuple(sorted(AUDIOVISUAL_FILES))
        if format_name == "audiovisual"
        else ({"wav": "audio.wav", "flac": "audio.flac", "mp3": "audio.mp3"}[format_name],)
    )
    media = tuple(
        ExperienceMedia(
            TypeAdapter(BundleFilename).validate_python(name, strict=True),
            len(real_audio[name]) if name in real_audio else len(name.encode() * 7000),
            hashlib.sha256(
                real_audio[name] if name in real_audio else name.encode() * 7000
            ).hexdigest(),
            partial(file_bytes, real_audio[name])
            if name in real_audio
            else partial(role_bytes, name),
        )
        for name in names
    )
    rights = ExperienceRights(projection=projection)
    stream = build_experience_archive(
        portable, receipt, rights, media, identity, issued_at=datetime(2026, 10, 22, tzinfo=UTC)
    )
    raw = b"".join(stream.iter_bytes())
    assert len(raw) == stream.content_length
    return ArchiveCase(raw, portable, receipt, rights, identity, media)


@pytest.mark.parametrize("format_name", ["wav", "flac", "mp3", "audiovisual"])
@pytest.mark.parametrize("projection", ["private", "teaching"])
def test_every_role_profile_has_complete_signed_roundtrip(
    monkeypatch: pytest.MonkeyPatch,
    format_name: Literal["wav", "flac", "mp3", "audiovisual"],
    projection: BundleProjection,
) -> None:
    """Read actual stream-writer ZIP bytes with independent standard-library ZIP inspection."""
    case = archive_case(monkeypatch, format_name, projection, timeline=format_name == "audiovisual")
    read = read_experience_archive(BytesIO(case.raw), case.identity)
    assert (read.portable, read.receipt, read.rights) == (case.portable, case.receipt, case.rights)
    with ZipFile(BytesIO(case.raw)) as archive:
        assert archive.testzip() is None
        assert archive.namelist() == [
            "manifest.json",
            *sorted(item.file for item in read.manifest.manifest().files),
        ]
        assert all(item.flag_bits == 0x0808 for item in archive.infolist())
        assert not {"delivery.json", "review.txt"} & set(archive.namelist())
    if projection == "teaching":
        assert all(
            sentinel not in case.raw
            for sentinel in (b"Private title", b"Private timeline", b"Private label")
        )


def rewritten_archive(
    case: ArchiveCase, changes: dict[str, bytes], *, resign: bool = True, remove: str = ""
) -> bytes:
    """Create a real hostile file through the same original streaming ZIP producer."""
    with ZipFile(BytesIO(case.raw)) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    files.update(changes)
    if remove:
        del files[remove]
    if resign:
        original = SignedExperienceManifest.model_validate_json(files["manifest.json"]).manifest()
        manifest = ExperienceManifest(
            projection=original.projection,
            issued_at=original.issued_at,
            project_sha256=original.project_sha256,
            files=tuple(
                ExperienceFile.model_validate(
                    dict(file=name, byte_length=len(data), sha256=hashlib.sha256(data).hexdigest())
                )
                for name, data in sorted(files.items())
                if name != "manifest.json"
            ),
        )
        files["manifest.json"] = canonical_programme_build_json(
            case.identity.sign(manifest)
        ).encode()
    entries = [
        ArchiveEntry(name, len(files[name]), partial(file_bytes, files[name]))
        for name in ["manifest.json", *sorted(name for name in files if name != "manifest.json")]
    ]
    return b"".join(StoredZipStream(entries).iter_bytes())


@pytest.mark.parametrize(
    "case_name",
    [
        "member-hash",
        "missing",
        "unknown-role",
        "project-binding",
        "receipt-clock",
        "receipt-media",
        "rights-projection",
        "explanation",
        "signature",
    ],
)
def test_uploaded_file_must_bind_every_member_and_readable_provenance(
    monkeypatch: pytest.MonkeyPatch, case_name: str
) -> None:
    """Even an authorised issuer cannot substitute mismatched project, rights or receipts."""
    case = archive_case(monkeypatch)
    with ZipFile(BytesIO(case.raw)) as archive:
        receipt = json.loads(archive.read("receipt.json"))
        rights = json.loads(archive.read("rights.json"))
    if case_name == "member-hash":
        raw = rewritten_archive(case, {"audio.wav": b"x" * case.media[0].byte_length}, resign=False)
    elif case_name == "missing":
        raw = rewritten_archive(case, {}, resign=False, remove="audio.wav")
    elif case_name == "unknown-role":
        raw = rewritten_archive(case, {"unknown.bin": b"unknown"}, resign=False)
    elif case_name == "project-binding":
        receipt["project_sha256"] = "f" * 64
        raw = rewritten_archive(
            case, {"receipt.json": canonical_programme_build_json(receipt).encode()}
        )
    elif case_name == "receipt-clock":
        receipt["frame_count"] += 1
        raw = rewritten_archive(
            case, {"receipt.json": canonical_programme_build_json(receipt).encode()}
        )
    elif case_name == "receipt-media":
        receipt["settings"]["format"] = "flac"
        receipt["codec"] = "flac"
        raw = rewritten_archive(
            case, {"receipt.json": canonical_programme_build_json(receipt).encode()}
        )
    elif case_name == "rights-projection":
        rights["projection"] = "teaching"
        raw = rewritten_archive(
            case, {"rights.json": canonical_programme_build_json(rights).encode()}
        )
    elif case_name == "explanation":
        raw = rewritten_archive(case, {"README.txt": b"permission invented"})
    else:
        with ZipFile(BytesIO(case.raw)) as archive:
            envelope = json.loads(archive.read("manifest.json"))
        envelope["signature"]["signature_b64"] = "A" * 86 + "=="
        raw = rewritten_archive(
            case, {"manifest.json": json.dumps(envelope).encode()}, resign=False
        )
    with pytest.raises(ValueError):
        read_experience_archive(BytesIO(raw), case.identity)


@pytest.mark.parametrize(
    "case_name",
    [
        "short",
        "trailing",
        "footer-signature",
        "disk",
        "entry-count",
        "comment",
        "directory-size",
        "directory-name",
        "directory-version",
        "local-header",
        "local-name",
        "descriptor",
        "central-crc",
        "central-mode",
        "gap",
    ],
)
def test_fixed_zip_layout_rejects_unbound_and_ambiguous_regions(
    monkeypatch: pytest.MonkeyPatch, case_name: str
) -> None:
    """Exercise concrete malicious stored ZIP bytes without mocking archive internals."""
    case = archive_case(monkeypatch)
    raw = bytearray(case.raw)
    directory = int.from_bytes(raw[-6:-2], "little")
    if case_name == "short":
        raw = bytearray(b"PK")
    elif case_name == "trailing":
        raw.extend(b"hidden")
    elif case_name == "footer-signature":
        raw[-22] = 0
    elif case_name == "disk":
        raw[-18] = 1
    elif case_name == "entry-count":
        raw[-14] = 5
    elif case_name == "comment":
        raw[-2] = 1
    elif case_name == "directory-size":
        raw[-10] ^= 1
    elif case_name == "directory-name":
        raw[directory + 46] = ord("x")
    elif case_name == "directory-version":
        raw[directory] = 0
    elif case_name == "local-header":
        raw[6] = 0
    elif case_name == "local-name":
        raw[30] = ord("x")
    elif case_name == "descriptor":
        manifest_size = int.from_bytes(raw[directory + 24 : directory + 28], "little")
        raw[43 + manifest_size + 4] ^= 1
    elif case_name == "central-crc":
        raw[directory + 16] ^= 1
    elif case_name == "central-mode":
        raw[directory + 38] ^= 1
    else:
        raw.insert(directory, 0)
    with pytest.raises(ValueError):
        read_experience_archive(BytesIO(raw), case.identity)


def test_truncated_stored_member_and_noncanonical_metadata_refuse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Retained valid signatures do not permit truncated bodies or alternate JSON spellings."""
    case = archive_case(monkeypatch)
    with pytest.raises(ValueError, match="truncated"):
        read_experience_archive(
            BytesIO(rewritten_archive(case, {"audio.wav": b"short"}, resign=False)), case.identity
        )
    with ZipFile(BytesIO(case.raw)) as archive:
        receipt = archive.read("receipt.json")
        envelope = archive.read("manifest.json")
    with pytest.raises(ValueError, match="JSON metadata is not canonical"):
        read_experience_archive(
            BytesIO(rewritten_archive(case, {"receipt.json": b" " + receipt})), case.identity
        )
    with pytest.raises(ValueError, match="signed envelope is not canonical"):
        read_experience_archive(
            BytesIO(rewritten_archive(case, {"manifest.json": b" " + envelope}, resign=False)),
            case.identity,
        )


def inadmissible_media_read() -> tuple[bytes]:
    """Fail if a refused declared allocation reaches any media I/O at all."""
    raise AssertionError("Inadmissible experience attempted to read media")


def test_writer_refuses_metadata_replacement_and_whole_zip_overhead_before_media_io(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Admission includes actual ZIP headers beyond declared payload and protects fixed metadata."""
    case = archive_case(monkeypatch, "audiovisual", timeline=True)
    bad = ExperienceMedia("project.json", 1, "a" * 64, inadmissible_media_read)
    with pytest.raises(ValueError, match="media cannot replace metadata"):
        build_experience_archive(
            case.portable,
            case.receipt,
            case.rights,
            (bad,),
            case.identity,
            issued_at=datetime(2026, 10, 22, tzinfo=UTC),
        )
    from fluctara.contracts.experience_bundle import METADATA_FILES
    from fluctara.size_limits import MAX_EXPERIENCE_BYTES

    with ZipFile(BytesIO(case.raw)) as archive:
        payload = MAX_EXPERIENCE_BYTES - sum(
            archive.getinfo(name).file_size for name in METADATA_FILES
        )
    sizes = (payload // 2, payload - payload // 2 - 3, 1, 1, 1)
    declared = tuple(
        ExperienceMedia(name, size, "a" * 64, inadmissible_media_read)
        for name, size in zip(sorted(AUDIOVISUAL_FILES), sizes, strict=True)
    )
    with pytest.raises(ValueError, match="archive exceeds its whole-file bound"):
        build_experience_archive(
            case.portable,
            case.receipt,
            case.rights,
            declared,
            case.identity,
            issued_at=datetime(2026, 10, 22, tzinfo=UTC),
        )


def test_caller_checkpoint_fences_real_archive_reads_and_final_verification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Enforce caller lifetime through the public reader without replacing bytes or the clock."""
    case = archive_case(monkeypatch)
    source = BytesIO(case.raw)

    def admitted() -> None:
        """Require original caller-owned file custody to remain open while reading."""
        if source.closed:
            raise RuntimeError("Archive caller already closed its file")

    assert (
        read_experience_archive(source, case.identity, checkpoint=admitted).portable
        == case.portable
    )

    def cancelled() -> None:
        """Represent the caller's actual processing cancellation boundary."""
        raise InterruptedError("Caller abandoned archive verification")

    with pytest.raises(InterruptedError, match="abandoned"):
        read_experience_archive(source, case.identity, checkpoint=cancelled)
