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
    """Persistent collaboration store: collaborations and shared data."""

    _engine_name = "researchcollab"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_collaboration(self, title: str, owner_id: str, study_id: str = "") -> dict[str, Any]:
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
        return self._load("collaboration", collab_id)

    def add_member(self, collab_id: str, user_id: str) -> dict[str, Any] | None:
        c = self._load("collaboration", collab_id)
        if not c:
            return None
        if user_id not in c["members"]:
            c["members"].append(user_id)
        self._store("collaboration", collab_id, c)
        return c

    def list_collaborations(
        self, user_id: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        return self._list_entities("collaboration", user_id=user_id, limit=limit)

    def share_data(
        self, collab_id: str, user_id: str, label: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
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

    def list_dsas(self, study_id: str | None = None) -> list[dict[str, Any]]:
        dsas = self._list_entities("dsa", limit=100)
        if study_id:
            dsas = [d for d in dsas if d.get("study_id") == study_id]
        return dsas

    def get_dsa(self, dsa_id: str) -> dict[str, Any] | None:
        return self._load("dsa", dsa_id)

    def activate_dsa(self, dsa_id: str) -> dict[str, Any] | None:
        d = self._load("dsa", dsa_id)
        if not d:
            return None
        d["status"] = "active"
        self._store("dsa", dsa_id, d)
        return d

    def revoke_dsa(self, dsa_id: str, actor: str = "system") -> dict[str, Any] | None:
        d = self._load("dsa", dsa_id)
        if not d:
            return None
        d["status"] = "revoked"
        d["revoked_by"] = actor
        self._store("dsa", dsa_id, d)
        return d

    def request_access(self, dsa_id: str, requester: str, justification: str) -> dict[str, Any]:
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
        r = self._load("access_request", request_id)
        if not r:
            return {"request_id": request_id, "status": "not_found"}
        r["status"] = "approved" if approved else "denied"
        r["reviewer"] = reviewer
        self._store("access_request", request_id, r)
        return r

    def list_access_requests(self, dsa_id: str | None = None) -> list[dict[str, Any]]:
        reqs = self._list_entities("access_request", limit=200)
        if dsa_id:
            reqs = [r for r in reqs if r.get("dsa_id") == dsa_id]
        return reqs

    def add_comment(
        self,
        study_id: str,
        author: str,
        body: str,
        parent_id: str | None = None,
    ) -> dict[str, Any]:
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

    def list_comments(self, study_id: str) -> list[dict[str, Any]]:
        comments = self._list_entities("comment", limit=200)
        return [c for c in comments if c.get("study_id") == study_id]

    def get_thread(self, study_id: str, parent_id: str) -> list[dict[str, Any]]:
        comments = self.list_comments(study_id)
        return [c for c in comments if c.get("parent_id") == parent_id]

    def publish_version(self, dataset_id: str, version_tag: str) -> dict[str, Any]:
        vid = uuid.uuid4().hex[:16]
        data = {
            "version_id": vid,
            "dataset_id": dataset_id,
            "version_tag": version_tag,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("dataset_version", vid, data)
        return data

    def list_versions(self, dataset_id: str) -> list[dict[str, Any]]:
        versions = self._list_entities("dataset_version", limit=100)
        return [v for v in versions if v.get("dataset_id") == dataset_id]

    def get_version(self, dataset_id: str, version_tag: str) -> dict[str, Any] | None:
        versions = self.list_versions(dataset_id)
        return next((v for v in versions if v.get("version_tag") == version_tag), None)

    def add_site(
        self,
        study_id: str,
        name: str,
        institution: str,
        pi_name: str = "",
        target_enrollment: int = 0,
    ) -> dict[str, Any]:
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

    def list_sites(self, study_id: str | None = None) -> list[dict[str, Any]]:
        sites = self._list_entities("site", limit=200)
        if study_id:
            sites = [s for s in sites if s.get("study_id") == study_id]
        return sites

    def get_site(self, site_id: str) -> dict[str, Any] | None:
        return self._load("site", site_id)

    def update_site_status(self, site_id: str, status: str) -> dict[str, Any] | None:
        s = self._load("site", site_id)
        if not s:
            return None
        s["status"] = status
        self._store("site", site_id, s)
        return s

    def update_enrollment(self, site_id: str, count: int) -> dict[str, Any] | None:
        s = self._load("site", site_id)
        if not s:
            return None
        s["current_enrollment"] = count
        self._store("site", site_id, s)
        return s

    def get_activity_feed(
        self, study_id: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        return []
