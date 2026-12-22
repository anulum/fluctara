# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research Export Compatibility
"""Standalone-compatible research export routes.

**Authorisation (lead first):**
- Every stateful route resolves the export service for the calling account
  via `get_research_export_compat_service(user_id)`, so consent records,
  the audit log and the pseudonym mapping are private to each account. One
  account can no longer read, check, withdraw or enumerate another
  account's consent records, nor read another account's audit trail; an
  export is audited under the account that performed it. The static
  reference routes (`formats`, `data-types`, `deidentification-levels`)
  carry no per-user state and are guarded by bearer authentication alone.

**Delivery:** `POST /export` answers with the export itself, a zip archive, and keeps no
copy on the server (since 2026-11-22; before, it wrote the files under the shared temp
directory and answered with their server paths).
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, ValidationError

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.export_accounting import charges_export_unit
from fluctara.clinicalvalidation.research_export_compat import (
    DataType,
    DeidentificationLevel,
    ExportConfig,
    ExportFormat,
    ResearchExportRefusal,
    get_research_export_compat_service,
)
from fluctara.refusals import RequestRefusal

router = APIRouter(prefix="/api/v2/research-export", tags=["Research Export"])


class ConsentRequest(BaseModel):
    """Record a versioned grant for a participant and study in the caller's account."""

    participant_id: str
    study_id: str
    consent_version: str
    consent_types: list[str]
    metadata: dict[str, Any] = Field(default_factory=dict)


class ConsentWithdrawRequest(BaseModel):
    """Identify the participant and study whose consent is being withdrawn."""

    participant_id: str
    study_id: str
    reason: str | None = None


class ExportPayload(BaseModel):
    """Select supplied records and configure the archive and de-identification level."""

    format: str = "csv"
    data_types: list[str] = Field(default_factory=lambda: ["all"])
    deidentification_level: str = "pseudonymized"
    include_metadata: bool = True
    include_timestamps: bool = True
    date_range_start: datetime | None = None
    date_range_end: datetime | None = None
    participant_ids: list[str] | None = Field(default=None, min_length=1)
    study_id: str | None = None
    compress: bool = True
    include_data_dictionary: bool = True
    data: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)


def _parse_export_payload(payload: dict[str, Any]) -> ExportPayload:
    """Validate the export body, refusing with a sentence that names the field.

    Parameters
    ----------
    payload : dict[str, Any]
        Export request fields to validate.

    Returns
    -------
    ExportPayload
        Validated fields for the export operation.

    Raises
    ------
    RequestRefusal
        With a caller-safe sentence: ``request`` is not an object, or the first
        invalid field and a fixed description of the expected value.
    """
    if "request" in payload:
        if not isinstance(payload["request"], dict):
            raise RequestRefusal("request must be an object")
        if payload.keys() - {"request", "data"} or "data" in payload["request"]:
            raise RequestRefusal("put export options inside request and data alongside it")
        normalized = dict(payload["request"])
        normalized["data"] = payload.get("data", {})
    else:
        normalized = dict(payload)
    try:
        return ExportPayload.model_validate(normalized)
    except ValidationError as exc:
        error = exc.errors()[0]
        field = ".".join(str(part) for part in error["loc"])
        reason = {
            "string_type": "Input should be a valid string",
            "bool_parsing": "Input should be a valid boolean, unable to interpret input",
            "missing": "Field required",
            "list_type": "Input should be a valid list",
            "dict_type": "Input should be a valid dictionary",
        }.get(error["type"], "Invalid export value")
        raise RequestRefusal(f"{field}: {reason}") from None


def _member[EnumT: Enum](enum_type: type[EnumT], value: str, field: str) -> EnumT:
    """Return the member named ``value`` or refuse with the allowed values as words."""
    try:
        return enum_type(value)
    except ValueError:
        allowed = ", ".join(str(member.value) for member in enum_type)
        raise RequestRefusal(f"{field} must be one of: {allowed}") from None


@router.get("/formats")
def list_export_formats() -> dict[str, Any]:
    """List the advertised archive formats and their descriptions."""
    return {"formats": get_research_export_compat_service().get_export_formats()}


@router.get("/data-types")
def list_data_types() -> dict[str, Any]:
    """List the record groups accepted by the export service."""
    return {"data_types": get_research_export_compat_service().get_data_types()}


@router.get("/deidentification-levels")
def list_deidentification_levels() -> dict[str, Any]:
    """List the available treatments for identifying fields."""
    service = get_research_export_compat_service()
    return {"levels": service.get_deidentification_levels()}


