# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme Catalogue Store
"""Transactional owner-scoped programme catalogue persistence."""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TypeVar, cast

from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.contracts.programme_catalogue import (
    CollectionMember,
    CollectionMembersReplace,
    Programme,
    ProgrammeAsset,
    ProgrammeAssetCreate,
    ProgrammeAuditEvent,
    ProgrammeCatalogueExport,
    ProgrammeCollection,
    ProgrammeCollectionCreate,
    ProgrammeCreate,
    ProgrammeLifecycle,
    ProgrammeSku,
    ProgrammeSkuCreate,
    ProgrammeVersion,
    ProgrammeVersionCreate,
    ProgrammeVersionTransition,
    canonical_programme_json,
    programme_catalogue_digest,
)
from fluctara.db.models import (
    ProgrammeAssetRecord,
    ProgrammeAuditRecord,
    ProgrammeCollectionRecord,
    ProgrammeCollectionRevisionRecord,
    ProgrammeIdempotencyRecord,
    ProgrammeRecord,
    ProgrammeSkuRecord,
    ProgrammeVersionRecord,
    ProgrammeVersionStateRecord,
)


class ProgrammeNotFoundError(LookupError):
    """A catalogue object is absent or belongs to another owner."""


class ProgrammeConflictError(RuntimeError):
    """Optimistic revision, idempotency, digest, or identity conflict."""


class ProgrammeTransitionError(RuntimeError):
    """A requested lifecycle or catalogue mutation is unsafe."""


_TRANSITIONS: dict[ProgrammeLifecycle, frozenset[ProgrammeLifecycle]] = {
    ProgrammeLifecycle.DRAFT: frozenset({ProgrammeLifecycle.ACTIVE, ProgrammeLifecycle.WITHDRAWN}),
    ProgrammeLifecycle.ACTIVE: frozenset(
        {ProgrammeLifecycle.WITHDRAWN, ProgrammeLifecycle.SUPERSEDED}
    ),
    ProgrammeLifecycle.WITHDRAWN: frozenset(),
    ProgrammeLifecycle.SUPERSEDED: frozenset(),
}

_ModelT = TypeVar("_ModelT", bound=BaseModel)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _event_digest(
    *,
    event_id: str,
    operator_id: str,
    action: str,
    entity_kind: str,
    entity_id: str,
    idempotency_key: str,
    resulting_revision: int,
    occurred_at: datetime,
    previous_event_sha256: str | None,
) -> str:
    return programme_catalogue_digest(
        {
            "schema": "fluctara.programme-catalogue-audit.v1",
            "event_id": event_id,
            "operator_id": operator_id,
            "action": action,
            "entity_kind": entity_kind,
            "entity_id": entity_id,
            "idempotency_key": idempotency_key,
            "resulting_revision": resulting_revision,
            "occurred_at": occurred_at,
            "previous_event_sha256": previous_event_sha256,
        }
    )


