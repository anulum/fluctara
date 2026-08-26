# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Creator Pipeline Test Support
"""Real programme-candidate and intake fixtures for creator-pipeline tests."""

from __future__ import annotations

import hashlib
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from tests.fixtures.programme_build_test_support import create_programme_build_fixture

from fluctara.audio.quality import QualityConfig, analyze_wav_quality
from fluctara.audio.release import (
    ApprovedMasterReference,
    AudioReleaseRequest,
    write_release_candidate,
)
from fluctara.contracts.programme_passport import seal_programme_passport
from fluctara.programmes.build import build_programme_candidate, load_programme_candidate
from fluctara.programmes.creator_pipeline import (
    CreatorReviewV1,
    CreatorSubmissionV1,
    canonical_creator_pipeline_json,
    seal_creator_review,
    seal_creator_submission,
)


@dataclass(frozen=True)
class CreatorPipelineFixture:
    """Complete local creator intake, candidate, and independent reviews."""

    intake_root: Path
    candidate_dir: Path
    submission: CreatorSubmissionV1
    rights_review: CreatorReviewV1
    programme_review: CreatorReviewV1


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def create_creator_pipeline_fixture(
    root: Path,
    *,
    passport_rights_expires_at: str | None = None,
) -> CreatorPipelineFixture:
    """Build a real verified programme candidate and matching creator intake."""

    fixture = create_programme_build_fixture(root / "programme", audio_duration_seconds=0.1)
    licence_evidence = b"concluded creator source licence evidence\n"
    rights_evidence = b"concluded commercial programme rights evidence\n"
    invitation_evidence = b"owner-issued invitation for creator.alpha and studio.fluctara\n"
    creator_agreement = b"creator royalty share agreement: 6000 basis points\n"
    studio_agreement = b"studio royalty share agreement: 4000 basis points\n"
    passport_body = fixture.passport.model_dump(mode="json", by_alias=True)
    passport_body["sources"][0]["licence_evidence_sha256"] = _sha(licence_evidence)
    passport_body["rights"][0]["evidence_sha256"] = _sha(rights_evidence)
    passport_body["rights"][0]["expires_at"] = passport_rights_expires_at
    passport = seal_programme_passport(passport_body)

    audio_path = fixture.primary_root / "media" / "master.wav"
    audio = audio_path.read_bytes()
    quality = QualityConfig()
    report = analyze_wav_quality(audio, quality)
    release_root = root / "release-adjusted"
    write_release_candidate(
        audio_path,
        AudioReleaseRequest(
            release_id="release.alpha-focus.1",
            programme_id=passport.programme_id,
            programme_version=passport.programme_version,
            asset_id="asset.alpha-focus.master",
            asset_version="1.0.0",
            source_origin="generated",
            commercial_tier="master",
            passport_sha256=passport.passport_sha256,
            quality_config=quality,
            approved_master=ApprovedMasterReference(
                reference_id="approved.alpha-focus.creator",
                source_container_sha256=str(report["source_container_sha256"]),
                audio_sha256=str(report["audio_sha256"]),
                configuration_sha256=str(report["configuration_sha256"]),
            ),
        ),
        release_root,
    )
    candidate = build_programme_candidate(
        build_id="build.creator.alpha-focus.1",
        built_at=datetime(2026, 8, 26, 3, 0, tzinfo=UTC),
        passport=passport,
        primary_root=fixture.primary_root,
        confirmation_root=fixture.confirmation_root,
        release_root=release_root,
        gate_results=fixture.gates,
        output_root=root / "candidates",
    )
    manifest = load_programme_candidate(candidate)

    intake = root / "intake"
    (intake / "source").mkdir(parents=True)
    (intake / "rights").mkdir()
    (intake / "governance").mkdir()
    source_path = intake / "source" / "source.bin"
    shutil.copyfile(fixture.primary_root / "source" / "source.bin", source_path)
    licence_path = intake / "rights" / "source-licence.txt"
    rights_path = intake / "rights" / "commercial-rights.txt"
    licence_path.write_bytes(licence_evidence)
    rights_path.write_bytes(rights_evidence)
    (intake / "governance" / "invitation.txt").write_bytes(invitation_evidence)
    (intake / "governance" / "creator-agreement.txt").write_bytes(creator_agreement)
    (intake / "governance" / "studio-agreement.txt").write_bytes(studio_agreement)
    source_bytes = source_path.read_bytes()

    submission = seal_creator_submission(
        {
            "submission_id": "submission.alpha-focus.1",
            "invitation_id": "invitation.alpha-focus.1",
            "invitation_file_id": "invitation.alpha-focus.1",
            "invitation_sha256": _sha(invitation_evidence),
            "creator_id": "creator.alpha",
            "studio_id": "studio.fluctara",
            "submitted_at": "2026-08-26T03:10:00Z",
            "programme_id": passport.programme_id,
            "programme_version": passport.programme_version,
            "passport_sha256": passport.passport_sha256,
            "build_manifest_sha256": manifest.build_manifest_sha256,
            "files": [
                {
                    "file_id": "agreement.creator-alpha",
                    "kind": "supporting_evidence",
                    "relative_path": "governance/creator-agreement.txt",
                    "media_type": "text/plain",
                    "sha256": _sha(creator_agreement),
                    "byte_length": len(creator_agreement),
                },
                {
                    "file_id": "agreement.studio-fluctara",
                    "kind": "supporting_evidence",
                    "relative_path": "governance/studio-agreement.txt",
                    "media_type": "text/plain",
                    "sha256": _sha(studio_agreement),
                    "byte_length": len(studio_agreement),
                },
                {
                    "file_id": "evidence.commercial-rights",
                    "kind": "rights_evidence",
                    "relative_path": "rights/commercial-rights.txt",
                    "media_type": "text/plain",
                    "sha256": _sha(rights_evidence),
                    "byte_length": len(rights_evidence),
                },
                {
                    "file_id": "evidence.source-licence",
                    "kind": "rights_evidence",
                    "relative_path": "rights/source-licence.txt",
                    "media_type": "text/plain",
                    "sha256": _sha(licence_evidence),
                    "byte_length": len(licence_evidence),
                },
                {
                    "file_id": "invitation.alpha-focus.1",
                    "kind": "supporting_evidence",
                    "relative_path": "governance/invitation.txt",
                    "media_type": "text/plain",
                    "sha256": _sha(invitation_evidence),
                    "byte_length": len(invitation_evidence),
                },
                {
                    "file_id": "source.alpha-focus",
                    "kind": "source_asset",
                    "relative_path": "source/source.bin",
                    "media_type": "application/octet-stream",
                    "sha256": _sha(source_bytes),
                    "byte_length": len(source_bytes),
                    "asset_id": "asset.alpha-focus.source",
                },
            ],
            "source_rights": [
                {
                    "source_id": "source.alpha-focus",
                    "rights_ids": ["rights.alpha-focus"],
                    "evidence_file_ids": [
                        "evidence.commercial-rights",
                        "evidence.source-licence",
                    ],
                    "permitted_uses": ["commercial_programme"],
                    "territories": ["CH", "EU"],
                    "expires_at": "2027-08-26T00:00:00Z",
                }
            ],
            "royalty_shares": [
                {
                    "payee_id": "creator.alpha",
                    "basis_points": 6000,
                    "agreement_sha256": _sha(creator_agreement),
                },
                {
                    "payee_id": "studio.fluctara",
                    "basis_points": 4000,
                    "agreement_sha256": _sha(studio_agreement),
                },
            ],
        }
    )
    common = {
        "submission_sha256": submission.submission_sha256,
        "passport_sha256": submission.passport_sha256,
        "build_manifest_sha256": submission.build_manifest_sha256,
        "decision": "approve",
    }
    rights_review = seal_creator_review(
        {
            **common,
            "review_id": "review.rights.alpha-focus.1",
            "role": "rights",
            "reviewer_id": "reviewer.rights",
            "reviewed_at": "2026-08-26T03:20:00Z",
        }
    )
    programme_review = seal_creator_review(
        {
            **common,
            "review_id": "review.programme.alpha-focus.1",
            "role": "programme",
            "reviewer_id": "reviewer.programme",
            "reviewed_at": "2026-08-26T03:21:00Z",
        }
    )
    return CreatorPipelineFixture(
        intake_root=intake,
        candidate_dir=candidate,
        submission=submission,
        rights_review=rights_review,
        programme_review=programme_review,
    )


def write_creator_record(path: Path, record: CreatorSubmissionV1 | CreatorReviewV1) -> None:
    """Write one canonical input record for a real CLI process test."""

    path.write_text(canonical_creator_pipeline_json(record) + "\n", encoding="utf-8")


__all__ = [
    "CreatorPipelineFixture",
    "create_creator_pipeline_fixture",
    "write_creator_record",
]
