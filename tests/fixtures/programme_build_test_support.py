# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme Build Test Support
"""Real-byte fixtures for the programme build and CLI test surfaces."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from fluctara.audio.quality import QualityConfig, analyze_wav_quality
from fluctara.audio.release import (
    ApprovedMasterReference,
    AudioReleaseRequest,
    write_release_candidate,
)
from fluctara.audio.synthesizer import stereo_to_wav_bytes
from fluctara.contracts.programme_passport import (
    REQUIRED_BUILD_GATE_IDS,
    BuildGateResult,
    BuildGateStatus,
    ProgrammeBuildAsset,
    ProgrammePassportV1,
    ReproducibilityMode,
    seal_programme_passport,
)


@dataclass(frozen=True)
class ProgrammeBuildFixture:
    """Complete local inputs for one real programme candidate build."""

    passport: ProgrammePassportV1
    primary_root: Path
    confirmation_root: Path | None
    release_root: Path
    output_root: Path
    gates: tuple[BuildGateResult, ...]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _master(duration_seconds: float) -> bytes:
    sample_rate = 48_000
    time = np.arange(round(sample_rate * duration_seconds), dtype=np.float64) / sample_rate
    left = 0.1 * np.sin(2 * np.pi * 997 * time)
    right = 0.1 * np.sin(2 * np.pi * 1013 * time + 0.4)
    return stereo_to_wav_bytes(
        left.astype(np.float32),
        right.astype(np.float32),
        sample_rate,
        24,
    )


def _write_inputs(root: Path, wav: bytes, source: bytes) -> None:
    (root / "media").mkdir(parents=True)
    (root / "source").mkdir(parents=True)
    (root / "media" / "master.wav").write_bytes(wav)
    (root / "source" / "source.bin").write_bytes(source)


def _youtube_bytes() -> tuple[bytes, bytes, bytes, bytes]:
    video = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2avc1mp41"
    captions = b"WEBVTT\n\n00:00.000 --> 00:00.500\nFLUCTARA preview\n"
    transcript = b"FLUCTARA preview. Platform playback is a transcoded demonstration.\n"
    static = bytes.fromhex(
        "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
        "0000000d49444154789c6360f8cff000000401010018dd8db10000000049454e44ae426082"
    )
    return video, captions, transcript, static


def _write_youtube_inputs(root: Path) -> None:
    video, captions, transcript, static = _youtube_bytes()
    (root / "media" / "preview.mp4").write_bytes(video)
    (root / "media" / "preview.en.vtt").write_bytes(captions)
    (root / "media" / "preview.en.txt").write_bytes(transcript)
    (root / "media" / "preview-static.png").write_bytes(static)


def create_programme_build_fixture(
    root: Path,
    *,
    mode: ReproducibilityMode = ReproducibilityMode.DETERMINISTIC_REBUILD,
    include_youtube: bool = False,
    audio_duration_seconds: float = 0.5,
    claim_state: Mapping[str, object] | None = None,
) -> ProgrammeBuildFixture:
    """Create exact source bytes, passport, release candidate and gate evidence."""

    wav = _master(audio_duration_seconds)
    source = b"fluctara-programme-source-v1\x00seed=42"
    primary = root / "primary"
    _write_inputs(primary, wav, source)
    if include_youtube:
        _write_youtube_inputs(primary)
    confirmation: Path | None = None
    retained = mode is ReproducibilityMode.RETAINED_NONDETERMINISTIC_SOURCE
    if not retained:
        confirmation = root / "confirmation"
        _write_inputs(confirmation, wav, source)
        if include_youtube:
            _write_youtube_inputs(confirmation)
    video, captions, transcript, static = _youtube_bytes()
    asset_records: list[dict[str, object]] = [
        {
            "asset_id": "asset.alpha-focus.master",
            "role": "commercial_audio",
            "filename": "media/master.wav",
            "media_type": "audio/wav",
            "artifact_sha256": _sha(wav),
            "byte_length": len(wav),
            "delivery_class": "exact_download",
            "source_asset_ids": ["asset.alpha-focus.source"],
            "rights_ids": ["rights.alpha-focus"],
            "codec": "pcm_s24le",
            "container": "wav",
            "sample_rate_hz": 48_000,
            "bit_depth": 24,
            "frame_count": round(48_000 * audio_duration_seconds),
            "duration_ns": round(1_000_000_000 * audio_duration_seconds),
            "channel_order": ["left", "right"],
            "publication_targets": [],
            "visual_intent": "none",
            "spoken_content": False,
            "release_id": "release.alpha-focus.1",
        },
        {
            "asset_id": "asset.alpha-focus.source",
            "role": "source_material",
            "filename": "source/source.bin",
            "media_type": "application/octet-stream",
            "artifact_sha256": _sha(source),
            "byte_length": len(source),
            "delivery_class": "internal_evidence",
            "source_asset_ids": [],
            "rights_ids": ["rights.alpha-focus"],
            "publication_targets": [],
            "visual_intent": "none",
            "spoken_content": False,
        },
    ]
    if include_youtube:
        asset_records.extend(
            [
                {
                    "asset_id": "asset.alpha-focus.caption",
                    "role": "captions",
                    "filename": "media/preview.en.vtt",
                    "media_type": "text/vtt",
                    "artifact_sha256": _sha(captions),
                    "byte_length": len(captions),
                    "delivery_class": "exact_download",
                    "rights_ids": ["rights.alpha-focus"],
                },
                {
                    "asset_id": "asset.alpha-focus.static",
                    "role": "artwork",
                    "filename": "media/preview-static.png",
                    "media_type": "image/png",
                    "artifact_sha256": _sha(static),
                    "byte_length": len(static),
                    "delivery_class": "exact_download",
                    "rights_ids": ["rights.alpha-focus"],
                },
                {
                    "asset_id": "asset.alpha-focus.transcript",
                    "role": "transcript",
                    "filename": "media/preview.en.txt",
                    "media_type": "text/plain",
                    "artifact_sha256": _sha(transcript),
                    "byte_length": len(transcript),
                    "delivery_class": "exact_download",
                    "rights_ids": ["rights.alpha-focus"],
                },
                {
                    "asset_id": "asset.alpha-focus.youtube",
                    "role": "preview_video",
                    "filename": "media/preview.mp4",
                    "media_type": "video/mp4",
                    "artifact_sha256": _sha(video),
                    "byte_length": len(video),
                    "delivery_class": "platform_transcoded_preview",
                    "source_asset_ids": ["asset.alpha-focus.master"],
                    "rights_ids": ["rights.alpha-focus"],
                    "codec": "h264",
                    "container": "mp4",
                    "duration_ns": 500_000_000,
                    "pixel_width": 1920,
                    "pixel_height": 1080,
                    "frame_rate_numerator": 30,
                    "frame_rate_denominator": 1,
                    "publication_targets": ["youtube"],
                    "visual_intent": "rhythmic_visual_stimulus",
                    "visual_dose_receipt_sha256": "a" * 64,
                    "static_alternative_asset_id": "asset.alpha-focus.static",
                    "spoken_content": True,
                    "caption_asset_id": "asset.alpha-focus.caption",
                    "transcript_asset_id": "asset.alpha-focus.transcript",
                },
            ]
        )
    asset_records.sort(key=lambda item: str(item["asset_id"]))
    assets = tuple(ProgrammeBuildAsset.model_validate(item) for item in asset_records)
    passport = seal_programme_passport(
        {
            "passport_id": "passport.alpha-focus.1",
            "programme_id": "programme.alpha-focus",
            "programme_version": "1.0.0",
            "catalogue_content_sha256": "1" * 64,
            "lifecycle": "active",
            "supersedes_passport_sha256": None,
            "reproducibility_mode": mode,
            "nondeterminism_reason": "approved_manual_master" if retained else None,
            "protocol": {
                "package_id": "package.alpha-focus",
                "package_version": "1.0.0",
                "package_sha256": "2" * 64,
                "compilation_inputs_sha256": "3" * 64,
                "ir_sha256": "4" * 64,
            },
            "recipe": {
                "builder_id": "fluctara.test-programme-builder",
                "builder_version": "1.0.0",
                "repository_commit": "5" * 40,
                "repository_tree": "6" * 40,
                "dependency_lock_sha256": "7" * 64,
                "environment_sha256": "8" * 64,
                "configuration_sha256": "9" * 64,
                "seeds": [{"seed_id": "seed.audio", "algorithm": "pcg64", "value": 42}],
                "calibrations": [
                    {
                        "calibration_id": "cal.digital-reference",
                        "quantity_id": "digital_full_scale",
                        "unit_ucum": "1",
                        "authority": "fixture_reference",
                        "evidence_sha256": "a" * 64,
                    }
                ],
            },
            "sources": [
                {
                    "source_id": "source.alpha-focus",
                    "asset_id": "asset.alpha-focus.source",
                    "source_class": "procedural_synthetic" if not retained else "manual_master",
                    "provenance_sha256": "b" * 64,
                    "licence_evidence_sha256": "c" * 64,
                    "retained": retained,
                }
            ],
            "mastering_plan_sha256": "d" * 64,
            "quality_profile_sha256": "e" * 64,
            "release_policy_sha256": "f" * 64,
            "assets": assets,
            "claim_states": [
                dict(claim_state)
                if claim_state is not None
                else {
                    "claim_id": "claim.alpha-focus.technical",
                    "status": "supported",
                    "evidence_graph_id": "graph.alpha-focus",
                    "evidence_graph_revision": 1,
                    "evidence_graph_sha256": "1" * 64,
                    "claim_object_sha256": "2" * 64,
                    "expires_at": "2027-08-26T00:00:00Z",
                }
            ],
            "qualifications": [
                {
                    "qualification_id": "qualification.alpha-focus",
                    "version": 1,
                    "status": "qualified",
                    "claim_sha256": "3" * 64,
                    "expires_at": "2027-08-26T00:00:00Z",
                    "limitations": ["digital candidate only"],
                }
            ],
            "rights": [
                {
                    "rights_id": "rights.alpha-focus",
                    "status": "concluded_commercial_use",
                    "evidence_sha256": "4" * 64,
                    "territories": ["CH", "EU"],
                    "customer_use_policy_sha256": "5" * 64,
                    "expires_at": None,
                }
            ],
            "safety_evidence": [
                {
                    "policy_id": "multimodal-safety-policy",
                    "policy_version": "2026-07-30",
                    "evidence_sha256": "6" * 64,
                    "rule_ids": ["SAFE-CMP-001", "SAFE-CMP-008"],
                }
            ],
            "accessibility_statement_sha256": "7" * 64,
            "support_policy_sha256": "8" * 64,
            "rollback_policy_sha256": "9" * 64,
            "limitations": ["candidate evidence only"],
        }
    )
    quality = QualityConfig()
    report = analyze_wav_quality(wav, quality)
    request = AudioReleaseRequest(
        release_id="release.alpha-focus.1",
        programme_id=passport.programme_id,
        programme_version=passport.programme_version,
        asset_id="asset.alpha-focus.master",
        asset_version="1.0.0",
        source_origin="generated" if not retained else "manual_upload",
        commercial_tier="master",
        passport_sha256=passport.passport_sha256,
        quality_config=quality,
        approved_master=ApprovedMasterReference(
            reference_id="approved.alpha-focus.1",
            source_container_sha256=str(report["source_container_sha256"]),
            audio_sha256=str(report["audio_sha256"]),
            configuration_sha256=str(report["configuration_sha256"]),
        ),
    )
    release_root = root / "release"
    write_release_candidate(primary / "media" / "master.wav", request, release_root)
    gates = tuple(
        BuildGateResult(
            gate_id=gate_id,
            status=BuildGateStatus.PASS,
            evidence_sha256=hashlib.sha256(gate_id.encode()).hexdigest(),
        )
        for gate_id in REQUIRED_BUILD_GATE_IDS
    )
    return ProgrammeBuildFixture(
        passport=passport,
        primary_root=primary,
        confirmation_root=confirmation,
        release_root=release_root,
        output_root=root / "output",
        gates=gates,
    )


__all__ = ["ProgrammeBuildFixture", "create_programme_build_fixture"]
