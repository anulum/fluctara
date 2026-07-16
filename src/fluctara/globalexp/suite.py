# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Global Expansion Suite
"""Global expansion suite.

Regions, compliance, data residency, partners, regulatory docs, deployments.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class Region(StrEnum):
    NA_EAST = "na_east"
    NA_WEST = "na_west"
    EU_WEST = "eu_west"
    EU_CENTRAL = "eu_central"
    EU_NORTH = "eu_north"
    UK = "uk"
    ASIA_EAST = "asia_east"
    ASIA_SOUTH = "asia_south"
    ASIA_SOUTHEAST = "asia_southeast"
    OCEANIA = "oceania"
    LATAM = "latam"
    MIDDLE_EAST = "middle_east"


class ComplianceFramework(StrEnum):
    GDPR = "gdpr"
    HIPAA = "hipaa"
    PIPEDA = "pipeda"
    LGPD = "lgpd"
    PIPA = "pipa"
    PDPA = "pdpa"


class ResidencyTier(StrEnum):
    LOCAL = "local"
    REGIONAL = "regional"
    GLOBAL = "global"


class DocumentType(StrEnum):
    DPA = "dpa"
    CONSENT = "consent"
    BAA = "baa"
    PRIVACY_NOTICE = "privacy_notice"
    TERMS = "terms"


REGION_METADATA: dict[str, dict[str, Any]] = {
    Region.NA_EAST: {
        "display": "North America East",
        "timezone": "America/New_York",
        "frameworks": [ComplianceFramework.HIPAA],
    },
    Region.NA_WEST: {
        "display": "North America West",
        "timezone": "America/Los_Angeles",
        "frameworks": [ComplianceFramework.HIPAA],
    },
    Region.EU_WEST: {
        "display": "Europe West",
        "timezone": "Europe/Paris",
        "frameworks": [ComplianceFramework.GDPR],
    },
    Region.EU_CENTRAL: {
        "display": "Europe Central",
        "timezone": "Europe/Berlin",
        "frameworks": [ComplianceFramework.GDPR],
    },
    Region.EU_NORTH: {
        "display": "Europe North",
        "timezone": "Europe/Stockholm",
        "frameworks": [ComplianceFramework.GDPR],
    },
    Region.UK: {
        "display": "United Kingdom",
        "timezone": "Europe/London",
        "frameworks": [ComplianceFramework.GDPR],
    },
    Region.ASIA_EAST: {
        "display": "Asia East",
        "timezone": "Asia/Tokyo",
        "frameworks": [ComplianceFramework.PIPA],
    },
    Region.ASIA_SOUTH: {
        "display": "Asia South",
        "timezone": "Asia/Kolkata",
        "frameworks": [ComplianceFramework.PDPA],
    },
    Region.ASIA_SOUTHEAST: {
        "display": "Asia Southeast",
        "timezone": "Asia/Singapore",
        "frameworks": [ComplianceFramework.PDPA],
    },
    Region.OCEANIA: {"display": "Oceania", "timezone": "Australia/Sydney", "frameworks": []},
    Region.LATAM: {
        "display": "Latin America",
        "timezone": "America/Sao_Paulo",
        "frameworks": [ComplianceFramework.LGPD],
    },
    Region.MIDDLE_EAST: {
        "display": "Middle East",
        "timezone": "Asia/Dubai",
        "frameworks": [ComplianceFramework.PDPA],
    },
}

COMPLIANCE_INFO: dict[str, dict[str, Any]] = {
    ComplianceFramework.GDPR: {
        "name": "General Data Protection Regulation",
        "jurisdiction": "EU/EEA",
        "requirements": [
            "data_minimization",
            "right_to_erasure",
            "dpo_appointment",
            "breach_notification_72h",
            "consent_management",
            "dpia",
        ],
    },
    ComplianceFramework.HIPAA: {
        "name": "Health Insurance Portability and Accountability Act",
        "jurisdiction": "United States",
        "requirements": [
            "baa_required",
            "phi_encryption",
            "access_controls",
            "audit_logging",
            "breach_notification",
            "minimum_necessary",
        ],
    },
    ComplianceFramework.PIPEDA: {
        "name": "Personal Information Protection and Electronic Documents Act",
        "jurisdiction": "Canada",
        "requirements": [
            "consent_required",
            "purpose_limitation",
            "retention_limits",
            "breach_notification",
        ],
    },
    ComplianceFramework.LGPD: {
        "name": "Lei Geral de Protecao de Dados",
        "jurisdiction": "Brazil",
        "requirements": [
            "legal_basis",
            "data_subject_rights",
            "dpo_appointment",
            "international_transfer_rules",
        ],
    },
    ComplianceFramework.PIPA: {
        "name": "Personal Information Protection Act",
        "jurisdiction": "South Korea / Japan",
        "requirements": [
            "consent_required",
            "cross_border_transfer",
            "breach_notification",
            "data_retention_limits",
        ],
    },
    ComplianceFramework.PDPA: {
        "name": "Personal Data Protection Act",
        "jurisdiction": "Singapore / India / Southeast Asia",
        "requirements": [
            "consent_required",
            "purpose_limitation",
            "data_protection_officer",
            "breach_notification",
        ],
    },
}


@dataclass
class RegionConfig:
    region: str
    display_name: str
    timezone: str
    frameworks: list[str] = field(default_factory=list)
    enabled: bool = True


@dataclass
class ComplianceRequirement:
    framework: str
    name: str
    jurisdiction: str
    requirements: list[str] = field(default_factory=list)


@dataclass
class DataResidencyPolicy:
    policy_id: str
    region: str
    tier: str = ResidencyTier.LOCAL
    storage_location: str = ""
    replication_allowed: bool = False
    allowed_transfer_regions: list[str] = field(default_factory=list)
    created_at: str = ""


@dataclass
class RegionalPartner:
    partner_id: str
    region: str
    name: str
    contact_email: str = ""
    certified: bool = False
    certification_date: str | None = None
    services: list[str] = field(default_factory=list)
    created_at: str = ""


@dataclass
class RegulatoryDocument:
    doc_id: str
    region: str
    doc_type: str
    title: str
    version: str = "1.0"
    content_hash: str = ""
    effective_date: str = ""
    created_at: str = ""


@dataclass
class RegionDeployment:
    deployment_id: str
    region: str
    environment: str = "production"
    version: str = ""
    status: str = "pending"
    endpoint: str = ""
    deployed_at: str | None = None
    created_at: str = ""


class GlobalExpansionSuite(PersistentEngineMixin):
    """Global expansion suite: regions, compliance, residency, partners, deployments.

    Region and compliance-framework catalogues are static metadata served without
    storage. Residency policies, regional partners, regulatory documents and
    regional deployments are operational records persisted through
    :class:`~fluctara.db.persistent.PersistentEngineMixin` (engine ``"globalexp"``)
    so they survive a restart or redeploy; the ``db=None`` fallback keeps them in
    memory for tests and CLI use. These are platform-wide administrative records,
    not per-user data, so they carry no owner scoping.
    """

    _engine_name = "globalexp"

    def __init__(self, db: Session | None = None) -> None:
        self._init_persistent(db)

    # --- Regions ---

    def list_regions(self) -> list[dict[str, Any]]:
        result = []
        for r in Region:
            meta = REGION_METADATA[r]
            cfg = RegionConfig(
                region=r.value,
                display_name=meta["display"],
                timezone=meta["timezone"],
                frameworks=[f.value for f in meta["frameworks"]],
            )
            result.append(asdict(cfg))
        return result

    def get_region(self, region: str) -> dict[str, Any] | None:
        meta = REGION_METADATA.get(region)
        if not meta:
            return None
        cfg = RegionConfig(
            region=region,
            display_name=meta["display"],
            timezone=meta["timezone"],
            frameworks=[f.value for f in meta["frameworks"]],
        )
        return asdict(cfg)

    # --- Compliance ---

    def list_frameworks(self) -> list[dict[str, Any]]:
        result = []
        for fw in ComplianceFramework:
            info = COMPLIANCE_INFO[fw]
            cr = ComplianceRequirement(
                framework=fw.value,
                name=info["name"],
                jurisdiction=info["jurisdiction"],
                requirements=info["requirements"],
            )
            result.append(asdict(cr))
        return result

    def get_framework(self, framework: str) -> dict[str, Any] | None:
        info = COMPLIANCE_INFO.get(framework)
        if not info:
            return None
        cr = ComplianceRequirement(
            framework=framework,
            name=info["name"],
            jurisdiction=info["jurisdiction"],
            requirements=info["requirements"],
        )
        return asdict(cr)

    def get_region_frameworks(self, region: str) -> list[dict[str, Any] | None]:
        meta = REGION_METADATA.get(region)
        if not meta:
            return []
        return [self.get_framework(f.value) for f in meta["frameworks"]]

    # --- Data Residency ---

    def create_residency_policy(
        self,
        region: str,
        tier: str = ResidencyTier.LOCAL,
        storage_location: str = "",
        replication_allowed: bool = False,
        allowed_transfer_regions: list[str] | None = None,
    ) -> DataResidencyPolicy:
        pid = uuid.uuid4().hex[:12]
        policy = DataResidencyPolicy(
            policy_id=pid,
            region=region,
            tier=tier,
            storage_location=storage_location or f"{region}-primary",
            replication_allowed=replication_allowed,
            allowed_transfer_regions=allowed_transfer_regions or [],
            created_at=datetime.now(UTC).isoformat(),
        )
        self._store("residency", pid, asdict(policy))
        return policy

    def list_residency_policies(self, region: str | None = None) -> list[dict[str, Any]]:
        policies_iter = self._list_entities("residency", limit=1_000_000)
        policies_iter.sort(key=lambda p: p["created_at"])
        if region:
            policies_iter = [p for p in policies_iter if p["region"] == region]
        return policies_iter

    def get_residency_policy(self, policy_id: str) -> dict[str, Any] | None:
        return self._load("residency", policy_id)

    # --- Partners ---

    def add_partner(
        self,
        region: str,
        name: str,
        contact_email: str = "",
        certified: bool = False,
        services: list[str] | None = None,
    ) -> RegionalPartner:
        pid = uuid.uuid4().hex[:12]
        now = datetime.now(UTC).isoformat()
        partner = RegionalPartner(
            partner_id=pid,
            region=region,
            name=name,
            contact_email=contact_email,
            certified=certified,
            certification_date=now if certified else None,
            services=services or [],
            created_at=now,
        )
        self._store("partner", pid, asdict(partner))
        return partner

    def list_partners(self, region: str | None = None) -> list[dict[str, Any]]:
        partners_list = self._list_entities("partner", limit=1_000_000)
        partners_list.sort(key=lambda p: p["created_at"])
        if region:
            partners_list = [p for p in partners_list if p["region"] == region]
        return partners_list

    def get_partner(self, partner_id: str) -> dict[str, Any] | None:
        return self._load("partner", partner_id)

    def certify_partner(self, partner_id: str) -> RegionalPartner | None:
        def _certify(data: dict[str, Any]) -> dict[str, Any]:
            data["certified"] = True
            data["certification_date"] = datetime.now(UTC).isoformat()
            return data

        updated = self._mutate("partner", partner_id, _certify)
        return RegionalPartner(**updated) if updated is not None else None

    # --- Regulatory Documents ---

    def create_document(
        self,
        region: str,
        doc_type: str,
        title: str,
        version: str = "1.0",
        content_hash: str = "",
        effective_date: str = "",
    ) -> RegulatoryDocument:
        did = uuid.uuid4().hex[:12]
        doc = RegulatoryDocument(
            doc_id=did,
            region=region,
            doc_type=doc_type,
            title=title,
            version=version,
            content_hash=content_hash,
            effective_date=effective_date or datetime.now(UTC).date().isoformat(),
            created_at=datetime.now(UTC).isoformat(),
        )
        self._store("document", did, asdict(doc))
        return doc

    def list_documents(
        self, region: str | None = None, doc_type: str | None = None
    ) -> list[dict[str, Any]]:
        docs_list = self._list_entities("document", limit=1_000_000)
        docs_list.sort(key=lambda d: d["created_at"])
        if region:
            docs_list = [d for d in docs_list if d["region"] == region]
        if doc_type:
            docs_list = [d for d in docs_list if d["doc_type"] == doc_type]
        return docs_list

    def get_document(self, doc_id: str) -> dict[str, Any] | None:
        return self._load("document", doc_id)

    # --- Deployments ---

    def create_deployment(
        self, region: str, version: str, environment: str = "production", endpoint: str = ""
    ) -> RegionDeployment:
        did = uuid.uuid4().hex[:12]
        dep = RegionDeployment(
            deployment_id=did,
            region=region,
            environment=environment,
            version=version,
            status="pending",
            endpoint=endpoint or f"https://{region}.fluctara.io",
            created_at=datetime.now(UTC).isoformat(),
        )
        self._store("deployment", did, asdict(dep))
        return dep

    def activate_deployment(self, deployment_id: str) -> RegionDeployment | None:
        def _activate(data: dict[str, Any]) -> dict[str, Any]:
            data["status"] = "active"
            data["deployed_at"] = datetime.now(UTC).isoformat()
            return data

        updated = self._mutate("deployment", deployment_id, _activate)
        return RegionDeployment(**updated) if updated is not None else None

    def list_deployments(self, region: str | None = None) -> list[dict[str, Any]]:
        deps_list = self._list_entities("deployment", limit=1_000_000)
        deps_list.sort(key=lambda d: d["created_at"])
        if region:
            deps_list = [d for d in deps_list if d["region"] == region]
        return deps_list

    def get_deployment(self, deployment_id: str) -> dict[str, Any] | None:
        return self._load("deployment", deployment_id)
