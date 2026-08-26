# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Creator Pipeline Tests
"""Real-boundary tests for curated creator intake and review."""

from __future__ import annotations

import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from jsonschema import ValidationError as JsonSchemaValidationError
from pydantic import ValidationError

from fluctara.programmes.creator_pipeline import (
    MAX_INTAKE_FILE_BYTES,
    CreatorCandidateStatus,
    CreatorPipelineReceiptV1,
    CreatorPipelineViolation,
    CreatorReviewV1,
    CreatorSubmissionV1,
    IntakeFile,
    IntakeFileKind,
    RoyaltyReconciliationV1,
    SourceRights,
    canonical_creator_pipeline_json,
    load_creator_receipt,
    load_creator_review,
    load_creator_submission,
    reconcile_royalties,
    review_creator_submission,
    seal_creator_review,
    seal_creator_submission,
    withdraw_creator_submission,
    write_creator_receipt,
)
from tests.fixtures.creator_pipeline_test_support import (
    CreatorPipelineFixture,
    create_creator_pipeline_fixture,
    write_creator_record,
)

RECORDED = datetime(2026, 8, 26, 3, 22, tzinfo=UTC)
SCHEMA_PATH = (
    Path(__file__).parents[2] / "schemas" / "fluctara.creator-programme-pipeline.v1.schema.json"
)


@pytest.fixture
def creator_fixture(tmp_path: Path) -> CreatorPipelineFixture:
    """Return a complete real-byte creator pipeline fixture."""

    return create_creator_pipeline_fixture(tmp_path)


def _submission_payload(submission: CreatorSubmissionV1) -> dict[str, Any]:
    payload = submission.model_dump(mode="json", by_alias=True)
    payload.pop("submission_sha256")
    return payload


def _review_payload(review: CreatorReviewV1) -> dict[str, Any]:
    payload = review.model_dump(mode="json", by_alias=True)
    payload.pop("review_sha256")
    return payload


def _receipt(fixture: CreatorPipelineFixture) -> CreatorPipelineReceiptV1:
    return review_creator_submission(
        receipt_id="receipt.alpha-focus.1",
        recorded_at=RECORDED,
        submission=fixture.submission,
        intake_root=fixture.intake_root,
        candidate_dir=fixture.candidate_dir,
        rights_review=fixture.rights_review,
        programme_review=fixture.programme_review,
    )


def _reviews_for(
    fixture: CreatorPipelineFixture,
    submission: CreatorSubmissionV1,
) -> tuple[CreatorReviewV1, CreatorReviewV1]:
    rights = seal_creator_review(
        {
            **_review_payload(fixture.rights_review),
            "submission_sha256": submission.submission_sha256,
            "passport_sha256": submission.passport_sha256,
            "build_manifest_sha256": submission.build_manifest_sha256,
        }
    )
    programme = seal_creator_review(
        {
            **_review_payload(fixture.programme_review),
            "submission_sha256": submission.submission_sha256,
            "passport_sha256": submission.passport_sha256,
            "build_manifest_sha256": submission.build_manifest_sha256,
        }
    )
    return rights, programme


def test_accepts_exact_candidate_and_reconciles_without_payment(
    creator_fixture: CreatorPipelineFixture,
) -> None:
    receipt = _receipt(creator_fixture)

    assert receipt.status is CreatorCandidateStatus.ACCEPTED_LOCAL
    assert receipt.state == "candidate_not_published"
    assert receipt.publication_authorized is False
    assert receipt.payment_executed is False
    assert receipt.revision == 1
    assert receipt.previous_receipt_sha256 is None
    assert len(receipt.observed_intake_sha256) == 64
    assert (
        CreatorPipelineReceiptV1.model_validate_json(canonical_creator_pipeline_json(receipt))
        == receipt
    )

    reconciliation = reconcile_royalties(
        receipt=receipt,
        statement_id="statement.alpha-focus.1",
        currency="CHF",
        royalty_pool_minor=101,
    )
    assert [(item.payee_id, item.amount_minor) for item in reconciliation.allocations] == [
        ("creator.alpha", 61),
        ("studio.fluctara", 40),
    ]
    assert reconciliation.payment_executed is False
    assert (
        RoyaltyReconciliationV1.model_validate_json(canonical_creator_pipeline_json(reconciliation))
        == reconciliation
    )


