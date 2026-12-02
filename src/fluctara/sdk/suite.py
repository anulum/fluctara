# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SDK Suite
"""White-label SDK suite: organizations, licenses, clinicians, patients, widgets.

The record types, tier catalogue and the stateless builders (:func:`new_license`,
:func:`build_embed_code`, :func:`widget_types`, :func:`protocols`) are shared by
the persistent store the ``/api/v1/sdk`` routes use
(:class:`fluctara.sdk.orm_store.ORMSDKSuiteStore`) and by :class:`SDKSuite`, the
in-memory reference implementation, which no route serves.
"""

from __future__ import annotations

import hmac
import html
import secrets
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from urllib.parse import quote, urlencode


class LicenseTier(StrEnum):
    """Names of the feature and seat-cap bundles in the SDK tier catalogue."""

    TRIAL = "trial"
    BASIC = "basic"
    PROFESSIONAL = "professional"
    ENTERPRISE = "enterprise"
    UNLIMITED = "unlimited"


class WidgetType(StrEnum):
    """Widget identifiers used by the SDK catalogue and embed builders."""

    SESSION_PLAYER = "session_player"
    QUICK_START = "quick_start"
    PROTOCOL_SELECTOR = "protocol_selector"
    BIOMETRICS_DISPLAY = "biometrics_display"
    PROGRESS_TRACKER = "progress_tracker"
    SCHEDULE_CALENDAR = "schedule_calendar"
    OUTCOMES_CHART = "outcomes_chart"
    PATIENT_LIST = "patient_list"


@dataclass
class LicenseFeatures:
    """Seat caps and optional capabilities attached to an issued licence."""

    max_clinicians: int
    max_patients: int
    custom_branding: bool
    api_access: bool
    white_label: bool
    analytics: bool
    priority_support: bool


TIER_FEATURES: dict[str, LicenseFeatures] = {
    "trial": LicenseFeatures(1, 5, False, False, False, False, False),
    "basic": LicenseFeatures(3, 50, False, True, False, True, False),
    "professional": LicenseFeatures(10, 200, True, True, True, True, False),
    "enterprise": LicenseFeatures(50, 2000, True, True, True, True, True),
    "unlimited": LicenseFeatures(999, 99999, True, True, True, True, True),
}


@dataclass
class BrandingConfig:
    """Default colours, logo URL, app name and font for SDK branding."""

    primary_color: str = "#6366f1"
    secondary_color: str = "#8b5cf6"
    logo_url: str = ""
    app_name: str = "Fluctara"
    font_family: str = "Inter"


@dataclass
class SDKLicense:
    """Issued organisation licence with feature values, credential and lifecycle dates."""

    license_id: str
    org_id: str
    tier: str
    features: dict[str, Any]
    api_key: str
    active: bool = True
    issued_at: str = ""
    expires_at: str | None = None


@dataclass
class Organization:
    """Registered organisation, current licence reference and branding values."""

    org_id: str
    name: str
    contact_email: str
    license_id: str
    branding: dict[str, Any] = field(default_factory=dict)
    created_at: str = ""


@dataclass
class Clinician:
    """Organisation clinician whose active flag determines seat use."""

    clinician_id: str
    org_id: str
    name: str
    email: str
    specialty: str = ""
    active: bool = True
    created_at: str = ""


@dataclass
class Patient:
    """Patient registration with its organisation, clinician and assigned protocols."""

    patient_id: str
    org_id: str
    clinician_id: str
    identifier: str
    protocol_ids: list[str] = field(default_factory=list)
    created_at: str = ""
    last_session_at: str | None = None


@dataclass
class UsageEvent:
    """Timestamped organisation event with a type and caller-supplied metadata."""

    event_id: str
    org_id: str
    event_type: str
    timestamp: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class WidgetConfig:
    """Organisation widget with its type, title and caller-supplied settings."""

    widget_id: str
    org_id: str
    widget_type: str
    title: str = ""
    config: dict[str, Any] = field(default_factory=dict)
    created_at: str = ""


