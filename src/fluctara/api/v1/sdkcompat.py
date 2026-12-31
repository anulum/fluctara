# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — White-label SDK Standalone Compatibility
"""Standalone-compatible /api/v3/sdk/* routes.

Mirrors the contract surface of CCW Standalone `add_phase44_endpoints.py`
— organisation registration with branding, license issuance with tier
upgrades + suspend, clinician + patient lifecycle, protocol assignment
+ session recording, analytics, widget configuration + embed code,
protocol templates, API documentation, widget types catalogue, and
license tier catalogue.

**Authorisation (lead first):**
- Every surface is behind the global `AuthMiddleware` (the `/api/v3/sdk`
  prefix is not in `EXEMPT_PREFIXES`), so `request.state.user_id` — the
  SDK customer's platform account — is always populated. The organisation
  is the tenant root: it records its ``owner`` (the registering account)
  in the module-global `_org_owner` map, and every child resource
  (license, clinician, patient) carries the `organization_id` that binds
  it to that owner. Each route that reads or mutates an org / license /
  clinician / patient resolves ownership through `_org_owner` and returns
  an indistinguishable 404 for a resource the caller does not own, so no
  tenant can read another tenant's PHI or licence secrets, enumerate its
  clinicians, or upgrade / suspend / tamper with its resources. The owner
  is never stored on the records themselves and never serialised, so the
  wire shape is unchanged. `/licenses/validate` is exempt from the owner
  gate by design — the api_key + api_secret pair is itself the capability.

**Caveats:**
- Closed-form stub only — there is NO real white-label SDK runtime,
  NO real PHI storage, NO real clinician credential verification.
  State lives in module-level dicts guarded by `threading.RLock`
  and resets on restart.
- Tier limits are enforced via simple integer thresholds; the
  standalone uses LicenseTier features (max_clinicians, max_patients,
  max_sessions_per_month) which the compat shim mirrors as a static
  table.
- A licence's ``api_secret`` is shown once, when the licence is issued, and only its
  SHA-256 digest is kept; validation hashes what the caller sends and compares the digests
  with :func:`hmac.compare_digest`, so the stored state cannot be read back into a
  credential and the comparison does not leak its progress through timing. The secret was
  previously kept in plaintext and compared with ``==``.
- Embed code and protocol templates are static placeholders.
- Tests cover the route contract, plan limits and record expiry.
  They provide no assurance about live clinical or white-label systems.
- This module is independent from `tenantcompat.py`. The former
  `sdkcorecompat.py` partner programme was retired on 2026-09-05;
  it shared no state with this module.

**Contract-locked American spellings:** the URL paths
`/organizations/...`, the request/response fields
`organization_id` / `organization_name` / `organizations`, and the
clinician request field `specializations` all use American
spelling because they MUST match the standalone /api/v3/sdk
contract exactly. Internal helpers and prose comments use British
(`organisation`, `specialisation`).
"""

from __future__ import annotations

import hashlib
import hmac
import html
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from threading import RLock
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from fluctara.api.retention import RECORDS_PER_ACCOUNT, AccountRecords, checked, owners_of

router = APIRouter(prefix="/api/v3/sdk", tags=["whitelabel-sdk"])


# -----------------------------------------------------------------------------
# Enums — match standalone phase44_whitelabel_sdk
# -----------------------------------------------------------------------------


class LicenseTier(StrEnum):
    """Commercial subscription tiers exposed by the white-label SDK compatibility surface."""

    TRIAL = "trial"
    BASIC = "basic"
    PROFESSIONAL = "professional"
    ENTERPRISE = "enterprise"
    UNLIMITED = "unlimited"


class LicenseStatus(StrEnum):
    """Lifecycle states of an issued white-label SDK licence."""

    ACTIVE = "active"
    SUSPENDED = "suspended"
    EXPIRED = "expired"


class ThemeMode(StrEnum):
    """Supported colour-scheme modes for tenant white-label branding."""

    LIGHT = "light"
    DARK = "dark"
    AUTO = "auto"


