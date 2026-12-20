# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Encrypted Studio export identity binding
"""Bind private job inputs and prepared receipts to their exact ledger custody."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from fluctara.contracts.studio_export import (
    OperationId,
    StudioExportJob,
    StudioExportManifest,
    StudioExportReceipt,
    studio_export_manifest_digest,
)
from fluctara.db.field_seal import PHISealCorruption, seal, unseal


class _ManifestCustody(BaseModel):
    """Encrypted account and operation binding around the portable render manifest."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    schema_version: Literal["fluctara.studio-job-input.v1"] = "fluctara.studio-job-input.v1"
    owner: Annotated[str, Field(min_length=1, max_length=256)]
    operation_id: OperationId
    manifest: StudioExportManifest


class _ReceiptCustody(BaseModel):
    """Prepared output receipt kept private until actual ledger settlement succeeds."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    schema_version: Literal["fluctara.studio-job-output.v1"] = "fluctara.studio-job-output.v1"
    owner: Annotated[str, Field(min_length=1, max_length=256)]
    operation_id: OperationId
    receipt: StudioExportReceipt


class _FailureCustody(BaseModel):
    """Fixed public failure text bound to one account and operation."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    schema_version: Literal["fluctara.studio-job-failure.v1"] = "fluctara.studio-job-failure.v1"
    owner: Annotated[str, Field(min_length=1, max_length=256)]
    operation_id: OperationId
    reason: Annotated[str, Field(min_length=1, max_length=256)]


def seal_export_manifest(owner: str, operation_id: str, manifest: StudioExportManifest) -> str:
    """Encrypt one canonical input after account reservation selects its operation ID."""
    return seal(
        _ManifestCustody(
            owner=owner, operation_id=operation_id, manifest=manifest
        ).model_dump_json()
    )


def open_export_manifest(
    owner: str, operation_id: str, admitted_digest: str, stored: object
) -> StudioExportManifest:
    """Decrypt an input only when account, operation and admission digest all agree.

    Parameters
    ----------
    owner : str
        Account whose records may be accessed.
    operation_id : str
        Identifier of the queued operation that failed.
    admitted_digest : str
        Digest admitted before the export manifest was opened.
    stored : object
        Persisted export manifest to verify and open.

    Returns
    -------
    StudioExportManifest
        Validated manifest matching the admitted digest.

    Raises
    ------
    PHISealCorruption
        The stored studio input lacks the required encryption.

    Notes
    -----
    ``PHISealError`` — Custody is not encrypted, the key is unavailable, or stored
    identity, format, manifest or digest differs from the ledger admission.
    """
    if not isinstance(stored, str) or not stored.startswith("phi1:"):
        raise PHISealCorruption("Studio export input is not encrypted")
    try:
        record = _ManifestCustody.model_validate_json(unseal(stored))
    except (ValidationError, ValueError) as exc:
        raise PHISealCorruption("Studio export input is malformed") from exc
    if (
        record.owner != owner
        or record.operation_id != operation_id
        or studio_export_manifest_digest(record.manifest) != admitted_digest
    ):
        raise PHISealCorruption("Studio export input differs from its admission")
    return record.manifest


def seal_export_receipt(owner: str, operation_id: str, receipt: StudioExportReceipt) -> str:
    """Encrypt measured output provenance without exposing worker credentials."""
    return seal(
        _ReceiptCustody(owner=owner, operation_id=operation_id, receipt=receipt).model_dump_json()
    )


def open_export_receipt(
    owner: str, operation_id: str, manifest: StudioExportManifest, stored: object
) -> StudioExportReceipt:
    """Decrypt and validate prepared output against the complete frozen job.

    A valid prepared receipt alone never establishes successful publication.
    The caller must separately verify retained bytes and ledger settlement.

    Parameters
    ----------
    owner : str
        Account whose records may be accessed.
    operation_id : str
        Identifier of the queued operation that failed.
    manifest : StudioExportManifest
        Manifest associated with the export receipt.
    stored : object
        Persisted export manifest to verify and open.

    Returns
    -------
    StudioExportReceipt
        Verified receipt corresponding to the supplied manifest.

    Raises
    ------
    PHISealCorruption
        The stored receipt lacks the required encryption.

    Notes
    -----
    ``PHISealError`` — The key, encryption envelope, identity or output binding is
    invalid.
    """
    if not isinstance(stored, str) or not stored.startswith("phi1:"):
        raise PHISealCorruption("Studio export receipt is not encrypted")
    try:
        record = _ReceiptCustody.model_validate_json(unseal(stored))
        StudioExportJob(
            operation_id=operation_id,
            state="succeeded",
            cancellation_requested=False,
            manifest=manifest,
            manifest_sha256=studio_export_manifest_digest(manifest),
            receipt=record.receipt,
        )
    except (ValidationError, ValueError) as exc:
        raise PHISealCorruption("Studio export receipt is malformed or mismatched") from exc
    if record.owner != owner or record.operation_id != operation_id:
        raise PHISealCorruption("Studio export receipt belongs to another operation")
    return record.receipt


def seal_export_failure(owner: str, operation_id: str, reason: str) -> str:
    """Encrypt a bounded public failure reason with exact owner and operation identity."""
    return seal(
        _FailureCustody(owner=owner, operation_id=operation_id, reason=reason).model_dump_json()
    )


def open_export_failure(owner: str, operation_id: str, stored: object) -> str:
    """Refuse plaintext, malformed or foreign failure custody instead of mislabelling a job."""
    if not isinstance(stored, str) or not stored.startswith("phi1:"):
        raise PHISealCorruption("Studio export failure is not encrypted")
    try:
        record = _FailureCustody.model_validate_json(unseal(stored))
    except (ValidationError, ValueError) as exc:
        raise PHISealCorruption("Studio export failure is malformed") from exc
    if record.owner != owner or record.operation_id != operation_id:
        raise PHISealCorruption("Studio export failure belongs to another operation")
    return record.reason