_DEFAULT_PROTOCOLS = [
    dict(
        id="proto-focus",
        name="Focus Enhancement",
        category="cognitive",
        duration_minutes=25,
        target_hz=12.0,
    ),
    dict(
        id="proto-relax",
        name="Deep Relaxation",
        category="wellness",
        duration_minutes=30,
        target_hz=7.83,
    ),
    dict(
        id="proto-sleep",
        name="Sleep Induction",
        category="sleep",
        duration_minutes=45,
        target_hz=2.0,
    ),
    dict(
        id="proto-anxiety",
        name="Anxiety Relief",
        category="clinical",
        duration_minutes=20,
        target_hz=10.0,
    ),
    dict(
        id="proto-pain",
        name="Pain Management",
        category="clinical",
        duration_minutes=25,
        target_hz=6.0,
    ),
    dict(
        id="proto-meditation",
        name="Meditation Support",
        category="wellness",
        duration_minutes=30,
        target_hz=7.0,
    ),
]


def new_license(org_id: str, tier: str) -> SDKLicense:
    """Issue a licence for ``org_id`` at ``tier`` with a fresh ``sdk_`` API key.

    An unknown tier keeps its name but carries the ``trial`` features.
    """
    features = TIER_FEATURES.get(tier, TIER_FEATURES["trial"])
    return SDKLicense(
        license_id=uuid.uuid4().hex[:12],
        org_id=org_id,
        tier=tier,
        features=asdict(features),
        api_key=f"sdk_{secrets.token_hex(16)}",
        issued_at=datetime.now(UTC).isoformat(),
    )


def build_embed_code(widget_id: str, widget_type: str, api_key: str) -> dict[str, Any]:
    """Build HTML and iframe embed snippets for a widget, escaping attribute values.

    Attribute values are HTML-escaped and the iframe query string is percent-encoded
    so caller-controlled widget fields cannot break out of HTML attributes or URLs.
    """
    safe_wid = html.escape(widget_id, quote=True)
    safe_type = html.escape(widget_type, quote=True)
    safe_key = html.escape(api_key, quote=True)
    iframe_src = html.escape(
        f"https://sdk.fluctara.com/v1/embed/{quote(widget_id, safe='')}"
        f"?{urlencode({'key': api_key}, quote_via=quote)}",
        quote=True,
    )
    return {
        "widget_id": widget_id,
        "html": (
            f'<div id="fluctara-widget-{safe_wid}" '
            f'data-type="{safe_type}" '
            f'data-key="{safe_key}"></div>\n'
            f'<script src="https://sdk.fluctara.com/v1/widget.js"></script>'
        ),
        "iframe": (
            f'<iframe src="{iframe_src}" width="400" height="300" frameborder="0"></iframe>'
        ),
    }


def widget_types() -> list[dict[str, Any]]:
    """Return the embeddable widget types with display names."""
    return [{"type": wt.value, "name": wt.value.replace("_", " ").title()} for wt in WidgetType]


def protocols() -> list[dict[str, Any]]:
    """Return shallow copies of the built-in SDK protocol summaries."""
    return [dict(p) for p in _DEFAULT_PROTOCOLS]


def protocol(protocol_id: str) -> dict[str, Any] | None:
    """Return a copy of the built-in protocol matching ``protocol_id``, or ``None``."""
    for p in _DEFAULT_PROTOCOLS:
        if p["id"] == protocol_id:
            return dict(p)
    return None