class WidgetType(StrEnum):
    """Embeddable white-label widget identifiers supported by the SDK."""

    AUDIO_PLAYER = "audio_player"
    SESSION_TIMER = "session_timer"
    BIOMETRIC_DASHBOARD = "biometric_dashboard"
    PROTOCOL_PICKER = "protocol_picker"
    PATIENT_PORTAL = "patient_portal"


# -----------------------------------------------------------------------------
# Tier features catalogue — concise representative table
# -----------------------------------------------------------------------------

_TIER_FEATURES: dict[str, dict[str, Any]] = {
    "trial": {
        "max_clinicians": 2,
        "max_patients": 10,
        "max_sessions_per_month": 50,
        "api_rate_limit": 100,
        "branding_allowed": False,
        "premium_protocols": False,
    },
    "basic": {
        "max_clinicians": 5,
        "max_patients": 50,
        "max_sessions_per_month": 500,
        "api_rate_limit": 1_000,
        "branding_allowed": False,
        "premium_protocols": False,
    },
    "professional": {
        "max_clinicians": 25,
        "max_patients": 500,
        "max_sessions_per_month": 5_000,
        "api_rate_limit": 10_000,
        "branding_allowed": True,
        "premium_protocols": True,
    },
    "enterprise": {
        "max_clinicians": 250,
        "max_patients": 5_000,
        "max_sessions_per_month": 50_000,
        "api_rate_limit": 100_000,
        "branding_allowed": True,
        "premium_protocols": True,
    },
    "unlimited": {
        "max_clinicians": 999_999,
        "max_patients": 999_999,
        "max_sessions_per_month": 999_999,
        "api_rate_limit": 999_999,
        "branding_allowed": True,
        "premium_protocols": True,
    },
}


# -----------------------------------------------------------------------------
# Static protocol templates — concise representative catalogue
# -----------------------------------------------------------------------------

_PROTOCOL_TEMPLATES: dict[str, dict[str, Any]] = {
    "stress_relief_basic": {
        "id": "stress_relief_basic",
        "name": "Basic Stress Relief",
        "description": "8-week guided stress reduction protocol",
        "category": "stress",
        "duration_weeks": 8,
        "sessions_per_week": 3,
        "session_duration_minutes": 20,
        "is_premium": False,
    },
    "sleep_improvement": {
        "id": "sleep_improvement",
        "name": "Sleep Improvement Protocol",
        "description": "12-week sleep quality enhancement programme",
        "category": "sleep",
        "duration_weeks": 12,
        "sessions_per_week": 5,
        "session_duration_minutes": 30,
        "is_premium": False,
    },
    "focus_training_pro": {
        "id": "focus_training_pro",
        "name": "Pro Focus Training",
        "description": "Advanced cognitive focus enhancement (premium)",
        "category": "cognition",
        "duration_weeks": 6,
        "sessions_per_week": 4,
        "session_duration_minutes": 25,
        "is_premium": True,
    },
    "anxiety_management": {
        "id": "anxiety_management",
        "name": "Anxiety Management",
        "description": "Evidence-informed anxiety regulation protocol",
        "category": "stress",
        "duration_weeks": 10,
        "sessions_per_week": 4,
        "session_duration_minutes": 25,
        "is_premium": True,
    },
}


# -----------------------------------------------------------------------------
# In-memory state
# -----------------------------------------------------------------------------

_LOCK = RLock()
_organizations: dict[str, dict[str, Any]] = {}
_branding: dict[str, dict[str, Any]] = {}


def _remove_organisation_data(org_id: str, owner: str) -> int:
    """Retire only children of the given organisation, within the owner's lists."""
    removed = int(_branding.pop(org_id, None) is not None)
    for store in (_licenses, _clinicians, _patients):
        removed += store.discard(owner, lambda row: row["organization_id"] == org_id)
    return removed


def _parent_owner(_key: str, row: dict[str, Any]) -> str:
    """Resolve a child through its organisation without altering its wire fields."""
    return _org_owner[row["organization_id"]]


def _retire_clinician(clinician_id: str, clinician: dict[str, Any]) -> None:
    """Remove patient records when their clinician expires."""
    owner = _org_owner[clinician["organization_id"]]
    _patients.discard(owner, lambda patient: patient["clinician_id"] == clinician_id)


