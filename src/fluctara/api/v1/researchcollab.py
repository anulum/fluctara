# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Researchcollab
"""REST endpoints for research collaboration � ORM-backed."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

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
    dsa_id: str
    requester: str
    justification: str


class ReviewBody(BaseModel):
    approved: bool
    reviewer: str = "admin"
    note: str = ""


class CommentBody(BaseModel):
    author: str
    body: str
    parent_id: str | None = None


class DatasetPublishBody(BaseModel):
    version_tag: str
    record_count: int = 0
    size_bytes: int = 0
    content_hash: str = ""
    published_by: str = ""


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
    actor: str = "system",
    eng: ORMResearchCollabEngine = Depends(_engine),
) -> Any:
    d = eng.revoke_dsa(dsa_id, actor)
    if not d:
        raise HTTPException(400, "Cannot revoke DSA")
    return d


@router.post("/access")
def request_access(
    req: AccessRequestBody,
    eng: ORMResearchCollabEngine = Depends(_engine),
) -> Any:
    return eng.request_access(req.dsa_id, req.requester, req.justification)


@router.post("/access/{request_id}/review")
def review_access(
    request_id: str,
    req: ReviewBody,
    eng: ORMResearchCollabEngine = Depends(_engine),
) -> Any:
    return eng.review_access(request_id, req.approved, req.reviewer)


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
    eng: ORMResearchCollabEngine = Depends(_engine),
) -> Any:
    return eng.add_comment(study_id, req.author, req.body, req.parent_id)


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
