# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Curated Creator Programme Pipeline
"""Offline, invitation-bound intake and independent programme review.

This module verifies local evidence and an existing programme candidate. It
cannot invite creators, accept contracts, pay royalties, publish, or mutate a
provider.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal, Self, cast

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

from fluctara.contracts.programme_passport import Digest, Identifier, RightsStatus
from fluctara.programmes.build import ProgrammeBuildViolation, load_programme_candidate

CREATOR_PIPELINE_SCHEMA: Literal["fluctara.creator-programme-pipeline.v1"] = (
    "fluctara.creator-programme-pipeline.v1"
)
PIPELINE_STATE: Literal["candidate_not_published"] = "candidate_not_published"
PIPELINE_AUTHORITY: Literal[
    "local evidence only; no onboarding, contract, payment, publication, upload, or provider"
] = "local evidence only; no onboarding, contract, payment, publication, upload, or provider"
RECONCILIATION_AUTHORITY: Literal[
    "accounting preview only; no contract, invoice, transfer, tax, or payment execution"
] = "accounting preview only; no contract, invoice, transfer, tax, or payment execution"
MAX_INTAKE_FILES = 256
MAX_INTAKE_FILE_BYTES = 1_073_741_824
MAX_INTAKE_TOTAL_BYTES = 2_147_483_648


class CreatorPipelineViolation(ValueError):
    """Creator intake, review, history, or reconciliation failed closed."""


class FrozenModel(BaseModel):
    """Closed immutable base for creator-pipeline wire records."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


def _aware(value: datetime, field: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must include a UTC offset")
    return value.astimezone(UTC)


def _canonical_bytes(value: object) -> bytes:
    payload = (
        value.model_dump(mode="json", by_alias=True, exclude_none=False)
        if isinstance(value, BaseModel)
        else value
    )
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=_json_default,
    ).encode()


def _json_default(value: object) -> object:
    if isinstance(value, datetime):
        return _aware(value, "timestamp").isoformat().replace("+00:00", "Z")
    model = cast(BaseModel, value)
    return model.model_dump(mode="json", by_alias=True, exclude_none=False)


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _without_hash(value: BaseModel, field: str) -> dict[str, Any]:
    payload = value.model_dump(mode="json", by_alias=True, exclude_none=False)
    payload.pop(field)
    return payload


def _ordered(values: tuple[str, ...], field: str) -> tuple[str, ...]:
    if tuple(sorted(set(values))) != values:
        raise ValueError(f"{field} must be unique and ascending")
    return values


class IntakeFileKind(StrEnum):
    """Closed role vocabulary for local intake files."""

    SOURCE_ASSET = "source_asset"
    RIGHTS_EVIDENCE = "rights_evidence"
    SUPPORTING_EVIDENCE = "supporting_evidence"


class IntakeFile(FrozenModel):
    """Expected regular file and its exact observed identity."""

    file_id: Identifier
    kind: IntakeFileKind
    relative_path: Annotated[str, Field(min_length=1, max_length=240)]
    media_type: Annotated[str, Field(min_length=3, max_length=128)]
    sha256: Digest
    byte_length: Annotated[int, Field(ge=1, le=MAX_INTAKE_FILE_BYTES)]
    asset_id: Identifier | None = None

    @field_validator("relative_path")
    @classmethod
    def safe_relative_path(cls, value: str) -> str:
        """Reject absolute, traversing, or non-normalized paths."""

        path = PurePosixPath(value)
        if (
            path.is_absolute()
            or path.as_posix() != value
            or any(part in {"", ".", ".."} for part in path.parts)
        ):
            raise ValueError("relative_path must be a normalized relative POSIX path")
        return value

    @model_validator(mode="after")
    def source_asset_link(self) -> Self:
        """Require an asset link only for source bytes."""

        if (self.kind is IntakeFileKind.SOURCE_ASSET) != (self.asset_id is not None):
            raise ValueError("only source_asset files require asset_id")
        return self