class SDKSuite:
    """In-memory reference implementation of the white-label SDK suite.

    No route serves it: ``/api/v1/sdk`` uses the persistent, owner-scoped
    :class:`fluctara.sdk.orm_store.ORMSDKSuiteStore`.
    """

    def __init__(self) -> None:
        """Start an empty suite with process-local records and event history."""
        self._organizations: dict[str, Organization] = {}
        self._licenses: dict[str, SDKLicense] = {}
        self._clinicians: dict[str, Clinician] = {}
        self._patients: dict[str, Patient] = {}
        self._usage_events: list[UsageEvent] = []
        self._widgets: dict[str, WidgetConfig] = {}

    # --- Organizations ---

    def register_organization(
        self,
        name: str,
        contact_email: str,
        tier: str = "trial",
        branding: dict[str, Any] | None = None,
    ) -> Organization:
        """Register the organisation and issue its first licence.

        An empty or absent branding mapping selects the built-in defaults.
        """
        oid = uuid.uuid4().hex[:12]
        lic = self._create_license(oid, tier)
        org = Organization(
            org_id=oid,
            name=name,
            contact_email=contact_email,
            license_id=lic.license_id,
            branding=branding or asdict(BrandingConfig()),
            created_at=datetime.now(UTC).isoformat(),
        )
        self._organizations[oid] = org
        return org

    def get_organization(self, org_id: str) -> dict[str, Any] | None:
        """Return a copy of the registered organisation, or ``None`` if unknown."""
        o = self._organizations.get(org_id)
        return asdict(o) if o else None

    def list_organizations(self) -> list[dict[str, Any]]:
        """Return copies of all registered organisations in this suite."""
        return [asdict(o) for o in self._organizations.values()]

    def update_branding(self, org_id: str, branding: dict[str, Any]) -> dict[str, Any] | None:
        """Merge the supplied settings into existing branding, or return ``None``."""
        o = self._organizations.get(org_id)
        if not o:
            return None
        o.branding.update(branding)
        return o.branding

    # --- Licenses ---

    def _create_license(self, org_id: str, tier: str) -> SDKLicense:
        lic = new_license(org_id, tier)
        self._licenses[lic.license_id] = lic
        return lic

    def get_license(self, org_id: str) -> dict[str, Any] | None:
        """Return a copy of the organisation's current licence, or ``None`` if absent."""
        o = self._organizations.get(org_id)
        if not o:
            return None
        lic = self._licenses.get(o.license_id)
        return asdict(lic) if lic else None

    def upgrade_license(self, org_id: str, new_tier: str) -> SDKLicense | None:
        """Replace the organisation's licence and deactivate its previous key."""
        o = self._organizations.get(org_id)
        if not o:
            return None
        old_lic = self._licenses.get(o.license_id)
        if old_lic:
            old_lic.active = False
        new_lic = self._create_license(org_id, new_tier)
        o.license_id = new_lic.license_id
        return new_lic

    def validate_api_key(self, api_key: str) -> dict[str, Any]:
        """Validate ``api_key`` in constant time against active organisation licences."""
        candidate = api_key.encode("utf-8")
        for lic in self._licenses.values():
            if lic.active and hmac.compare_digest(lic.api_key.encode("utf-8"), candidate):
                org = self._organizations.get(lic.org_id)
                return {
                    "valid": True,
                    "org_id": lic.org_id,
                    "tier": lic.tier,
                    "org_name": org.name if org else "",
                }
        return {"valid": False}

    # --- Clinicians ---

    def add_clinician(
        self, org_id: str, name: str, email: str, specialty: str = ""
    ) -> Clinician | None:
        """Register an active clinician within the organisation's licence cap.

        Return ``None`` when the organisation is unknown or its active seats
        have reached the cap.
        """
        if org_id not in self._organizations:
            return None
        lic = self.get_license(org_id)
        if lic:
            current = sum(1 for c in self._clinicians.values() if c.org_id == org_id and c.active)
            if current >= lic["features"]["max_clinicians"]:
                return None
        cid = uuid.uuid4().hex[:12]
        c = Clinician(
            clinician_id=cid,
            org_id=org_id,
            name=name,
            email=email,
            specialty=specialty,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._clinicians[cid] = c
        return c

    def list_clinicians(self, org_id: str) -> list[dict[str, Any]]:
        """Return copies of active and inactive clinicians in the organisation."""
        return [asdict(c) for c in self._clinicians.values() if c.org_id == org_id]

    def deactivate_clinician(self, clinician_id: str) -> Clinician | None:
        """Release the clinician's active seat while retaining the registration."""
        c = self._clinicians.get(clinician_id)
        if c:
            c.active = False
        return c

    def get_clinician_org(self, clinician_id: str) -> str | None:
        """Return the org_id owning ``clinician_id``, or None if unknown.

        Lets the route layer resolve a clinician to its tenant root so it can
        enforce ownership before acting on a clinician addressed only by id.
        """
        c = self._clinicians.get(clinician_id)
        return c.org_id if c else None

    # --- Patients ---

    def add_patient(
        self, org_id: str, clinician_id: str, identifier: str, protocol_ids: list[str] | None = None
    ) -> Patient | None:
        """Enrol a patient under an active clinician belonging to ``org_id``, within tier limits.

        Returns ``None`` if the organisation does not exist, the clinician is unknown, belongs to
        another organisation, or is deactivated, or the licence patient cap has been reached.
        """
        if org_id not in self._organizations:
            return None
        clinician = self._clinicians.get(clinician_id)
        if clinician is None or clinician.org_id != org_id or not clinician.active:
            return None
        lic = self.get_license(org_id)
        if lic:
            current = sum(1 for p in self._patients.values() if p.org_id == org_id)
            if current >= lic["features"]["max_patients"]:
                return None
        pid = uuid.uuid4().hex[:12]
        p = Patient(
            patient_id=pid,
            org_id=org_id,
            clinician_id=clinician_id,
            identifier=identifier,
            protocol_ids=list(protocol_ids) if protocol_ids else [],
            created_at=datetime.now(UTC).isoformat(),
        )
        self._patients[pid] = p
        return p

    def list_patients(self, org_id: str, clinician_id: str | None = None) -> list[dict[str, Any]]:
        """Return copies of the organisation's patients, with an optional clinician filter."""
        items = [p for p in self._patients.values() if p.org_id == org_id]
        if clinician_id:
            items = [p for p in items if p.clinician_id == clinician_id]
        return [asdict(p) for p in items]

    def assign_protocol(self, patient_id: str, protocol_id: str) -> Patient | None:
        """Append a protocol once to the patient's list, or return ``None`` if absent."""
        p = self._patients.get(patient_id)
        if not p:
            return None
        if protocol_id not in p.protocol_ids:
            p.protocol_ids.append(protocol_id)
        return p

    def get_patient_org(self, patient_id: str) -> str | None:
        """Return the org_id owning ``patient_id``, or None if unknown.

        Lets the route layer resolve a patient to its tenant root so it can
        enforce ownership before acting on a patient addressed only by id.
        """
        p = self._patients.get(patient_id)
        return p.org_id if p else None

    # --- Usage analytics ---

    def record_usage(
        self, org_id: str, event_type: str, metadata: dict[str, Any] | None = None
    ) -> UsageEvent:
        """Append a UTC-stamped event and return the recorded value."""
        evt = UsageEvent(
            event_id=uuid.uuid4().hex[:12],
            org_id=org_id,
            event_type=event_type,
            timestamp=datetime.now(UTC).isoformat(),
            metadata=metadata or {},
        )
        self._usage_events.append(evt)
        return evt

    def get_usage_summary(self, org_id: str) -> dict[str, Any]:
        """Count events by type, active clinicians and patients in the organisation."""
        events = [e for e in self._usage_events if e.org_id == org_id]
        by_type: dict[str, int] = {}
        for e in events:
            by_type[e.event_type] = by_type.get(e.event_type, 0) + 1
        return {
            "org_id": org_id,
            "total_events": len(events),
            "by_type": by_type,
            "clinician_count": sum(
                1 for c in self._clinicians.values() if c.org_id == org_id and c.active
            ),
            "patient_count": sum(1 for p in self._patients.values() if p.org_id == org_id),
        }

    # --- Widgets ---

    def create_widget(
        self, org_id: str, widget_type: str, title: str = "", config: dict[str, Any] | None = None
    ) -> WidgetConfig | None:
        """Register a widget for a known organisation, deriving its title if empty."""
        if org_id not in self._organizations:
            return None
        wid = uuid.uuid4().hex[:12]
        w = WidgetConfig(
            widget_id=wid,
            org_id=org_id,
            widget_type=widget_type,
            title=title or widget_type.replace("_", " ").title(),
            config=config or {},
            created_at=datetime.now(UTC).isoformat(),
        )
        self._widgets[wid] = w
        return w

    def list_widgets(self, org_id: str) -> list[dict[str, Any]]:
        """Return copies of the organisation's registered widget settings."""
        return [asdict(w) for w in self._widgets.values() if w.org_id == org_id]

    def get_widget_org(self, widget_id: str) -> str | None:
        """Return the org_id owning ``widget_id``, or None if unknown.

        Lets the route layer resolve a widget to its tenant root so it can
        enforce ownership before returning an embed code that carries the
        organisation's API key.
        """
        w = self._widgets.get(widget_id)
        return w.org_id if w else None

    def get_widget_types(self) -> list[dict[str, Any]]:
        """Return the shared widget catalogue with its display names."""
        return widget_types()

    def generate_embed_code(self, widget_id: str) -> dict[str, Any] | None:
        """Build the embed snippets for ``widget_id``, or ``None`` when it is unknown."""
        w = self._widgets.get(widget_id)
        if not w:
            return None
        org = self._organizations.get(w.org_id)
        api_key = ""
        if org:
            lic = self._licenses.get(org.license_id)
            api_key = lic.api_key if lic else ""
        return build_embed_code(widget_id, w.widget_type, api_key)

    # --- Protocols ---

    def list_protocols(self) -> list[dict[str, Any]]:
        """Return shallow copies of the built-in SDK protocol summaries."""
        return protocols()

    def get_protocol(self, protocol_id: str) -> dict[str, Any] | None:
        """Return a copy of the built-in protocol matching ``protocol_id``, or ``None``."""
        return protocol(protocol_id)
