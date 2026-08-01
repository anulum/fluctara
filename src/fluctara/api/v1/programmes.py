# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme Catalogue API
"""Authenticated catalogue reads and operator-scoped local mutations."""

from __future__ import annotations

from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException

from fluctara.api.v1.deps import get_current_user_id, require_operator
from fluctara.contracts.programme_catalogue import (
    CollectionMembersReplace,
    Programme,
    ProgrammeAsset,
    ProgrammeAssetCreate,
    ProgrammeAuditEvent,
    ProgrammeCatalogueExport,
    ProgrammeCollection,
    ProgrammeCollectionCreate,
    ProgrammeCreate,
    ProgrammeSku,
    ProgrammeSkuCreate,
    ProgrammeVersion,
    ProgrammeVersionCreate,
    ProgrammeVersionTransition,
)
from fluctara.db.deps import Session, get_db
from fluctara.programmes.store import (
    ProgrammeConflictError,
    ProgrammeNotFoundError,
    ProgrammeStore,
    ProgrammeTransitionError,
)

router = APIRouter(prefix="/api/v1/programmes", tags=["programmes"])


def _store(db: Session = Depends(get_db)) -> ProgrammeStore:
    return ProgrammeStore(db)


UserId = Annotated[str, Depends(get_current_user_id)]
OperatorId = Annotated[str, Depends(require_operator)]
Store = Annotated[ProgrammeStore, Depends(_store)]