class SourceRights(FrozenModel):
    """Concluded rights mapping for one exact passport source."""

    source_id: Identifier
    rights_ids: tuple[Identifier, ...] = Field(min_length=1, max_length=128)
    evidence_file_ids: tuple[Identifier, ...] = Field(min_length=1, max_length=128)
    permitted_uses: tuple[Identifier, ...] = Field(min_length=1, max_length=32)
    territories: tuple[Identifier, ...] = Field(min_length=1, max_length=128)
    expires_at: datetime

    @field_validator("rights_ids", "evidence_file_ids", "permitted_uses", "territories")
    @classmethod
    def ordered_values(cls, values: tuple[str, ...], info: object) -> tuple[str, ...]:
        """Require deterministic set ordering."""

        return _ordered(values, getattr(info, "field_name", "values"))

    @field_validator("expires_at")
    @classmethod
    def aware_expiry(cls, value: datetime) -> datetime:
        """Normalize rights expiry to UTC."""

        return _aware(value, "expires_at")

    @model_validator(mode="after")
    def commercial_use(self) -> Self:
        """Require the bounded use needed for a commercial programme candidate."""

        if "commercial_programme" not in self.permitted_uses:
            raise ValueError("source rights must permit commercial_programme")
        return self


class RoyaltyShare(FrozenModel):
    """Contract-derived accounting share; it is not a payment instruction."""

    payee_id: Identifier
    basis_points: Annotated[int, Field(ge=1, le=10_000)]
    agreement_sha256: Digest


class CreatorSubmissionV1(FrozenModel):
    """Invitation-bound creator intake manifest."""

    schema_id: Literal["fluctara.creator-programme-pipeline.v1"] = Field(
        default=CREATOR_PIPELINE_SCHEMA,
        alias="schema",
    )
    record_type: Literal["creator_submission"] = "creator_submission"
    submission_id: Identifier
    invitation_id: Identifier
    invitation_file_id: Identifier
    invitation_sha256: Digest
    creator_id: Identifier
    studio_id: Identifier
    submitted_at: datetime
    programme_id: Identifier
    programme_version: Annotated[str, Field(min_length=1, max_length=128)]
    passport_sha256: Digest
    build_manifest_sha256: Digest
    files: tuple[IntakeFile, ...] = Field(min_length=1, max_length=MAX_INTAKE_FILES)
    source_rights: tuple[SourceRights, ...] = Field(min_length=1, max_length=512)
    royalty_shares: tuple[RoyaltyShare, ...] = Field(min_length=1, max_length=256)
    submission_sha256: Digest

    @field_validator("submitted_at")
    @classmethod
    def aware_submission(cls, value: datetime) -> datetime:
        """Normalize the submission time to UTC."""

        return _aware(value, "submitted_at")

    @model_validator(mode="after")
    def verify_submission(self, info: ValidationInfo) -> Self:
        """Verify ordering, identity separation, shares, and self-hash."""

        ordered_keys = (
            (tuple(item.file_id for item in self.files), "files"),
            (tuple(item.source_id for item in self.source_rights), "source_rights"),
            (tuple(item.payee_id for item in self.royalty_shares), "royalty_shares"),
        )
        for keys, label in ordered_keys:
            if tuple(sorted(set(keys))) != keys:
                raise ValueError(f"{label} must be unique and ascending")
        paths = tuple(item.relative_path for item in self.files)
        if len(paths) != len(set(paths)):
            raise ValueError("intake relative paths must be unique")
        if sum(item.byte_length for item in self.files) > MAX_INTAKE_TOTAL_BYTES:
            raise ValueError("intake exceeds the two GiB aggregate limit")
        if sum(item.basis_points for item in self.royalty_shares) != 10_000:
            raise ValueError("royalty shares must total exactly 10000 basis points")
        sealing = isinstance(info.context, dict) and info.context.get("sealing") is True
        if not sealing and self.submission_sha256 != _digest(
            _without_hash(self, "submission_sha256")
        ):
            raise ValueError("submission_sha256 does not authenticate the submission")
        return self