_org_owner = owners_of(_organizations, _remove_organisation_data)
_licenses: AccountRecords[str, dict[str, Any]] = AccountRecords(_parent_owner)
_clinicians: AccountRecords[str, dict[str, Any]] = AccountRecords(_parent_owner, _retire_clinician)
_patients: AccountRecords[str, dict[str, Any]] = AccountRecords(_parent_owner)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _parse_enum(value: str, enum_cls: type[StrEnum], field_name: str) -> Any:
    try:
        return enum_cls(value)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid {field_name}: {value}") from exc


def _require_org(org_id: str, owner: str) -> dict[str, Any]:
    org = _organizations.get(org_id)
    if org is None or _org_owner.get(org_id) != owner:
        raise HTTPException(404, "Organization not found")
    return org


def _require_license(license_id: str, owner: str) -> dict[str, Any]:
    lic = _licenses.get(license_id)
    if lic is None or _org_owner.get(lic["organization_id"]) != owner:
        raise HTTPException(404, "License not found")
    return lic


def _require_clinician(clinician_id: str, owner: str) -> dict[str, Any]:
    clinician = _clinicians.get(clinician_id)
    if clinician is None or _org_owner.get(clinician["organization_id"]) != owner:
        raise HTTPException(404, "Clinician not found")
    return clinician


def _require_patient(patient_id: str, owner: str) -> dict[str, Any]:
    patient = _patients.get(patient_id)
    if patient is None or _org_owner.get(patient["organization_id"]) != owner:
        raise HTTPException(404, "Patient not found")
    return patient


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


class RegisterOrganizationRequest(BaseModel):
    """Request payload for registering a white-label SDK organisation."""

    name: str = Field(..., min_length=2, max_length=200)
    type: str = Field(..., min_length=1)
    contact_email: str = Field(..., min_length=3)
    contact_phone: str | None = None
    address: str | None = None
    website: str | None = None


class UpdateBrandingRequest(BaseModel):
    """Request payload for updating a tenant organisation's white-label branding."""

    organization_name: str = Field(..., min_length=1)
    logo_url: str | None = None
    favicon_url: str | None = None
    primary_color: str = "#3b82f6"
    secondary_color: str = "#8b5cf6"
    accent_color: str = "#22c55e"
    background_color: str = "#0f172a"
    text_color: str = "#e2e8f0"
    font_family: str = "Inter, system-ui, sans-serif"
    border_radius: str = "8px"
    custom_css: str | None = None
    theme_mode: str = "dark"


class IssueLicenseRequest(BaseModel):
    """Request payload for issuing a new API licence for an owned organisation."""

    organization_id: str
    tier: str = "basic"
    duration_days: int = Field(365, ge=1, le=3650)
    domain_whitelist: list[str] = Field(default_factory=list)


class RegisterClinicianRequest(BaseModel):
    """Request payload for registering a clinician within an owned organisation."""

    name: str = Field(..., min_length=1, max_length=200)
    email: str = Field(..., min_length=3)
    role: str = "clinician"
    specializations: list[str] = Field(default_factory=list)
    license_number: str | None = None
    npi: str | None = None


class CreatePatientRequest(BaseModel):
    """Request payload for creating a patient under an organisation's clinician."""

    clinician_id: str
    external_id: str | None = None
    demographics: dict[str, Any] = Field(default_factory=dict)
    conditions: list[str] = Field(default_factory=list)


class AssignProtocolRequest(BaseModel):
    """Request payload for assigning a protocol template to an owned patient."""

    protocol_id: str = Field(..., min_length=1)


class RecordSessionRequest(BaseModel):
    """Request payload for recording a completed patient session outcome."""

    outcome_data: dict[str, Any] = Field(default_factory=dict)


class ValidateLicenseRequest(BaseModel):
    """Credential pair presented to validate an issued SDK licence."""

    api_key: str = Field(..., min_length=1)
    api_secret: str = Field(..., min_length=1)


class GenerateEmbedRequest(BaseModel):
    """Widget type and safe HTML DOM identifier for generating embed markup."""

    widget_type: str
    container_id: str = Field(
        "ccw-widget",
        pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,63}$",
    )


