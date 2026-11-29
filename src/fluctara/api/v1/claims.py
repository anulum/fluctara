# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Claim Lifecycle API
"""Owner claim custody and operator-only accountable human review routes."""

from __future__ import annotations

import threading
from collections.abc import Sequence
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, status

from fluctara.api.v1.deps import get_current_user_id, require_operator
from fluctara.api.v1.evidence_graph import get_evidence_graph_store
from fluctara.claims.contracts import (
    ClaimAction,
    ClaimCorrection,
    ClaimEvidenceDisclosure,
    ClaimEvidenceDisclosurePage,
    ClaimEvidenceReference,
    ClaimLifecycleRevision,
    ClaimPage,
    ClaimPromotion,
    ClaimRevocation,
    ClaimSubmission,
)
from fluctara.claims.policy import ClaimPolicyViolation, disclosure_for_claim
from fluctara.claims.store import (
    ClaimIdempotencyConflict,
    ClaimIntegrityError,
    ClaimLifecycleStore,
    ClaimRevisionConflict,
)
from fluctara.config import claim_lifecycle_db_path
from fluctara.contracts.evidence_graph import (
    EvidenceObjectKind,
    EvidenceObjectState,
    EvidenceRelationType,
)
from fluctara.evidence.graph import EvidenceGraphStore, EvidenceIntegrityError

router = APIRouter(prefix="/api/v1/claims", tags=["claims"])

_store_lock = threading.Lock()
_claim_store: ClaimLifecycleStore | None = None
_claim_store_path: str | None = None


def get_claim_lifecycle_store() -> ClaimLifecycleStore:
    """Return the lazy claim authority, rotating when its path changes."""

    global _claim_store, _claim_store_path
    path = claim_lifecycle_db_path()
    with _store_lock:
        if _claim_store is None or _claim_store_path != path:
            if _claim_store is not None:
                _claim_store.close()
            _claim_store = ClaimLifecycleStore(path)
            _claim_store_path = path
        return _claim_store


def reset_claim_lifecycle_store() -> None:
    """Close the lazy store for isolated application and test lifecycles."""

    global _claim_store, _claim_store_path
    with _store_lock:
        if _claim_store is not None:
            _claim_store.close()
        _claim_store = None
        _claim_store_path = None


def existing_claim_lifecycle_store() -> ClaimLifecycleStore | None:
    """The claim lifecycle store when claims can exist: the live one, or one over its file.

    ``None`` when no store is live for the configured path and ``claim-lifecycle.db`` does not
    exist there, so a rights job does not create an empty database (since 2026-11-24).
    """
    path = claim_lifecycle_db_path()
    with _store_lock:
        live = _claim_store is not None and _claim_store_path == path
    if not live and not Path(path).is_file():
        return None
    return get_claim_lifecycle_store()


def _evidence_is_clear(
    owner_id: str,
    references: Sequence[ClaimEvidenceReference],
    evidence_store: EvidenceGraphStore,
    *,
    claim_id: str | None,
) -> bool:
    for reference in references:
        envelope = evidence_store.get_graph(owner_id, reference.graph_id)
        if envelope is None:
            return False
        graph = envelope["graph"]
        if (
            graph["revision"] != reference.graph_revision
            or envelope["revision_digest"] != reference.graph_sha256
        ):
            return False
        if any(item["state"] != EvidenceObjectState.PRESENT for item in graph["objects"]):
            return False
        if claim_id is None:
            continue
        claim_objects = {
            item["object_id"]
            for item in graph["objects"]
            if item["kind"] == EvidenceObjectKind.CLAIM_STATE
        }
        if claim_id not in claim_objects:
            return False
        if any(
            relation["relation_type"] == EvidenceRelationType.CONTRADICTS_CLAIM
            and relation["target_object_id"] == claim_id
            for relation in graph["relations"]
        ):
            return False
    return True


_WRITE_REFUSALS: tuple[type[Exception], ...] = (
    ClaimIdempotencyConflict,
    ClaimRevisionConflict,
    ClaimPolicyViolation,
    ClaimIntegrityError,
    EvidenceIntegrityError,
)
"""Authored refusals a lifecycle write may raise; anything else stays a server error."""


def _write_refusal(exc: Exception) -> HTTPException:
    """Map one authored write refusal from ``_WRITE_REFUSALS`` to its caller response.

    Conflicts and policy refusals carry fixed sentences written in the claim producers, so
    their text is returned; integrity failures get a fixed sentence without stored detail.
    """

    if isinstance(exc, (ClaimIdempotencyConflict, ClaimRevisionConflict)):
        return HTTPException(409, str(exc))
    if isinstance(exc, ClaimPolicyViolation):
        return HTTPException(422, str(exc))
    return HTTPException(503, "Claim or evidence integrity unavailable")