class ReviewRole(StrEnum):
    """Independent review lanes required before local acceptance."""

    RIGHTS = "rights"
    PROGRAMME = "programme"


class ReviewDecision(StrEnum):
    """Closed review decision vocabulary."""

    APPROVE = "approve"
    REJECT = "reject"


class CreatorReviewV1(FrozenModel):
    """Self-hashed review of one exact submission and programme candidate."""

    schema_id: Literal["fluctara.creator-programme-pipeline.v1"] = Field(
        default=CREATOR_PIPELINE_SCHEMA,
        alias="schema",
    )
    record_type: Literal["creator_review"] = "creator_review"
    review_id: Identifier
    role: ReviewRole
    reviewer_id: Identifier
    reviewed_at: datetime
    submission_sha256: Digest
    passport_sha256: Digest
    build_manifest_sha256: Digest
    decision: ReviewDecision
    reason: Annotated[str, Field(min_length=1, max_length=512)] | None = None
    review_sha256: Digest

    @field_validator("reviewed_at")
    @classmethod
    def aware_review(cls, value: datetime) -> datetime:
        """Normalize the review time to UTC."""

        return _aware(value, "reviewed_at")

    @model_validator(mode="after")
    def verify_review(self, info: ValidationInfo) -> Self:
        """Require rejection reasons and authenticate the record."""

        if (self.decision is ReviewDecision.REJECT) != (self.reason is not None):
            raise ValueError("only rejected reviews require a reason")
        sealing = isinstance(info.context, dict) and info.context.get("sealing") is True
        if not sealing and self.review_sha256 != _digest(_without_hash(self, "review_sha256")):
            raise ValueError("review_sha256 does not authenticate the review")
        return self


class CreatorCandidateStatus(StrEnum):
    """Local lifecycle states; none authorizes publication."""

    ACCEPTED_LOCAL = "accepted_local"
    CORRECTION_REQUIRED = "correction_required"
    WITHDRAWN = "withdrawn"


class CreatorPipelineReceiptV1(FrozenModel):
    """Immutable review/correction/withdrawal audit record."""

    schema_id: Literal["fluctara.creator-programme-pipeline.v1"] = Field(
        default=CREATOR_PIPELINE_SCHEMA,
        alias="schema",
    )
    record_type: Literal["creator_pipeline_receipt"] = "creator_pipeline_receipt"
    receipt_id: Identifier
    revision: Annotated[int, Field(ge=1)]
    recorded_at: datetime
    state: Literal["candidate_not_published"] = PIPELINE_STATE
    authority: Literal[
        "local evidence only; no onboarding, contract, payment, publication, upload, or provider"
    ] = PIPELINE_AUTHORITY
    publication_authorized: Literal[False] = False
    payment_executed: Literal[False] = False
    status: CreatorCandidateStatus
    reason: Annotated[str, Field(min_length=1, max_length=512)] | None = None
    observed_intake_sha256: Digest
    submission: CreatorSubmissionV1
    rights_review: CreatorReviewV1
    programme_review: CreatorReviewV1
    previous_receipt_sha256: Digest | None = None
    receipt_sha256: Digest

    @field_validator("recorded_at")
    @classmethod
    def aware_recorded(cls, value: datetime) -> datetime:
        """Normalize the receipt time to UTC."""

        return _aware(value, "recorded_at")

    @model_validator(mode="after")
    def verify_receipt(self) -> Self:
        """Verify lifecycle shape, review roles, and receipt self-hash."""

        if self.rights_review.role is not ReviewRole.RIGHTS:
            raise ValueError("rights_review must have the rights role")
        if self.programme_review.role is not ReviewRole.PROGRAMME:
            raise ValueError("programme_review must have the programme role")
        if (self.revision == 1) != (self.previous_receipt_sha256 is None):
            raise ValueError("only revision one may omit previous_receipt_sha256")
        if (self.status is CreatorCandidateStatus.WITHDRAWN) != (self.reason is not None):
            raise ValueError("only withdrawn receipts require a reason")
        if self.receipt_sha256 != _digest(_without_hash(self, "receipt_sha256")):
            raise ValueError("receipt_sha256 does not authenticate the receipt")
        return self