def _is_active_license(lic: dict[str, Any]) -> bool:
    return (
        lic["status"] == LicenseStatus.ACTIVE.value
        and datetime.fromisoformat(lic["expires_at"]) >= _now()
    )


# -----------------------------------------------------------------------------
# Status
# -----------------------------------------------------------------------------


@router.get("/status")
def get_sdk_status(http_request: Request) -> dict[str, Any]:
    """Return operational status and caller-scoped organisation, licence and clinical counts."""
    owner: str = http_request.state.user_id
    with _LOCK:
        org_ids = _org_owner.keys_for(owner)
        licenses = _licenses.values_for(owner)
        return {
            "status": "operational",
            "engine": "White-label SDK",
            "version": "1.0.0",
            "total_organizations": len(org_ids),
            "total_licenses": len(licenses),
            "active_licenses": sum(1 for lic in licenses if _is_active_license(lic)),
            "total_clinicians": len(_clinicians.keys_for(owner)),
            "total_patients": len(_patients.keys_for(owner)),
            "supported_tiers": list(_TIER_FEATURES.keys()),
        }


# -----------------------------------------------------------------------------
# Organisations
# -----------------------------------------------------------------------------


@router.post("/organizations")
def register_organization(
    request: RegisterOrganizationRequest,
    http_request: Request,
) -> dict[str, Any]:
    """Register a new white-label organisation owned by the authenticated account."""
    owner: str = http_request.state.user_id
    org_id = f"org_{uuid.uuid4().hex[:12]}"
    record = {
        "id": org_id,
        "name": request.name,
        "type": request.type,
        "contact_email": request.contact_email,
        "contact_phone": request.contact_phone,
        "address": request.address,
        "website": request.website,
        "created_at": _now_iso(),
    }
    with _LOCK:
        _organizations[org_id] = checked(record)
        _org_owner[org_id] = owner
    return {
        "status": "registered",
        "organization_id": org_id,
        "name": request.name,
    }


@router.get("/organizations/{org_id}")
def get_organization(org_id: str, http_request: Request) -> dict[str, Any]:
    """Return an owned organisation with its current branding configuration."""
    owner: str = http_request.state.user_id
    with _LOCK:
        org = dict(_require_org(org_id, owner))
        org["branding"] = _branding.get(org_id)
    return org


@router.put("/organizations/{org_id}/branding")
def update_branding(
    org_id: str, request: UpdateBrandingRequest, http_request: Request
) -> dict[str, Any]:
    """Update the white-label theme and branding settings for an owned organisation."""
    owner: str = http_request.state.user_id
    _parse_enum(request.theme_mode, ThemeMode, "theme_mode")
    with _LOCK:
        _require_org(org_id, owner)
        _branding[org_id] = checked(request.model_dump())
    return {"status": "updated"}


# -----------------------------------------------------------------------------
# Licenses
# -----------------------------------------------------------------------------


def _secret_digest(secret: str) -> str:
    """Return the digest kept for a licence secret; the secret itself is never stored."""
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def _build_license_record(
    request: IssueLicenseRequest, tier: LicenseTier, secret: str
) -> dict[str, Any]:
    """Build the stored licence record; ``secret`` is kept only as a digest."""
    license_id = f"lic_{uuid.uuid4().hex[:12]}"
    expires_at = (_now() + timedelta(days=request.duration_days)).isoformat()
    return {
        "id": license_id,
        "organization_id": request.organization_id,
        "tier": tier.value,
        "status": LicenseStatus.ACTIVE.value,
        "api_key": f"sk_{secrets.token_hex(16)}",
        "api_secret_digest": _secret_digest(secret),
        "issued_at": _now_iso(),
        "expires_at": expires_at,
        "domain_whitelist": list(request.domain_whitelist),
    }


def _now() -> datetime:
    return datetime.now(UTC)


