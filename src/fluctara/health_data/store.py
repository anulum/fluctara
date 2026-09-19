# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Health observation store
"""Where a person's observations and consents are kept, and who may read them.

Rows live in the shared ``GenericStore`` under the engine name ``health_data``, owned by the
account they belong to, so the privacy pipeline exports and erases them with everything else
that account holds. What they hold — heart rate, sleep, mood, the supplements someone takes —
is health information, so the payload is sealed at rest with the other protected stores
(:mod:`fluctara.db.field_seal`): a production deployment without the key fails the write rather
than storing it in the clear. Two entity types:

``observation`` (owner = account)
    One recorded observation, built and validated by
    :mod:`fluctara.health_data.observations`.
``consent`` (owner = account)
    One consent to import from a source, as :mod:`fluctara.health_data.consent` describes it.

An import that repeats a record the source already sent is recognised by its dedupe key and
kept once. Counts are bounded per account: a device that syncs every heartbeat must not be
able to fill the store on one person's behalf.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.health_data.consent import (
    find_consent,
    new_consent,
    normalise_scope,
    normalise_source,
    withdraw,
)
from fluctara.health_data.observations import (
    ObservationRefused,
    Provenance,
    build_observation,
    dedupe_key,
)

MAX_OBSERVATIONS_PER_ACCOUNT = 50_000
"""Most observations one account may hold."""

MAX_CONSENTS_PER_ACCOUNT = 200
"""Most consent records one account may hold, granted or withdrawn."""


class ObservationLimitReached(Exception):
    """The account already holds :data:`MAX_OBSERVATIONS_PER_ACCOUNT` observations."""


class ConsentLimitReached(Exception):
    """The account already holds :data:`MAX_CONSENTS_PER_ACCOUNT` consent records."""


class ConsentMissing(Exception):
    """No active consent covers this source and observation type."""


class HealthDataStore(PersistentEngineMixin):
    """The observations and consents of every account, sealed at rest."""

    _engine_name = "health_data"
    _seal_at_rest = True
    """These rows are a person's health record; a stolen database file must yield ciphertext."""

    def __init__(self, db: Session | None = None) -> None:
        """Bind to ``db``, or keep state in memory when no session is given."""
        self._init_persistent(db)

    @staticmethod
    def _now() -> datetime:
        """Return the current UTC time."""
        return datetime.now(UTC)

    # --- Consent ---

    def grant_consent(
        self, user_id: str, *, source: str, scope: Iterable[str], note: str = ""
    ) -> dict[str, Any]:
        """Record a consent to import from ``source`` for the named observation types.

        Raises
        ------
        ConsentRefused
            If the source or the scope is not acceptable.
        ConsentLimitReached
            If the account already holds the maximum number of consent records.
        """
        source_name = normalise_source(source)
        types = normalise_scope(scope)
        if self._count_entities("consent", user_id) >= MAX_CONSENTS_PER_ACCOUNT:
            raise ConsentLimitReached
        record = new_consent(
            consent_id=f"con_{uuid.uuid4().hex[:16]}",
            source=source_name,
            scope=types,
            granted_at=self._now().isoformat(),
            note=note,
        )
        self._store("consent", record["id"], record, user_id=user_id)
        return dict(record)

    def list_consents(self, user_id: str) -> list[dict[str, Any]]:
        """Return every consent the account holds, granted or withdrawn."""
        records = self._list_entities("consent", user_id, limit=MAX_CONSENTS_PER_ACCOUNT)
        return sorted(records, key=lambda r: str(r.get("granted_at", "")))

    def withdraw_consent(self, user_id: str, consent_id: str) -> dict[str, Any] | None:
        """Record the withdrawal of one consent, or return ``None`` when the account has none.

        Withdrawing stops further imports under it; observations already kept are erased
        through the privacy pipeline, not here.
        """
        if self._load_owned("consent", consent_id, user_id) is None:
            return None
        now = self._now()
        updated = self._mutate(
            "consent", consent_id, lambda record: withdraw(record, now), user_id=user_id
        )
        return dict(updated) if updated is not None else None

    # --- Observations ---

    def record_self_report(
        self,
        user_id: str,
        *,
        type_id: str,
        started_at: str,
        value: float | None = None,
        ended_at: str | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """Record one observation the account holder entered themselves.

        Raises
        ------
        ObservationRefused
            If the observation does not satisfy the rules of its type.
        ObservationLimitReached
            If the account already holds the maximum number of observations.
        """
        return self._record(
            user_id,
            type_id=type_id,
            provenance=Provenance.SELF_REPORT,
            started_at=started_at,
            value=value,
            ended_at=ended_at,
            note=note,
        )

    def import_observation(
        self,
        user_id: str,
        *,
        type_id: str,
        source: str,
        source_record_id: str,
        started_at: str,
        value: float | None = None,
        ended_at: str | None = None,
        provenance: Provenance = Provenance.CONNECTED_APP,
        note: str = "",
    ) -> dict[str, Any]:
        """Record one observation a device or application produced, under an active consent.

        A record the source already sent is recognised by its dedupe key and the stored
        observation is returned unchanged, so a resynchronisation adds nothing.

        Raises
        ------
        ConsentMissing
            If no active consent of the account covers this source and type.
        ObservationRefused
            If the observation does not satisfy the rules of its type.
        ObservationLimitReached
            If the account already holds the maximum number of observations.
        """
        source_name = normalise_source(source)
        consent = find_consent(self.list_consents(user_id), source_name, type_id)
        if consent is None:
            raise ConsentMissing
        if source_record_id:
            key = dedupe_key(type_id, provenance, source_name, source_record_id)
            existing = self._observation_with_key(user_id, key)
            if existing is not None:
                return existing
        return self._record(
            user_id,
            type_id=type_id,
            provenance=provenance,
            started_at=started_at,
            value=value,
            ended_at=ended_at,
            source=source_name,
            source_record_id=source_record_id,
            consent_id=str(consent["id"]),
            note=note,
        )

    def _record(
        self,
        user_id: str,
        *,
        type_id: str,
        provenance: Provenance,
        started_at: str,
        value: float | None,
        ended_at: str | None,
        source: str = "",
        source_record_id: str = "",
        consent_id: str | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """Validate and store one observation of any provenance."""
        if self._count_entities("observation", user_id) >= MAX_OBSERVATIONS_PER_ACCOUNT:
            raise ObservationLimitReached
        record = build_observation(
            observation_id=f"obs_{uuid.uuid4().hex[:16]}",
            type_id=type_id,
            provenance=provenance,
            started_at=started_at,
            recorded_at=self._now().isoformat(),
            value=value,
            ended_at=ended_at,
            source=source,
            source_record_id=source_record_id,
            consent_id=consent_id,
            note=note,
        )
        self._store("observation", record["id"], record, user_id=user_id)
        return dict(record)

    def _observation_with_key(self, user_id: str, key: str) -> dict[str, Any] | None:
        """Return the account's observation carrying this dedupe key, if it holds one."""
        for record in self._all_observations(user_id):
            if record.get("dedupe_key") == key:
                return record
        return None

    def _all_observations(self, user_id: str) -> list[dict[str, Any]]:
        """Return every observation the account holds, newest start first."""
        records = self._list_entities("observation", user_id, limit=MAX_OBSERVATIONS_PER_ACCOUNT)
        return sorted(records, key=lambda r: str(r.get("started_at", "")), reverse=True)

    def list_observations(
        self,
        user_id: str,
        *,
        types: Sequence[str] | None = None,
        since: str | None = None,
        until: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Return the account's observations, newest first, filtered by type and window.

        ``since`` and ``until`` are compared against each observation's start as ISO 8601
        strings, which order the same way as the moments they encode while every stored value
        carries an offset.
        """
        wanted = set(types) if types else None
        selected: list[dict[str, Any]] = []
        for record in self._all_observations(user_id):
            if wanted is not None and record.get("type") not in wanted:
                continue
            started = str(record.get("started_at", ""))
            if since is not None and started < since:
                continue
            if until is not None and started > until:
                continue
            selected.append(record)
            if len(selected) >= limit:
                break
        return selected

    def get_observation(self, user_id: str, observation_id: str) -> dict[str, Any] | None:
        """Return one observation of the account, or ``None`` when it holds no such record."""
        record = self._load_owned("observation", observation_id, user_id)
        return dict(record) if record is not None else None

    def delete_observation(self, user_id: str, observation_id: str) -> bool:
        """Delete one observation of the account; report whether it held one."""
        return self._delete_owned("observation", observation_id, user_id)

    def count_observations(self, user_id: str) -> int:
        """Return how many observations the account holds."""
        return self._count_entities("observation", user_id)


__all__ = [
    "MAX_CONSENTS_PER_ACCOUNT",
    "MAX_OBSERVATIONS_PER_ACCOUNT",
    "ConsentLimitReached",
    "ConsentMissing",
    "HealthDataStore",
    "ObservationLimitReached",
    "ObservationRefused",
]