class RoyaltyAllocation(FrozenModel):
    """One deterministic integer-minor-unit accounting allocation."""

    payee_id: Identifier
    basis_points: Annotated[int, Field(ge=1, le=10_000)]
    amount_minor: Annotated[int, Field(ge=0)]
    agreement_sha256: Digest


class RoyaltyReconciliationV1(FrozenModel):
    """Hash-bound accounting preview with no payment side effect."""

    schema_id: Literal["fluctara.creator-programme-pipeline.v1"] = Field(
        default=CREATOR_PIPELINE_SCHEMA,
        alias="schema",
    )
    record_type: Literal["royalty_reconciliation"] = "royalty_reconciliation"
    statement_id: Identifier
    receipt_sha256: Digest
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    royalty_pool_minor: Annotated[int, Field(ge=0, le=10**15)]
    allocations: tuple[RoyaltyAllocation, ...] = Field(min_length=1, max_length=256)
    authority: Literal[
        "accounting preview only; no contract, invoice, transfer, tax, or payment execution"
    ] = RECONCILIATION_AUTHORITY
    payment_executed: Literal[False] = False
    reconciliation_sha256: Digest

    @model_validator(mode="after")
    def verify_reconciliation(self) -> Self:
        """Verify conservation, ordering, and self-hash."""

        payees = tuple(item.payee_id for item in self.allocations)
        if tuple(sorted(set(payees))) != payees:
            raise ValueError("allocations must be unique and ascending by payee_id")
        if sum(item.amount_minor for item in self.allocations) != self.royalty_pool_minor:
            raise ValueError("royalty allocations must conserve the complete pool")
        if self.reconciliation_sha256 != _digest(_without_hash(self, "reconciliation_sha256")):
            raise ValueError("reconciliation_sha256 does not authenticate the record")
        return self


def seal_creator_submission(value: dict[str, Any]) -> CreatorSubmissionV1:
    """Validate and self-hash one creator submission."""

    payload = dict(value)
    payload.setdefault("schema", CREATOR_PIPELINE_SCHEMA)
    payload.setdefault("record_type", "creator_submission")
    payload["submission_sha256"] = "0" * 64
    draft = CreatorSubmissionV1.model_validate(payload, context={"sealing": True})
    payload = _without_hash(draft, "submission_sha256")
    payload["submission_sha256"] = _digest(payload)
    return CreatorSubmissionV1.model_validate(payload)


def seal_creator_review(value: dict[str, Any]) -> CreatorReviewV1:
    """Validate and self-hash one independent review."""

    payload = dict(value)
    payload.setdefault("schema", CREATOR_PIPELINE_SCHEMA)
    payload.setdefault("record_type", "creator_review")
    payload["review_sha256"] = "0" * 64
    draft = CreatorReviewV1.model_validate(payload, context={"sealing": True})
    payload = _without_hash(draft, "review_sha256")
    payload["review_sha256"] = _digest(payload)
    return CreatorReviewV1.model_validate(payload)