def _raise_store_error(exc: Exception) -> NoReturn:
    if isinstance(exc, ProgrammeNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from None
    if isinstance(exc, ProgrammeConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from None
    if isinstance(exc, ProgrammeTransitionError):
        raise HTTPException(status_code=422, detail=str(exc)) from None
    raise exc


@router.post("", response_model=Programme, status_code=201)
def create_programme(
    request: ProgrammeCreate,
    operator_id: OperatorId,
    store: Store,
) -> Programme:
    """Create one stable identity in the operator's owner scope."""

    try:
        return store.create_programme(operator_id, operator_id, request)
    except ProgrammeConflictError as exc:
        _raise_store_error(exc)


@router.get("", response_model=list[Programme])
def list_programmes(user_id: UserId, store: Store) -> list[Programme]:
    """List the authenticated owner's stable programme identities."""

    return list(store.list_programmes(user_id))


@router.get("/export", response_model=ProgrammeCatalogueExport)
def export_catalogue(user_id: UserId, store: Store) -> ProgrammeCatalogueExport:
    """Export all local catalogue history and its deterministic digest."""

    return store.export_catalogue(user_id)


@router.get("/audit", response_model=list[ProgrammeAuditEvent])
def list_audit(user_id: UserId, store: Store) -> list[ProgrammeAuditEvent]:
    """Read the authenticated owner's hash-chained mutation trail."""

    return list(store.list_audit(user_id))


@router.get("/assets", response_model=list[ProgrammeAsset])
def list_all_assets(user_id: UserId, store: Store) -> list[ProgrammeAsset]:
    """List all immutable assets in the authenticated owner scope."""

    return list(store.list_assets(user_id))


@router.get("/skus", response_model=list[ProgrammeSku])
def list_all_skus(user_id: UserId, store: Store) -> list[ProgrammeSku]:
    """List local-only SKU metadata without provider assertions."""

    return list(store.list_skus(user_id))


@router.post("/collections", response_model=ProgrammeCollection, status_code=201)
def create_collection(
    request: ProgrammeCollectionCreate,
    operator_id: OperatorId,
    store: Store,
) -> ProgrammeCollection:
    """Create a stable collection with an empty first revision."""

    try:
        return store.create_collection(operator_id, operator_id, request)
    except ProgrammeConflictError as exc:
        _raise_store_error(exc)


@router.get("/collections", response_model=list[ProgrammeCollection])
def list_collections(user_id: UserId, store: Store) -> list[ProgrammeCollection]:
    """List latest collection membership revisions."""

    return list(store.list_collections(user_id))


@router.get("/collections/{collection_id}", response_model=ProgrammeCollection)
def get_collection(
    collection_id: str,
    user_id: UserId,
    store: Store,
) -> ProgrammeCollection:
    """Read one owner-scoped collection revision."""

    try:
        return store.get_collection(user_id, collection_id)
    except ProgrammeNotFoundError as exc:
        _raise_store_error(exc)


@router.put("/collections/{collection_id}/members", response_model=ProgrammeCollection)
def replace_collection_members(
    collection_id: str,
    request: CollectionMembersReplace,
    operator_id: OperatorId,
    store: Store,
) -> ProgrammeCollection:
    """Append an ordered exact-version membership snapshot."""

    try:
        return store.replace_collection_members(
            operator_id,
            operator_id,
            collection_id,
            request,
        )
    except (
        ProgrammeConflictError,
        ProgrammeNotFoundError,
        ProgrammeTransitionError,
    ) as exc:
        _raise_store_error(exc)


@router.get("/{programme_id}", response_model=Programme)
def get_programme(programme_id: str, user_id: UserId, store: Store) -> Programme:
    """Read one stable owner-scoped programme identity."""

    try:
        return store.get_programme(user_id, programme_id)
    except ProgrammeNotFoundError as exc:
        _raise_store_error(exc)


@router.post("/{programme_id}/versions", response_model=ProgrammeVersion, status_code=201)
def create_version(
    programme_id: str,
    request: ProgrammeVersionCreate,
    operator_id: OperatorId,
    store: Store,
) -> ProgrammeVersion:
    """Append immutable version content in draft state."""

    try:
        return store.create_version(operator_id, operator_id, programme_id, request)
    except (ProgrammeConflictError, ProgrammeNotFoundError) as exc:
        _raise_store_error(exc)


@router.get("/{programme_id}/versions", response_model=list[ProgrammeVersion])
def list_versions(
    programme_id: str,
    user_id: UserId,
    store: Store,
) -> list[ProgrammeVersion]:
    """List all immutable versions, including retired history."""

    try:
        return list(store.list_versions(user_id, programme_id))
    except ProgrammeNotFoundError as exc:
        _raise_store_error(exc)


@router.get("/{programme_id}/versions/{version}", response_model=ProgrammeVersion)
def get_version(
    programme_id: str,
    version: str,
    user_id: UserId,
    store: Store,
) -> ProgrammeVersion:
    """Read immutable version content and its latest state."""

    try:
        return store.get_version(user_id, programme_id, version)
    except ProgrammeNotFoundError as exc:
        _raise_store_error(exc)


@router.post(
    "/{programme_id}/versions/{version}/transitions",
    response_model=ProgrammeVersion,
)
def transition_version(
    programme_id: str,
    version: str,
    request: ProgrammeVersionTransition,
    operator_id: OperatorId,
    store: Store,
) -> ProgrammeVersion:
    """Append a validated lifecycle state."""

    try:
        return store.transition_version(
            operator_id,
            operator_id,
            programme_id,
            version,
            request,
        )
    except (
        ProgrammeConflictError,
        ProgrammeNotFoundError,
        ProgrammeTransitionError,
    ) as exc:
        _raise_store_error(exc)


@router.post("/{programme_id}/assets", response_model=ProgrammeAsset, status_code=201)
def add_asset(
    programme_id: str,
    request: ProgrammeAssetCreate,
    operator_id: OperatorId,
    store: Store,
) -> ProgrammeAsset:
    """Attach an immutable digest-addressed technical object."""

    try:
        return store.add_asset(operator_id, operator_id, programme_id, request)
    except (
        ProgrammeConflictError,
        ProgrammeNotFoundError,
        ProgrammeTransitionError,
    ) as exc:
        _raise_store_error(exc)


@router.get("/{programme_id}/assets", response_model=list[ProgrammeAsset])
def list_assets(
    programme_id: str,
    user_id: UserId,
    store: Store,
) -> list[ProgrammeAsset]:
    """List one programme's immutable technical objects."""

    try:
        return list(store.list_assets(user_id, programme_id))
    except ProgrammeNotFoundError as exc:
        _raise_store_error(exc)


@router.post("/{programme_id}/skus", response_model=ProgrammeSku, status_code=201)
def add_sku(
    programme_id: str,
    request: ProgrammeSkuCreate,
    operator_id: OperatorId,
    store: Store,
) -> ProgrammeSku:
    """Create local-only SKU metadata without any provider write."""

    try:
        return store.add_sku(operator_id, operator_id, programme_id, request)
    except (ProgrammeConflictError, ProgrammeNotFoundError) as exc:
        _raise_store_error(exc)


@router.get("/{programme_id}/skus", response_model=list[ProgrammeSku])
def list_skus(
    programme_id: str,
    user_id: UserId,
    store: Store,
) -> list[ProgrammeSku]:
    """List one programme's local-only SKU metadata."""

    try:
        return list(store.list_skus(user_id, programme_id))
    except ProgrammeNotFoundError as exc:
        _raise_store_error(exc)
