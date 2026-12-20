# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research collaboration records and status values
"""Research collaboration records and status values."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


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
    parties : list[str]
        Participant identifiers supplied when the agreement was created.
    status : str
        Current lifecycle label. New agreements start in draft.
    data_types : list[str]
        Data categories covered by the agreement.
    purpose : str
        Declared purpose for sharing the data.
    expires_at : str | None
        Optional expiry metadata supplied by the caller.
    created_at : str
        ISO 8601 UTC timestamps assigned by the suite.
    updated_at : str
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
    request_id : str
        Request and referenced agreement identifiers.
    dsa_id : str
        Request and referenced agreement identifiers.
    requester : str
        Actor who submitted the request.
    justification : str
        Reason supplied by the requester.
    status : str
        Current review label. New requests start pending.
    reviewer : str | None
        Actor recorded when a decision is made.
    review_note : str
        Explanation supplied with the decision.
    requested_at : str
        Submission timestamp in ISO 8601 UTC.
    reviewed_at : str | None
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
    comment_id : str
        Comment and owning study identifiers.
    study_id : str
        Comment and owning study identifiers.
    author : str
        Recorded author and message text.
    body : str
        Recorded author and message text.
    parent_id : str | None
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
    version_id : str
        Generated version identifier, dataset identifier and caller's tag.
    dataset_id : str
        Generated version identifier, dataset identifier and caller's tag.
    version_tag : str
        Generated version identifier, dataset identifier and caller's tag.
    record_count : int
        Caller-supplied number of records and size in bytes.
    size_bytes : int
        Caller-supplied number of records and size in bytes.
    sha256 : str
        Supplied content digest or a generated digest of the record identifiers.
    doi : str | None
        Local DOI placeholder, when populated by the publisher method.
    published_by : str
        Recorded publisher and publication timestamp in ISO 8601 UTC.
    published_at : str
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
    site_id : str
        Site and study identifiers.
    study_id : str
        Site and study identifiers.
    name : str
        Site name, institution and principal investigator.
    institution : str
        Site name, institution and principal investigator.
    pi_name : str
        Site name, institution and principal investigator.
    status : str
        Operational label. New in-memory sites start in planning.
    target_enrollment : int
        Planned and recorded participant counts.
    current_enrollment : int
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
    entry_id : str
        Event and study identifiers. Dataset publication uses an empty study ID.
    study_id : str
        Event and study identifiers. Dataset publication uses an empty study ID.
    activity_type : str
        Event label from the collaboration vocabulary.
    actor : str
        Recorded actor and human-readable description.
    summary : str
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