def _safe_file(root: Path, relative_path: str) -> Path:
    if root.is_symlink():
        raise CreatorPipelineViolation("intake root cannot be a symlink")
    try:
        resolved_root = root.resolve(strict=True)
    except FileNotFoundError as exc:
        raise CreatorPipelineViolation("intake root is missing") from exc
    if not resolved_root.is_dir():
        raise CreatorPipelineViolation("intake root must be a directory")
    current = resolved_root
    for part in PurePosixPath(relative_path).parts:
        current /= part
        if current.is_symlink():
            raise CreatorPipelineViolation("intake paths cannot contain symlinks")
    try:
        resolved = current.resolve(strict=True)
        resolved.relative_to(resolved_root)
    except (FileNotFoundError, ValueError) as exc:
        raise CreatorPipelineViolation("intake file is missing or escapes its root") from exc
    if not resolved.is_file():
        raise CreatorPipelineViolation("intake path must resolve to a regular file")
    return resolved


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
    except OSError as exc:
        raise CreatorPipelineViolation("intake file is unreadable") from exc
    return digest.hexdigest()


def _observe_intake(submission: CreatorSubmissionV1, root: Path) -> str:
    records: list[dict[str, object]] = []
    for item in submission.files:
        path = _safe_file(root, item.relative_path)
        size = path.stat().st_size
        if size != item.byte_length:
            raise CreatorPipelineViolation(f"intake bytes do not match manifest: {item.file_id}")
        digest = _file_digest(path)
        if digest != item.sha256:
            raise CreatorPipelineViolation(f"intake bytes do not match manifest: {item.file_id}")
        records.append({"file_id": item.file_id, "sha256": digest, "byte_length": size})
    resolved_root = root.resolve(strict=True)
    for path in resolved_root.rglob("*"):
        if path.is_symlink():
            raise CreatorPipelineViolation("intake root cannot contain symlinks")
    actual = {
        path.relative_to(resolved_root).as_posix()
        for path in resolved_root.rglob("*")
        if path.is_file()
    }
    declared = {item.relative_path for item in submission.files}
    if actual != declared:
        raise CreatorPipelineViolation("intake root has missing or unexpected files")
    return _digest(records)


def _verify_candidate_and_rights(
    submission: CreatorSubmissionV1,
    candidate_dir: Path,
    reviewed_at: datetime,
) -> None:
    try:
        manifest = load_programme_candidate(candidate_dir)
    except (ProgrammeBuildViolation, FileNotFoundError, OSError, ValueError) as exc:
        raise CreatorPipelineViolation("programme candidate failed existing verification") from exc
    passport = manifest.passport
    if (
        passport.programme_id != submission.programme_id
        or passport.programme_version != submission.programme_version
        or passport.passport_sha256 != submission.passport_sha256
        or manifest.build_manifest_sha256 != submission.build_manifest_sha256
    ):
        raise CreatorPipelineViolation("submission does not identify the exact candidate")
    files_by_id = {item.file_id: item for item in submission.files}
    invitation = files_by_id.get(submission.invitation_file_id)
    if (
        invitation is None
        or invitation.kind is not IntakeFileKind.SUPPORTING_EVIDENCE
        or invitation.sha256 != submission.invitation_sha256
    ):
        raise CreatorPipelineViolation("submission omits its exact invitation evidence")
    evidence_digests = {
        item.sha256 for item in submission.files if item.kind is not IntakeFileKind.SOURCE_ASSET
    }
    if any(item.agreement_sha256 not in evidence_digests for item in submission.royalty_shares):
        raise CreatorPipelineViolation("royalty shares omit exact agreement evidence")
    source_files = {
        item.asset_id: item for item in submission.files if item.kind is IntakeFileKind.SOURCE_ASSET
    }
    if len(source_files) != len(
        [item for item in submission.files if item.kind is IntakeFileKind.SOURCE_ASSET]
    ):
        raise CreatorPipelineViolation("each source asset may appear only once")
    rights_by_source = {item.source_id: item for item in submission.source_rights}
    passport_assets = {item.asset_id: item for item in passport.assets}
    passport_rights = {item.rights_id: item for item in passport.rights}
    if set(rights_by_source) != {item.source_id for item in passport.sources}:
        raise CreatorPipelineViolation("submission rights must cover every passport source")
    for source in passport.sources:
        asset = passport_assets[source.asset_id]
        intake = source_files.get(source.asset_id)
        rights = rights_by_source[source.source_id]
        if (
            intake is None
            or intake.sha256 != asset.artifact_sha256
            or intake.byte_length != asset.byte_length
            or set(rights.rights_ids) != set(asset.rights_ids)
            or rights.expires_at <= reviewed_at
        ):
            raise CreatorPipelineViolation("source bytes or rights mapping is invalid or expired")
        evidence = []
        for file_id in rights.evidence_file_ids:
            item = files_by_id.get(file_id)
            if item is None or item.kind is not IntakeFileKind.RIGHTS_EVIDENCE:
                raise CreatorPipelineViolation(
                    "rights evidence reference is missing or misclassified"
                )
            evidence.append(item.sha256)
        required_digests = {source.licence_evidence_sha256}
        required_territories: set[str] = set()
        for rights_id in rights.rights_ids:
            reference = passport_rights[rights_id]
            if reference.status is not RightsStatus.CONCLUDED_COMMERCIAL_USE or (
                reference.expires_at is not None and reference.expires_at <= reviewed_at
            ):
                raise CreatorPipelineViolation("passport rights are not concluded and current")
            required_digests.add(reference.evidence_sha256)
            required_territories.update(reference.territories)
        if not required_digests.issubset(evidence):
            raise CreatorPipelineViolation("intake omits exact passport rights evidence")
        if set(rights.territories) != required_territories:
            raise CreatorPipelineViolation("intake territories differ from passport rights")


