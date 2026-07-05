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

**Known gap (object-level authorisation) — confirmed, not yet closed.** The
surface is a multi-institution research-governance console: agreements list
free-text ``parties``, and studies, sites, dataset versions and comments carry
no membership roster tied to an authenticated identity, nor is there an
operator/admin role. Consequently any authenticated caller can still *read* and
*mutate* any DSA, access request, site, dataset version or comment by id
(activate/revoke an agreement, approve an access request, change a site's
enrolment). Closing this needs a study/collaboration membership model plus an
admin role — an architectural change tracked with the operator-surface BFLA
work — and is deliberately not band-aided with a sole-owner column, which would
break the multi-party contract a DSA implies.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.researchcollab.orm_engine import ORMResearchCollabEngine

router = APIRouter(prefix="/api/v1/researchcollab", tags=["researchcollab"])


def _engine(db: Session = Depends(get_db)) -> ORMResearchCollabEngine:
    return ORMResearchCollabEngine(db=db)


class CreateDSARequest(BaseModel):
    study_id: str
    title: str
    parties: list[str]
    data_types: list[str] = Field(default_factory=list)
    purpose: str = ""
    expires_at: str | None = None


class AccessRequestBody(BaseModel):
    # The requester is the authenticated caller — never a client-supplied field.
    dsa_id: str
    justification: str


class ReviewBody(BaseModel):
    # The reviewer is the authenticated caller — never a client-supplied field.
    approved: bool
    note: str = ""


class CommentBody(BaseModel):
    # The author is the authenticated caller — never a client-supplied field.
    body: str
    parent_id: str | None = None


class DatasetPublishBody(BaseModel):
    version_tag: str
    record_count: int = 0
    size_bytes: int = 0
    content_hash: str = ""


class AddSiteBody(BaseModel):
    study_id: str
    name: str
    institution: str
    pi_name: str
    target_enrollment: int = 0


@router.post("/dsa")
def create_dsa(
    req: CreateDSARequest,
    eng: ORMResearchCollabEngine = Depends(_engine),
) -> Any:
    return eng.create_dsa(req.study_id, req.title, req.parties)


@router.get("/dsa")
def list_dsas(
    study_id: str | None = None,
    eng: ORMResearchCollabEngine = Depends(_engine),
) -> Any:
    return {"dsas": eng.list_dsas(study_id)}


@router.get("/dsa/{dsa_id}")
def get_dsa(dsa_id: str, eng: ORMResearchCollabEngine = Depends(_engine)) -> Any:
    d = eng.get_dsa(dsa_id)
    if not d:
        raise HTTPException(404, "DSA not found")
    return d


@router.post("/dsa/{dsa_id}/activate")
def activate_dsa(dsa_id: str, eng: ORMResearchCollabEngine = Depends(_engine)) -> Any:
    d = eng.activate_dsa(dsa_id)
    if not d:
        raise HTTPException(400, "Cannot activate DSA")
    return d


@router.post("/dsa/{dsa_id}/revoke")
def revoke_dsa(
    dsa_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMResearchCollabEngine = Depends(_engine),
) -> Any:
    d = eng.revoke_dsa(dsa_id, user_id)
    if not d:
        raise HTTPException(400, "Cannot revoke DSA")
    return d


@router.post("/access")
def request_access(
    req: AccessRequestBody,
    user_id: str = Depends(get_current_user_id),
    eng: ORMResearchCollabEngine = Depends(_engine),
) -> Any:
    return eng.request_access(req.dsa_id, user_id, req.justification)


@router.post("/access/{request_id}/review")
def review_access(
    request_id: str,
    req: ReviewBody,
    user_id: str = Depends(get_current_user_id),
    eng: ORMResearchCollabEngine = Depends(_engine),
) -> Any:
    return eng.review_access(request_id, req.approved, user_id)


@router.get("/access")
def list_access_requests(
    dsa_id: str | None = None,
    eng: ORMResearchCollabEngine = Depends(_engine),
) -> Any:
    return {"requests": eng.list_access_requests(dsa_id)}


@router.post("/studies/{study_id}/comments")
def add_comment(
    study_id: str,
    req: CommentBody,
    user_id: str = Depends(get_current_user_id),
    eng: ORMResearchCollabEngine = Depends(_engine),
) -> Any:
    return eng.add_comment(study_id, user_id, req.body, req.parent_id)


@router.get("/studies/{study_id}/comments")
def list_comments(study_id: str, eng: ORMResearchCollabEngine = Depends(_engine)) -> Any:
    return {"comments": eng.list_comments(study_id)}


@router.get("/studies/{study_id}/comments/{parent_id}/thread")
def get_thread(
    study_id: str,
    parent_id: str,
    eng: ORMResearchCollabEngine = Depends(_engine),
) -> Any:
    return {"thread": eng.get_thread(study_id, parent_id)}


@router.post("/datasets/{dataset_id}/versions")
def publish_version(
    dataset_id: str,
    req: DatasetPublishBody,
    eng: ORMResearchCollabEngine = Depends(_engine),
) -> Any:
    return eng.publish_version(dataset_id, req.version_tag)


@router.get("/datasets/{dataset_id}/versions")
def list_versions(
    dataset_id: str,
    eng: ORMResearchCollabEngine = Depends(_engine),
) -> Any:
    return {"versions": eng.list_versions(dataset_id)}


@router.get("/datasets/{dataset_id}/versions/{version_tag}")
def get_version(
    dataset_id: str,
    version_tag: str,
    eng: ORMResearchCollabEngine = Depends(_engine),
) -> Any:
    v = eng.get_version(dataset_id, version_tag)
    if not v:
        raise HTTPException(404, "Version not found")
    return v


@router.post("/sites")
def add_site(
    req: AddSiteBody,
    eng: ORMResearchCollabEngine = Depends(_engine),
) -> Any:
    return eng.add_site(req.study_id, req.name, req.institution)


@router.get("/sites")
def list_sites(
    study_id: str | None = None,
    eng: ORMResearchCollabEngine = Depends(_engine),
) -> Any:
    return {"sites": eng.list_sites(study_id)}


@router.get("/sites/{site_id}")
def get_site(site_id: str, eng: ORMResearchCollabEngine = Depends(_engine)) -> Any:
    s = eng.get_site(site_id)
    if not s:
        raise HTTPException(404, "Site not found")
    return s


@router.patch("/sites/{site_id}/status")
def update_site_status(
    site_id: str,
    status: str,
    eng: ORMResearchCollabEngine = Depends(_engine),
) -> Any:
    s = eng.update_site_status(site_id, status)
    if not s:
        raise HTTPException(404, "Site not found")
    return s


@router.patch("/sites/{site_id}/enrollment")
def update_enrollment(
    site_id: str,
    count: int,
    eng: ORMResearchCollabEngine = Depends(_engine),
) -> Any:
    s = eng.update_enrollment(site_id, count)
    if not s:
        raise HTTPException(404, "Site not found")
    return s


@router.get("/activity")
def activity_feed(
    study_id: str | None = None,
    limit: int = 50,
    eng: ORMResearchCollabEngine = Depends(_engine),
) -> Any:
    return {"activity": eng.get_activity_feed(study_id, limit)}
