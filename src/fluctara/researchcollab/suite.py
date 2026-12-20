# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research Collab Suite
"""In-memory research collaboration for callers that enforce their own permissions.

Each suite owns one activity feed. The agreement, access, comment, dataset and
site stores append to that feed after successful writes. Access requests resolve
the original agreement by ID so later reviews see the current study. The HTTP
routes use the separate database-backed collaboration store.
"""

from __future__ import annotations

from typing import Any

from fluctara.researchcollab._access import AccessStore as _AccessStore
from fluctara.researchcollab._activity import ActivityFeed as _ActivityFeed
from fluctara.researchcollab._agreements import AgreementStore as _AgreementStore
from fluctara.researchcollab._comments import CommentStore as _CommentStore
from fluctara.researchcollab._datasets import DatasetStore as _DatasetStore
from fluctara.researchcollab._records import (
    AccessRequest,
    AccessRequestStatus,
    ActivityEntry,
    ActivityType,
    Comment,
    DatasetVersion,
    DataSharingAgreement,
    DSAStatus,
    SiteCoordination,
    SiteStatus,
)
from fluctara.researchcollab._sites import SiteStore as _SiteStore

__all__ = [
    "DSAStatus",
    "AccessRequestStatus",
    "SiteStatus",
    "ActivityType",
    "DataSharingAgreement",
    "AccessRequest",
    "Comment",
    "DatasetVersion",
    "SiteCoordination",
    "ActivityEntry",
    "ResearchCollabSuite",
]