@router.post("/licenses")
def issue_license(request: IssueLicenseRequest, http_request: Request) -> dict[str, Any]:
    """Issue a new SDK licence for an owned organisation, returning its one-time secret."""
    owner: str = http_request.state.user_id
    tier = _parse_enum(request.tier, LicenseTier, "tier")
    secret = secrets.token_hex(32)
    with _LOCK:
        _require_org(request.organization_id, owner)
        record = _build_license_record(request, tier, secret)
        _licenses[record["id"]] = checked(record)
    return {
        "status": "issued",
        "license_id": record["id"],
        "api_key": record["api_key"],
        "api_secret": secret,
        "tier": tier.value,
        "expires_at": record["expires_at"],
    }


@router.get("/licenses/{license_id}")
def get_license(license_id: str, http_request: Request) -> dict[str, Any]:
    """Return metadata for an owned licence with its secret digest omitted."""
    owner: str = http_request.state.user_id
    with _LOCK:
        lic = dict(_require_license(license_id, owner))
    # The secret is shown once at issuance; only its digest is kept, and the digest is
    # not published either.
    lic.pop("api_secret_digest", None)
    return lic


@router.post("/licenses/validate")
def validate_license(request: ValidateLicenseRequest) -> dict[str, Any]:
    """Validate an ``api_key``/``api_secret`` pair in constant time and check active status."""
    presented_key = request.api_key.encode("utf-8")
    presented_digest = _secret_digest(request.api_secret).encode("utf-8")
    with _LOCK:
        for lic in _licenses.values():
            if hmac.compare_digest(
                str(lic["api_key"]).encode("utf-8"), presented_key
            ) and hmac.compare_digest(
                str(lic["api_secret_digest"]).encode("utf-8"), presented_digest
            ):
                if lic["status"] != LicenseStatus.ACTIVE.value:
                    return {"valid": False, "reason": "license not active"}
                if datetime.fromisoformat(lic["expires_at"]) < _now():
                    return {"valid": False, "reason": "license expired"}
                return {
                    "valid": True,
                    "license_id": lic["id"],
                    "organization_id": lic["organization_id"],
                    "tier": lic["tier"],
                }
    return {"valid": False, "reason": "credentials not found"}


@router.post("/licenses/{license_id}/upgrade")
def upgrade_license(
    license_id: str, http_request: Request, new_tier: str = Query(..., min_length=1)
) -> dict[str, Any]:
    """Change the subscription tier of an owned SDK licence."""
    owner: str = http_request.state.user_id
    tier = _parse_enum(new_tier, LicenseTier, "tier")
    with _LOCK:
        lic = _require_license(license_id, owner)
        _licenses[license_id] = checked({**lic, "tier": tier.value})
    return {"status": "upgraded", "new_tier": tier.value}


@router.post("/licenses/{license_id}/suspend")
def suspend_license(
    license_id: str, http_request: Request, reason: str = Query("")
) -> dict[str, Any]:
    """Suspend an owned SDK licence and record the suspension reason."""
    owner: str = http_request.state.user_id
    with _LOCK:
        lic = _require_license(license_id, owner)
        _licenses[license_id] = checked(
            {**lic, "status": LicenseStatus.SUSPENDED.value, "suspended_reason": reason}
        )
    return {"status": "suspended"}


# -----------------------------------------------------------------------------
# Clinicians
# -----------------------------------------------------------------------------


@router.post("/organizations/{org_id}/clinicians")
def register_clinician(
    org_id: str, request: RegisterClinicianRequest, http_request: Request
) -> dict[str, Any]:
    """Register a clinician within an owned organisation subject to active licence limits."""
    owner: str = http_request.state.user_id
    with _LOCK:
        _require_org(org_id, owner)
        # Only active, non-expired licences grant quota above the trial cap.
        org_licenses = [
            lic
            for lic in _licenses.values_for(owner)
            if lic["organization_id"] == org_id and _is_active_license(lic)
        ]
        max_clinicians = (
            max(_TIER_FEATURES[lic["tier"]]["max_clinicians"] for lic in org_licenses)
            if org_licenses
            else _TIER_FEATURES["trial"]["max_clinicians"]
        )
        owned = sum(1 for c in _clinicians.values_for(owner) if c["organization_id"] == org_id)
        if owned >= max_clinicians:
            raise HTTPException(
                400, "Could not register clinician (limit reached or org not found)"
            )
        clinician_id = f"cln_{uuid.uuid4().hex[:12]}"
        record = {
            "id": clinician_id,
            "organization_id": org_id,
            "name": request.name,
            "email": request.email,
            "role": request.role,
            "specializations": list(request.specializations),
            "license_number": request.license_number,
            "npi": request.npi,
            "last_login_at": None,
            "created_at": _now_iso(),
        }
        _clinicians[clinician_id] = checked(record)
    return {
        "status": "registered",
        "clinician_id": clinician_id,
        "name": request.name,
    }


