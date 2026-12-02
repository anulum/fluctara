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
    """Lifecycle labels for a research data-sharing agreement."""

    DRAFT = "draft"
    PENDING_REVIEW = "pending_review"
    ACTIVE = "active"
    EXPIRED = "expired"
    REVOKED = "revoked"


class AccessRequestStatus(StrEnum):
    """Decision labels for a request to access data under an agreement."""

    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"
    REVOKED = "revoked"


class SiteStatus(StrEnum):
    """Operational labels for a participating research site."""

    PLANNING = "planning"
    RECRUITING = "recruiting"
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    WITHDRAWN = "withdrawn"


class ActivityType(StrEnum):
    """Identifiers used to classify entries in the collaboration activity feed."""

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
    """Record the parties, declared data types and purpose of a study agreement.

    Attributes
    ----------
    dsa_id : str
        Agreement identifier.
    study_id : str
        Study this agreement belongs to.
    title : str
        Display title.
    parties : list of str
        Participant identifiers supplied when the agreement was created.
    status : str
        Current lifecycle label. New agreements start in draft.
    data_types : list of str
        Data categories covered by the agreement.
    purpose : str
        Declared purpose for sharing the data.
    expires_at : str or None
        Optional expiry metadata supplied by the caller.
    created_at, updated_at : str
        ISO 8601 UTC timestamps assigned by the suite.
    """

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
    """Record a request against an agreement and its review decision.

    Attributes
    ----------
    request_id, dsa_id : str
        Request and referenced agreement identifiers.
    requester : str
        Actor who submitted the request.
    justification : str
        Reason supplied by the requester.
    status : str
        Current review label. New requests start pending.
    reviewer : str or None
        Actor recorded when a decision is made.
    review_note : str
        Explanation supplied with the decision.
    requested_at : str
        Submission timestamp in ISO 8601 UTC.
    reviewed_at : str or None
        Review timestamp in ISO 8601 UTC when a decision was recorded.
    """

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
    """A study comment that can point to a parent by identifier.

    Attributes
    ----------
    comment_id, study_id : str
        Comment and owning study identifiers.
    author, body : str
        Recorded author and message text.
    parent_id : str or None
        Identifier supplied for a reply. A top-level comment has no parent.
    created_at : str
        Creation timestamp in ISO 8601 UTC.
    """

    comment_id: str
    study_id: str
    author: str
    body: str
    parent_id: str | None = None
    created_at: str = ""


@dataclass
class DatasetVersion:
    """Describe a version registered in the in-memory dataset catalogue.

    Attributes
    ----------
    version_id, dataset_id, version_tag : str
        Generated version identifier, dataset identifier and caller's tag.
    record_count, size_bytes : int
        Caller-supplied number of records and size in bytes.
    sha256 : str
        Supplied content digest or a generated digest of the record identifiers.
    doi : str or None
        Local DOI placeholder, when populated by the publisher method.
    published_by, published_at : str
        Recorded publisher and publication timestamp in ISO 8601 UTC.
    """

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
    """Track participation and enrolment for one site in one study.

    Attributes
    ----------
    site_id, study_id : str
        Site and study identifiers.
    name, institution, pi_name : str
        Site name, institution and principal investigator.
    status : str
        Operational label. New in-memory sites start in planning.
    target_enrollment, current_enrollment : int
        Planned and recorded participant counts.
    created_at : str
        Creation timestamp in ISO 8601 UTC.
    """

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
    """Record an in-memory collaboration event and the affected resource.

    Attributes
    ----------
    entry_id, study_id : str
        Event and study identifiers. Dataset publication uses an empty study ID.
    activity_type : str
        Event label from the collaboration vocabulary.
    actor, summary : str
        Recorded actor and human-readable description.
    resource_id : str
        Identifier of the record affected by the event.
    timestamp : str
        Event timestamp in ISO 8601 UTC.
    """

    entry_id: str
    study_id: str
    activity_type: str
    actor: str
    summary: str
    resource_id: str = ""
    timestamp: str = ""