class ResearchCollabSuite:
    """Keep study agreements, comments, datasets, sites and activity in memory.

    Callers enforce authorisation before invoking the store. Successful writes
    return the stored record. Lookups and listings return snapshots.
    """

    def __init__(self) -> None:
        """Start with an empty collaboration store and activity feed."""
        self._feed = _ActivityFeed()
        self._agreements = _AgreementStore(self._feed)
        self._access = _AccessStore(self._feed, self._agreements)
        self._comments = _CommentStore(self._feed)
        self._datasets = _DatasetStore(self._feed)
        self._sites = _SiteStore(self._feed)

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
        study_id : str
            Study identifier and agreement title.
        title : str
            Study identifier and agreement title.
        parties : list[str]
            Participant identifiers. Activity records the first party or, for
            an empty list, the system actor.
        data_types : list[str] | None
            Data categories covered by the agreement.
            Optional.
        purpose : str
            Declared purpose of the agreement.
            Optional.
        expires_at : str | None
            Expiry metadata to keep with the agreement.
            Optional.

        Returns
        -------
        DataSharingAgreement
            Stored draft with a new ID and UTC timestamps.
        """
        return self._agreements.create_dsa(
            study_id, title, parties, data_types, purpose, expires_at
        )

    def get_dsa(self, dsa_id: str) -> dict[str, Any] | None:
        """Return an agreement snapshot by identifier.

        Parameters
        ----------
        dsa_id : str
            Agreement identifier.

        Returns
        -------
        dict[str, Any] | None
            Agreement fields, or None if the identifier is absent.
        """
        return self._agreements.get_dsa(dsa_id)

    def list_dsas(self, study_id: str | None = None) -> list[dict[str, Any]]:
        """List agreement snapshots in creation order.

        Parameters
        ----------
        study_id : str | None
            Restrict results to this study when supplied and nonempty.
            Optional.

        Returns
        -------
        list[dict[str, Any]]
            Agreement snapshots for the selected studies.
        """
        return self._agreements.list_dsas(study_id)

    def activate_dsa(self, dsa_id: str) -> DataSharingAgreement | None:
        """Activate a draft or pending-review agreement and record the transition.

        Parameters
        ----------
        dsa_id : str
            Agreement identifier.

        Returns
        -------
        DataSharingAgreement | None
            The stored active agreement, or None for an absent agreement or a
            status outside draft and pending review.
        """
        return self._agreements.activate_dsa(dsa_id)

    def revoke_dsa(self, dsa_id: str, actor: str = "system") -> DataSharingAgreement | None:
        """Revoke an agreement and record the actor in the study feed.

        Parameters
        ----------
        dsa_id : str
            Agreement identifier and activity actor. The actor defaults to system.
        actor : str
            Agreement identifier and activity actor. The actor defaults to system.

        Returns
        -------
        DataSharingAgreement | None
            The stored revoked agreement, or None if absent or already revoked.
        """
        return self._agreements.revoke_dsa(dsa_id, actor)

    def request_access(
        self, dsa_id: str, requester: str, justification: str
    ) -> AccessRequest | None:
        """Store a pending access request against an existing agreement.

        Parameters
        ----------
        dsa_id : str
            Agreement identifier, requesting actor and reason for the request.
        requester : str
            Agreement identifier, requesting actor and reason for the request.
        justification : str
            Agreement identifier, requesting actor and reason for the request.

        Returns
        -------
        AccessRequest | None
            The new pending request, or None if the agreement is absent.
        """
        return self._access.request_access(dsa_id, requester, justification)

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
        reviewer : str
            Recorded reviewer and explanation. The reviewer defaults to admin.
            Optional.
        note : str
            Recorded reviewer and explanation. The reviewer defaults to admin.
            Optional.
            Optional.

        Returns
        -------
        AccessRequest | None
            The updated request, or None for a missing or previously decided request.
        """
        return self._access.review_access(request_id, approved, reviewer, note)

    def list_access_requests(self, dsa_id: str | None = None) -> list[dict[str, Any]]:
        """List access request snapshots in submission order.

        Parameters
        ----------
        dsa_id : str | None
            Restrict results to this agreement when supplied and nonempty.
            Optional.

        Returns
        -------
        list[dict[str, Any]]
            Matching access request snapshots.
        """
        return self._access.list_access_requests(dsa_id)

    def add_comment(
        self, study_id: str, author: str, body: str, parent_id: str | None = None
    ) -> Comment:
        """Append a study comment and emit a comment activity entry.

        Parameters
        ----------
        study_id : str
            Study identifier, recorded author and message text.
        author : str
            Study identifier, recorded author and message text.
        body : str
            Study identifier, recorded author and message text.
        parent_id : str | None
            Supplied parent identifier for a reply.
            Optional.

        Returns
        -------
        Comment
            Stored comment with a new identifier and UTC creation timestamp.
        """
        return self._comments.add_comment(study_id, author, body, parent_id)

    def list_comments(self, study_id: str) -> list[dict[str, Any]]:
        """List the comments in one study in insertion order.

        Parameters
        ----------
        study_id : str
            Study identifier.

        Returns
        -------
        list[dict[str, Any]]
            Comment snapshots. A study with no comments yields an empty list.
        """
        return self._comments.list_comments(study_id)

    def get_thread(self, study_id: str, parent_id: str) -> list[dict[str, Any]]:
        """Return the identified comment and its direct replies in one study.

        Parameters
        ----------
        study_id : str
            Study identifier and identifier of the thread's root comment.
        parent_id : str
            Study identifier and identifier of the thread's root comment.

        Returns
        -------
        list[dict[str, Any]]
            Matching comment snapshots in insertion order, including the root
            when present.
        """
        return self._comments.get_thread(study_id, parent_id)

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
        dataset_id : str
            Dataset identifier and the caller's version tag.
        version_tag : str
            Dataset identifier and the caller's version tag.
        record_count : int
            Declared record count and size in bytes.
            Optional.
        size_bytes : int
            Declared record count and size in bytes.
            Optional.
            Optional.
        content_hash : str
            Stored digest when nonempty. An empty value uses the SHA-256 digest
            of the dataset ID, tag and generated version ID joined by colons.
            Optional.
        published_by : str
            Actor recorded with the version and activity.
            Optional.

        Returns
        -------
        DatasetVersion
            Stored version metadata with a local DOI placeholder.
        """
        return self._datasets.publish_dataset_version(
            dataset_id, version_tag, record_count, size_bytes, content_hash, published_by
        )

    def list_dataset_versions(self, dataset_id: str) -> list[dict[str, Any]]:
        """List registered versions of one dataset in publication order.

        Parameters
        ----------
        dataset_id : str
            Dataset identifier.

        Returns
        -------
        list[dict[str, Any]]
            Version snapshots for the dataset.
        """
        return self._datasets.list_dataset_versions(dataset_id)

    def get_dataset_version(self, dataset_id: str, version_tag: str) -> dict[str, Any] | None:
        """Find the earliest registered version with a matching tag.

        Parameters
        ----------
        dataset_id : str
            Dataset identifier and exact version tag.
        version_tag : str
            Dataset identifier and exact version tag.

        Returns
        -------
        dict[str, Any] | None
            The matching version snapshot, or None if absent.
        """
        return self._datasets.get_dataset_version(dataset_id, version_tag)

    def add_site(
        self, study_id: str, name: str, institution: str, pi_name: str, target_enrollment: int = 0
    ) -> SiteCoordination:
        """Register a planning site and record the principal investigator as actor.

        Parameters
        ----------
        study_id : str
            Study identifier, site name, institution and principal investigator.
        name : str
            Study identifier, site name, institution and principal investigator.
        institution : str
            Study identifier, site name, institution and principal investigator.
        pi_name : str
            Study identifier, site name, institution and principal investigator.
        target_enrollment : int
            Planned number of participants. Defaults to zero.
            Optional.

        Returns
        -------
        SiteCoordination
            Stored site with a new identifier and zero current enrolment.
        """
        return self._sites.add_site(study_id, name, institution, pi_name, target_enrollment)

    def update_site_status(self, site_id: str, status: str) -> SiteCoordination | None:
        """Set a site's status and record the supplied value in the activity feed.

        Parameters
        ----------
        site_id : str
            Site identifier and new status label.
        status : str
            Site identifier and new status label.

        Returns
        -------
        SiteCoordination | None
            The updated site, or None if the site is absent.
        """
        return self._sites.update_site_status(site_id, status)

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
        SiteCoordination | None
            The updated site, or None if the site is absent.
        """
        return self._sites.update_enrollment(site_id, count)

    def list_sites(self, study_id: str | None = None) -> list[dict[str, Any]]:
        """List site snapshots in registration order.

        Parameters
        ----------
        study_id : str | None
            Restrict results to this study when supplied and nonempty.
            Optional.

        Returns
        -------
        list[dict[str, Any]]
            Snapshot of each matching site.
        """
        return self._sites.list_sites(study_id)

    def get_site(self, site_id: str) -> dict[str, Any] | None:
        """Return a site snapshot by identifier.

        Parameters
        ----------
        site_id : str
            Site identifier.

        Returns
        -------
        dict[str, Any] | None
            Site fields, or None if the identifier is absent.
        """
        return self._sites.get_site(site_id)

    def get_activity_feed(
        self, study_id: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        """List the trailing window of the activity feed in insertion order.

        Parameters
        ----------
        study_id : str | None
            Filter by study before taking the window when supplied and nonempty.
            Optional.
        limit : int
            Number of trailing entries to keep. Zero keeps all matching entries.
            A negative value drops its absolute count from the start.
            Optional.

        Returns
        -------
        list[dict[str, Any]]
            Activity snapshots in the selected window.
        """
        return self._feed.get_activity_feed(study_id, limit)
