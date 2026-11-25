# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Intervention Evidence Graph API
"""Authenticated owner-scoped evidence graph, correction, query, and export routes."""

from __future__ import annotations

import threading
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.config import evidence_graph_db_path
from fluctara.contracts.evidence_graph import (
    EvidenceObject,
    EvidenceObjectKind,
    EvidenceObjectState,
    EvidenceRelation,
    EvidenceRelationType,
)
from fluctara.evidence.graph import (
    EvidenceGraphStore,
    EvidenceIdempotencyConflict,
    EvidenceIntegrityError,
    EvidenceRevisionConflict,
)
from fluctara.inspection.comparison import (
    EvidenceComparison,
    EvidenceComparisonExport,
    compare_evidence_revisions,
    redact_evidence_comparison,
)
from fluctara.inspection.evidence import EvidenceInspection, project_evidence_graph

router = APIRouter(prefix="/api/v1/evidence-graphs", tags=["evidence-graphs"])

_store_lock = threading.Lock()
_evidence_store: EvidenceGraphStore | None = None
_evidence_store_path: str | None = None


class StrictRequest(BaseModel):
    """Closed API request body."""

    model_config = ConfigDict(extra="forbid")


class GraphCreateRequest(StrictRequest):
    """Private subject input and public pseudonymous graph content."""

    subject_id: str = Field(
        min_length=1,
        max_length=256,
        pattern=r"^[^\x00-\x1f\x7f-\x9f]+$",
    )
    idempotency_key: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^[^\x00-\x1f\x7f-\x9f]+$",
    )
    purpose_id: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^[^\x00-\x1f\x7f-\x9f]+$",
    )
    objects: list[EvidenceObject] = Field(min_length=1, max_length=256)
    relations: list[EvidenceRelation] = Field(default_factory=list, max_length=512)


class GraphCorrectionRequest(StrictRequest):
    """Exact current revision and replacement graph content."""

    expected_revision: int = Field(ge=1)
    correction_reason: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^[^\x00-\x1f\x7f-\x9f]+$",
    )
    objects: list[EvidenceObject] = Field(min_length=1, max_length=256)
    relations: list[EvidenceRelation] = Field(default_factory=list, max_length=512)


class SubjectPseudonymiseRequest(StrictRequest):
    """Private subject identifier removed from the mapping authority."""

    subject_id: str = Field(
        min_length=1,
        max_length=256,
        pattern=r"^[^\x00-\x1f\x7f-\x9f]+$",
    )


def get_evidence_graph_store() -> EvidenceGraphStore:
    """Return the lazy process authority, rotating when its path changes."""
    global _evidence_store, _evidence_store_path
    path = evidence_graph_db_path()
    with _store_lock:
        if _evidence_store is None or _evidence_store_path != path:
            if _evidence_store is not None:
                _evidence_store.close()
            _evidence_store = EvidenceGraphStore(path)
            _evidence_store_path = path
        return _evidence_store


def reset_evidence_graph_store() -> None:
    """Close the lazy store for isolated application and test lifecycles."""
    global _evidence_store, _evidence_store_path
    with _store_lock:
        if _evidence_store is not None:
            _evidence_store.close()
        _evidence_store = None
        _evidence_store_path = None


def existing_evidence_graph_store() -> EvidenceGraphStore | None:
    """The evidence graph store when graphs can exist: the live one, or one over its file.

    ``None`` when no store is live for the configured path and ``evidence-graph.db`` does not
    exist there, so a rights job does not create an empty database (since 2026-11-24).
    """
    path = evidence_graph_db_path()
    with _store_lock:
        live = _evidence_store is not None and _evidence_store_path == path
    if not live and not Path(path).is_file():
        return None
    return get_evidence_graph_store()


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_evidence_graph(
    request: GraphCreateRequest,
    user_id: str = Depends(get_current_user_id),
    store: EvidenceGraphStore = Depends(get_evidence_graph_store),
) -> Any:
    """Create or idempotently replay one owner-scoped graph."""
    try:
        return store.create_graph(
            user_id,
            request.subject_id,
            request.idempotency_key,
            request.purpose_id,
            request.objects,
            request.relations,
        )
    except EvidenceIdempotencyConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except EvidenceIntegrityError as exc:
        raise HTTPException(503, "Evidence graph integrity unavailable") from exc


@router.post("/{graph_id}/revisions", status_code=status.HTTP_201_CREATED)
async def correct_evidence_graph(
    graph_id: str,
    request: GraphCorrectionRequest,
    user_id: str = Depends(get_current_user_id),
    store: EvidenceGraphStore = Depends(get_evidence_graph_store),
) -> Any:
    """Append one exact immutable correction."""
    try:
        graph = store.correct_graph(
            user_id,
            graph_id,
            request.expected_revision,
            request.correction_reason,
            request.objects,
            request.relations,
        )
    except EvidenceRevisionConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except EvidenceIntegrityError as exc:
        raise HTTPException(503, "Evidence graph integrity unavailable") from exc
    if graph is None:
        raise HTTPException(404, "Evidence graph not found")
    return graph


@router.get("")
async def query_evidence_graphs(
    object_kind: EvidenceObjectKind | None = None,
    object_id: str | None = Query(None, min_length=1, max_length=128),
    object_state: EvidenceObjectState | None = None,
    relation_type: EvidenceRelationType | None = None,
    limit: int = Query(100, ge=1, le=200),
    user_id: str = Depends(get_current_user_id),
    store: EvidenceGraphStore = Depends(get_evidence_graph_store),
) -> Any:
    """Query latest owned graphs by exact typed provenance."""
    try:
        return store.query_graphs(
            user_id,
            object_kind=object_kind,
            object_id=object_id,
            object_state=object_state,
            relation_type=relation_type,
            limit=limit,
        )
    except EvidenceIntegrityError as exc:
        raise HTTPException(503, "Evidence graph integrity unavailable") from exc