class ProgrammeStore:
    """Normalized catalogue with immutable content and append-only histories."""

    _LOCK_COUNT = 64
    _locks = tuple(threading.RLock() for _ in range(_LOCK_COUNT))

    def __init__(
        self,
        db: Session,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """Bind the programme catalogue to its database session and history clock."""
        self._db = db
        self._now = now or (lambda: datetime.now(UTC))

    def _lock(self, owner_id: str, identity: str) -> threading.RLock:
        return self._locks[hash(f"{owner_id}:{identity}") % self._LOCK_COUNT]

    def create_programme(
        self,
        owner_id: str,
        operator_id: str,
        request: ProgrammeCreate,
    ) -> Programme:
        """Create stable identity or replay the exact prior result."""
        action = "programme.create"
        replay_action = self._scoped_action(action, request.programme_id or request.slug)
        with self._lock(owner_id, request.programme_id or request.slug):
            replay = self._replay(owner_id, replay_action, request, Programme)
            if replay is not None:
                return replay
            programme_id = request.programme_id or f"programme-{uuid.uuid4().hex}"
            now = self._now()
            result = Programme(
                programme_id=programme_id,
                slug=request.slug,
                title=request.title,
                revision=1,
                created_at=now,
                updated_at=now,
            )
            self._db.add(
                ProgrammeRecord(
                    owner_id=owner_id,
                    programme_id=programme_id,
                    slug=request.slug,
                    title=request.title,
                    revision=1,
                    created_at=now,
                    updated_at=now,
                )
            )
            self._audit(
                owner_id=owner_id,
                operator_id=operator_id,
                action=action,
                entity_kind="programme",
                entity_id=programme_id,
                idempotency_key=request.idempotency_key,
                resulting_revision=1,
                occurred_at=now,
            )
            self._remember(owner_id, replay_action, request, result)
            self._commit("programme identity already exists")
            return result

    def get_programme(self, owner_id: str, programme_id: str) -> Programme:
        """Read one owner-scoped stable identity."""
        return self._programme(self._programme_row(owner_id, programme_id))

    def list_programmes(self, owner_id: str) -> tuple[Programme, ...]:
        """List stable identities in deterministic identifier order."""
        rows = (
            self._db.query(ProgrammeRecord)
            .filter(ProgrammeRecord.owner_id == owner_id)
            .order_by(ProgrammeRecord.programme_id)
            .all()
        )
        return tuple(self._programme(row) for row in rows)

    def create_version(
        self,
        owner_id: str,
        operator_id: str,
        programme_id: str,
        request: ProgrammeVersionCreate,
    ) -> ProgrammeVersion:
        """Append immutable version content and its initial draft state."""
        action = "programme.version.create"
        replay_action = self._scoped_action(action, programme_id)
        with self._lock(owner_id, programme_id):
            replay = self._replay(owner_id, replay_action, request, ProgrammeVersion)
            if replay is not None:
                return replay
            programme = self._programme_row(owner_id, programme_id)
            self._expect_revision(programme.revision, request.expected_revision)
            if request.supersedes_version is not None:
                self._version_row(owner_id, programme_id, request.supersedes_version)
            now = self._now()
            content: dict[str, object] = {
                "programme_id": programme_id,
                "version": request.version,
                "name": request.name,
                "description": request.description,
                "locales": request.locales,
                "compatibility": request.compatibility,
                "evidence_ceiling": request.evidence_ceiling,
                "supersedes_version": request.supersedes_version,
            }
            content_sha256 = programme_catalogue_digest(content)
            result = ProgrammeVersion(
                programme_id=programme_id,
                version=request.version,
                name=request.name,
                description=request.description,
                locales=request.locales,
                compatibility=request.compatibility,
                evidence_ceiling=request.evidence_ceiling,
                supersedes_version=request.supersedes_version,
                content_sha256=content_sha256,
                lifecycle=ProgrammeLifecycle.DRAFT,
                state_revision=1,
                created_at=now,
                state_changed_at=now,
            )
            self._db.add(
                ProgrammeVersionRecord(
                    owner_id=owner_id,
                    programme_id=programme_id,
                    version=request.version,
                    content_sha256=content_sha256,
                    content_json=canonical_programme_json(content),
                    created_at=now,
                )
            )
            self._db.add(
                ProgrammeVersionStateRecord(
                    owner_id=owner_id,
                    programme_id=programme_id,
                    version=request.version,
                    state_revision=1,
                    lifecycle=ProgrammeLifecycle.DRAFT.value,
                    reason="initial_draft",
                    changed_at=now,
                )
            )
            revision = self._advance_programme(programme, request.expected_revision, now)
            self._audit(
                owner_id=owner_id,
                operator_id=operator_id,
                action=action,
                entity_kind="programme_version",
                entity_id=f"{programme_id}:{request.version}",
                idempotency_key=request.idempotency_key,
                resulting_revision=revision,
                occurred_at=now,
            )
            self._remember(owner_id, replay_action, request, result)
            self._commit("programme version identity or content already exists")
            return result

    def get_version(
        self,
        owner_id: str,
        programme_id: str,
        version: str,
    ) -> ProgrammeVersion:
        """Read immutable content joined to the latest lifecycle state."""
        return self._version(owner_id, self._version_row(owner_id, programme_id, version))

    def list_versions(
        self,
        owner_id: str,
        programme_id: str,
    ) -> tuple[ProgrammeVersion, ...]:
        """List every version, including withdrawn and superseded history."""
        self._programme_row(owner_id, programme_id)
        rows = (
            self._db.query(ProgrammeVersionRecord)
            .filter(
                ProgrammeVersionRecord.owner_id == owner_id,
                ProgrammeVersionRecord.programme_id == programme_id,
            )
            .order_by(ProgrammeVersionRecord.version)
            .all()
        )
        return tuple(self._version(owner_id, row) for row in rows)

    def transition_version(
        self,
        owner_id: str,
        operator_id: str,
        programme_id: str,
        version: str,
        request: ProgrammeVersionTransition,
    ) -> ProgrammeVersion:
        """Append a validated lifecycle state without rewriting version content."""
        action = "programme.version.transition"
        replay_action = self._scoped_action(action, programme_id, version)
        with self._lock(owner_id, programme_id):
            replay = self._replay(owner_id, replay_action, request, ProgrammeVersion)
            if replay is not None:
                return replay
            programme = self._programme_row(owner_id, programme_id)
            self._expect_revision(programme.revision, request.expected_revision)
            version_row = self._version_row(owner_id, programme_id, version)
            current = self._latest_state(owner_id, programme_id, version)
            current_lifecycle = ProgrammeLifecycle(current.lifecycle)
            if request.target not in _TRANSITIONS[current_lifecycle]:
                raise ProgrammeTransitionError(
                    f"transition {current_lifecycle.value}->{request.target.value} is not allowed"
                )
            if request.superseded_by_version is not None:
                if request.superseded_by_version == version:
                    raise ProgrammeTransitionError("a version cannot supersede itself")
                replacement = self.get_version(
                    owner_id,
                    programme_id,
                    request.superseded_by_version,
                )
                if replacement.lifecycle is not ProgrammeLifecycle.ACTIVE:
                    raise ProgrammeTransitionError("superseding version must already be active")
            now = self._now()
            state_revision = current.state_revision + 1
            self._db.add(
                ProgrammeVersionStateRecord(
                    owner_id=owner_id,
                    programme_id=programme_id,
                    version=version,
                    state_revision=state_revision,
                    lifecycle=request.target.value,
                    superseded_by_version=request.superseded_by_version,
                    reason=request.reason,
                    changed_at=now,
                )
            )
            revision = self._advance_programme(programme, request.expected_revision, now)
            result = self._version_from_rows(
                version_row,
                lifecycle=request.target,
                state_revision=state_revision,
                superseded_by_version=request.superseded_by_version,
                state_changed_at=now,
            )
            self._audit(
                owner_id=owner_id,
                operator_id=operator_id,
                action=action,
                entity_kind="programme_version",
                entity_id=f"{programme_id}:{version}",
                idempotency_key=request.idempotency_key,
                resulting_revision=revision,
                occurred_at=now,
            )
            self._remember(owner_id, replay_action, request, result)
            self._commit("concurrent programme lifecycle conflict")
            return result

    def add_asset(
        self,
        owner_id: str,
        operator_id: str,
        programme_id: str,
        request: ProgrammeAssetCreate,
    ) -> ProgrammeAsset:
        """Attach one digest-addressed technical object."""
        action = "programme.asset.create"
        replay_action = self._scoped_action(action, programme_id)
        with self._lock(owner_id, programme_id):
            replay = self._replay(owner_id, replay_action, request, ProgrammeAsset)
            if replay is not None:
                return replay
            programme = self._programme_row(owner_id, programme_id)
            self._expect_revision(programme.revision, request.expected_revision)
            version = self.get_version(owner_id, programme_id, request.version)
            if version.lifecycle in {
                ProgrammeLifecycle.WITHDRAWN,
                ProgrammeLifecycle.SUPERSEDED,
            }:
                raise ProgrammeTransitionError("retired versions cannot accept new assets")
            now = self._now()
            asset_id = request.asset_id or f"asset-{uuid.uuid4().hex}"
            result = ProgrammeAsset(
                asset_id=asset_id,
                programme_id=programme_id,
                version=request.version,
                role=request.role,
                artifact_sha256=request.artifact_sha256,
                media_type=request.media_type,
                byte_length=request.byte_length,
                codec=request.codec,
                locale=request.locale,
                created_at=now,
            )
            self._db.add(
                ProgrammeAssetRecord(
                    owner_id=owner_id,
                    asset_id=asset_id,
                    programme_id=programme_id,
                    version=request.version,
                    asset_json=result.model_dump_json(),
                    artifact_sha256=request.artifact_sha256,
                    created_at=now,
                )
            )
            revision = self._advance_programme(programme, request.expected_revision, now)
            self._audit(
                owner_id=owner_id,
                operator_id=operator_id,
                action=action,
                entity_kind="programme_asset",
                entity_id=asset_id,
                idempotency_key=request.idempotency_key,
                resulting_revision=revision,
                occurred_at=now,
            )
            self._remember(owner_id, replay_action, request, result)
            self._commit("asset identity or digest already exists")
            return result

    def list_assets(
        self,
        owner_id: str,
        programme_id: str | None = None,
    ) -> tuple[ProgrammeAsset, ...]:
        """List immutable assets, optionally for one owner-scoped programme."""
        query = self._db.query(ProgrammeAssetRecord).filter(
            ProgrammeAssetRecord.owner_id == owner_id
        )
        if programme_id is not None:
            self._programme_row(owner_id, programme_id)
            query = query.filter(ProgrammeAssetRecord.programme_id == programme_id)
        rows = query.order_by(ProgrammeAssetRecord.asset_id).all()
        return tuple(ProgrammeAsset.model_validate_json(row.asset_json) for row in rows)

    def add_sku(
        self,
        owner_id: str,
        operator_id: str,
        programme_id: str,
        request: ProgrammeSkuCreate,
    ) -> ProgrammeSku:
        """Persist local-only price metadata without provider mutation."""
        action = "programme.sku.create"
        replay_action = self._scoped_action(action, programme_id)
        with self._lock(owner_id, programme_id):
            replay = self._replay(owner_id, replay_action, request, ProgrammeSku)
            if replay is not None:
                return replay
            programme = self._programme_row(owner_id, programme_id)
            self._expect_revision(programme.revision, request.expected_revision)
            self._version_row(owner_id, programme_id, request.version)
            now = self._now()
            sku_id = request.sku_id or f"sku-{uuid.uuid4().hex}"
            result = ProgrammeSku(
                sku_id=sku_id,
                programme_id=programme_id,
                version=request.version,
                currency=request.currency,
                unit_amount_minor=request.unit_amount_minor,
                tax_behaviour=request.tax_behaviour,
                created_at=now,
            )
            self._db.add(
                ProgrammeSkuRecord(
                    owner_id=owner_id,
                    sku_id=sku_id,
                    programme_id=programme_id,
                    version=request.version,
                    sku_json=result.model_dump_json(),
                    created_at=now,
                )
            )
            revision = self._advance_programme(programme, request.expected_revision, now)
            self._audit(
                owner_id=owner_id,
                operator_id=operator_id,
                action=action,
                entity_kind="programme_sku",
                entity_id=sku_id,
                idempotency_key=request.idempotency_key,
                resulting_revision=revision,
                occurred_at=now,
            )
            self._remember(owner_id, replay_action, request, result)
            self._commit("local SKU identity already exists")
            return result

    def list_skus(
        self,
        owner_id: str,
        programme_id: str | None = None,
    ) -> tuple[ProgrammeSku, ...]:
        """List local SKU metadata with no provider assertions."""
        query = self._db.query(ProgrammeSkuRecord).filter(ProgrammeSkuRecord.owner_id == owner_id)
        if programme_id is not None:
            self._programme_row(owner_id, programme_id)
            query = query.filter(ProgrammeSkuRecord.programme_id == programme_id)
        rows = query.order_by(ProgrammeSkuRecord.sku_id).all()
        return tuple(ProgrammeSku.model_validate_json(row.sku_json) for row in rows)

    def create_collection(
        self,
        owner_id: str,
        operator_id: str,
        request: ProgrammeCollectionCreate,
    ) -> ProgrammeCollection:
        """Create stable collection identity and an empty first revision."""
        action = "programme.collection.create"
        replay_action = self._scoped_action(action, request.collection_id or request.slug)
        with self._lock(owner_id, request.collection_id or request.slug):
            replay = self._replay(owner_id, replay_action, request, ProgrammeCollection)
            if replay is not None:
                return replay
            collection_id = request.collection_id or f"collection-{uuid.uuid4().hex}"
            now = self._now()
            members: tuple[CollectionMember, ...] = ()
            members_sha256 = programme_catalogue_digest([])
            result = ProgrammeCollection(
                collection_id=collection_id,
                slug=request.slug,
                title=request.title,
                revision=1,
                members=members,
                members_sha256=members_sha256,
                created_at=now,
                updated_at=now,
            )
            self._db.add(
                ProgrammeCollectionRecord(
                    owner_id=owner_id,
                    collection_id=collection_id,
                    slug=request.slug,
                    title=request.title,
                    revision=1,
                    created_at=now,
                    updated_at=now,
                )
            )
            self._db.add(
                ProgrammeCollectionRevisionRecord(
                    owner_id=owner_id,
                    collection_id=collection_id,
                    revision=1,
                    members_sha256=members_sha256,
                    members_json="[]",
                    created_at=now,
                )
            )
            self._audit(
                owner_id=owner_id,
                operator_id=operator_id,
                action=action,
                entity_kind="programme_collection",
                entity_id=collection_id,
                idempotency_key=request.idempotency_key,
                resulting_revision=1,
                occurred_at=now,
            )
            self._remember(owner_id, replay_action, request, result)
            self._commit("collection identity already exists")
            return result

    def replace_collection_members(
        self,
        owner_id: str,
        operator_id: str,
        collection_id: str,
        request: CollectionMembersReplace,
    ) -> ProgrammeCollection:
        """Append a complete exact-version membership snapshot."""
        action = "programme.collection.members.replace"
        replay_action = self._scoped_action(action, collection_id)
        with self._lock(owner_id, collection_id):
            replay = self._replay(owner_id, replay_action, request, ProgrammeCollection)
            if replay is not None:
                return replay
            collection = self._collection_row(owner_id, collection_id)
            self._expect_revision(collection.revision, request.expected_revision)
            for member in request.members:
                version = self.get_version(owner_id, member.programme_id, member.version)
                if version.lifecycle is not ProgrammeLifecycle.ACTIVE:
                    raise ProgrammeTransitionError(
                        "new collection revisions may reference only active versions"
                    )
            now = self._now()
            revision = collection.revision + 1
            members_json = canonical_programme_json(
                [member.model_dump(mode="json") for member in request.members]
            )
            members_sha256 = hashlib.sha256(members_json.encode()).hexdigest()
            advanced = (
                self._db.query(ProgrammeCollectionRecord)
                .filter(
                    ProgrammeCollectionRecord.row_id == collection.row_id,
                    ProgrammeCollectionRecord.revision == request.expected_revision,
                )
                .update(
                    {"revision": revision, "updated_at": now},
                    synchronize_session=False,
                )
            )
            if advanced != 1:
                self._db.rollback()
                raise ProgrammeConflictError("concurrent collection revision conflict")
            self._db.add(
                ProgrammeCollectionRevisionRecord(
                    owner_id=owner_id,
                    collection_id=collection_id,
                    revision=revision,
                    members_sha256=members_sha256,
                    members_json=members_json,
                    created_at=now,
                )
            )
            result = ProgrammeCollection(
                collection_id=collection.collection_id,
                slug=collection.slug,
                title=collection.title,
                revision=revision,
                members=request.members,
                members_sha256=members_sha256,
                created_at=_utc(collection.created_at),
                updated_at=now,
            )
            self._audit(
                owner_id=owner_id,
                operator_id=operator_id,
                action=action,
                entity_kind="programme_collection",
                entity_id=collection_id,
                idempotency_key=request.idempotency_key,
                resulting_revision=revision,
                occurred_at=now,
            )
            self._remember(owner_id, replay_action, request, result)
            self._commit("concurrent collection revision conflict")
            return result

    def get_collection(self, owner_id: str, collection_id: str) -> ProgrammeCollection:
        """Read the latest owner-scoped collection revision."""
        return self._collection(owner_id, self._collection_row(owner_id, collection_id))

    def list_collections(self, owner_id: str) -> tuple[ProgrammeCollection, ...]:
        """List latest collection revisions in deterministic order."""
        rows = (
            self._db.query(ProgrammeCollectionRecord)
            .filter(ProgrammeCollectionRecord.owner_id == owner_id)
            .order_by(ProgrammeCollectionRecord.collection_id)
            .all()
        )
        return tuple(self._collection(owner_id, row) for row in rows)

    def list_audit(self, owner_id: str) -> tuple[ProgrammeAuditEvent, ...]:
        """Return the complete owner-scoped append-only mutation trail."""
        rows = (
            self._db.query(ProgrammeAuditRecord)
            .filter(ProgrammeAuditRecord.owner_id == owner_id)
            .order_by(ProgrammeAuditRecord.sequence)
            .all()
        )
        return tuple(self._audit_event(row) for row in rows)

    def verify_audit_chain(self, owner_id: str) -> bool:
        """Verify predecessor links and event digests for one owner."""
        previous: str | None = None
        for event in self.list_audit(owner_id):
            if event.previous_event_sha256 != previous:
                return False
            expected = _event_digest(
                event_id=event.event_id,
                operator_id=event.operator_id,
                action=event.action,
                entity_kind=event.entity_kind,
                entity_id=event.entity_id,
                idempotency_key=event.idempotency_key,
                resulting_revision=event.resulting_revision,
                occurred_at=event.occurred_at,
                previous_event_sha256=event.previous_event_sha256,
            )
            if event.event_sha256 != expected:
                return False
            previous = event.event_sha256
        return True

    def export_catalogue(self, owner_id: str) -> ProgrammeCatalogueExport:
        """Export all owner history with a deterministic content digest."""
        programmes = self.list_programmes(owner_id)
        versions = tuple(
            version
            for programme in programmes
            for version in self.list_versions(owner_id, programme.programme_id)
        )
        assets = self.list_assets(owner_id)
        skus = self.list_skus(owner_id)
        collections = self.list_collections(owner_id)
        audit = self.list_audit(owner_id)
        payload: dict[str, object] = {
            "schema_id": "fluctara.programme-catalogue.v1",
            "programmes": programmes,
            "versions": versions,
            "assets": assets,
            "skus": skus,
            "collections": collections,
            "audit": audit,
        }
        return ProgrammeCatalogueExport(
            programmes=programmes,
            versions=versions,
            assets=assets,
            skus=skus,
            collections=collections,
            audit=audit,
            catalogue_sha256=programme_catalogue_digest(payload),
        )

    def _programme_row(self, owner_id: str, programme_id: str) -> ProgrammeRecord:
        row = (
            self._db.query(ProgrammeRecord)
            .filter(
                ProgrammeRecord.owner_id == owner_id,
                ProgrammeRecord.programme_id == programme_id,
            )
            .one_or_none()
        )
        if row is None:
            raise ProgrammeNotFoundError("programme not found")
        return row

    @staticmethod
    def _programme(row: ProgrammeRecord) -> Programme:
        return Programme(
            programme_id=row.programme_id,
            slug=row.slug,
            title=row.title,
            revision=row.revision,
            created_at=_utc(row.created_at),
            updated_at=_utc(row.updated_at),
        )

    def _version_row(
        self,
        owner_id: str,
        programme_id: str,
        version: str,
    ) -> ProgrammeVersionRecord:
        row = (
            self._db.query(ProgrammeVersionRecord)
            .filter(
                ProgrammeVersionRecord.owner_id == owner_id,
                ProgrammeVersionRecord.programme_id == programme_id,
                ProgrammeVersionRecord.version == version,
            )
            .one_or_none()
        )
        if row is None:
            raise ProgrammeNotFoundError("programme version not found")
        return row

    def _latest_state(
        self,
        owner_id: str,
        programme_id: str,
        version: str,
    ) -> ProgrammeVersionStateRecord:
        row = (
            self._db.query(ProgrammeVersionStateRecord)
            .filter(
                ProgrammeVersionStateRecord.owner_id == owner_id,
                ProgrammeVersionStateRecord.programme_id == programme_id,
                ProgrammeVersionStateRecord.version == version,
            )
            .order_by(ProgrammeVersionStateRecord.state_revision.desc())
            .first()
        )
        if row is None:
            raise ProgrammeConflictError("programme version state history is missing")
        return row

    def _version(self, owner_id: str, row: ProgrammeVersionRecord) -> ProgrammeVersion:
        state = self._latest_state(owner_id, row.programme_id, row.version)
        return self._version_from_rows(
            row,
            lifecycle=ProgrammeLifecycle(state.lifecycle),
            state_revision=state.state_revision,
            superseded_by_version=state.superseded_by_version,
            state_changed_at=_utc(state.changed_at),
        )

    @staticmethod
    def _version_from_rows(
        row: ProgrammeVersionRecord,
        *,
        lifecycle: ProgrammeLifecycle,
        state_revision: int,
        superseded_by_version: str | None,
        state_changed_at: datetime,
    ) -> ProgrammeVersion:
        content = json.loads(row.content_json)
        if programme_catalogue_digest(content) != row.content_sha256:
            raise ProgrammeConflictError("persisted programme version digest mismatch")
        return ProgrammeVersion(
            **content,
            content_sha256=row.content_sha256,
            lifecycle=lifecycle,
            state_revision=state_revision,
            superseded_by_version=superseded_by_version,
            created_at=_utc(row.created_at),
            state_changed_at=state_changed_at,
        )

    def _collection_row(
        self,
        owner_id: str,
        collection_id: str,
    ) -> ProgrammeCollectionRecord:
        row = (
            self._db.query(ProgrammeCollectionRecord)
            .filter(
                ProgrammeCollectionRecord.owner_id == owner_id,
                ProgrammeCollectionRecord.collection_id == collection_id,
            )
            .one_or_none()
        )
        if row is None:
            raise ProgrammeNotFoundError("programme collection not found")
        return row

    def _collection(
        self,
        owner_id: str,
        row: ProgrammeCollectionRecord,
    ) -> ProgrammeCollection:
        revision = (
            self._db.query(ProgrammeCollectionRevisionRecord)
            .filter(
                ProgrammeCollectionRevisionRecord.owner_id == owner_id,
                ProgrammeCollectionRevisionRecord.collection_id == row.collection_id,
                ProgrammeCollectionRevisionRecord.revision == row.revision,
            )
            .one_or_none()
        )
        if revision is None:
            raise ProgrammeConflictError("collection revision history is missing")
        members_payload = json.loads(revision.members_json)
        if programme_catalogue_digest(members_payload) != revision.members_sha256:
            raise ProgrammeConflictError("persisted collection membership digest mismatch")
        return ProgrammeCollection(
            collection_id=row.collection_id,
            slug=row.slug,
            title=row.title,
            revision=row.revision,
            members=tuple(CollectionMember.model_validate(item) for item in members_payload),
            members_sha256=revision.members_sha256,
            created_at=_utc(row.created_at),
            updated_at=_utc(row.updated_at),
        )

    def _advance_programme(
        self,
        row: ProgrammeRecord,
        expected_revision: int,
        now: datetime,
    ) -> int:
        revision = expected_revision + 1
        advanced = (
            self._db.query(ProgrammeRecord)
            .filter(
                ProgrammeRecord.row_id == row.row_id,
                ProgrammeRecord.revision == expected_revision,
            )
            .update(
                {"revision": revision, "updated_at": now},
                synchronize_session=False,
            )
        )
        if advanced != 1:
            self._db.rollback()
            raise ProgrammeConflictError("concurrent programme revision conflict")
        return revision

    def _audit(
        self,
        *,
        owner_id: str,
        operator_id: str,
        action: str,
        entity_kind: str,
        entity_id: str,
        idempotency_key: str,
        resulting_revision: int,
        occurred_at: datetime,
    ) -> None:
        previous = (
            self._db.query(ProgrammeAuditRecord)
            .filter(ProgrammeAuditRecord.owner_id == owner_id)
            .order_by(ProgrammeAuditRecord.sequence.desc())
            .first()
        )
        previous_sha256 = previous.event_sha256 if previous is not None else None
        event_id = f"catalogue-event-{uuid.uuid4().hex}"
        self._db.add(
            ProgrammeAuditRecord(
                event_id=event_id,
                owner_id=owner_id,
                operator_id=operator_id,
                action=action,
                entity_kind=entity_kind,
                entity_id=entity_id,
                idempotency_key=idempotency_key,
                resulting_revision=resulting_revision,
                occurred_at=occurred_at,
                previous_event_sha256=previous_sha256,
                event_sha256=_event_digest(
                    event_id=event_id,
                    operator_id=operator_id,
                    action=action,
                    entity_kind=entity_kind,
                    entity_id=entity_id,
                    idempotency_key=idempotency_key,
                    resulting_revision=resulting_revision,
                    occurred_at=occurred_at,
                    previous_event_sha256=previous_sha256,
                ),
            )
        )

    @staticmethod
    def _audit_event(row: ProgrammeAuditRecord) -> ProgrammeAuditEvent:
        return ProgrammeAuditEvent(
            sequence=row.sequence,
            event_id=row.event_id,
            operator_id=row.operator_id,
            action=row.action,
            entity_kind=row.entity_kind,
            entity_id=row.entity_id,
            idempotency_key=row.idempotency_key,
            resulting_revision=row.resulting_revision,
            occurred_at=_utc(row.occurred_at),
            previous_event_sha256=row.previous_event_sha256,
            event_sha256=row.event_sha256,
        )

    def _replay(
        self,
        owner_id: str,
        action: str,
        request: BaseModel,
        model: type[_ModelT],
    ) -> _ModelT | None:
        row = (
            self._db.query(ProgrammeIdempotencyRecord)
            .filter(
                ProgrammeIdempotencyRecord.owner_id == owner_id,
                ProgrammeIdempotencyRecord.idempotency_key == self._idempotency_key(request),
            )
            .one_or_none()
        )
        if row is None:
            return None
        request_sha256 = programme_catalogue_digest(request)
        if row.action != action or row.request_sha256 != request_sha256:
            raise ProgrammeConflictError("idempotency key was reused for a different mutation")
        return model.model_validate_json(row.response_json)

    def _remember(
        self,
        owner_id: str,
        action: str,
        request: BaseModel,
        response: BaseModel,
    ) -> None:
        self._db.add(
            ProgrammeIdempotencyRecord(
                owner_id=owner_id,
                idempotency_key=self._idempotency_key(request),
                action=action,
                request_sha256=programme_catalogue_digest(request),
                response_json=response.model_dump_json(),
                created_at=self._now(),
            )
        )

    @staticmethod
    def _idempotency_key(request: BaseModel) -> str:
        return cast(str, request.model_dump()["idempotency_key"])

    @staticmethod
    def _scoped_action(action: str, *identity: str) -> str:
        scope = ":".join(identity)
        return f"{action}:{hashlib.sha256(scope.encode()).hexdigest()[:16]}"

    @staticmethod
    def _expect_revision(current: int, expected: int) -> None:
        if current != expected:
            raise ProgrammeConflictError(
                f"expected revision {expected}, current revision is {current}"
            )

    def _commit(self, conflict_message: str) -> None:
        try:
            self._db.commit()
        except IntegrityError as exc:
            self._db.rollback()
            raise ProgrammeConflictError(conflict_message) from exc