@router.post("", response_model=ClaimLifecycleRevision, status_code=status.HTTP_201_CREATED)
def submit_claim(
    request: ClaimSubmission,
    owner_id: str = Depends(get_current_user_id),
    store: ClaimLifecycleStore = Depends(get_claim_lifecycle_store),
    evidence_store: EvidenceGraphStore = Depends(get_evidence_graph_store),
) -> ClaimLifecycleRevision:
    """Submit one owner claim after resolving every exact evidence revision."""

    try:
        if not _evidence_is_clear(owner_id, request.evidence, evidence_store, claim_id=None):
            raise ClaimPolicyViolation(
                "claim evidence is missing, stale, withdrawn, or unavailable"
            )
        return store.submit_claim(owner_id, request)
    except _WRITE_REFUSALS as exc:
        raise _write_refusal(exc) from exc


@router.get("", response_model=ClaimPage)
def list_owned_claims(
    limit: int = Query(100, ge=1, le=200),
    owner_id: str = Depends(get_current_user_id),
    store: ClaimLifecycleStore = Depends(get_claim_lifecycle_store),
) -> ClaimPage:
    """List authenticated current claims owned by the caller."""

    try:
        return ClaimPage(items=store.list_claims(owner_id, limit=limit))
    except ClaimIntegrityError as exc:
        raise HTTPException(503, "Claim integrity unavailable") from exc


def _disclosure_evidence_is_clear(
    owner_id: str,
    claim: ClaimLifecycleRevision,
    evidence_store: EvidenceGraphStore,
) -> bool:
    """Re-verify attached evidence graphs at disclosure time without mutating claim history."""

    for reference in claim.evidence:
        envelope = evidence_store.get_graph(owner_id, reference.graph_id)
        if envelope is None:
            return False
        graph = envelope["graph"]
        if (
            graph["revision"] != reference.graph_revision
            or envelope["revision_digest"] != reference.graph_sha256
        ):
            return False
        if any(item["state"] != EvidenceObjectState.PRESENT for item in graph["objects"]):
            return False
        if any(
            relation["relation_type"] == EvidenceRelationType.CONTRADICTS_CLAIM
            and relation["target_object_id"] == claim.claim_id
            for relation in graph["relations"]
        ):
            return False
        if claim.action is ClaimAction.PROMOTE:
            claim_objects = {
                item["object_id"]
                for item in graph["objects"]
                if item["kind"] == EvidenceObjectKind.CLAIM_STATE
            }
            if claim.claim_id not in claim_objects:
                return False
    return True


@router.get("/disclosures", response_model=ClaimEvidenceDisclosurePage)
def list_claim_disclosures(
    limit: int = Query(100, ge=1, le=200),
    evidence_graph_id: str | None = Query(default=None, min_length=1, max_length=128),
    source_id: str | None = Query(default=None, min_length=1, max_length=128),
    evidence_graph_ids: list[str] | None = Query(default=None),
    source_ids: list[str] | None = Query(default=None),
    owner_id: str = Depends(get_current_user_id),
    store: ClaimLifecycleStore = Depends(get_claim_lifecycle_store),
    evidence_store: EvidenceGraphStore = Depends(get_evidence_graph_store),
) -> ClaimEvidenceDisclosurePage:
    """List authenticated claim disclosures filtered before limiting with live evidence checks."""

    try:
        claims = store.list_claims(owner_id, limit=None)
    except ClaimIntegrityError as exc:
        raise HTTPException(503, "Claim integrity unavailable") from exc

    multi_sources = {s.strip() for s in (source_ids or []) if s.strip()}
    multi_graphs = {g.strip() for g in (evidence_graph_ids or []) if g.strip()}
    disclosures: list[ClaimEvidenceDisclosure] = []
    truncated = False
    for item in claims:
        if source_id is not None and item.source.source_id != source_id:
            continue
        if evidence_graph_id is not None and not any(
            ref.graph_id == evidence_graph_id for ref in item.evidence
        ):
            continue
        if multi_sources or multi_graphs:
            matches_source = bool(multi_sources and item.source.source_id in multi_sources)
            matches_graph = bool(
                multi_graphs and any(ref.graph_id in multi_graphs for ref in item.evidence)
            )
            if not (matches_source or matches_graph):
                continue
        if len(disclosures) >= limit:
            truncated = True
            break
        try:
            ev_clear = _disclosure_evidence_is_clear(owner_id, item, evidence_store)
        except EvidenceIntegrityError as exc:
            raise HTTPException(503, "Claim or evidence integrity unavailable") from exc
        disclosures.append(disclosure_for_claim(item, evidence_clear=ev_clear))
    return ClaimEvidenceDisclosurePage(items=tuple(disclosures), truncated=truncated)


