# Fluctara Engine
# Copyright (c) 2023-2026 Miroslav Sotek. All rights reserved.
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for research collaboration: DSAs, access, comments, datasets, sites."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fluctara.researchcollab.engine import ResearchCollabEngine

router = APIRouter(prefix="/api/v1/researchcollab", tags=["researchcollab"])

_engine: ResearchCollabEngine | None = None


def _lazy() -> ResearchCollabEngine:
    global _engine
    if _engine is None:
        _engine = ResearchCollabEngine()
    return _engine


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
def create_dsa(req: CreateDSARequest):
    d = _lazy().create_dsa(
        req.study_id, req.title, req.parties, req.data_types, req.purpose, req.expires_at
    )
    return asdict(d)


@router.get("/dsa")
def list_dsas(study_id: str | None = None):
    return {"dsas": _lazy().list_dsas(study_id)}


@router.get("/dsa/{dsa_id}")
def get_dsa(dsa_id: str):
    d = _lazy().get_dsa(dsa_id)
    if not d:
        raise HTTPException(404, "DSA not found")
    return d


@router.post("/dsa/{dsa_id}/activate")
def activate_dsa(dsa_id: str):
    d = _lazy().activate_dsa(dsa_id)
    if not d:
        raise HTTPException(400, "Cannot activate DSA")
    return asdict(d)


@router.post("/dsa/{dsa_id}/revoke")
def revoke_dsa(dsa_id: str, actor: str = "system"):
    d = _lazy().revoke_dsa(dsa_id, actor)
    if not d:
        raise HTTPException(400, "Cannot revoke DSA")
    return asdict(d)


@router.post("/access")
def request_access(req: AccessRequestBody):
    r = _lazy().request_access(req.dsa_id, req.requester, req.justification)
    if not r:
        raise HTTPException(404, "DSA not found")
    return asdict(r)


@router.post("/access/{request_id}/review")
def review_access(request_id: str, req: ReviewBody):
    r = _lazy().review_access(request_id, req.approved, req.reviewer, req.note)
    if not r:
        raise HTTPException(400, "Cannot review request")
    return asdict(r)


@router.get("/access")
def list_access_requests(dsa_id: str | None = None):
    return {"requests": _lazy().list_access_requests(dsa_id)}


@router.post("/studies/{study_id}/comments")
def add_comment(study_id: str, req: CommentBody):
    c = _lazy().add_comment(study_id, req.author, req.body, req.parent_id)
    return asdict(c)


@router.get("/studies/{study_id}/comments")
def list_comments(study_id: str):
    return {"comments": _lazy().list_comments(study_id)}


@router.get("/studies/{study_id}/comments/{parent_id}/thread")
def get_thread(study_id: str, parent_id: str):
    return {"thread": _lazy().get_thread(study_id, parent_id)}


@router.post("/datasets/{dataset_id}/versions")
def publish_version(dataset_id: str, req: DatasetPublishBody):
    v = _lazy().publish_dataset_version(
        dataset_id,
        req.version_tag,
        req.record_count,
        req.size_bytes,
        req.content_hash,
        req.published_by,
    )
    return asdict(v)


@router.get("/datasets/{dataset_id}/versions")
def list_versions(dataset_id: str):
    return {"versions": _lazy().list_dataset_versions(dataset_id)}


@router.get("/datasets/{dataset_id}/versions/{version_tag}")
def get_version(dataset_id: str, version_tag: str):
    v = _lazy().get_dataset_version(dataset_id, version_tag)
    if not v:
        raise HTTPException(404, "Version not found")
    return v


@router.post("/sites")
def add_site(req: AddSiteBody):
    s = _lazy().add_site(
        req.study_id, req.name, req.institution, req.pi_name, req.target_enrollment
    )
    return asdict(s)


@router.get("/sites")
def list_sites(study_id: str | None = None):
    return {"sites": _lazy().list_sites(study_id)}


@router.get("/sites/{site_id}")
def get_site(site_id: str):
    s = _lazy().get_site(site_id)
    if not s:
        raise HTTPException(404, "Site not found")
    return s


@router.patch("/sites/{site_id}/status")
def update_site_status(site_id: str, status: str):
    s = _lazy().update_site_status(site_id, status)
    if not s:
        raise HTTPException(404, "Site not found")
    return asdict(s)


@router.patch("/sites/{site_id}/enrollment")
def update_enrollment(site_id: str, count: int):
    s = _lazy().update_enrollment(site_id, count)
    if not s:
        raise HTTPException(404, "Site not found")
    return asdict(s)


@router.get("/activity")
def activity_feed(study_id: str | None = None, limit: int = 50):
    return {"activity": _lazy().get_activity_feed(study_id, limit)}