@router.get("/organizations/{org_id}/clinicians")
def get_organization_clinicians(org_id: str, http_request: Request) -> dict[str, Any]:
    """List every clinician belonging to an owned organisation."""
    owner: str = http_request.state.user_id
    with _LOCK:
        _require_org(org_id, owner)
        items = [dict(c) for c in _clinicians.values_for(owner) if c["organization_id"] == org_id]
    return {"count": len(items), "clinicians": items}


@router.get("/clinicians/{clinician_id}")
def get_clinician(clinician_id: str, http_request: Request) -> dict[str, Any]:
    """Return an owned clinician record, or 404 when missing or foreign."""
    owner: str = http_request.state.user_id
    with _LOCK:
        clinician = _require_clinician(clinician_id, owner)
    return dict(clinician)


@router.post("/clinicians/{clinician_id}/login")
def record_clinician_login(clinician_id: str, http_request: Request) -> dict[str, Any]:
    """Stamp ``last_login_at`` on an owned clinician record."""
    owner: str = http_request.state.user_id
    with _LOCK:
        clinician = _require_clinician(clinician_id, owner)
        _clinicians[clinician_id] = checked({**clinician, "last_login_at": _now_iso()})
    return {"status": "recorded"}


# -----------------------------------------------------------------------------
# Patients
# -----------------------------------------------------------------------------


@router.post("/organizations/{org_id}/patients")
def create_patient(
    org_id: str, request: CreatePatientRequest, http_request: Request
) -> dict[str, Any]:
    """Create a patient under an organisation's clinician subject to active licence limits."""
    owner: str = http_request.state.user_id
    with _LOCK:
        _require_org(org_id, owner)
        clinician = _clinicians.get(request.clinician_id)
        if clinician is None or clinician["organization_id"] != org_id:
            raise HTTPException(
                400,
                "Could not create patient (limit reached or org not found)",
            )
        org_licenses = [
            lic
            for lic in _licenses.values_for(owner)
            if lic["organization_id"] == org_id and _is_active_license(lic)
        ]
        max_patients = (
            max(_TIER_FEATURES[lic["tier"]]["max_patients"] for lic in org_licenses)
            if org_licenses
            else _TIER_FEATURES["trial"]["max_patients"]
        )
        owned = sum(1 for p in _patients.values_for(owner) if p["organization_id"] == org_id)
        if owned >= max_patients:
            raise HTTPException(
                400,
                "Could not create patient (limit reached or org not found)",
            )
        patient_id = f"pat_{uuid.uuid4().hex[:12]}"
        record = {
            "id": patient_id,
            "organization_id": org_id,
            "clinician_id": request.clinician_id,
            "external_id": request.external_id,
            "demographics": dict(request.demographics),
            "conditions": list(request.conditions),
            "assigned_protocols": [],
            "sessions_completed": 0,
            "created_at": _now_iso(),
        }
        _patients[patient_id] = checked(record)
    return {"status": "created", "patient_id": patient_id}


@router.get("/patients/{patient_id}")
def get_patient(patient_id: str, http_request: Request) -> dict[str, Any]:
    """Return an owned patient record, or 404 when missing or foreign."""
    owner: str = http_request.state.user_id
    with _LOCK:
        patient = _require_patient(patient_id, owner)
    return dict(patient)


@router.get("/clinicians/{clinician_id}/patients")
def get_clinician_patients(clinician_id: str, http_request: Request) -> dict[str, Any]:
    """List summaries of caller-owned patients assigned to ``clinician_id``."""
    owner: str = http_request.state.user_id
    with _LOCK:
        items = [
            {
                "id": p["id"],
                "external_id": p["external_id"],
                "conditions": list(p["conditions"]),
                "assigned_protocols": list(p["assigned_protocols"]),
                "sessions_completed": p["sessions_completed"],
                "created_at": p["created_at"],
            }
            for p in _patients.values_for(owner)
            if p["clinician_id"] == clinician_id and _org_owner.get(p["organization_id"]) == owner
        ]
    return {"count": len(items), "patients": items}