def test_closed_schema_accepts_every_record_and_rejects_extra_fields(
    creator_fixture: CreatorPipelineFixture,
) -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    receipt = _receipt(creator_fixture)
    reconciliation = reconcile_royalties(
        receipt=receipt,
        statement_id="statement.schema.1",
        currency="CHF",
        royalty_pool_minor=17,
    )
    for record in (
        creator_fixture.submission,
        creator_fixture.rights_review,
        receipt,
        reconciliation,
    ):
        validator.validate(record.model_dump(mode="json", by_alias=True))
    invalid = receipt.model_dump(mode="json", by_alias=True)
    invalid["publish"] = True
    with pytest.raises(JsonSchemaValidationError):
        validator.validate(invalid)


def test_rejection_correction_and_withdrawal_form_a_hash_chain(
    creator_fixture: CreatorPipelineFixture,
) -> None:
    rejected_payload = _review_payload(creator_fixture.rights_review)
    rejected_payload.update(
        {
            "review_id": "review.rights.alpha-focus.rejected",
            "decision": "reject",
            "reason": "licence territory needs correction",
        }
    )
    rejected = seal_creator_review(rejected_payload)
    correction = review_creator_submission(
        receipt_id="receipt.alpha-focus.correction",
        recorded_at=RECORDED,
        submission=creator_fixture.submission,
        intake_root=creator_fixture.intake_root,
        candidate_dir=creator_fixture.candidate_dir,
        rights_review=rejected,
        programme_review=creator_fixture.programme_review,
    )
    assert correction.status is CreatorCandidateStatus.CORRECTION_REQUIRED

    accepted = review_creator_submission(
        receipt_id="receipt.alpha-focus.accepted",
        recorded_at=datetime(2026, 8, 26, 3, 23, tzinfo=UTC),
        submission=creator_fixture.submission,
        intake_root=creator_fixture.intake_root,
        candidate_dir=creator_fixture.candidate_dir,
        rights_review=creator_fixture.rights_review,
        programme_review=creator_fixture.programme_review,
        previous_receipt=correction,
    )
    assert accepted.revision == 2
    assert accepted.previous_receipt_sha256 == correction.receipt_sha256

    withdrawn = withdraw_creator_submission(
        receipt_id="receipt.alpha-focus.withdrawn",
        recorded_at=datetime(2026, 8, 26, 3, 24, tzinfo=UTC),
        previous_receipt=accepted,
        candidate_dir=creator_fixture.candidate_dir,
        actor_id="reviewer.withdrawal",
        reason="  rights holder requested withdrawal  ",
    )
    assert withdrawn.status is CreatorCandidateStatus.WITHDRAWN
    assert withdrawn.reason == "rights holder requested withdrawal"
    assert withdrawn.revision == 3
    assert withdrawn.previous_receipt_sha256 == accepted.receipt_sha256
    reconciliation = reconcile_royalties(
        receipt=withdrawn,
        statement_id="statement.post-withdrawal",
        currency="EUR",
        royalty_pool_minor=0,
    )
    assert sum(item.amount_minor for item in reconciliation.allocations) == 0


