# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research Collab Suite
"""Research collaboration suite: DSAs, access requests, comments, datasets, sites, activity."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class DSAStatus(StrEnum):
    DRAFT = "draft"
    PENDING_REVIEW = "pending_review"
    ACTIVE = "active"
    EXPIRED = "expired"
    REVOKED = "revoked"


class AccessRequestStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"
    REVOKED = "revoked"


class SiteStatus(StrEnum):
    PLANNING = "planning"
    RECRUITING = "recruiting"
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    WITHDRAWN = "withdrawn"


class ActivityType(StrEnum):
    DSA_CREATED = "dsa_created"
    DSA_ACTIVATED = "dsa_activated"
    DSA_EXPIRED = "dsa_expired"
    DSA_REVOKED = "dsa_revoked"
    ACCESS_REQUESTED = "access_requested"
    ACCESS_APPROVED = "access_approved"
    ACCESS_DENIED = "access_denied"
    COMMENT_ADDED = "comment_added"
    DATASET_PUBLISHED = "dataset_published"
    SITE_ADDED = "site_added"
    SITE_STATUS_CHANGED = "site_status_changed"
    ENROLLMENT_UPDATED = "enrollment_updated"


@dataclass
class DataSharingAgreement:
    dsa_id: str
    study_id: str
    title: str
    parties: list[str]
    status: str = DSAStatus.DRAFT
    data_types: list[str] = field(default_factory=list)
    purpose: str = ""
    expires_at: str | None = None
    created_at: str = ""
    updated_at: str = ""


@dataclass
class AccessRequest:
    request_id: str
    dsa_id: str
    requester: str
    justification: str
    status: str = AccessRequestStatus.PENDING
    reviewer: str | None = None
    review_note: str = ""
    requested_at: str = ""
    reviewed_at: str | None = None


@dataclass
class Comment:
    comment_id: str
    study_id: str
    author: str
    body: str
    parent_id: str | None = None
    created_at: str = ""


@dataclass
class DatasetVersion:
    version_id: str
    dataset_id: str
    version_tag: str
    record_count: int = 0
    size_bytes: int = 0
    sha256: str = ""
    doi: str | None = None
    published_by: str = ""
    published_at: str = ""


@dataclass
class SiteCoordination:
    site_id: str
    study_id: str
    name: str
    institution: str
    pi_name: str
    status: str = SiteStatus.PLANNING
    target_enrollment: int = 0
    current_enrollment: int = 0
    created_at: str = ""


@dataclass
class ActivityEntry:
    entry_id: str
    study_id: str
    activity_type: str
    actor: str
    summary: str
    resource_id: str = ""
    timestamp: str = ""


class ResearchCollabSuite:
    """In-memory research collaboration: DSAs, access requests, datasets, sites, activity."""

    def __init__(self) -> None:
        self._dsas: dict[str, DataSharingAgreement] = {}
        self._access_requests: dict[str, AccessRequest] = {}
        self._comments: dict[str, list[Comment]] = {}
        self._datasets: dict[str, list[DatasetVersion]] = {}
        self._sites: dict[str, SiteCoordination] = {}
        self._activity: list[ActivityEntry] = []

    # --- DSA ---

    def create_dsa(
        self,
        study_id: str,
        title: str,
        parties: list[str],
        data_types: list[str] | None = None,
        purpose: str = "",
        expires_at: str | None = None,
    ) -> DataSharingAgreement:
        did = uuid.uuid4().hex[:12]
        now = datetime.now(UTC).isoformat()
        dsa = DataSharingAgreement(
            dsa_id=did,
            study_id=study_id,
            title=title,
            parties=parties,
            data_types=data_types or [],
            purpose=purpose,
            expires_at=expires_at,
            created_at=now,
            updated_at=now,
        )
        self._dsas[did] = dsa
        self._emit(
            study_id,
            ActivityType.DSA_CREATED,
            parties[0] if parties else "system",
            f"DSA '{title}' created",
            did,
        )
        return dsa

    def get_dsa(self, dsa_id: str) -> dict[str, Any] | None:
        d = self._dsas.get(dsa_id)
        return asdict(d) if d else None

    def list_dsas(self, study_id: str | None = None) -> list[dict[str, Any]]:
        items = list(self._dsas.values())
        if study_id:
            items = [d for d in items if d.study_id == study_id]
        return [asdict(d) for d in items]

    def activate_dsa(self, dsa_id: str) -> DataSharingAgreement | None:
        d = self._dsas.get(dsa_id)
        if not d or d.status not in (DSAStatus.DRAFT, DSAStatus.PENDING_REVIEW):
            return None
        d.status = DSAStatus.ACTIVE
        d.updated_at = datetime.now(UTC).isoformat()
        self._emit(
            d.study_id, ActivityType.DSA_ACTIVATED, "system", f"DSA '{d.title}' activated", dsa_id
        )
        return d

    def revoke_dsa(self, dsa_id: str, actor: str = "system") -> DataSharingAgreement | None:
        d = self._dsas.get(dsa_id)
        if not d or d.status == DSAStatus.REVOKED:
            return None
        d.status = DSAStatus.REVOKED
        d.updated_at = datetime.now(UTC).isoformat()
        self._emit(d.study_id, ActivityType.DSA_REVOKED, actor, f"DSA '{d.title}' revoked", dsa_id)
        return d

    # --- Access Requests ---

    def request_access(
        self, dsa_id: str, requester: str, justification: str
    ) -> AccessRequest | None:
        if dsa_id not in self._dsas:
            return None
        rid = uuid.uuid4().hex[:12]
        req = AccessRequest(
            request_id=rid,
            dsa_id=dsa_id,
            requester=requester,
            justification=justification,
            requested_at=datetime.now(UTC).isoformat(),
        )
        self._access_requests[rid] = req
        dsa = self._dsas[dsa_id]
        self._emit(
            dsa.study_id,
            ActivityType.ACCESS_REQUESTED,
            requester,
            f"Access requested on DSA '{dsa.title}'",
            rid,
        )
        return req

    def review_access(
        self, request_id: str, approved: bool, reviewer: str = "admin", note: str = ""
    ) -> AccessRequest | None:
        req = self._access_requests.get(request_id)
        if not req or req.status != AccessRequestStatus.PENDING:
            return None
        req.status = AccessRequestStatus.APPROVED if approved else AccessRequestStatus.DENIED
        req.reviewer = reviewer
        req.review_note = note
        req.reviewed_at = datetime.now(UTC).isoformat()
        dsa = self._dsas.get(req.dsa_id)
        study_id = dsa.study_id if dsa else ""
        atype = ActivityType.ACCESS_APPROVED if approved else ActivityType.ACCESS_DENIED
        self._emit(
            study_id,
            atype,
            reviewer,
            f"Access {'approved' if approved else 'denied'} for {req.requester}",
            request_id,
        )
        return req

    def list_access_requests(self, dsa_id: str | None = None) -> list[dict[str, Any]]:
        items = list(self._access_requests.values())
        if dsa_id:
            items = [r for r in items if r.dsa_id == dsa_id]
        return [asdict(r) for r in items]

    # --- Comments ---

    def add_comment(
        self, study_id: str, author: str, body: str, parent_id: str | None = None
    ) -> Comment:
        cid = uuid.uuid4().hex[:12]
        c = Comment(
            comment_id=cid,
            study_id=study_id,
            author=author,
            body=body,
            parent_id=parent_id,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._comments.setdefault(study_id, []).append(c)
        self._emit(study_id, ActivityType.COMMENT_ADDED, author, f"Comment by {author}", cid)
        return c

    def list_comments(self, study_id: str) -> list[dict[str, Any]]:
        return [asdict(c) for c in self._comments.get(study_id, [])]

    def get_thread(self, study_id: str, parent_id: str) -> list[dict[str, Any]]:
        return [
            asdict(c)
            for c in self._comments.get(study_id, [])
            if c.parent_id == parent_id or c.comment_id == parent_id
        ]

    # --- Datasets ---

    def publish_dataset_version(
        self,
        dataset_id: str,
        version_tag: str,
        record_count: int = 0,
        size_bytes: int = 0,
        content_hash: str = "",
        published_by: str = "",
    ) -> DatasetVersion:
        vid = uuid.uuid4().hex[:12]
        sha = (
            content_hash or hashlib.sha256(f"{dataset_id}:{version_tag}:{vid}".encode()).hexdigest()
        )
        doi_placeholder = f"10.xxxx/fluctara.{dataset_id}.{version_tag}"
        v = DatasetVersion(
            version_id=vid,
            dataset_id=dataset_id,
            version_tag=version_tag,
            record_count=record_count,
            size_bytes=size_bytes,
            sha256=sha,
            doi=doi_placeholder,
            published_by=published_by,
            published_at=datetime.now(UTC).isoformat(),
        )
        self._datasets.setdefault(dataset_id, []).append(v)
        self._emit(
            "",
            ActivityType.DATASET_PUBLISHED,
            published_by,
            f"Dataset {dataset_id} v{version_tag} published",
            vid,
        )
        return v

    def list_dataset_versions(self, dataset_id: str) -> list[dict[str, Any]]:
        return [asdict(v) for v in self._datasets.get(dataset_id, [])]

    def get_dataset_version(self, dataset_id: str, version_tag: str) -> dict[str, Any] | None:
        for v in self._datasets.get(dataset_id, []):
            if v.version_tag == version_tag:
                return asdict(v)
        return None

    # --- Sites ---

    def add_site(
        self, study_id: str, name: str, institution: str, pi_name: str, target_enrollment: int = 0
    ) -> SiteCoordination:
        sid = uuid.uuid4().hex[:12]
        site = SiteCoordination(
            site_id=sid,
            study_id=study_id,
            name=name,
            institution=institution,
            pi_name=pi_name,
            target_enrollment=target_enrollment,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._sites[sid] = site
        self._emit(study_id, ActivityType.SITE_ADDED, pi_name, f"Site '{name}' added to study", sid)
        return site

    def update_site_status(self, site_id: str, status: str) -> SiteCoordination | None:
        s = self._sites.get(site_id)
        if not s:
            return None
        s.status = status
        self._emit(
            s.study_id,
            ActivityType.SITE_STATUS_CHANGED,
            "system",
            f"Site '{s.name}' status changed to {status}",
            site_id,
        )
        return s

    def update_enrollment(self, site_id: str, count: int) -> SiteCoordination | None:
        s = self._sites.get(site_id)
        if not s:
            return None
        s.current_enrollment = count
        self._emit(
            s.study_id,
            ActivityType.ENROLLMENT_UPDATED,
            "system",
            f"Site '{s.name}' enrollment: {count}/{s.target_enrollment}",
            site_id,
        )
        return s

    def list_sites(self, study_id: str | None = None) -> list[dict[str, Any]]:
        items = list(self._sites.values())
        if study_id:
            items = [s for s in items if s.study_id == study_id]
        return [asdict(s) for s in items]

    def get_site(self, site_id: str) -> dict[str, Any] | None:
        s = self._sites.get(site_id)
        return asdict(s) if s else None

    # --- Activity Feed ---

    def _emit(
        self, study_id: str, activity_type: str, actor: str, summary: str, resource_id: str = ""
    ) -> None:
        self._activity.append(
            ActivityEntry(
                entry_id=uuid.uuid4().hex[:12],
                study_id=study_id,
                activity_type=activity_type,
                actor=actor,
                summary=summary,
                resource_id=resource_id,
                timestamp=datetime.now(UTC).isoformat(),
            )
        )

    def get_activity_feed(
        self, study_id: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        entries = self._activity
        if study_id:
            entries = [e for e in entries if e.study_id == study_id]
        return [asdict(e) for e in entries[-limit:]]
