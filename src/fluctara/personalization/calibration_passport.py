# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personal calibration passport custody
"""Sealed, owner-scoped calibration passport revisions.

One record per account holds the current passport revision and a bounded map of
idempotency keys. Payloads are sealed at rest like other health-adjacent stores,
and the row carries the owner, so privacy export and erasure reach it through the
generic store adapter.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from fluctara.contracts.calibration_passport import (
    SERVER_ONLY_PROVENANCE,
    BreathResonanceComponent,
    CalibrationComponents,
    CalibrationPassport,
    CalibrationPassportInput,
    IafComponent,
    measured_anchors,
)
from fluctara.db.persistent import PersistentEngineMixin

#: How far ahead of the server clock a measurement time may lie (client clock skew).
MEASUREMENT_CLOCK_SKEW = timedelta(minutes=5)

#: Idempotency keys kept per account; older keys stop replaying.
IDEMPOTENCY_KEYS_KEPT = 50


def _keep_newest_keys(*kept: dict[str, Any]) -> None:
    """Drop the oldest idempotency keys of each map beyond :data:`IDEMPOTENCY_KEYS_KEPT`.

    Parameters
    ----------
    *kept : dict[str, Any]
        Insertion-ordered maps keyed by idempotency key, trimmed in place.
    """
    for entries in kept:
        while len(entries) > IDEMPOTENCY_KEYS_KEPT:
            del entries[next(iter(entries))]


class CalibrationPassportConflictError(ValueError):
    """A passport revision conflicts with the stored state or the provenance rules."""


class CalibrationReferenceNotFoundError(LookupError):
    """A passport component names a record the account does not own."""


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _digest(components: CalibrationComponents, revision: int) -> str:
    payload = {"revision": revision, "components": components.model_dump(mode="json")}
    return hashlib.sha256(_canonical(payload).encode()).hexdigest()


class CalibrationPassportService(PersistentEngineMixin):
    """Append owner-scoped passport revisions with server-only measured provenance."""

    _engine_name = "calibration_passports"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Persist through ``db``; without one, keep revisions in memory."""
        self._init_persistent(db)

    @staticmethod
    def _owner_key(owner_id: str) -> str:
        return hashlib.sha256(f"{owner_id}\0calibration-passport".encode()).hexdigest()

    @staticmethod
    def _passport(value: object) -> CalibrationPassport:
        if not isinstance(value, dict):
            raise CalibrationPassportConflictError("stored calibration passport is malformed")
        return CalibrationPassport.model_validate(value)

    def current(self, owner_id: str) -> CalibrationPassport | None:
        """Return the account's current passport revision, or ``None`` before the first."""
        record = self._load_owned("passport", self._owner_key(owner_id), owner_id)
        if record is None:
            return None
        return self._passport(record.get("passport"))

    def delete(self, owner_id: str) -> bool:
        """Delete the account's passport and its idempotency history; ``False`` if none."""
        if self._load_owned("passport", self._owner_key(owner_id), owner_id) is None:
            return False
        return self._delete("passport", self._owner_key(owner_id))

    def record(
        self,
        owner_id: str,
        request: CalibrationPassportInput,
        *,
        display_profile_exists: Callable[[str], bool],
        now: datetime | None = None,
    ) -> CalibrationPassport:
        """Append a client-submitted revision, or replay the one its key already made.

        Parameters
        ----------
        owner_id : str
            Authenticated account.
        request : CalibrationPassportInput
            The complete new revision and the revision the client read.
        display_profile_exists : Callable[[str], bool]
            Whether the account owns a display profile id (checked when linked).
        now : datetime | None
            Server time for the record; the current UTC time when omitted.

        Returns
        -------
        CalibrationPassport
            Passport with the recorded calibration.

        Raises
        ------
        CalibrationPassportConflictError
            Stale revision, reused key with other content, a future measurement, or a
            server-only component the client introduced or changed.
        CalibrationReferenceNotFoundError
            A display link to a profile the account does not own.
        """
        recorded_at = datetime.now(UTC) if now is None else now
        components = request.components
        self._check_measurement_times(components, recorded_at)
        display = components.display
        if display is not None and not display_profile_exists(
            display.visual_calibration_profile_id
        ):
            raise CalibrationReferenceNotFoundError("visual calibration profile not found")
        wire = _canonical(request.model_dump(mode="json"))

        def build(revision: int) -> dict[str, Any]:
            passport = CalibrationPassport(
                revision=revision,
                passport_sha256=_digest(components, revision),
                recorded_at=recorded_at,
                components=components,
                calibrated_anchors=measured_anchors(components),
            )
            return passport.model_dump(mode="json", by_alias=True)

        def create() -> dict[str, Any]:
            return {"passport": None, "inputs": {}, "results": {}}

        def revise(record: dict[str, Any]) -> dict[str, Any]:
            inputs: dict[str, str] = record.setdefault("inputs", {})
            results: dict[str, Any] = record.setdefault("results", {})
            prior = inputs.get(request.idempotency_key)
            if prior is not None:
                if prior != wire:
                    raise CalibrationPassportConflictError(
                        "calibration passport idempotency key was reused"
                    )
                return record
            stored = record.get("passport")
            current = None if stored is None else self._passport(stored)
            current_revision = 0 if current is None else current.revision
            if request.expected_revision != current_revision:
                raise CalibrationPassportConflictError(
                    f"expected revision {request.expected_revision}, current revision is "
                    f"{current_revision}"
                )
            self._check_server_only(components, current)
            result = build(current_revision + 1)
            record["passport"] = result
            inputs[request.idempotency_key] = wire
            results[request.idempotency_key] = result
            _keep_newest_keys(inputs, results)
            return record

        record = self._mutate(
            "passport",
            self._owner_key(owner_id),
            revise,
            user_id=owner_id,
            create_default=create,
        )
        # Invariant: a mutation with a default whose callback returns a record is always stored.
        if record is None:  # pragma: no cover - see the invariant above
            raise CalibrationPassportConflictError("passport write produced no revision")
        return self._passport(record["results"][request.idempotency_key])

    def record_measured(
        self,
        owner_id: str,
        *,
        iaf: IafComponent | None = None,
        breath_resonance: BreathResonanceComponent | None = None,
        now: datetime | None = None,
    ) -> CalibrationPassport:
        """Write server-measured components into a new revision, keeping all others.

        Only the server calls this, with components derived from measurement records
        it holds; it is the one way ``measured_eeg`` and ``measured_hrv_sweep`` enter
        a passport.

        Parameters
        ----------
        owner_id : str
            Identifier of the account requesting the export.
        iaf : IafComponent | None
            Measured individual alpha frequency.
        breath_resonance : BreathResonanceComponent | None
            Measured breathing resonance for the calibration.
        now : datetime | None
            Clock or reference time for the operation.

        Returns
        -------
        CalibrationPassport
            Passport containing the measured calibration and its provenance.

        Raises
        ------
        CalibrationPassportConflictError
            The stored passport conflicts with the measured record.
        ValueError
            No component given, or a component without server-only provenance.
        """
        updates: dict[str, IafComponent | BreathResonanceComponent] = {}
        if iaf is not None:
            updates["iaf"] = iaf
        if breath_resonance is not None:
            updates["breath_resonance"] = breath_resonance
        if not updates:
            raise ValueError("record_measured needs at least one measured component")
        for name, component in updates.items():
            if component.provenance.value not in SERVER_ONLY_PROVENANCE:
                raise ValueError(f"{name} passed to record_measured must have measured provenance")
        recorded_at = datetime.now(UTC) if now is None else now

        def create() -> dict[str, Any]:
            return {"passport": None, "inputs": {}, "results": {}}

        def revise(record: dict[str, Any]) -> dict[str, Any]:
            stored = record.get("passport")
            current = None if stored is None else self._passport(stored)
            base = CalibrationComponents() if current is None else current.components
            components = base.model_copy(update=updates)
            revision = 1 if current is None else current.revision + 1
            record["passport"] = CalibrationPassport(
                revision=revision,
                passport_sha256=_digest(components, revision),
                recorded_at=recorded_at,
                components=components,
                calibrated_anchors=measured_anchors(components),
            ).model_dump(mode="json", by_alias=True)
            return record

        record = self._mutate(
            "passport",
            self._owner_key(owner_id),
            revise,
            user_id=owner_id,
            create_default=create,
        )
        # Invariant: a mutation with a default whose callback returns a record is always stored.
        if record is None:  # pragma: no cover - see the invariant above
            raise CalibrationPassportConflictError("passport write produced no revision")
        return self._passport(record["passport"])

    def forget_measured(
        self, owner_id: str, now: datetime | None = None
    ) -> CalibrationPassport | None:
        """Drop every IAF and the server-measured components after ``PUR-BIOMETRIC`` is withdrawn.

        Writes a new revision without IAF and measured breathing rate,
        keeping every other component. Expire request and response pairs containing
        withdrawn anchors even if the latest revision no longer contains one.
        Return the surviving passport when anything changed, otherwise ``None``.
        """
        recorded_at = datetime.now(UTC) if now is None else now

        def revise(record: dict[str, Any]) -> dict[str, Any] | None:
            results = record.get("results", {})
            expired = []
            for key, result in results.items():
                anchors = self._passport(result).components
                if anchors.iaf is not None or anchors.server_only():
                    expired.append(key)
            for key in expired:
                del results[key]
                record["inputs"].pop(key, None)
            stored = record.get("passport")
            if stored is None:
                return None
            current = self._passport(stored)
            measured = current.components.server_only()
            if current.components.iaf is not None:
                measured["iaf"] = current.components.iaf
            if not measured:
                return record if expired else None
            components = current.components.model_copy(update=dict.fromkeys(measured))
            revision = current.revision + 1
            passport = CalibrationPassport(
                revision=revision,
                passport_sha256=_digest(components, revision),
                recorded_at=recorded_at,
                components=components,
                calibrated_anchors=measured_anchors(components),
            )
            record["passport"] = passport.model_dump(mode="json", by_alias=True)
            return record

        updated = self._mutate("passport", self._owner_key(owner_id), revise, user_id=owner_id)
        return self._passport(updated["passport"]) if updated else None

    @staticmethod
    def _check_measurement_times(components: CalibrationComponents, now: datetime) -> None:
        for name in CalibrationComponents.model_fields:
            component = getattr(components, name)
            if component is not None and component.measured_at > now + MEASUREMENT_CLOCK_SKEW:
                raise CalibrationPassportConflictError(f"{name} measurement time is in the future")
        loopback = components.audio_loopback
        if (
            loopback is not None
            and loopback.timing_report.observed_at > now + MEASUREMENT_CLOCK_SKEW
        ):
            raise CalibrationPassportConflictError(
                "audio_loopback timing_report observed_at is in the future"
            )

    @staticmethod
    def _check_server_only(
        components: CalibrationComponents, current: CalibrationPassport | None
    ) -> None:
        """Let a client carry a server-measured component forward, never create or edit one."""
        for name, component in components.server_only().items():
            kept = None if current is None else getattr(current.components, name)
            if kept != component:
                raise CalibrationPassportConflictError(
                    f"{name} with measured provenance is written by the server from its own "
                    "measurement record"
                )


def forget_measured_anchors(user_id: str, db: Session) -> int:
    """Drop all IAF and server-measured anchors; 1 when a new revision was written."""
    return int(CalibrationPassportService(db).forget_measured(user_id) is not None)


__all__ = [
    "IDEMPOTENCY_KEYS_KEPT",
    "MEASUREMENT_CLOCK_SKEW",
    "CalibrationPassportConflictError",
    "CalibrationPassportService",
    "CalibrationReferenceNotFoundError",
    "forget_measured_anchors",
]