class ResearchCollabSuite:
    """Keep study agreements, comments, datasets, sites and activity in memory.

    Callers enforce authorisation before invoking the store. Successful writes
    return the stored record. Lookups and listings return snapshots.
    """

    def __init__(self) -> None:
        """Start with an empty collaboration store and activity feed."""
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
        """Create a draft agreement and record its creation in the study feed.

        Parameters
        ----------
        study_id, title : str
            Study identifier and agreement title.
        parties : list of str
            Participant identifiers. Activity records the first party or, for
            an empty list, the system actor.
        data_types : list of str or None, optional
            Data categories covered by the agreement.
        purpose : str, optional
            Declared purpose of the agreement.
        expires_at : str or None, optional
            Expiry metadata to keep with the agreement.

        Returns
        -------
        DataSharingAgreement
            Stored draft with a new ID and UTC timestamps.
        """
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
        """Return an agreement snapshot by identifier.

        Parameters
        ----------
        dsa_id : str
            Agreement identifier.

        Returns
        -------
        dict or None
            Agreement fields, or None if the identifier is absent.
        """
        d = self._dsas.get(dsa_id)
        return asdict(d) if d else None

    def list_dsas(self, study_id: str | None = None) -> list[dict[str, Any]]:
        """List agreement snapshots in creation order.

        Parameters
        ----------
        study_id : str or None, optional
            Restrict results to this study when supplied and nonempty.

        Returns
        -------
        list of dict
            Agreement snapshots for the selected studies.
        """
        items = list(self._dsas.values())
        if study_id:
            items = [d for d in items if d.study_id == study_id]
        return [asdict(d) for d in items]

    def activate_dsa(self, dsa_id: str) -> DataSharingAgreement | None:
        """Activate a draft or pending-review agreement and record the transition.

        Parameters
        ----------
        dsa_id : str
            Agreement identifier.

        Returns
        -------
        DataSharingAgreement or None
            The stored active agreement, or None for an absent agreement or a
            status outside draft and pending review.
        """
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
        """Revoke an agreement and record the actor in the study feed.

        Parameters
        ----------
        dsa_id, actor : str
            Agreement identifier and activity actor. The actor defaults to system.

        Returns
        -------
        DataSharingAgreement or None
            The stored revoked agreement, or None if absent or already revoked.
        """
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
        """Store a pending access request against an existing agreement.

        Parameters
        ----------
        dsa_id, requester, justification : str
            Agreement identifier, requesting actor and reason for the request.

        Returns
        -------
        AccessRequest or None
            The new pending request, or None if the agreement is absent.
        """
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
        """Record a decision and emit the associated activity for a pending request.

        Parameters
        ----------
        request_id : str
            Access request identifier.
        approved : bool
            Select approval when true and denial when false.
        reviewer, note : str, optional
            Recorded reviewer and explanation. The reviewer defaults to admin.

        Returns
        -------
        AccessRequest or None
            The updated request, or None for a missing or previously decided request.
        """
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
        """List access request snapshots in submission order.

        Parameters
        ----------
        dsa_id : str or None, optional
            Restrict results to this agreement when supplied and nonempty.

        Returns
        -------
        list of dict
            Matching access request snapshots.
        """
        items = list(self._access_requests.values())
        if dsa_id:
            items = [r for r in items if r.dsa_id == dsa_id]
        return [asdict(r) for r in items]

    # --- Comments ---

    def add_comment(
        self, study_id: str, author: str, body: str, parent_id: str | None = None
    ) -> Comment:
        """Append a study comment and emit a comment activity entry.

        Parameters
        ----------
        study_id, author, body : str
            Study identifier, recorded author and message text.
        parent_id : str or None, optional
            Supplied parent identifier for a reply.

        Returns
        -------
        Comment
            Stored comment with a new identifier and UTC creation timestamp.
        """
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
        """List the comments in one study in insertion order.

        Parameters
        ----------
        study_id : str
            Study identifier.

        Returns
        -------
        list of dict
            Comment snapshots. A study with no comments yields an empty list.
        """
        return [asdict(c) for c in self._comments.get(study_id, [])]

    def get_thread(self, study_id: str, parent_id: str) -> list[dict[str, Any]]:
        """Return the identified comment and its direct replies in one study.

        Parameters
        ----------
        study_id, parent_id : str
            Study identifier and identifier of the thread's root comment.

        Returns
        -------
        list of dict
            Matching comment snapshots in insertion order, including the root
            when present.
        """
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
        """Register dataset version metadata and emit a dataset activity entry.

        Parameters
        ----------
        dataset_id, version_tag : str
            Dataset identifier and the caller's version tag.
        record_count, size_bytes : int, optional
            Declared record count and size in bytes.
        content_hash : str, optional
            Stored digest when nonempty. An empty value uses the SHA-256 digest
            of the dataset ID, tag and generated version ID joined by colons.
        published_by : str, optional
            Actor recorded with the version and activity.

        Returns
        -------
        DatasetVersion
            Stored version metadata with a local DOI placeholder.
        """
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
        """List registered versions of one dataset in publication order.

        Parameters
        ----------
        dataset_id : str
            Dataset identifier.

        Returns
        -------
        list of dict
            Version snapshots for the dataset.
        """
        return [asdict(v) for v in self._datasets.get(dataset_id, [])]

    def get_dataset_version(self, dataset_id: str, version_tag: str) -> dict[str, Any] | None:
        """Find the earliest registered version with a matching tag.

        Parameters
        ----------
        dataset_id, version_tag : str
            Dataset identifier and exact version tag.

        Returns
        -------
        dict or None
            The matching version snapshot, or None if absent.
        """
        for v in self._datasets.get(dataset_id, []):
            if v.version_tag == version_tag:
                return asdict(v)
        return None

    # --- Sites ---

    def add_site(
        self, study_id: str, name: str, institution: str, pi_name: str, target_enrollment: int = 0
    ) -> SiteCoordination:
        """Register a planning site and record the principal investigator as actor.

        Parameters
        ----------
        study_id, name, institution, pi_name : str
            Study identifier, site name, institution and principal investigator.
        target_enrollment : int, optional
            Planned number of participants. Defaults to zero.

        Returns
        -------
        SiteCoordination
            Stored site with a new identifier and zero current enrolment.
        """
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
        """Set a site's status and record the supplied value in the activity feed.

        Parameters
        ----------
        site_id, status : str
            Site identifier and new status label.

        Returns
        -------
        SiteCoordination or None
            The updated site, or None if the site is absent.
        """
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
        """Replace a site's current participant count and emit an activity entry.

        Parameters
        ----------
        site_id : str
            Site identifier.
        count : int
            Current number of participants.

        Returns
        -------
        SiteCoordination or None
            The updated site, or None if the site is absent.
        """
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
        """List site snapshots in registration order.

        Parameters
        ----------
        study_id : str or None, optional
            Restrict results to this study when supplied and nonempty.

        Returns
        -------
        list of dict
            Snapshot of each matching site.
        """
        items = list(self._sites.values())
        if study_id:
            items = [s for s in items if s.study_id == study_id]
        return [asdict(s) for s in items]

    def get_site(self, site_id: str) -> dict[str, Any] | None:
        """Return a site snapshot by identifier.

        Parameters
        ----------
        site_id : str
            Site identifier.

        Returns
        -------
        dict or None
            Site fields, or None if the identifier is absent.
        """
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
        """List the trailing window of the activity feed in insertion order.

        Parameters
        ----------
        study_id : str or None, optional
            Filter by study before taking the window when supplied and nonempty.
        limit : int, optional
            Number of trailing entries to keep. Zero keeps all matching entries.
            A negative value drops its absolute count from the start.

        Returns
        -------
        list of dict
            Activity snapshots in the selected window.
        """
        entries = self._activity
        if study_id:
            entries = [e for e in entries if e.study_id == study_id]
        return [asdict(e) for e in entries[-limit:]]