def _verify_reviews(
    submission: CreatorSubmissionV1,
    rights_review: CreatorReviewV1,
    programme_review: CreatorReviewV1,
) -> None:
    if (
        rights_review.role is not ReviewRole.RIGHTS
        or programme_review.role is not ReviewRole.PROGRAMME
    ):
        raise CreatorPipelineViolation("reviews must occupy the rights and programme lanes")
    reviewers = {rights_review.reviewer_id, programme_review.reviewer_id}
    if (
        len(reviewers) != 2
        or submission.creator_id in reviewers
        or submission.studio_id in reviewers
    ):
        raise CreatorPipelineViolation(
            "reviewers must be distinct from creator/studio and each other"
        )
    expected = (
        submission.submission_sha256,
        submission.passport_sha256,
        submission.build_manifest_sha256,
    )
    for review in (rights_review, programme_review):
        if (
            review.submission_sha256,
            review.passport_sha256,
            review.build_manifest_sha256,
        ) != expected or review.reviewed_at < submission.submitted_at:
            raise CreatorPipelineViolation(
                "review does not bind the exact submission and candidate"
            )


def review_creator_submission(
    *,
    receipt_id: str,
    recorded_at: datetime,
    submission: CreatorSubmissionV1,
    intake_root: Path,
    candidate_dir: Path,
    rights_review: CreatorReviewV1,
    programme_review: CreatorReviewV1,
    previous_receipt: CreatorPipelineReceiptV1 | None = None,
) -> CreatorPipelineReceiptV1:
    """Verify real intake/candidate boundaries and issue one immutable local receipt."""

    _verify_reviews(submission, rights_review, programme_review)
    latest_review = max(rights_review.reviewed_at, programme_review.reviewed_at)
    normalized_recorded = _aware(recorded_at, "recorded_at")
    if normalized_recorded < latest_review:
        raise CreatorPipelineViolation("recorded_at cannot precede review completion")
    _verify_candidate_and_rights(submission, candidate_dir, latest_review)
    observed = _observe_intake(submission, intake_root)
    if previous_receipt is None:
        revision = 1
        previous_digest = None
    else:
        if (
            previous_receipt.status is not CreatorCandidateStatus.CORRECTION_REQUIRED
            or previous_receipt.submission.submission_id != submission.submission_id
            or previous_receipt.submission.invitation_id != submission.invitation_id
            or previous_receipt.submission.creator_id != submission.creator_id
            or previous_receipt.submission.studio_id != submission.studio_id
            or previous_receipt.submission.programme_id != submission.programme_id
        ):
            raise CreatorPipelineViolation(
                "only the same correction-required intake may be revised"
            )
        revision = previous_receipt.revision + 1
        previous_digest = previous_receipt.receipt_sha256
    approved = (
        rights_review.decision is ReviewDecision.APPROVE
        and programme_review.decision is ReviewDecision.APPROVE
    )
    payload: dict[str, Any] = {
        "schema": CREATOR_PIPELINE_SCHEMA,
        "record_type": "creator_pipeline_receipt",
        "receipt_id": receipt_id,
        "revision": revision,
        "recorded_at": normalized_recorded,
        "state": PIPELINE_STATE,
        "authority": PIPELINE_AUTHORITY,
        "publication_authorized": False,
        "payment_executed": False,
        "status": (
            CreatorCandidateStatus.ACCEPTED_LOCAL
            if approved
            else CreatorCandidateStatus.CORRECTION_REQUIRED
        ),
        "reason": None,
        "observed_intake_sha256": observed,
        "submission": submission,
        "rights_review": rights_review,
        "programme_review": programme_review,
        "previous_receipt_sha256": previous_digest,
    }
    payload["receipt_sha256"] = _digest(payload)
    return CreatorPipelineReceiptV1.model_validate(payload)