@router.post("/subjects/pseudonymise")
async def pseudonymise_evidence_subject(
    request: SubjectPseudonymiseRequest,
    user_id: str = Depends(get_current_user_id),
    store: EvidenceGraphStore = Depends(get_evidence_graph_store),
) -> Any:
    """Remove one private subject mapping without deleting evidence history."""
    return store.pseudonymise_subject(user_id, request.subject_id)


@router.get("/{graph_id}")
async def get_evidence_graph(
    graph_id: str,
    user_id: str = Depends(get_current_user_id),
    store: EvidenceGraphStore = Depends(get_evidence_graph_store),
) -> Any:
    """Return one owned latest graph revision."""
    try:
        graph = store.get_graph(user_id, graph_id)
    except EvidenceIntegrityError as exc:
        raise HTTPException(503, "Evidence graph integrity unavailable") from exc
    if graph is None:
        raise HTTPException(404, "Evidence graph not found")
    return graph


@router.get("/{graph_id}/inspection", response_model=EvidenceInspection)
async def inspect_evidence_graph(
    graph_id: str,
    expected_revision: int = Query(ge=1),
    user_id: str = Depends(get_current_user_id),
    store: EvidenceGraphStore = Depends(get_evidence_graph_store),
) -> EvidenceInspection:
    """Read one owner-scoped current revision as redacted, non-causal relations."""
    try:
        source = store.get_graph(user_id, graph_id)
        if source is None:
            raise HTTPException(404, "Evidence graph not found")
        if source["graph"]["revision"] != expected_revision:
            raise HTTPException(409, "Evidence graph revision changed; reload before inspection")
        return project_evidence_graph(source)
    except EvidenceIntegrityError as exc:
        raise HTTPException(503, "Evidence graph integrity unavailable") from exc
    except ValueError as exc:
        raise HTTPException(503, "Evidence graph inspection unavailable") from exc


@router.get("/{graph_id}/history")
async def get_evidence_graph_history(
    graph_id: str,
    user_id: str = Depends(get_current_user_id),
    store: EvidenceGraphStore = Depends(get_evidence_graph_store),
) -> Any:
    """Return every immutable revision for one owned graph."""
    try:
        history = store.list_history(user_id, graph_id)
    except EvidenceIntegrityError as exc:
        raise HTTPException(503, "Evidence graph integrity unavailable") from exc
    if history is None:
        raise HTTPException(404, "Evidence graph not found")
    return history


@router.get("/{graph_id}/comparison", response_model=EvidenceComparison)
async def compare_evidence_graph(
    graph_id: str,
    base_revision: int = Query(ge=1),
    target_revision: int = Query(ge=1),
    expected_current_revision: int = Query(ge=1),
    user_id: str = Depends(get_current_user_id),
    store: EvidenceGraphStore = Depends(get_evidence_graph_store),
) -> EvidenceComparison:
    """Compare exact owned revisions against an integrity-checked current head."""
    if base_revision >= target_revision or target_revision > expected_current_revision:
        raise HTTPException(422, "Comparison requires ascending distinct revisions")
    try:
        sources = store.comparison_sources(
            user_id, graph_id, base_revision, target_revision, expected_current_revision
        )
        if sources is None:
            raise HTTPException(404, "Evidence graph not found")
        return compare_evidence_revisions(*sources)
    except EvidenceRevisionConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except EvidenceIntegrityError as exc:
        raise HTTPException(503, "Evidence graph integrity unavailable") from exc
    except ValueError as exc:
        raise HTTPException(503, "Evidence graph comparison unavailable") from exc


@router.get("/{graph_id}/comparison/export", response_model=EvidenceComparisonExport)
async def export_evidence_comparison(
    graph_id: str,
    base_revision: int = Query(ge=1),
    target_revision: int = Query(ge=1),
    expected_current_revision: int = Query(ge=1),
    user_id: str = Depends(get_current_user_id),
    store: EvidenceGraphStore = Depends(get_evidence_graph_store),
) -> EvidenceComparisonExport:
    """Export a current-head-bound diff without source IDs or private values."""
    comparison = await compare_evidence_graph(
        graph_id,
        base_revision,
        target_revision,
        expected_current_revision,
        user_id,
        store,
    )
    return redact_evidence_comparison(comparison)


@router.get("/{graph_id}/export")
async def export_evidence_graph(
    graph_id: str,
    user_id: str = Depends(get_current_user_id),
    store: EvidenceGraphStore = Depends(get_evidence_graph_store),
) -> Any:
    """Export complete pseudonymous graph history."""
    try:
        export = store.export_graph(user_id, graph_id)
    except EvidenceIntegrityError as exc:
        raise HTTPException(503, "Evidence graph integrity unavailable") from exc
    if export is None:
        raise HTTPException(404, "Evidence graph not found")
    return export


@router.get("/{graph_id}/integrity")
async def verify_evidence_graph(
    graph_id: str,
    user_id: str = Depends(get_current_user_id),
    store: EvidenceGraphStore = Depends(get_evidence_graph_store),
) -> Any:
    """Verify one owned graph's complete revision chain and head."""
    integrity = store.verify_integrity(user_id, graph_id)
    if integrity is None:
        raise HTTPException(404, "Evidence graph not found")
    return asdict(integrity)


__all__ = [
    "existing_evidence_graph_store",
    "get_evidence_graph_store",
    "reset_evidence_graph_store",
    "router",
]