@router.get("/review-queue", response_model=ClaimPage)
def list_claim_review_queue(
    limit: int = Query(100, ge=1, le=200),
    _reviewer_id: str = Depends(require_operator),
    store: ClaimLifecycleStore = Depends(get_claim_lifecycle_store),
) -> ClaimPage:
    """List current claims visible to an accountable operator reviewer."""

    try:
        return ClaimPage(items=store.list_for_review(limit=limit))
    except ClaimIntegrityError as exc:
        raise HTTPException(503, "Claim integrity unavailable") from exc


@router.get("/{claim_id}", response_model=ClaimLifecycleRevision)
def get_owned_claim(
    claim_id: str,
    owner_id: str = Depends(get_current_user_id),
    store: ClaimLifecycleStore = Depends(get_claim_lifecycle_store),
) -> ClaimLifecycleRevision:
    """Return one current owner claim without leaking foreign identity."""

    try:
        claim = store.get_claim(owner_id, claim_id)
    except ClaimIntegrityError as exc:
        raise HTTPException(503, "Claim integrity unavailable") from exc
    if claim is None:
        raise HTTPException(404, "Claim not found")
    return claim


@router.get("/{claim_id}/history", response_model=tuple[ClaimLifecycleRevision, ...])
def get_owned_claim_history(
    claim_id: str,
    owner_id: str = Depends(get_current_user_id),
    store: ClaimLifecycleStore = Depends(get_claim_lifecycle_store),
) -> tuple[ClaimLifecycleRevision, ...]:
    """Return every immutable revision of one owner claim."""

    try:
        history = store.list_history(owner_id, claim_id)
    except ClaimIntegrityError as exc:
        raise HTTPException(503, "Claim integrity unavailable") from exc
    if history is None:
        raise HTTPException(404, "Claim not found")
    return history


@router.post(
    "/{claim_id}/promotions",
    response_model=ClaimLifecycleRevision,
    status_code=status.HTTP_201_CREATED,
)
def promote_claim(
    claim_id: str,
    request: ClaimPromotion,
    reviewer_id: str = Depends(require_operator),
    store: ClaimLifecycleStore = Depends(get_claim_lifecycle_store),
    evidence_store: EvidenceGraphStore = Depends(get_evidence_graph_store),
) -> ClaimLifecycleRevision:
    """Record one adjacent promotion after accountable human evidence review."""

    try:
        current = store.get_for_review(claim_id)
        if current is None:
            raise ClaimRevisionConflict("claim is unavailable")
        evidence_clear = _evidence_is_clear(
            current.owner_id,
            request.evidence,
            evidence_store,
            claim_id=claim_id,
        )
        return store.promote_claim(
            reviewer_id,
            claim_id,
            request,
            evidence_clear=evidence_clear,
        )
    except _WRITE_REFUSALS as exc:
        raise _write_refusal(exc) from exc


@router.post(
    "/{claim_id}/corrections",
    response_model=ClaimLifecycleRevision,
    status_code=status.HTTP_201_CREATED,
)
def correct_claim(
    claim_id: str,
    request: ClaimCorrection,
    owner_id: str = Depends(get_current_user_id),
    store: ClaimLifecycleStore = Depends(get_claim_lifecycle_store),
    evidence_store: EvidenceGraphStore = Depends(get_evidence_graph_store),
) -> ClaimLifecycleRevision:
    """Append an owner correction after resolving replacement evidence."""

    try:
        if not _evidence_is_clear(owner_id, request.evidence, evidence_store, claim_id=None):
            raise ClaimPolicyViolation("correction evidence is missing, stale, or withdrawn")
        corrected = store.correct_claim(owner_id, claim_id, request)
        if corrected is None:
            raise HTTPException(404, "Claim not found")
        return corrected
    except _WRITE_REFUSALS as exc:
        raise _write_refusal(exc) from exc


@router.post(
    "/{claim_id}/revocations",
    response_model=ClaimLifecycleRevision,
    status_code=status.HTTP_201_CREATED,
)
def revoke_claim(
    claim_id: str,
    request: ClaimRevocation,
    owner_id: str = Depends(get_current_user_id),
    store: ClaimLifecycleStore = Depends(get_claim_lifecycle_store),
) -> ClaimLifecycleRevision:
    """Append an owner revocation without deleting lifecycle history."""

    try:
        revoked = store.revoke_claim(owner_id, claim_id, request)
        if revoked is None:
            raise HTTPException(404, "Claim not found")
        return revoked
    except _WRITE_REFUSALS as exc:
        raise _write_refusal(exc) from exc


__all__ = [
    "existing_claim_lifecycle_store",
    "get_claim_lifecycle_store",
    "reset_claim_lifecycle_store",
    "router",
]