def withdraw_creator_submission(
    *,
    receipt_id: str,
    recorded_at: datetime,
    previous_receipt: CreatorPipelineReceiptV1,
    candidate_dir: Path,
    actor_id: str,
    reason: str,
) -> CreatorPipelineReceiptV1:
    """Append a local withdrawal without deleting or publishing prior evidence."""

    if previous_receipt.status is CreatorCandidateStatus.WITHDRAWN:
        raise CreatorPipelineViolation("a withdrawn intake cannot be withdrawn again")
    if actor_id in {
        previous_receipt.submission.creator_id,
        previous_receipt.submission.studio_id,
    }:
        raise CreatorPipelineViolation("withdrawal requires an independent reviewer")
    normalized = _aware(recorded_at, "recorded_at")
    if normalized <= previous_receipt.recorded_at:
        raise CreatorPipelineViolation("withdrawal must follow the previous receipt")
    _verify_candidate_and_rights(
        previous_receipt.submission,
        candidate_dir,
        previous_receipt.recorded_at,
    )
    cleaned_reason = reason.strip()
    if not cleaned_reason or len(cleaned_reason) > 512:
        raise CreatorPipelineViolation("withdrawal reason must contain 1 to 512 characters")
    payload = previous_receipt.model_dump(mode="json", by_alias=True, exclude_none=False)
    payload.update(
        {
            "receipt_id": receipt_id,
            "revision": previous_receipt.revision + 1,
            "recorded_at": normalized,
            "status": CreatorCandidateStatus.WITHDRAWN,
            "reason": cleaned_reason,
            "previous_receipt_sha256": previous_receipt.receipt_sha256,
        }
    )
    payload.pop("receipt_sha256")
    payload["receipt_sha256"] = _digest(payload)
    return CreatorPipelineReceiptV1.model_validate(payload)


