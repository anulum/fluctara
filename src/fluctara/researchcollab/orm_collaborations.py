# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Collaboration Store
"""ORM-backed collaboration store — collaborations and shared data."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMCollaborationStore(PersistentEngineMixin):
    """Store collaboration and research records using the supplied session.

    Each instance can also hold records in memory for callers without a
    database session. The caller enforces access to collaboration records.
    """

    _engine_name = "researchcollab"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None):
        """Bind a database session or initialise instance-local storage.

        Parameters
        ----------
        db : sqlalchemy.orm.Session or None, optional
            Session used for persisted records. With None, records live in the
            current store instance.
        """
        self._init_persistent(db)

    def create_collaboration(self, title: str, owner_id: str, study_id: str = "") -> dict[str, Any]:
        """Create and persist a research collaboration owned by ``owner_id``."""
        cid = uuid.uuid4().hex[:16]
        data = {
            "collab_id": cid,
            "title": title,
            "owner_id": owner_id,
            "study_id": study_id,
            "members": [owner_id],
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("collaboration", cid, data, user_id=owner_id)
        return data

    def get_collaboration(self, collab_id: str) -> dict[str, Any] | None:
        """Return a collaboration by ID, or ``None`` if absent."""
        return self._load("collaboration", collab_id)

    def add_member(self, collab_id: str, user_id: str) -> dict[str, Any] | None:
        """Atomically append ``user_id`` to a collaboration's member roster if absent."""

        def _add(collab: dict[str, Any]) -> dict[str, Any]:
            members: list[str] = list(collab.get("members", []))
            if user_id not in members:
                members.append(user_id)
            collab["members"] = members
            return collab

        return self._mutate("collaboration", collab_id, _add)

    def list_collaborations(
        self, user_id: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        """List up to ``limit`` collaborations, optionally scoped to ``user_id``."""
        return self._list_entities("collaboration", user_id=user_id, limit=limit)

    def share_data(
        self, collab_id: str, user_id: str, label: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """Persist a shared-data record associated with ``collab_id`` and ``user_id``."""
        did = uuid.uuid4().hex[:16]
        data = {
            "share_id": did,
            "collab_id": collab_id,
            "user_id": user_id,
            "label": label,
            "payload": payload,
            "shared_at": datetime.now(UTC).isoformat(),
        }
        self._store("shared_data", did, data, user_id=user_id)
        return data

    def list_shared_data(
        self, user_id: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        """List up to ``limit`` shared-data records, optionally scoped to ``user_id``."""
        return self._list_entities("shared_data", user_id=user_id, limit=limit)

    def create_dsa(
        self,
        study_id: str,
        title: str,
        parties: list[str],
        data_types: list[str] | None = None,
        purpose: str = "",
        expires_at: str | None = None,
    ) -> dict[str, Any]:
        """Create a draft data-sharing agreement (DSA) for ``study_id``."""
        did = uuid.uuid4().hex[:16]
        data = {
            "dsa_id": did,
            "study_id": study_id,
            "title": title,
            "parties": parties,
            "data_types": data_types or [],
            "purpose": purpose,
            "expires_at": expires_at,
            "status": "draft",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("dsa", did, data)
        return data

    def list_dsas(
        self, study_id: str | None = None, limit: int | None = 100
    ) -> list[dict[str, Any]]:
        """List DSAs, filtering by ``study_id`` before applying ``limit``."""
        if study_id is None:
            return self._list_entities("dsa", limit=limit)
        dsas = self._list_entities("dsa", limit=None)
        return [d for d in dsas if d.get("study_id") == study_id][:limit]

    def get_dsa(self, dsa_id: str) -> dict[str, Any] | None:
        """Return one DSA by ID, or ``None`` if absent."""
        return self._load("dsa", dsa_id)

    def activate_dsa(self, dsa_id: str) -> dict[str, Any] | None:
        """Atomically transition a DSA's status to ``active``."""

        def _activate(dsa: dict[str, Any]) -> dict[str, Any]:
            dsa["status"] = "active"
            return dsa

        return self._mutate("dsa", dsa_id, _activate)

    def revoke_dsa(self, dsa_id: str, actor: str = "system") -> dict[str, Any] | None:
        """Atomically mark a DSA as ``revoked`` and record ``actor``."""

        def _revoke(dsa: dict[str, Any]) -> dict[str, Any]:
            dsa["status"] = "revoked"
            dsa["revoked_by"] = actor
            return dsa

        return self._mutate("dsa", dsa_id, _revoke)

    def request_access(self, dsa_id: str, requester: str, justification: str) -> dict[str, Any]:
        """Create a pending access request referencing ``dsa_id``."""
        rid = uuid.uuid4().hex[:16]
        data = {
            "request_id": rid,
            "dsa_id": dsa_id,
            "requester": requester,
            "justification": justification,
            "status": "pending",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("access_request", rid, data)
        return data

    def review_access(
        self,
        request_id: str,
        approved: bool,
        reviewer: str = "admin",
        note: str = "",
    ) -> dict[str, Any]:
        """Atomically approve or deny an access request, recording reviewer and note."""

        def _review(req: dict[str, Any]) -> dict[str, Any]:
            req["status"] = "approved" if approved else "denied"
            req["reviewer"] = reviewer
            req["note"] = note
            return req

        updated = self._mutate("access_request", request_id, _review)
        if updated is None:
            return {"request_id": request_id, "status": "not_found"}
        return updated

    def list_access_requests(
        self, dsa_id: str | None = None, limit: int | None = 200
    ) -> list[dict[str, Any]]:
        """List access requests, filtering by ``dsa_id`` before applying ``limit``."""
        if dsa_id is None:
            return self._list_entities("access_request", limit=limit)
        reqs = self._list_entities("access_request", limit=None)
        return [r for r in reqs if r.get("dsa_id") == dsa_id][:limit]

    def add_comment(
        self,
        study_id: str,
        author: str,
        body: str,
        parent_id: str | None = None,
    ) -> dict[str, Any]:
        """Persist a study comment or threaded reply authored by ``author``."""
        cid = uuid.uuid4().hex[:16]
        data = {
            "comment_id": cid,
            "study_id": study_id,
            "author": author,
            "body": body,
            "parent_id": parent_id,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("comment", cid, data)
        return data

    def list_comments(self, study_id: str, limit: int | None = 200) -> list[dict[str, Any]]:
        """List comments for ``study_id``, filtering before applying ``limit``."""
        comments = self._list_entities("comment", limit=None)
        return [c for c in comments if c.get("study_id") == study_id][:limit]

    def get_thread(self, study_id: str, parent_id: str) -> list[dict[str, Any]]:
        """Return all replies in ``study_id`` matching ``parent_id``."""
        comments = self.list_comments(study_id, limit=None)
        return [c for c in comments if c.get("parent_id") == parent_id]

    def publish_version(self, dataset_id: str, version_tag: str) -> dict[str, Any]:
        """Publish and persist a tagged dataset version record."""
        vid = uuid.uuid4().hex[:16]
        data = {
            "version_id": vid,
            "dataset_id": dataset_id,
            "version_tag": version_tag,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("dataset_version", vid, data)
        return data

    def list_versions(self, dataset_id: str, limit: int | None = 100) -> list[dict[str, Any]]:
        """List versions for ``dataset_id``, filtering before applying ``limit``."""
        versions = self._list_entities("dataset_version", limit=None)
        return [v for v in versions if v.get("dataset_id") == dataset_id][:limit]

    def get_version(self, dataset_id: str, version_tag: str) -> dict[str, Any] | None:
        """Return the dataset version matching ``dataset_id`` and ``version_tag``."""
        versions = self.list_versions(dataset_id, limit=None)
        return next((v for v in versions if v.get("version_tag") == version_tag), None)

    def add_site(
        self,
        study_id: str,
        name: str,
        institution: str,
        pi_name: str = "",
        target_enrollment: int = 0,
    ) -> dict[str, Any]:
        """Register a participating research site for ``study_id``."""
        sid = uuid.uuid4().hex[:16]
        data = {
            "site_id": sid,
            "study_id": study_id,
            "name": name,
            "institution": institution,
            "pi_name": pi_name,
            "target_enrollment": target_enrollment,
            "status": "active",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("site", sid, data)
        return data

    def list_sites(
        self, study_id: str | None = None, limit: int | None = 200
    ) -> list[dict[str, Any]]:
        """List research sites, filtering by ``study_id`` before applying ``limit``."""
        if study_id is None:
            return self._list_entities("site", limit=limit)
        sites = self._list_entities("site", limit=None)
        return [s for s in sites if s.get("study_id") == study_id][:limit]

    def get_site(self, site_id: str) -> dict[str, Any] | None:
        """Return one research site by ID, or ``None`` if absent."""
        return self._load("site", site_id)

    def update_site_status(self, site_id: str, status: str) -> dict[str, Any] | None:
        """Atomically update a research site's status."""

        def _set_status(site: dict[str, Any]) -> dict[str, Any]:
            site["status"] = status
            return site

        return self._mutate("site", site_id, _set_status)

    def update_enrollment(self, site_id: str, count: int) -> dict[str, Any] | None:
        """Atomically update a research site's current enrolment count."""

        def _set_enrollment(site: dict[str, Any]) -> dict[str, Any]:
            site["current_enrollment"] = count
            return site

        return self._mutate("site", site_id, _set_enrollment)

    def get_activity_feed(
        self, study_id: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        """Return the empty activity feed stub (event aggregation is not implemented)."""
        return []