@pytest.mark.parametrize(
    ("path", "message"),
    [
        ("/absolute", "normalized relative"),
        ("source/../escape", "normalized relative"),
        ("source//file", "normalized relative"),
    ],
)
def test_intake_file_rejects_unsafe_paths(path: str, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        IntakeFile(
            file_id="file.alpha",
            kind=IntakeFileKind.RIGHTS_EVIDENCE,
            relative_path=path,
            media_type="text/plain",
            sha256="a" * 64,
            byte_length=1,
        )


@pytest.mark.parametrize(
    ("kind", "asset_id"),
    [("source_asset", None), ("rights_evidence", "asset.alpha")],
)
def test_intake_file_requires_source_asset_link(kind: IntakeFileKind, asset_id: str | None) -> None:
    with pytest.raises(ValidationError, match="only source_asset"):
        IntakeFile(
            file_id="file.alpha",
            kind=kind,
            relative_path="source/file.bin",
            media_type="application/octet-stream",
            sha256="a" * 64,
            byte_length=1,
            asset_id=asset_id,
        )


def test_source_rights_require_ordering_commercial_use_and_aware_expiry() -> None:
    base = {
        "source_id": "source.alpha",
        "rights_ids": ["rights.alpha"],
        "evidence_file_ids": ["evidence.alpha"],
        "permitted_uses": ["commercial_programme"],
        "territories": ["CH", "EU"],
        "expires_at": "2027-01-01T00:00:00Z",
    }
    for field, value, message in (
        ("rights_ids", ["rights.z", "rights.a"], "unique and ascending"),
        ("permitted_uses", ["youtube_preview"], "commercial_programme"),
        ("expires_at", "2027-01-01T00:00:00", "UTC offset"),
    ):
        payload = {**base, field: value}
        with pytest.raises(ValidationError, match=message):
            SourceRights.model_validate(payload)


def test_submission_rejects_identity_order_size_share_and_digest_defects(
    creator_fixture: CreatorPipelineFixture,
) -> None:
    base = _submission_payload(creator_fixture.submission)
    cases: list[tuple[dict[str, Any], str]] = []
    cases.append(({**base, "files": list(reversed(base["files"]))}, "unique and ascending"))
    duplicate_paths = [dict(item) for item in base["files"]]
    duplicate_paths[1]["relative_path"] = duplicate_paths[0]["relative_path"]
    cases.append(({**base, "files": duplicate_paths}, "relative paths must be unique"))
    oversized = [dict(item) for item in base["files"]]
    for item in oversized:
        item["byte_length"] = MAX_INTAKE_FILE_BYTES
    cases.append(({**base, "files": oversized}, "aggregate limit"))
    shares = [dict(item) for item in base["royalty_shares"]]
    shares[0]["basis_points"] = 5999
    cases.append(({**base, "royalty_shares": shares}, "exactly 10000"))
    cases.append(({**base, "submitted_at": "2026-08-26T03:10:00"}, "UTC offset"))
    for payload, message in cases:
        with pytest.raises(ValidationError, match=message):
            seal_creator_submission(payload)
    tampered = creator_fixture.submission.model_dump(mode="json", by_alias=True)
    tampered["invitation_id"] = "invitation.tampered"
    with pytest.raises(ValidationError, match="does not authenticate"):
        CreatorSubmissionV1.model_validate(tampered)


def test_review_rejects_time_reason_and_digest_defects(
    creator_fixture: CreatorPipelineFixture,
) -> None:
    base = _review_payload(creator_fixture.rights_review)
    for changes, message in (
        ({"reviewed_at": "2026-08-26T03:20:00"}, "UTC offset"),
        ({"decision": "reject", "reason": None}, "rejected reviews require"),
        ({"decision": "approve", "reason": "not allowed"}, "rejected reviews require"),
    ):
        with pytest.raises(ValidationError, match=message):
            seal_creator_review({**base, **changes})
    tampered = creator_fixture.rights_review.model_dump(mode="json", by_alias=True)
    tampered["reviewer_id"] = "reviewer.tampered"
    with pytest.raises(ValidationError, match="does not authenticate"):
        CreatorReviewV1.model_validate(tampered)


def test_real_intake_rejects_tampering_unexpected_files_and_symlinks(
    creator_fixture: CreatorPipelineFixture,
) -> None:
    source = creator_fixture.intake_root / "source" / "source.bin"
    source.write_bytes(b"x" * source.stat().st_size)
    with pytest.raises(CreatorPipelineViolation, match="bytes do not match"):
        _receipt(creator_fixture)

    second = create_creator_pipeline_fixture(creator_fixture.intake_root.parent / "second")
    (second.intake_root / "unexpected.txt").write_text("unexpected")
    with pytest.raises(CreatorPipelineViolation, match="missing or unexpected"):
        _receipt(second)

    third = create_creator_pipeline_fixture(creator_fixture.intake_root.parent / "third")
    target = third.intake_root / "rights" / "commercial-rights.txt"
    target.unlink()
    target.symlink_to(third.intake_root / "rights" / "source-licence.txt")
    with pytest.raises(CreatorPipelineViolation, match="cannot contain symlinks"):
        _receipt(third)

    fourth = create_creator_pipeline_fixture(creator_fixture.intake_root.parent / "oversized")
    oversized = fourth.intake_root / "source" / "source.bin"
    with oversized.open("r+b") as handle:
        handle.truncate(MAX_INTAKE_FILE_BYTES + 1)
    with pytest.raises(CreatorPipelineViolation, match="bytes do not match"):
        _receipt(fourth)


def test_real_intake_rejects_missing_non_directory_and_symlink_roots(
    creator_fixture: CreatorPipelineFixture,
    tmp_path: Path,
) -> None:
    missing = tmp_path / "missing"
    with pytest.raises(CreatorPipelineViolation, match="root is missing"):
        review_creator_submission(
            receipt_id="receipt.missing",
            recorded_at=RECORDED,
            submission=creator_fixture.submission,
            intake_root=missing,
            candidate_dir=creator_fixture.candidate_dir,
            rights_review=creator_fixture.rights_review,
            programme_review=creator_fixture.programme_review,
        )
    plain = tmp_path / "plain"
    plain.write_text("not a directory")
    with pytest.raises(CreatorPipelineViolation, match="must be a directory"):
        review_creator_submission(
            receipt_id="receipt.file-root",
            recorded_at=RECORDED,
            submission=creator_fixture.submission,
            intake_root=plain,
            candidate_dir=creator_fixture.candidate_dir,
            rights_review=creator_fixture.rights_review,
            programme_review=creator_fixture.programme_review,
        )
    linked = tmp_path / "linked"
    linked.symlink_to(creator_fixture.intake_root, target_is_directory=True)
    with pytest.raises(CreatorPipelineViolation, match="root cannot be a symlink"):
        review_creator_submission(
            receipt_id="receipt.link-root",
            recorded_at=RECORDED,
            submission=creator_fixture.submission,
            intake_root=linked,
            candidate_dir=creator_fixture.candidate_dir,
            rights_review=creator_fixture.rights_review,
            programme_review=creator_fixture.programme_review,
        )


def test_real_intake_rejects_missing_directory_unreadable_and_nested_symlink_files(
    tmp_path: Path,
) -> None:
    missing = create_creator_pipeline_fixture(tmp_path / "missing-file")
    missing_source = missing.intake_root / "source" / "source.bin"
    missing_source.unlink()
    with pytest.raises(CreatorPipelineViolation, match="missing or escapes"):
        _receipt(missing)

    directory = create_creator_pipeline_fixture(tmp_path / "directory-file")
    directory_source = directory.intake_root / "source" / "source.bin"
    directory_source.unlink()
    directory_source.mkdir()
    with pytest.raises(CreatorPipelineViolation, match="regular file"):
        _receipt(directory)

    unreadable = create_creator_pipeline_fixture(tmp_path / "unreadable-file")
    unreadable_source = unreadable.intake_root / "source" / "source.bin"
    unreadable_source.chmod(0)
    if not os.access(unreadable_source, os.R_OK):
        with pytest.raises(CreatorPipelineViolation, match="unreadable"):
            _receipt(unreadable)

    nested = create_creator_pipeline_fixture(tmp_path / "nested-link")
    (nested.intake_root / "extra-link").symlink_to(nested.intake_root / "source" / "source.bin")
    with pytest.raises(CreatorPipelineViolation, match="cannot contain symlinks"):
        _receipt(nested)


def test_source_and_rights_inventory_mappings_fail_closed(tmp_path: Path) -> None:
    duplicate = create_creator_pipeline_fixture(tmp_path / "duplicate-source")
    duplicate_payload = _submission_payload(duplicate.submission)
    duplicate_files = [dict(item) for item in duplicate_payload["files"]]
    duplicate_file = dict(duplicate_files[-1])
    duplicate_file["file_id"] = "source.alpha-focus.copy"
    duplicate_file["relative_path"] = "source/source-copy.bin"
    duplicate_files.append(duplicate_file)
    shutil.copyfile(
        duplicate.intake_root / "source" / "source.bin",
        duplicate.intake_root / "source" / "source-copy.bin",
    )
    duplicate_submission = seal_creator_submission({**duplicate_payload, "files": duplicate_files})
    rights_review, programme_review = _reviews_for(duplicate, duplicate_submission)
    with pytest.raises(CreatorPipelineViolation, match="source asset may appear only once"):
        review_creator_submission(
            receipt_id="receipt.duplicate-source",
            recorded_at=RECORDED,
            submission=duplicate_submission,
            intake_root=duplicate.intake_root,
            candidate_dir=duplicate.candidate_dir,
            rights_review=rights_review,
            programme_review=programme_review,
        )

    missing_rights = create_creator_pipeline_fixture(tmp_path / "missing-rights")
    missing_rights_payload = _submission_payload(missing_rights.submission)
    source_rights = [dict(item) for item in missing_rights_payload["source_rights"]]
    source_rights[0]["source_id"] = "source.unrelated"
    missing_rights_submission = seal_creator_submission(
        {**missing_rights_payload, "source_rights": source_rights}
    )
    rights_review, programme_review = _reviews_for(missing_rights, missing_rights_submission)
    with pytest.raises(CreatorPipelineViolation, match="cover every passport source"):
        review_creator_submission(
            receipt_id="receipt.missing-rights",
            recorded_at=RECORDED,
            submission=missing_rights_submission,
            intake_root=missing_rights.intake_root,
            candidate_dir=missing_rights.candidate_dir,
            rights_review=rights_review,
            programme_review=programme_review,
        )

    misclassified = create_creator_pipeline_fixture(tmp_path / "misclassified-rights")
    misclassified_payload = _submission_payload(misclassified.submission)
    files = [dict(item) for item in misclassified_payload["files"]]
    commercial_rights = next(
        item for item in files if item["file_id"] == "evidence.commercial-rights"
    )
    commercial_rights["kind"] = "supporting_evidence"
    misclassified_submission = seal_creator_submission({**misclassified_payload, "files": files})
    rights_review, programme_review = _reviews_for(misclassified, misclassified_submission)
    with pytest.raises(CreatorPipelineViolation, match="missing or misclassified"):
        review_creator_submission(
            receipt_id="receipt.misclassified-rights",
            recorded_at=RECORDED,
            submission=misclassified_submission,
            intake_root=misclassified.intake_root,
            candidate_dir=misclassified.candidate_dir,
            rights_review=rights_review,
            programme_review=programme_review,
        )

    omitted = create_creator_pipeline_fixture(tmp_path / "omitted-rights")
    omitted_payload = _submission_payload(omitted.submission)
    source_rights = [dict(item) for item in omitted_payload["source_rights"]]
    source_rights[0]["evidence_file_ids"] = ["evidence.commercial-rights"]
    omitted_submission = seal_creator_submission(
        {**omitted_payload, "source_rights": source_rights}
    )
    rights_review, programme_review = _reviews_for(omitted, omitted_submission)
    with pytest.raises(CreatorPipelineViolation, match="omits exact"):
        review_creator_submission(
            receipt_id="receipt.omitted-rights",
            recorded_at=RECORDED,
            submission=omitted_submission,
            intake_root=omitted.intake_root,
            candidate_dir=omitted.candidate_dir,
            rights_review=rights_review,
            programme_review=programme_review,
        )

    missing_invitation = create_creator_pipeline_fixture(tmp_path / "missing-invitation")
    missing_invitation_payload = _submission_payload(missing_invitation.submission)
    missing_invitation_submission = seal_creator_submission(
        {
            **missing_invitation_payload,
            "invitation_file_id": "evidence.commercial-rights",
        }
    )
    rights_review, programme_review = _reviews_for(
        missing_invitation, missing_invitation_submission
    )
    with pytest.raises(CreatorPipelineViolation, match="invitation evidence"):
        review_creator_submission(
            receipt_id="receipt.missing-invitation",
            recorded_at=RECORDED,
            submission=missing_invitation_submission,
            intake_root=missing_invitation.intake_root,
            candidate_dir=missing_invitation.candidate_dir,
            rights_review=rights_review,
            programme_review=programme_review,
        )

    missing_agreement = create_creator_pipeline_fixture(tmp_path / "missing-agreement")
    missing_agreement_payload = _submission_payload(missing_agreement.submission)
    royalty_shares = [dict(item) for item in missing_agreement_payload["royalty_shares"]]
    royalty_shares[0]["agreement_sha256"] = "f" * 64
    missing_agreement_submission = seal_creator_submission(
        {**missing_agreement_payload, "royalty_shares": royalty_shares}
    )
    rights_review, programme_review = _reviews_for(missing_agreement, missing_agreement_submission)
    with pytest.raises(CreatorPipelineViolation, match="agreement evidence"):
        review_creator_submission(
            receipt_id="receipt.missing-agreement",
            recorded_at=RECORDED,
            submission=missing_agreement_submission,
            intake_root=missing_agreement.intake_root,
            candidate_dir=missing_agreement.candidate_dir,
            rights_review=rights_review,
            programme_review=programme_review,
        )

    wrong_territory = create_creator_pipeline_fixture(tmp_path / "wrong-territory")
    wrong_territory_payload = _submission_payload(wrong_territory.submission)
    source_rights = [dict(item) for item in wrong_territory_payload["source_rights"]]
    source_rights[0]["territories"] = ["CH"]
    wrong_territory_submission = seal_creator_submission(
        {**wrong_territory_payload, "source_rights": source_rights}
    )
    rights_review, programme_review = _reviews_for(wrong_territory, wrong_territory_submission)
    with pytest.raises(CreatorPipelineViolation, match="territories differ"):
        review_creator_submission(
            receipt_id="receipt.wrong-territory",
            recorded_at=RECORDED,
            submission=wrong_territory_submission,
            intake_root=wrong_territory.intake_root,
            candidate_dir=wrong_territory.candidate_dir,
            rights_review=rights_review,
            programme_review=programme_review,
        )


def test_expired_passport_rights_fail_closed(tmp_path: Path) -> None:
    fixture = create_creator_pipeline_fixture(
        tmp_path,
        passport_rights_expires_at="2026-08-26T03:20:00Z",
    )
    with pytest.raises(CreatorPipelineViolation, match="not concluded and current"):
        _receipt(fixture)


def test_candidate_rights_and_review_authority_fail_closed(
    creator_fixture: CreatorPipelineFixture,
) -> None:
    base = _submission_payload(creator_fixture.submission)
    wrong_candidate = seal_creator_submission({**base, "programme_version": "9.9.9"})
    with pytest.raises(CreatorPipelineViolation, match="exact candidate"):
        review_creator_submission(
            receipt_id="receipt.wrong-candidate",
            recorded_at=RECORDED,
            submission=wrong_candidate,
            intake_root=creator_fixture.intake_root,
            candidate_dir=creator_fixture.candidate_dir,
            rights_review=seal_creator_review(
                {
                    **_review_payload(creator_fixture.rights_review),
                    "submission_sha256": wrong_candidate.submission_sha256,
                }
            ),
            programme_review=seal_creator_review(
                {
                    **_review_payload(creator_fixture.programme_review),
                    "submission_sha256": wrong_candidate.submission_sha256,
                }
            ),
        )

    expired_rights = [dict(item) for item in base["source_rights"]]
    expired_rights[0]["expires_at"] = "2026-08-26T03:20:00Z"
    expired = seal_creator_submission({**base, "source_rights": expired_rights})
    with pytest.raises(CreatorPipelineViolation, match="invalid or expired"):
        review_creator_submission(
            receipt_id="receipt.expired",
            recorded_at=RECORDED,
            submission=expired,
            intake_root=creator_fixture.intake_root,
            candidate_dir=creator_fixture.candidate_dir,
            rights_review=seal_creator_review(
                {
                    **_review_payload(creator_fixture.rights_review),
                    "submission_sha256": expired.submission_sha256,
                }
            ),
            programme_review=seal_creator_review(
                {
                    **_review_payload(creator_fixture.programme_review),
                    "submission_sha256": expired.submission_sha256,
                }
            ),
        )

    same_reviewer = seal_creator_review(
        {
            **_review_payload(creator_fixture.programme_review),
            "reviewer_id": creator_fixture.rights_review.reviewer_id,
        }
    )
    with pytest.raises(CreatorPipelineViolation, match="must be distinct"):
        review_creator_submission(
            receipt_id="receipt.same-reviewer",
            recorded_at=RECORDED,
            submission=creator_fixture.submission,
            intake_root=creator_fixture.intake_root,
            candidate_dir=creator_fixture.candidate_dir,
            rights_review=creator_fixture.rights_review,
            programme_review=same_reviewer,
        )


def test_review_binding_role_and_recording_time_fail_closed(
    creator_fixture: CreatorPipelineFixture,
) -> None:
    wrong_role = seal_creator_review(
        {
            **_review_payload(creator_fixture.rights_review),
            "role": "programme",
        }
    )
    with pytest.raises(CreatorPipelineViolation, match="rights and programme lanes"):
        review_creator_submission(
            receipt_id="receipt.role",
            recorded_at=RECORDED,
            submission=creator_fixture.submission,
            intake_root=creator_fixture.intake_root,
            candidate_dir=creator_fixture.candidate_dir,
            rights_review=wrong_role,
            programme_review=creator_fixture.programme_review,
        )
    wrong_binding = seal_creator_review(
        {
            **_review_payload(creator_fixture.rights_review),
            "passport_sha256": "f" * 64,
        }
    )
    with pytest.raises(CreatorPipelineViolation, match="exact submission"):
        review_creator_submission(
            receipt_id="receipt.binding",
            recorded_at=RECORDED,
            submission=creator_fixture.submission,
            intake_root=creator_fixture.intake_root,
            candidate_dir=creator_fixture.candidate_dir,
            rights_review=wrong_binding,
            programme_review=creator_fixture.programme_review,
        )
    with pytest.raises(CreatorPipelineViolation, match="cannot precede"):
        review_creator_submission(
            receipt_id="receipt.early",
            recorded_at=datetime(2026, 8, 26, 3, 20, tzinfo=UTC),
            submission=creator_fixture.submission,
            intake_root=creator_fixture.intake_root,
            candidate_dir=creator_fixture.candidate_dir,
            rights_review=creator_fixture.rights_review,
            programme_review=creator_fixture.programme_review,
        )


def test_invalid_correction_and_withdrawal_transitions_fail_closed(
    creator_fixture: CreatorPipelineFixture,
) -> None:
    accepted = _receipt(creator_fixture)
    with pytest.raises(CreatorPipelineViolation, match="correction-required"):
        review_creator_submission(
            receipt_id="receipt.re-review",
            recorded_at=datetime(2026, 8, 26, 3, 24, tzinfo=UTC),
            submission=creator_fixture.submission,
            intake_root=creator_fixture.intake_root,
            candidate_dir=creator_fixture.candidate_dir,
            rights_review=creator_fixture.rights_review,
            programme_review=creator_fixture.programme_review,
            previous_receipt=accepted,
        )
    with pytest.raises(CreatorPipelineViolation, match="independent reviewer"):
        withdraw_creator_submission(
            receipt_id="receipt.creator-withdrawal",
            recorded_at=datetime(2026, 8, 26, 3, 24, tzinfo=UTC),
            previous_receipt=accepted,
            candidate_dir=creator_fixture.candidate_dir,
            actor_id=creator_fixture.submission.creator_id,
            reason="creator cannot self-authorize this transition",
        )
    with pytest.raises(CreatorPipelineViolation, match="must follow"):
        withdraw_creator_submission(
            receipt_id="receipt.early-withdrawal",
            recorded_at=accepted.recorded_at,
            previous_receipt=accepted,
            candidate_dir=creator_fixture.candidate_dir,
            actor_id="reviewer.withdrawal",
            reason="too early",
        )
    for reason in (" ", "x" * 513):
        with pytest.raises(CreatorPipelineViolation, match="1 to 512"):
            withdraw_creator_submission(
                receipt_id="receipt.bad-reason",
                recorded_at=datetime(2026, 8, 26, 3, 24, tzinfo=UTC),
                previous_receipt=accepted,
                candidate_dir=creator_fixture.candidate_dir,
                actor_id="reviewer.withdrawal",
                reason=reason,
            )
    withdrawn = withdraw_creator_submission(
        receipt_id="receipt.withdrawn",
        recorded_at=datetime(2026, 8, 26, 3, 24, tzinfo=UTC),
        previous_receipt=accepted,
        candidate_dir=creator_fixture.candidate_dir,
        actor_id="reviewer.withdrawal",
        reason="withdrawn once",
    )
    with pytest.raises(CreatorPipelineViolation, match="cannot be withdrawn again"):
        withdraw_creator_submission(
            receipt_id="receipt.withdrawn-again",
            recorded_at=datetime(2026, 8, 26, 3, 25, tzinfo=UTC),
            previous_receipt=withdrawn,
            candidate_dir=creator_fixture.candidate_dir,
            actor_id="reviewer.withdrawal",
            reason="duplicate",
        )


def test_reconciliation_rejects_unreviewed_and_unbounded_inputs(
    creator_fixture: CreatorPipelineFixture,
) -> None:
    rejected_payload = _review_payload(creator_fixture.programme_review)
    rejected_payload.update({"decision": "reject", "reason": "quality correction"})
    correction = review_creator_submission(
        receipt_id="receipt.correction",
        recorded_at=RECORDED,
        submission=creator_fixture.submission,
        intake_root=creator_fixture.intake_root,
        candidate_dir=creator_fixture.candidate_dir,
        rights_review=creator_fixture.rights_review,
        programme_review=seal_creator_review(rejected_payload),
    )
    with pytest.raises(CreatorPipelineViolation, match="cannot enter reconciliation"):
        reconcile_royalties(
            receipt=correction,
            statement_id="statement.invalid",
            currency="CHF",
            royalty_pool_minor=100,
        )
    accepted = _receipt(creator_fixture)
    for amount in (-1, 10**15 + 1):
        with pytest.raises(CreatorPipelineViolation, match="bounded range"):
            reconcile_royalties(
                receipt=accepted,
                statement_id="statement.invalid",
                currency="CHF",
                royalty_pool_minor=amount,
            )


def test_atomic_receipt_io_and_closed_loaders(
    creator_fixture: CreatorPipelineFixture,
    tmp_path: Path,
) -> None:
    receipt = _receipt(creator_fixture)
    output = tmp_path / "receipts" / "receipt.json"
    write_creator_receipt(output, receipt)
    assert load_creator_receipt(output) == receipt
    assert not list(output.parent.glob(f".{output.name}.*"))
    with pytest.raises(CreatorPipelineViolation, match="already exists"):
        write_creator_receipt(output, receipt)
    real_parent = tmp_path / "real-parent"
    real_parent.mkdir()
    linked_parent = tmp_path / "linked-parent"
    linked_parent.symlink_to(real_parent, target_is_directory=True)
    with pytest.raises(CreatorPipelineViolation, match="traverse a symlink"):
        write_creator_receipt(linked_parent / "receipt.json", receipt)

    submission_path = tmp_path / "submission.json"
    review_path = tmp_path / "review.json"
    write_creator_record(submission_path, creator_fixture.submission)
    write_creator_record(review_path, creator_fixture.rights_review)
    assert load_creator_submission(submission_path) == creator_fixture.submission
    assert load_creator_review(review_path) == creator_fixture.rights_review

    for loader, path, message in (
        (load_creator_submission, tmp_path / "missing-submission", "submission"),
        (load_creator_review, tmp_path / "missing-review", "review"),
        (load_creator_receipt, tmp_path / "missing-receipt", "receipt"),
    ):
        with pytest.raises(CreatorPipelineViolation, match=message):
            loader(path)


def test_atomic_receipt_failure_removes_temporary_file(
    creator_fixture: CreatorPipelineFixture,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    receipt = _receipt(creator_fixture)
    output = tmp_path / "failed-receipt.json"

    def fail_rename(_source: Path, _target: Path) -> Path:
        raise OSError("injected atomic rename failure")

    monkeypatch.setattr(Path, "rename", fail_rename)
    with pytest.raises(OSError, match="atomic rename failure"):
        write_creator_receipt(output, receipt)
    assert not output.exists()
    assert not list(tmp_path.glob(f".{output.name}.*"))

    with pytest.raises(OSError):
        write_creator_receipt(tmp_path / ("x" * 300), receipt)


def test_receipt_and_reconciliation_models_reject_tampering(
    creator_fixture: CreatorPipelineFixture,
) -> None:
    receipt = _receipt(creator_fixture)
    base = receipt.model_dump(mode="json", by_alias=True)
    for changes, message in (
        ({"revision": 2, "previous_receipt_sha256": None}, "revision one"),
        ({"status": "withdrawn", "reason": None}, "withdrawn receipts require"),
        ({"recorded_at": "2026-08-26T03:22:00"}, "UTC offset"),
        ({"receipt_id": "receipt.tampered"}, "does not authenticate"),
    ):
        with pytest.raises(ValidationError, match=message):
            CreatorPipelineReceiptV1.model_validate({**base, **changes})
    with pytest.raises(ValidationError, match="rights_review must have the rights role"):
        CreatorPipelineReceiptV1.model_validate(
            {
                **base,
                "rights_review": creator_fixture.programme_review.model_dump(
                    mode="json", by_alias=True
                ),
            }
        )
    with pytest.raises(ValidationError, match="programme_review must have the programme role"):
        CreatorPipelineReceiptV1.model_validate(
            {
                **base,
                "programme_review": creator_fixture.rights_review.model_dump(
                    mode="json", by_alias=True
                ),
            }
        )

    reconciliation = reconcile_royalties(
        receipt=receipt,
        statement_id="statement.alpha",
        currency="CHF",
        royalty_pool_minor=10,
    )
    payload = reconciliation.model_dump(mode="json", by_alias=True)
    allocations = list(reversed(payload["allocations"]))
    with pytest.raises(ValidationError, match="unique and ascending"):
        RoyaltyReconciliationV1.model_validate({**payload, "allocations": allocations})
    allocations = [dict(item) for item in payload["allocations"]]
    allocations[0]["amount_minor"] += 1
    with pytest.raises(ValidationError, match="conserve"):
        RoyaltyReconciliationV1.model_validate({**payload, "allocations": allocations})
    with pytest.raises(ValidationError, match="does not authenticate"):
        RoyaltyReconciliationV1.model_validate({**payload, "statement_id": "statement.tampered"})


def test_candidate_tamper_and_non_file_candidate_fail_closed(
    creator_fixture: CreatorPipelineFixture,
    tmp_path: Path,
) -> None:
    manifest = creator_fixture.candidate_dir / "programme-build-manifest.json"
    manifest.write_text("{}")
    with pytest.raises(CreatorPipelineViolation, match="existing verification"):
        _receipt(creator_fixture)

    plain = tmp_path / "plain-candidate"
    plain.write_text("not a candidate")
    second = create_creator_pipeline_fixture(tmp_path / "second-candidate")
    with pytest.raises(CreatorPipelineViolation, match="existing verification"):
        review_creator_submission(
            receipt_id="receipt.plain-candidate",
            recorded_at=RECORDED,
            submission=second.submission,
            intake_root=second.intake_root,
            candidate_dir=plain,
            rights_review=second.rights_review,
            programme_review=second.programme_review,
        )


def test_permission_mode_does_not_change_manifest_identity(
    creator_fixture: CreatorPipelineFixture,
) -> None:
    source = creator_fixture.intake_root / "source" / "source.bin"
    source.chmod(0o400)
    receipt = _receipt(creator_fixture)
    assert receipt.status is CreatorCandidateStatus.ACCEPTED_LOCAL
    assert os.access(source, os.R_OK)