def reconcile_royalties(
    *,
    receipt: CreatorPipelineReceiptV1,
    statement_id: str,
    currency: str,
    royalty_pool_minor: int,
) -> RoyaltyReconciliationV1:
    """Allocate an owner-supplied pool exactly, without executing a payment."""

    if receipt.status is CreatorCandidateStatus.CORRECTION_REQUIRED:
        raise CreatorPipelineViolation("correction-required intake cannot enter reconciliation")
    if royalty_pool_minor < 0 or royalty_pool_minor > 10**15:
        raise CreatorPipelineViolation("royalty_pool_minor is outside the bounded range")
    shares = receipt.submission.royalty_shares
    floors = {item.payee_id: royalty_pool_minor * item.basis_points // 10_000 for item in shares}
    remainder = royalty_pool_minor - sum(floors.values())
    priority = sorted(
        shares,
        key=lambda item: (
            -(royalty_pool_minor * item.basis_points % 10_000),
            item.payee_id,
        ),
    )
    for item in priority[:remainder]:
        floors[item.payee_id] += 1
    allocations = tuple(
        RoyaltyAllocation(
            payee_id=item.payee_id,
            basis_points=item.basis_points,
            amount_minor=floors[item.payee_id],
            agreement_sha256=item.agreement_sha256,
        )
        for item in shares
    )
    payload: dict[str, Any] = {
        "schema": CREATOR_PIPELINE_SCHEMA,
        "record_type": "royalty_reconciliation",
        "statement_id": statement_id,
        "receipt_sha256": receipt.receipt_sha256,
        "currency": currency,
        "royalty_pool_minor": royalty_pool_minor,
        "allocations": allocations,
        "authority": RECONCILIATION_AUTHORITY,
        "payment_executed": False,
    }
    payload["reconciliation_sha256"] = _digest(payload)
    return RoyaltyReconciliationV1.model_validate(payload)


def write_creator_receipt(path: Path, receipt: CreatorPipelineReceiptV1) -> None:
    """Atomically write one new receipt without replacing an existing path."""

    if path.exists() or path.is_symlink():
        raise CreatorPipelineViolation("receipt destination already exists")
    path.parent.mkdir(parents=True, exist_ok=True)
    if any(parent.is_symlink() for parent in path.parents):
        raise CreatorPipelineViolation("receipt destination cannot traverse a symlink")
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        dir=path.parent,
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(canonical_creator_pipeline_json(receipt).encode() + b"\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary.rename(path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def load_creator_submission(path: Path) -> CreatorSubmissionV1:
    """Load and verify one closed creator submission JSON object."""

    try:
        return CreatorSubmissionV1.model_validate_json(path.read_bytes())
    except (OSError, ValueError) as exc:
        raise CreatorPipelineViolation("creator submission is unreadable or invalid") from exc


def load_creator_review(path: Path) -> CreatorReviewV1:
    """Load and verify one closed creator review JSON object."""

    try:
        return CreatorReviewV1.model_validate_json(path.read_bytes())
    except (OSError, ValueError) as exc:
        raise CreatorPipelineViolation("creator review is unreadable or invalid") from exc


def load_creator_receipt(path: Path) -> CreatorPipelineReceiptV1:
    """Load and verify one closed creator pipeline receipt JSON object."""

    try:
        return CreatorPipelineReceiptV1.model_validate_json(path.read_bytes())
    except (OSError, ValueError) as exc:
        raise CreatorPipelineViolation("creator receipt is unreadable or invalid") from exc


def canonical_creator_pipeline_json(value: BaseModel) -> str:
    """Return canonical UTF-8 JSON for any validated pipeline record."""

    return _canonical_bytes(value).decode()


__all__ = [
    "CREATOR_PIPELINE_SCHEMA",
    "CreatorCandidateStatus",
    "CreatorPipelineReceiptV1",
    "CreatorPipelineViolation",
    "CreatorReviewV1",
    "CreatorSubmissionV1",
    "IntakeFileKind",
    "ReviewDecision",
    "ReviewRole",
    "RoyaltyReconciliationV1",
    "canonical_creator_pipeline_json",
    "load_creator_receipt",
    "load_creator_review",
    "load_creator_submission",
    "reconcile_royalties",
    "review_creator_submission",
    "seal_creator_review",
    "seal_creator_submission",
    "withdraw_creator_submission",
    "write_creator_receipt",
]
