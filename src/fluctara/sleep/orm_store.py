# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Sleep Store
"""Sealed, owner-scoped storage of reported sleep and dream records.

No method detects sleep, estimates hormones, scores sleep quality or emits a
cue. Unlabelled historical records are projected as legacy_unknown without a
read-time migration. Real persistence errors propagate to the caller.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from copy import deepcopy
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import update
from sqlalchemy.orm import Query, Session

from fluctara.db.models import GenericStore
from fluctara.db.persistent import PersistentEngineMixin
from fluctara.sleep.clock_rules import clock_suggestion
from fluctara.sleep.observations import (
    DREAM_FREQUENCIES,
    MAX_STAGE_RECORDS,
    STAGE_FREQUENCIES,
    DreamProtocol,
    SleepRecordConflict,
    append_stage,
    cue_receipt,
    project_record,
    require_open,
    validate_limit,
    validate_profile,
    validate_report,
    validate_stage,
)


class ORMSleepStore(PersistentEngineMixin):
    """Store reported records in GenericStore, or explicit no-DB memory.

    ``owner`` is the authenticated account in API calls. ``None`` retains the
    existing direct-library unscoped contract; it is never used by those routes.
    Session JSON updates use compare-and-swap so another worker cannot silently lose a
    concurrently committed record. A conflict asks the caller to reload.
    """

    _engine_name = "sleep"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Use the supplied request SQL session, or isolated per-instance memory."""
        self._init_persistent(db)

    def _decode_payload(self, stored: str) -> dict[str, Any]:
        """Reject a persisted non-object instead of interpreting corruption as absence."""
        record = super()._decode_payload(stored)
        if not isinstance(record, dict):
            raise ValueError("Stored sleep record must be a JSON object")
        return record

    def _record_query(self, db: Session, kind: str, owner: str | None) -> Query[GenericStore]:
        """Scope actual SQL and refresh retained ORM rows on every recording read."""
        query = (
            db.query(GenericStore)
            .populate_existing()
            .filter(GenericStore.engine == self._engine_name, GenericStore.entity_type == kind)
        )
        return query.filter(GenericStore.user_id == owner) if owner is not None else query

    def _load_session(
        self, entity_type: str, session_id: str, owner: str | None
    ) -> dict[str, Any] | None:
        """Read authoritative raw SQL, including when a caller retains cached ORM rows."""
        if self._db is not None:
            query = self._record_query(self._db, entity_type, owner).filter(
                GenericStore.entity_id == session_id
            )
            row = query.first()
            return self._decode_payload(row.data_json) if row is not None else None
        if owner is None:
            return self._load(entity_type, session_id)
        return self._load_owned(entity_type, session_id, owner)

    def _mutate_session(
        self,
        kind: str,
        session_id: str,
        owner: str | None,
        mutate: Callable[[dict[str, Any]], None],
    ) -> dict[str, Any] | None:
        """Apply a validated record mutation atomically and return an independent view.

        Missing and foreign IDs return None. Repeated identical completion does
        not write or change timestamps. DB comparison uses the complete previous
        stored bytes, including sealed payloads; failed CAS leaves prior data intact.
        """
        with self._key_lock(kind, session_id):
            if self._db is None:
                original = self._load_session(kind, session_id, owner)
                if original is None:
                    return None
                changed = deepcopy(original)
                mutate(changed)
                if changed != original:
                    self._store(kind, session_id, changed)
            else:
                query = self._record_query(self._db, kind, owner).filter(
                    GenericStore.entity_id == session_id
                )
                row = query.first()
                if row is None:
                    return None
                original = self._decode_payload(row.data_json)
                changed = deepcopy(original)
                mutate(changed)
                if changed != original:
                    result = self._db.execute(
                        update(GenericStore)
                        .where(GenericStore.id == row.id, GenericStore.data_json == row.data_json)
                        .values(
                            data_json=self._encode_payload(changed), updated_at=datetime.now(UTC)
                        )
                        .execution_options(synchronize_session=False)
                    )
                    if int(getattr(result, "rowcount", 0)) != 1:
                        self._db.rollback()
                        raise SleepRecordConflict(
                            "Record changed concurrently; reload before retry"
                        )
                    self._commit()
            return project_record(changed, kind)

    def start_sleep_session(
        self, target_stage: str = "n3", owner: str | None = None
    ) -> dict[str, Any]:
        """Start a reported-stage document; no player or physiology is started."""
        validate_stage(target_stage)
        sid = uuid.uuid4().hex
        data = {
            "session_id": sid,
            "started_at": datetime.now(UTC).isoformat(),
            "target_stage": target_stage,
            "current_stage": "awake",
            "stages_history": [],
            "total_deep_min": 0.0,
            "total_rem_min": 0.0,
            "sleep_score": None,
            "ended_at": None,
            "measurement_source": "user_report",
        }
        self._store("sleep_session", sid, data, user_id=owner)
        return project_record(data, "sleep_session")

    def update_stage(
        self, session_id: str, stage: str, duration_min: float = 0.0, owner: str | None = None
    ) -> dict[str, Any] | None:
        """Append 0–1440 reported minutes for a valid stage of an open document.

        Returns the complete record plus the declared catalogue midpoint in Hz.
        The historical ``recommended_frequency`` name is retained with explicit
        editorial provenance; it is not an output or evidence of sleep staging.
        """
        selected = validate_stage(stage, duration_min)

        def apply(record: dict[str, Any]) -> None:
            """Append the caller's report after lifecycle/resource validation."""
            append_stage(record, stage, duration_min, datetime.now(UTC).isoformat())

        result = self._mutate_session("sleep_session", session_id, owner, apply)
        if result is not None:
            low, high = STAGE_FREQUENCIES[selected]
            result.update(
                stage=stage,
                recommended_frequency=(low + high) / 2,
                frequency_source="editorial_catalogue",
            )
        return result

    def end_sleep_session(self, session_id: str, owner: str | None = None) -> dict[str, Any] | None:
        """Complete a reported document once, preserving repeat-stop timestamps."""

        def apply(record: dict[str, Any]) -> None:
            """Set completion only when this document has not already ended."""
            if record.get("ended_at") is None:
                record["ended_at"] = datetime.now(UTC).isoformat()

        return self._mutate_session("sleep_session", session_id, owner, apply)

    def stop_sleep_session(
        self, session_id: str, owner: str | None = None
    ) -> dict[str, Any] | None:
        """Compatibility spelling for idempotent document completion."""
        return self.end_sleep_session(session_id, owner)

    def get_sleep_session(self, session_id: str, owner: str | None = None) -> dict[str, Any] | None:
        """Read an independent source-labelled document, or None for absent/foreign."""
        record = self._load_session("sleep_session", session_id, owner)
        return project_record(record, "sleep_session") if record is not None else None

    def list_sleep_sessions(
        self, limit: int = 20, owner: str | None = None
    ) -> list[dict[str, Any]]:
        """Read up to100 independent owner documents; reported minutes stay reported."""
        return self._list_record_views("sleep_session", limit, owner)

    def _list_record_views(self, kind: str, limit: int, owner: str | None) -> list[dict[str, Any]]:
        """Read bounded authoritative SQL or independent newest-first memory records."""
        validate_limit(limit)
        if self._db is None:
            records = list(reversed(self._list_entities(kind, user_id=owner, limit=None)))[:limit]
        else:
            rows = (
                self._record_query(self._db, kind, owner)
                .order_by(GenericStore.created_at.desc())
                .limit(limit)
                .all()
            )
            records = [self._decode_payload(row.data_json) for row in rows]
        return [project_record(record, kind) for record in records]

    def set_circadian_profile(
        self,
        user_id: str,
        chronotype: str = "intermediate",
        wake_time: str = "07:00",
        sleep_time: str = "23:00",
    ) -> dict[str, Any]:
        """Save validated self-description/clock preferences without derived hormones.

        Existing unknown fields survive an update. This changes the caller's
        reported inputs explicitly; GET operations never create a profile.
        """
        validate_profile(chronotype, wake_time, sleep_time)
        data = deepcopy(self._load_session("circadian_profile", user_id, None) or {})
        data.update(
            user_id=user_id,
            chronotype=chronotype,
            wake_time=wake_time,
            sleep_time=sleep_time,
            measurement_source="user_report",
        )
        # Keep historical raw values for recovery; public projections remain unknown.
        data.setdefault("optimal_nap_window", None)
        data.setdefault("melatonin_onset_est", None)
        data.setdefault("light_exposure_min", None)
        self._store("circadian_profile", user_id, data, user_id=user_id)
        return project_record(data, "circadian_profile")

    def get_circadian_profile(self, user_id: str) -> dict[str, Any] | None:
        """Read reported inputs with unavailable measurements, preserving raw rows."""
        record = self._load_session("circadian_profile", user_id, None)
        return project_record(record, "circadian_profile") if record is not None else None

    def get_circadian_recommendation(self, user_id: str, current_hour: int) -> dict[str, Any]:
        """Evaluate explicit editorial clock rules without saving defaults or playing."""
        return clock_suggestion(self.get_circadian_profile(user_id), current_hour)

    def start_dream_session(
        self, protocol: str = "lucid_induction", owner: str | None = None
    ) -> dict[str, Any]:
        """Create a journal-intent record and declared tone choice; no REM inference."""
        selected = DreamProtocol(protocol)
        sid = uuid.uuid4().hex
        data = {
            "session_id": sid,
            "protocol": protocol,
            "started_at": datetime.now(UTC).isoformat(),
            "target_frequency": DREAM_FREQUENCIES[selected],
            "frequency_source": "editorial_catalogue",
            "rem_detected": None,
            "lucidity_cues_sent": 0,
            "cue_requests": 0,
            "output_emitted": False,
            "measurement_source": "user_report",
            "dream_report": "",
            "ended_at": None,
        }
        self._store("dream_session", sid, data, user_id=owner)
        return project_record(data, "dream_session")

    def send_lucidity_cue(self, session_id: str, owner: str | None = None) -> dict[str, Any] | None:
        """Record one bounded intent and explicitly report that no output was emitted.

        The retained method/route name is historical. This is an append operation:
        an uncertain acknowledgement requires readback, never an automatic retry.
        """

        def apply(record: dict[str, Any]) -> None:
            """Increment declared request count only for an open bounded record."""
            require_open(record)
            count = record.get("cue_requests", 0)
            if count >= MAX_STAGE_RECORDS:
                raise SleepRecordConflict("Cue intent document is full")
            record["cue_requests"] = count + 1

        result = self._mutate_session("dream_session", session_id, owner, apply)
        return cue_receipt(result) if result is not None else None

    def stop_dream_session(
        self, session_id: str, dream_report: str = "", owner: str | None = None
    ) -> dict[str, Any] | None:
        """Freeze a bounded reported narrative; identical repeat completion is stable."""
        validate_report(dream_report)

        def apply(record: dict[str, Any]) -> None:
            """Freeze once, rejecting replacement of an already completed narrative."""
            if record.get("ended_at") is not None:
                if record.get("dream_report", "") != dream_report:
                    raise SleepRecordConflict("Completed dream report is already frozen")
                return
            record["ended_at"] = datetime.now(UTC).isoformat()
            record["dream_report"] = dream_report

        return self._mutate_session("dream_session", session_id, owner, apply)

    def list_dream_sessions(
        self, limit: int = 20, owner: str | None = None
    ) -> list[dict[str, Any]]:
        """List independent reported narratives with actual output/provenance fields."""
        return self._list_record_views("dream_session", limit, owner)