@router.post("/export")
@charges_export_unit("/api/v2/research-export/export")
def export_data(
    payload: dict[str, Any] = Body(...),
    user_id: str = Depends(get_current_user_id),
) -> Response:
    """Return a de-identified research export of the supplied data as a zip archive.

    Send options beside ``data`` or group all options under ``request`` beside ``data``.
    Omit ``participant_ids`` for an unrestricted selection. An empty list returns 400.

    The archive is the response body (``application/zip``, named in ``Content-Disposition``);
    ``X-Fluctara-Export-Format`` and ``X-Fluctara-Export-Records`` give the format and the
    number of exported records, ``X-Fluctara-Export-Withheld`` the number of records left out
    because their participant's consent is withdrawn (to ``study_id``, or to any study when
    none is given). The archive is discarded after delivery. The account keeps an audit entry
    and pays one export unit for a successful delivery.
    """
    service = get_research_export_compat_service(user_id)
    try:
        request = _parse_export_payload(payload)
        config = ExportConfig(
            format=_member(ExportFormat, request.format, "format"),
            data_types=[_member(DataType, item, "data_types") for item in request.data_types],
            deidentification_level=_member(
                DeidentificationLevel, request.deidentification_level, "deidentification_level"
            ),
            include_metadata=request.include_metadata,
            include_timestamps=request.include_timestamps,
            date_range_start=request.date_range_start,
            date_range_end=request.date_range_end,
            participant_ids=request.participant_ids,
            study_id=request.study_id,
            compress=request.compress,
            include_data_dictionary=request.include_data_dictionary,
        )
    except RequestRefusal as exc:
        raise HTTPException(status_code=400, detail=f"Invalid parameter: {exc.detail}") from exc
    # Invariant: the parser and the enum lookup turn every ValueError into a RequestRefusal,
    # and ExportConfig stores its fields without checking them.
    except ValueError:  # pragma: no cover - every known failure is a RequestRefusal
        raise HTTPException(400, "Invalid parameter: check the export options") from None
    try:
        result = service.export_data(config, request.data, user_id=user_id)
    except ResearchExportRefusal as exc:
        raise HTTPException(status_code=400, detail=f"Invalid parameter: {exc}") from exc
    return Response(
        content=result["archive"],
        media_type="application/zip",
        headers={
            "Content-Disposition": f"attachment; filename={result['archive_name']}",
            "X-Fluctara-Export-Format": str(result["format"]),
            "X-Fluctara-Export-Records": str(sum(result["record_counts"].values())),
            "X-Fluctara-Export-Withheld": str(result["withheld_records"]),
        },
    )


@router.get("/audit-log")
def get_audit_log(
    limit: int = Query(default=100, ge=1, le=1000),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Read up to 1,000 recent entries for this account, oldest first."""
    return {"entries": get_research_export_compat_service(user_id).get_audit_log(limit)}


@router.post("/consent/record")
def record_consent(
    request: ConsentRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Record consent for this account and return the resulting grant."""
    service = get_research_export_compat_service(user_id)
    consent = service.record_consent(
        participant_id=request.participant_id,
        study_id=request.study_id,
        consent_version=request.consent_version,
        consent_types=request.consent_types,
        metadata=request.metadata,
    )
    return {"success": True, "consent": consent.to_dict()}


@router.post("/consent/withdraw")
def withdraw_consent(
    request: ConsentWithdrawRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Withdraw a recorded grant or return 404 if this account has no such record."""
    service = get_research_export_compat_service(user_id)
    consent = service.withdraw_consent(
        participant_id=request.participant_id,
        study_id=request.study_id,
        reason=request.reason,
    )
    if consent is None:
        raise HTTPException(status_code=404, detail="Consent record not found")
    return {"success": True, "consent": consent.to_dict()}


@router.get("/consent/check")
def check_consent(
    participant_id: str,
    study_id: str,
    consent_type: str | None = None,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Check a participant's grant for a study and optionally a specific consent type."""
    service = get_research_export_compat_service(user_id)
    has_valid_consent, consent = service.consent_manager.check_consent(
        participant_id,
        study_id,
        consent_type,
    )
    return {
        "has_valid_consent": has_valid_consent,
        "consent": consent.to_dict() if consent else None,
    }


@router.get("/consent/participants")
def get_consented_participants(
    study_id: str,
    consent_type: str | None = None,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List participants with current grants for the study and optional consent type."""
    service = get_research_export_compat_service(user_id)
    participants = service.consent_manager.get_consented_participants(
        study_id,
        consent_type,
    )
    return {"study_id": study_id, "participants": participants, "count": len(participants)}
