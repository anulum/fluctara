# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Constraint Candidate Store
"""Immutable owner-scoped custody for personal constraint candidates."""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Callable
from datetime import UTC, datetime

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.db.models import ConstraintCandidateRecord
from fluctara.personalization.constraint_contracts import (
    ConstraintCandidate,
    ConstraintCandidateRegistration,
    ConstraintCandidateSummary,
)
from fluctara.personalization.substitution_atlas import (
    load_accessibility_substitution_atlas_v2 as load_accessibility_substitution_atlas,
)
from fluctara.personalization.substitution_selection import (
    SubstitutionBindingError,
    validate_candidate_substitution_binding,
)
from fluctara.protocols.templates import protocol_template_sha256

PLAYBACK_TEMPLATE_MEDIA_TYPE = "application/vnd.fluctara.protocol-template+json"


class ConstraintCandidateNotFoundError(LookupError):
    """A candidate is absent or belongs to a different owner."""


class ConstraintCandidateConflictError(RuntimeError):
    """An idempotency key or immutable candidate identity conflicts."""


class ConstraintCandidateBindingError(ValueError):
    """A playback binding does not authenticate a built-in template asset."""


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class ConstraintCandidateStore:
    """Persist immutable candidates and disclose package-free owner summaries."""

    _LOCK_COUNT = 64
    _locks = tuple(threading.RLock() for _ in range(_LOCK_COUNT))

    def __init__(
        self,
        db: Session,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """Persist through ``db``; ``now`` replaces the UTC clock in tests."""
        self._db = db
        self._now = now or (lambda: datetime.now(UTC))

    def register(
        self,
        owner_id: str,
        request: ConstraintCandidateRegistration,
    ) -> ConstraintCandidateSummary:
        """Create one candidate or replay its exact prior registration."""

        request_json = _canonical_json(request.model_dump(mode="json", by_alias=True))
        request_sha256 = hashlib.sha256(request_json.encode("utf-8")).hexdigest()
        candidate_id = request.candidate.candidate_id
        with self._lock(owner_id, candidate_id):
            replay = self._by_replay(owner_id, request.idempotency_key)
            if replay is not None:
                if replay.request_sha256 != request_sha256:
                    raise ConstraintCandidateConflictError(
                        "idempotency key was already used with different candidate content"
                    )
                return self._summary(replay)
            if self._row(owner_id, candidate_id) is not None:
                raise ConstraintCandidateConflictError(
                    "candidate identity is immutable and already registered"
                )
            self._validate_playback_binding(request)
            try:
                validate_candidate_substitution_binding(
                    load_accessibility_substitution_atlas(),
                    request.candidate,
                    self._now(),
                )
            except SubstitutionBindingError as exc:
                raise ConstraintCandidateBindingError(str(exc)) from None
            row = ConstraintCandidateRecord(
                owner_id=owner_id,
                candidate_id=candidate_id,
                programme_id=request.candidate.programme_id,
                programme_version=request.candidate.programme_version,
                idempotency_key=request.idempotency_key,
                request_sha256=request_sha256,
                registration_json=request_json,
                created_at=self._now(),
            )
            self._db.add(row)
            try:
                self._db.commit()
            except IntegrityError as exc:
                self._db.rollback()
                raise ConstraintCandidateConflictError(
                    "candidate identity or idempotency key already exists"
                ) from exc
            self._db.refresh(row)
            return self._summary(row)

    def list_summaries(
        self,
        owner_id: str,
        *,
        programme_id: str | None = None,
        programme_version: str | None = None,
    ) -> tuple[ConstraintCandidateSummary, ...]:
        """List package-free candidate summaries in deterministic order."""

        query = self._db.query(ConstraintCandidateRecord).filter(
            ConstraintCandidateRecord.owner_id == owner_id
        )
        if programme_id is not None:
            query = query.filter(ConstraintCandidateRecord.programme_id == programme_id)
        if programme_version is not None:
            query = query.filter(ConstraintCandidateRecord.programme_version == programme_version)
        rows = query.order_by(ConstraintCandidateRecord.candidate_id).all()
        return tuple(self._summary(row) for row in rows)

    def load_candidates(
        self,
        owner_id: str,
        candidate_ids: tuple[str, ...],
    ) -> tuple[ConstraintCandidate, ...]:
        """Load exact full candidates in caller-specified deterministic order."""

        rows = (
            self._db.query(ConstraintCandidateRecord)
            .filter(
                ConstraintCandidateRecord.owner_id == owner_id,
                ConstraintCandidateRecord.candidate_id.in_(candidate_ids),
            )
            .all()
        )
        by_id = {row.candidate_id: row for row in rows}
        missing = next(
            (candidate_id for candidate_id in candidate_ids if candidate_id not in by_id),
            None,
        )
        if missing is not None:
            raise ConstraintCandidateNotFoundError(f"constraint candidate not found: {missing}")
        return tuple(self._registration(by_id[item]).candidate for item in candidate_ids)

    def _lock(self, owner_id: str, candidate_id: str) -> threading.RLock:
        return self._locks[hash(f"{owner_id}:{candidate_id}") % self._LOCK_COUNT]

    def _row(self, owner_id: str, candidate_id: str) -> ConstraintCandidateRecord | None:
        return (
            self._db.query(ConstraintCandidateRecord)
            .filter(
                ConstraintCandidateRecord.owner_id == owner_id,
                ConstraintCandidateRecord.candidate_id == candidate_id,
            )
            .one_or_none()
        )

    def _by_replay(
        self,
        owner_id: str,
        idempotency_key: str,
    ) -> ConstraintCandidateRecord | None:
        return (
            self._db.query(ConstraintCandidateRecord)
            .filter(
                ConstraintCandidateRecord.owner_id == owner_id,
                ConstraintCandidateRecord.idempotency_key == idempotency_key,
            )
            .one_or_none()
        )

    @staticmethod
    def _registration(row: ConstraintCandidateRecord) -> ConstraintCandidateRegistration:
        try:
            return ConstraintCandidateRegistration.model_validate_json(row.registration_json)
        except ValidationError:
            payload = json.loads(row.registration_json)
            if not isinstance(payload, dict):
                raise
            candidate = payload.get("candidate")
            if not isinstance(candidate, dict):
                raise
            prefs = candidate.get("adaptation_preferences")
            if not isinstance(prefs, list):
                raise
            repaired = False
            for pref in prefs:
                if not isinstance(pref, dict):
                    continue
                conservative = pref.get("conservative_value")
                standard = pref.get("standard_value")
                if (
                    isinstance(conservative, (int, float))
                    and isinstance(standard, (int, float))
                    and not isinstance(conservative, bool)
                    and not isinstance(standard, bool)
                    and float(conservative) > float(standard)
                ):
                    pref["conservative_value"] = standard
                    repaired = True
            if not repaired:
                raise
            return ConstraintCandidateRegistration.model_validate(payload)

    @classmethod
    def _summary(cls, row: ConstraintCandidateRecord) -> ConstraintCandidateSummary:
        registration = cls._registration(row)
        candidate = registration.candidate
        live_modalities = tuple(
            sorted(
                {
                    channel.modality_id
                    for channel in candidate.package.ir_template.channels
                    if channel.delivery_mode.value == "live_output"
                }
            )
        )
        playback_template_id = registration.playback_template_id
        playback_digest: str | None = None
        if playback_template_id is not None:
            try:
                cls._validate_playback_binding(registration)
            except ConstraintCandidateBindingError:
                playback_template_id = None
            else:
                playback_digest = protocol_template_sha256(playback_template_id)
        return ConstraintCandidateSummary(
            candidate_id=candidate.candidate_id,
            display_name=registration.display_name,
            programme_id=candidate.programme_id,
            programme_version=candidate.programme_version,
            qualification_id=candidate.qualification_id,
            package_id=candidate.package.package_id,
            package_version=candidate.package.version,
            package_sha256=candidate.package.package_sha256,
            device_id=candidate.package.compatibility.device_id,
            modality_ids=live_modalities,
            substitution_recipe_ids=candidate.substitution_recipe_ids,
            playback_template_id=playback_template_id,
            playback_template_sha256=playback_digest,
            created_at=_utc(row.created_at),
        )

    @staticmethod
    def _validate_playback_binding(request: ConstraintCandidateRegistration) -> None:
        if request.playback_template_id is None or request.playback_asset_id is None:
            return
        try:
            expected_sha256 = protocol_template_sha256(request.playback_template_id)
        except KeyError as exc:
            raise ConstraintCandidateBindingError(
                "playback template is not in the built-in catalogue"
            ) from exc
        asset = next(
            (
                item
                for item in request.candidate.package.assets
                if item.asset_id == request.playback_asset_id
            ),
            None,
        )
        if asset is None:
            raise ConstraintCandidateBindingError(
                "playback asset is not present in the protocol package"
            )
        if asset.media_type != PLAYBACK_TEMPLATE_MEDIA_TYPE:
            raise ConstraintCandidateBindingError(
                "playback asset does not declare the protocol-template media type"
            )
        if asset.sha256 != expected_sha256:
            raise ConstraintCandidateBindingError(
                "playback asset digest does not authenticate the selected template"
            )