@router.post("/patients/{patient_id}/protocols")
def assign_protocol(
    patient_id: str, request: AssignProtocolRequest, http_request: Request
) -> dict[str, Any]:
    """Idempotently assign a catalogued protocol template to an owned patient."""
    owner: str = http_request.state.user_id
    with _LOCK:
        patient = _patients.get(patient_id)
        if (
            patient is None
            or _org_owner.get(patient["organization_id"]) != owner
            or request.protocol_id not in _PROTOCOL_TEMPLATES
        ):
            raise HTTPException(400, "Could not assign protocol")
        if request.protocol_id not in patient["assigned_protocols"]:
            _patients[patient_id] = checked(
                {
                    **patient,
                    "assigned_protocols": [*patient["assigned_protocols"], request.protocol_id],
                }
            )
    return {"status": "assigned", "protocol_id": request.protocol_id}


@router.post("/patients/{patient_id}/sessions/complete")
def record_session(
    patient_id: str, request: RecordSessionRequest, http_request: Request
) -> dict[str, Any]:
    """Increment completed sessions and append outcome data with a server-owned timestamp."""
    owner: str = http_request.state.user_id
    with _LOCK:
        patient = _require_patient(patient_id, owner)
        outcomes = [
            *patient.get("session_outcomes", ()),
            {**request.outcome_data, "recorded_at": _now_iso()},
        ]
        _patients[patient_id] = checked(
            {
                **patient,
                "sessions_completed": patient["sessions_completed"] + 1,
                "session_outcomes": outcomes[-RECORDS_PER_ACCOUNT:],
            }
        )
    return {"status": "recorded"}


# -----------------------------------------------------------------------------
# Analytics
# -----------------------------------------------------------------------------


@router.get("/licenses/{license_id}/analytics")
def get_analytics(
    license_id: str,
    http_request: Request,
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
) -> dict[str, Any]:
    """Return clinician, patient, session and active-protocol totals for an owned licence."""
    owner: str = http_request.state.user_id
    with _LOCK:
        lic = _require_license(license_id, owner)
        org_id = lic["organization_id"]
        clinicians = [c for c in _clinicians.values_for(owner) if c["organization_id"] == org_id]
        patients = [p for p in _patients.values_for(owner) if p["organization_id"] == org_id]
        total_sessions = sum(p["sessions_completed"] for p in patients)
    return {
        "license_id": license_id,
        "organization_id": org_id,
        "tier": lic["tier"],
        "period_start": start_date,
        "period_end": end_date,
        "total_clinicians": len(clinicians),
        "total_patients": len(patients),
        "total_sessions": total_sessions,
        "active_protocols": sum(len(p["assigned_protocols"]) for p in patients),
    }


# -----------------------------------------------------------------------------
# Widgets
# -----------------------------------------------------------------------------


@router.get("/licenses/{license_id}/widgets/{widget_type}")
def get_widget_config(license_id: str, widget_type: str, http_request: Request) -> dict[str, Any]:
    """Return default widget configuration for an owned licence, enforcing tier/active gates."""
    owner: str = http_request.state.user_id
    wtype = _parse_enum(widget_type, WidgetType, "widget_type")
    with _LOCK:
        lic = _require_license(license_id, owner)
        branding_allowed = (
            _is_active_license(lic) and _TIER_FEATURES[lic["tier"]]["branding_allowed"]
        )
    if not branding_allowed and wtype == WidgetType.PATIENT_PORTAL:
        raise HTTPException(403, "Patient portal widget requires professional tier or higher")
    return {
        "license_id": license_id,
        "widget_type": wtype.value,
        "tier": lic["tier"],
        "config": {
            "container_id": f"ccw-{wtype.value}",
            "theme": "dark",
            "auto_init": True,
        },
    }


