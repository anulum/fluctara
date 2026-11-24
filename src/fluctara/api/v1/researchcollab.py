# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Researchcollab
"""REST endpoints for research collaboration — ORM-backed.

Every route runs behind the global ``AuthMiddleware`` (the prefix is not
exempt), so the caller is authenticated. The acting identity on each write is
taken from the bearer token, never from the request body or query: a caller can
no longer file an access request, post a study comment, review a request, or
revoke an agreement under a *forged* identity (previously ``requester``,
``author``, ``reviewer`` and ``actor`` were client-asserted and recorded
verbatim).

Shared agreement, access, site, version and discussion records require the
existing deployment operator role, resolved from the verified JWT and
``FLUCTARA_OPERATOR_USERS``. Anonymous requests receive 401; authenticated
nonoperators receive 403. The allowlist defaults to deny and role suspension
remains enforced by the existing authentication middleware.

An operator can administer these multi-party records; this access bridge does
not implement study membership, participant consent, recipient-specific sharing
or data delivery. Those research-sharing qualifications remain pending. Free-text
``parties`` are not an authenticated membership roster.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import ListLimit, get_current_user_id, require_operator
from fluctara.db.deps import Session, get_db
from fluctara.researchcollab.orm_collaborations import ORMCollaborationStore

router = APIRouter(prefix="/api/v1/researchcollab", tags=["researchcollab"])


def _engine(db: Session = Depends(get_db)) -> ORMCollaborationStore:
    return ORMCollaborationStore(db=db)


class CreateDSARequest(BaseModel):
    """Payload for creating a draft data-sharing agreement."""

    study_id: str
    title: str
    parties: list[str]
    data_types: list[str] = Field(default_factory=list)
    purpose: str = ""
    expires_at: str | None = None


class AccessRequestBody(BaseModel):
    """Payload for filing an access request against an agreement."""

    # The requester is the authenticated caller — never a client-supplied field.
    dsa_id: str
    justification: str


class ReviewBody(BaseModel):
    """Payload for recording an operator approval or denial and review note."""

    # The reviewer is the authenticated caller — never a client-supplied field.
    approved: bool
    note: str = ""


class CommentBody(BaseModel):
    """Payload for posting a study comment or reply."""

    # The author is the authenticated caller — never a client-supplied field.
    body: str
    parent_id: str | None = None


class DatasetPublishBody(BaseModel):
    """Payload for publishing a tagged dataset version."""

    version_tag: str
    record_count: int = 0
    size_bytes: int = 0
    content_hash: str = ""


class AddSiteBody(BaseModel):
    """Payload for registering a participating study site."""

    study_id: str
    name: str
    institution: str
    pi_name: str
    target_enrollment: int = 0


@router.post("/dsa", dependencies=[Depends(require_operator)])
def create_dsa(
    req: CreateDSARequest,
    eng: ORMCollaborationStore = Depends(_engine),
) -> Any:
    """Create a draft record from study, title and free-text parties only."""
    return eng.create_dsa(req.study_id, req.title, req.parties)


@router.get("/dsa", dependencies=[Depends(require_operator)])
def list_dsas(
    study_id: str | None = None,
    eng: ORMCollaborationStore = Depends(_engine),
) -> Any:
    """List up to 100 shared agreements, optionally filtered by study."""
    return {"dsas": eng.list_dsas(study_id)}


@router.get("/dsa/{dsa_id}", dependencies=[Depends(require_operator)])
def get_dsa(dsa_id: str, eng: ORMCollaborationStore = Depends(_engine)) -> Any:
    """Read a shared agreement for an operator, or return HTTP 404."""
    d = eng.get_dsa(dsa_id)
    if not d:
        raise HTTPException(404, "DSA not found")
    return d


@router.post("/dsa/{dsa_id}/activate", dependencies=[Depends(require_operator)])
def activate_dsa(dsa_id: str, eng: ORMCollaborationStore = Depends(_engine)) -> Any:
    """Set an agreement status to active without granting data delivery."""
    d = eng.activate_dsa(dsa_id)
    if not d:
        raise HTTPException(400, "Cannot activate DSA")
    return d


@router.post("/dsa/{dsa_id}/revoke", dependencies=[Depends(require_operator)])
def revoke_dsa(
    dsa_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollaborationStore = Depends(_engine),
) -> Any:
    """Revoke an agreement and record the authenticated operator identity."""
    d = eng.revoke_dsa(dsa_id, user_id)
    if not d:
        raise HTTPException(400, "Cannot revoke DSA")
    return d


@router.post("/access", dependencies=[Depends(require_operator)])
def request_access(
    req: AccessRequestBody,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollaborationStore = Depends(_engine),
) -> Any:
    """Persist a pending access request with the operator as requester."""
    return eng.request_access(req.dsa_id, user_id, req.justification)


@router.post("/access/{request_id}/review", dependencies=[Depends(require_operator)])
def review_access(
    request_id: str,
    req: ReviewBody,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollaborationStore = Depends(_engine),
) -> Any:
    """Record approval or denial with the operator as reviewer and persist the review note."""
    return eng.review_access(request_id, req.approved, user_id, note=req.note)


@router.get("/access", dependencies=[Depends(require_operator)])
def list_access_requests(
    dsa_id: str | None = None,
    eng: ORMCollaborationStore = Depends(_engine),
) -> Any:
    """List up to 200 requests, optionally filtered by agreement."""
    return {"requests": eng.list_access_requests(dsa_id)}


@router.post("/studies/{study_id}/comments", dependencies=[Depends(require_operator)])
def add_comment(
    study_id: str,
    req: CommentBody,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollaborationStore = Depends(_engine),
) -> Any:
    """Persist a study comment or reply under the operator identity."""
    return eng.add_comment(study_id, user_id, req.body, req.parent_id)


@router.get("/studies/{study_id}/comments", dependencies=[Depends(require_operator)])
def list_comments(study_id: str, eng: ORMCollaborationStore = Depends(_engine)) -> Any:
    """List stored study comments, including both roots and replies."""
    return {"comments": eng.list_comments(study_id)}


@router.get(
    "/studies/{study_id}/comments/{parent_id}/thread", dependencies=[Depends(require_operator)]
)
def get_thread(
    study_id: str,
    parent_id: str,
    eng: ORMCollaborationStore = Depends(_engine),
) -> Any:
    """Return replies matching the study and parent comment identifiers."""
    return {"thread": eng.get_thread(study_id, parent_id)}


@router.post("/datasets/{dataset_id}/versions", dependencies=[Depends(require_operator)])
def publish_version(
    dataset_id: str,
    req: DatasetPublishBody,
    eng: ORMCollaborationStore = Depends(_engine),
) -> Any:
    """Store a dataset version tag; count, size and hash are not forwarded."""
    return eng.publish_version(dataset_id, req.version_tag)


@router.get("/datasets/{dataset_id}/versions", dependencies=[Depends(require_operator)])
def list_versions(
    dataset_id: str,
    eng: ORMCollaborationStore = Depends(_engine),
) -> Any:
    """List stored versions belonging to the selected dataset."""
    return {"versions": eng.list_versions(dataset_id)}


@router.get(
    "/datasets/{dataset_id}/versions/{version_tag}", dependencies=[Depends(require_operator)]
)
def get_version(
    dataset_id: str,
    version_tag: str,
    eng: ORMCollaborationStore = Depends(_engine),
) -> Any:
    """Read the matching dataset version tag, or return HTTP 404."""
    v = eng.get_version(dataset_id, version_tag)
    if not v:
        raise HTTPException(404, "Version not found")
    return v


@router.post("/sites", dependencies=[Depends(require_operator)])
def add_site(
    req: AddSiteBody,
    eng: ORMCollaborationStore = Depends(_engine),
) -> Any:
    """Store study, name and institution; PI and target remain defaults."""
    return eng.add_site(req.study_id, req.name, req.institution)


@router.get("/sites", dependencies=[Depends(require_operator)])
def list_sites(
    study_id: str | None = None,
    eng: ORMCollaborationStore = Depends(_engine),
) -> Any:
    """List up to 200 sites, optionally filtered by study."""
    return {"sites": eng.list_sites(study_id)}


@router.get("/sites/{site_id}", dependencies=[Depends(require_operator)])
def get_site(site_id: str, eng: ORMCollaborationStore = Depends(_engine)) -> Any:
    """Read a shared site record for an operator, or return HTTP 404."""
    s = eng.get_site(site_id)
    if not s:
        raise HTTPException(404, "Site not found")
    return s


@router.patch("/sites/{site_id}/status", dependencies=[Depends(require_operator)])
def update_site_status(
    site_id: str,
    status: str,
    eng: ORMCollaborationStore = Depends(_engine),
) -> Any:
    """Persist the requested site status, or return HTTP 404."""
    s = eng.update_site_status(site_id, status)
    if not s:
        raise HTTPException(404, "Site not found")
    return s


@router.patch("/sites/{site_id}/enrollment", dependencies=[Depends(require_operator)])
def update_enrollment(
    site_id: str,
    count: int,
    eng: ORMCollaborationStore = Depends(_engine),
) -> Any:
    """Persist the current enrolment count, or return HTTP 404."""
    s = eng.update_enrollment(site_id, count)
    if not s:
        raise HTTPException(404, "Site not found")
    return s


@router.get("/activity", dependencies=[Depends(require_operator)])
def activity_feed(
    study_id: str | None = None,
    limit: ListLimit = 50,
    eng: ORMCollaborationStore = Depends(_engine),
) -> Any:
    """Return the empty activity feed; event aggregation is not implemented."""
    return {"activity": eng.get_activity_feed(study_id, limit)}