@router.post("/licenses/{license_id}/embed")
def generate_embed_code(
    license_id: str, request: GenerateEmbedRequest, http_request: Request
) -> dict[str, Any]:
    """Return HTML-escaped widget embed markup for an owned licence and validated container ID."""
    owner: str = http_request.state.user_id
    wtype = _parse_enum(request.widget_type, WidgetType, "widget_type")
    with _LOCK:
        _require_license(license_id, owner)
    safe_container = html.escape(request.container_id, quote=True)
    safe_license = html.escape(license_id, quote=True)
    code = (
        f'<div id="{safe_container}"></div>'
        f'<script src="https://cdn.ccw.app/sdk/v1/{wtype.value}.js"'
        f' data-license="{safe_license}"'
        f' data-container="{safe_container}"></script>'
    )
    return {
        "embed_code": code,
        "widget_type": wtype.value,
        "container_id": request.container_id,
    }


# -----------------------------------------------------------------------------
# Protocol templates
# -----------------------------------------------------------------------------


@router.get("/protocols")
def list_protocols(
    http_request: Request,
    license_id: str | None = Query(None),
    category: str | None = Query(None),
) -> dict[str, Any]:
    """List static SDK protocol templates filtered by optional ``category`` and active licence."""
    owner: str = http_request.state.user_id
    with _LOCK:
        is_premium_allowed = True
        if license_id is not None:
            lic = _require_license(license_id, owner)
            is_premium_allowed = (
                _is_active_license(lic) and _TIER_FEATURES[lic["tier"]]["premium_protocols"]
            )
    items: list[dict[str, Any]] = []
    for tpl in _PROTOCOL_TEMPLATES.values():
        if category is not None and tpl["category"] != category:
            continue
        if not is_premium_allowed and tpl["is_premium"]:
            continue
        items.append(dict(tpl))
    return {"count": len(items), "protocols": items}


@router.get("/protocols/{protocol_id}")
def get_protocol(protocol_id: str) -> dict[str, Any]:
    """Return one static SDK protocol template by identifier, or 404 when unknown."""
    with _LOCK:
        tpl = _PROTOCOL_TEMPLATES.get(protocol_id)
    if tpl is None:
        raise HTTPException(404, "Protocol not found")
    return dict(tpl)


# -----------------------------------------------------------------------------
# Documentation / catalogues
# -----------------------------------------------------------------------------


@router.get("/licenses/{license_id}/docs")
def get_api_documentation(license_id: str, http_request: Request) -> dict[str, Any]:
    """Return SDK API endpoint documentation and tier rate limit for an owned licence."""
    owner: str = http_request.state.user_id
    with _LOCK:
        lic = _require_license(license_id, owner)
    return {
        "license_id": license_id,
        "tier": lic["tier"],
        "base_url": "https://api.ccw.app/v3/sdk",
        "authentication": {
            "type": "API Key",
            "header": "X-CCW-API-Key + X-CCW-API-Secret",
        },
        "endpoints": [
            {"path": "/organizations", "methods": ["POST", "GET"]},
            {"path": "/clinicians", "methods": ["POST", "GET"]},
            {"path": "/patients", "methods": ["POST", "GET"]},
            {"path": "/protocols", "methods": ["GET"]},
        ],
        "rate_limit": _TIER_FEATURES[lic["tier"]]["api_rate_limit"],
    }


@router.get("/widget-types")
def list_widget_types() -> dict[str, Any]:
    """List the catalogue of embeddable white-label widget types."""
    return {
        "widget_types": [
            {"id": w.value, "name": w.value.replace("_", " ").title()} for w in WidgetType
        ]
    }


@router.get("/license-tiers")
def list_license_tiers() -> dict[str, Any]:
    """List all white-label SDK licence tiers and their feature quotas."""
    return {
        "tiers": [
            {"tier": tier, "features": dict(features)} for tier, features in _TIER_FEATURES.items()
        ]
    }


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s SDK organisations, branding, licences, clinicians, and patients."""
    removed = 0
    with _LOCK:
        for org_id in _org_owner.keys_for(user_id):
            del _org_owner[org_id]
            removed += int(_organizations.pop(org_id, None) is not None)
            removed += _remove_organisation_data(org_id, user_id)
    return removed
