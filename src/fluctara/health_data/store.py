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
than storing it in the clear. Three entity types:

``observation`` (owner = account)
    One recorded observation, built and validated by
    :mod:`fluctara.health_data.observations`.
``suppression`` (owner = account)
    A sealed source record digest. A deleted import stays deleted across replays.
``consent`` (owner = account)
    One consent to import from a source, as :mod:`fluctara.health_data.consent` describes it.

An import that repeats a record the source already sent is recognised by its dedupe key and
kept once. Counts are bounded per account: a device that syncs every heartbeat must not be
able to fill the store on one person's behalf.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from heapq import nlargest
from itertools import chain
from operator import itemgetter
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from fluctara.db.models import GenericStore
from fluctara.db.persistent import PersistentEngineMixin
from fluctara.health_data.consent import (
    covers,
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
    parse_moment,
)

MAX_OBSERVATIONS_PER_ACCOUNT = 50_000
"""Most observations one account may hold."""

_CLOUD_SOURCES = frozenset({"google_health", "oura", "polar", "whoop", "withings"})
_MAX_CLOUD_OBSERVATIONS = 40_000
MAX_GOOGLE_OBSERVATIONS = _MAX_CLOUD_OBSERVATIONS
"""Shared cloud limit, retaining the original public Google ceiling name."""

MAX_CONSENTS_PER_ACCOUNT = 200
"""Most consent records one account may hold, granted or withdrawn."""


class ObservationSuppressed(Exception):
    """The account holder deleted this source reading."""


class ObservationLimitReached(Exception):
    """The account or the importing source has reached its observation limit."""


class ConsentLimitReached(Exception):
    """The account already holds :data:`MAX_CONSENTS_PER_ACCOUNT` consent records."""


class ConsentMissing(Exception):
    """No active consent covers this source and observation type."""


class HealthDataStore(PersistentEngineMixin):
    """The observations and consents of every account, sealed at rest."""

    _engine_name = "health_data"
    _account_namespace = 5526094
    _seal_at_rest = True
    """These rows are a person's health record; a stolen database file must yield ciphertext."""

    def __init__(self, db: Session | None = None) -> None:
        """Bind to ``db``, or keep state in memory when no session is given."""
        self._init_persistent(db)
        self._import_keys: tuple[str, str, dict[str, str]] | None = None

    @contextmanager
    def index_import(self, user_id: str, source: str) -> Iterator[None]:
        """Index one serialised source run without retaining decrypted observations.

        The caller holds exclusive import access for this account and provider.
        Re-read matches by owner and ID so a concurrent deletion remains visible.
        Keep the grant check inside each import, even on a duplicate.
        """
        previous = self._import_keys
        self._import_keys = (user_id, source, self._source_keys(user_id, source))
        try:
            yield
        finally:
            self._import_keys = previous

    def _source_keys(self, user_id: str, source: str) -> dict[str, str]:
        """Count even records with no source ID, without treating them as duplicates."""
        return {
            row.get("dedupe_key") or row["id"]: row["id"]
            for row in self._all_observations(user_id)
            if row.get("source") == source
            or (source in _CLOUD_SOURCES and row.get("source") in _CLOUD_SOURCES)
        }

    @staticmethod
    def _now() -> datetime:
        """Return the current UTC time."""
        return datetime.now(UTC)

    # --- Consent ---

    def grant_consent(
        self, user_id: str, *, source: str, scope: Iterable[str], note: str = ""
    ) -> dict[str, Any]:
        """Record a consent to import from ``source`` for the named observation types.

        Parameters
        ----------
        user_id : str
            Account identifier used to scope the operation.
        source : str
            Origin of the supplied record.
        scope : Iterable[str]
            Uses authorised by the consent grant.
        note : str
            Additional context supplied with consent.

        Returns
        -------
        dict[str, Any]
            Persisted consent grant for the selected scope.

        Raises
        ------
        ConsentLimitReached
            If the account already holds the maximum number of consent records.

        Notes
        -----
        ``ConsentRefused`` — If the source or the scope is not acceptable.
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

        Parameters
        ----------
        user_id : str
            Account identifier used to scope the operation.
        type_id : str
            Kind of self-reported observation.
        started_at : str
            Start of the observation interval.
        value : float | None
            Input value to validate or record.
        ended_at : str | None
            Time at which the observation interval ended.
        note : str
            Additional context supplied with consent.

        Returns
        -------
        dict[str, Any]
            Recorded observation and its provenance.

        Notes
        -----
        ``ObservationRefused`` — If the observation does not satisfy the rules of its
        type.

        ``ObservationLimitReached`` — If the account already holds the maximum number of
        observations.
        """
        with self._writer(user_id):
            return self._record(
                user_id,
                type_id=type_id,
                provenance=Provenance.SELF_REPORT,
                started_at=started_at,
                value=value,
                ended_at=ended_at,
                note=note,
            )

    @contextmanager
    def _writer(self, user_id: str) -> Iterator[None]:
        """Serialise imports, deletions and quota checks for one account."""
        if self._db is None:
            with self._mem_lock:
                yield
            return
        clean = not self._has_uncommitted_writes()
        try:
            self.reserve(user_id)
            yield
        finally:
            # A duplicate or rejection bypasses the normal commit in _store.
            if clean and self._db.in_transaction():
                self._db.rollback()

    def _import_consent(
        self, user_id: str, source: str, type_id: str, consent_id: str | None
    ) -> str:
        """Check the grant inside the writer and hold its row through commit."""
        if consent_id is None:
            grant = find_consent(self.list_consents(user_id), source, type_id)
            if grant is None:
                raise ConsentMissing
            consent_id = str(grant["id"])
        if self._db is None:
            grant = self._load_owned("consent", consent_id, user_id)
        else:
            # Read the column directly so a retained ORM object cannot mask withdrawal.
            payload = self._db.scalar(
                select(GenericStore.data_json)
                .where(
                    GenericStore.engine == self._engine_name,
                    GenericStore.entity_type == "consent",
                    GenericStore.entity_id == consent_id,
                    GenericStore.user_id == user_id,
                )
                .with_for_update()
            )
            grant = self._decode_payload(payload) if payload is not None else None
        if grant is None or not covers(grant, source, type_id):
            raise ConsentMissing
        return consent_id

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
        consent_id: str | None = None,
    ) -> dict[str, Any]:
        """Record one observation a device or application produced, under an active consent.

        A replay does not add another observation. Cloud providers can revise the
        value and measurement times together under the original active grant.

        Parameters
        ----------
        user_id : str
            Account identifier used to scope the operation.
        type_id : str
            Kind of self-reported observation.
        source : str
            Origin of the supplied record.
        source_record_id : str
            Identifier assigned by the originating system.
        started_at : str
            Start of the observation interval.
        value : float | None
            Input value to validate or record.
        ended_at : str | None
            Time at which the observation interval ended.
        provenance : Provenance
            Origin and acquisition context of the imported observation.
        note : str
            Additional context supplied with consent.
        consent_id : str | None
            Exact grant bound to the connection. Omission selects the first covering grant.

        Returns
        -------
        dict[str, Any]
            Imported measurement with its source identity.

        Raises
        ------
        ObservationSuppressed
            If the owner deleted this source record.
        ObservationLimitReached
            If the account or connected source has reached its reading limit.

        Notes
        -----
        ``ConsentMissing`` — If no active grant covers this account, source and type or
        the specified grant does not cover them.

        ``ObservationRefused`` — If the observation does not satisfy the rules of its
        type.
        """
        source_name = normalise_source(source)
        with self._writer(user_id):
            grant_id = self._import_consent(user_id, source_name, type_id, consent_id)
            index = self._import_keys
            keys = (
                index[2]
                if index and index[:2] == (user_id, source_name)
                else self._source_keys(user_id, source_name)
            )
            if source_record_id:
                key = dedupe_key(type_id, provenance, source_name, source_record_id)
                if key in keys:
                    existing = self.get_observation(user_id, keys[key])
                    if existing is not None:
                        return self._reconcile(
                            user_id, grant_id, existing, value, started_at, ended_at
                        )
                if self._load_owned("suppression", self._marker(user_id, key), user_id):
                    raise ObservationSuppressed
            if source_name in _CLOUD_SOURCES and len(keys) >= _MAX_CLOUD_OBSERVATIONS:
                raise ObservationLimitReached
            record = self._record(
                user_id,
                type_id=type_id,
                provenance=provenance,
                started_at=started_at,
                value=value,
                ended_at=ended_at,
                source=source_name,
                source_record_id=source_record_id,
                consent_id=grant_id,
                note=note,
            )
            keys[record["dedupe_key"] or record["id"]] = record["id"]
            return record

    def _reconcile(
        self,
        user_id: str,
        grant_id: str,
        stored: dict[str, Any],
        value: float | None,
        started_at: str,
        ended_at: str | None,
    ) -> dict[str, Any]:
        """Validate the provider value and measurement times under the original locked grant."""
        if stored["source"] not in _CLOUD_SOURCES or stored["consent_id"] != grant_id:
            return stored
        corrected = build_observation(
            observation_id=stored["id"],
            type_id=stored["type"],
            provenance=Provenance(stored["provenance"]),
            started_at=started_at,
            recorded_at=stored["recorded_at"],
            value=value,
            ended_at=ended_at,
            source=stored["source"],
            source_record_id=stored["source_record_id"],
            consent_id=grant_id,
            note=stored["note"],
        )
        if corrected == stored:
            return stored
        self._store("observation", stored["id"], corrected, user_id=user_id)
        return dict(corrected)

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

    @staticmethod
    def _marker(user_id: str, key: str) -> str:
        """Partition the source-specific digest by owner without exposing the digest."""
        return sha256(f"{user_id}:{key}".encode()).hexdigest()

    def _all_observations(self, user_id: str) -> list[dict[str, Any]]:
        """Return the account's stored observations without reading other sources."""
        return self._list_entities("observation", user_id, limit=MAX_OBSERVATIONS_PER_ACCOUNT)

    def list_observations(
        self,
        user_id: str,
        *,
        types: Sequence[str] | None = None,
        since: str | None = None,
        until: str | None = None,
        limit: int = 200,
        projected: Iterable[dict[str, Any]] = (),
        include_self_reports: bool = True,
    ) -> list[dict[str, Any]]:
        """Select by inclusive start instants and return the newest observations first.

        The caller may supply this same account's read-only journal projections. Apply
        one window and one page limit across both sources, preserving original offsets.
        When consent is absent, exclude typed reports before ordering or paging
        so they cannot displace permitted imports or contribute to a trend.
        Invalid or offset-free bounds raise ObservationRefused even on an empty account.
        """
        lower = parse_moment(since, "since") if since is not None else None
        upper = parse_moment(until, "until") if until is not None else None
        wanted = set(types) if types else None

        def matches() -> Iterator[tuple[datetime, dict[str, Any]]]:
            """Parse each matching start once and keep only page-sized sorting state."""
            for record in chain(self._all_observations(user_id), projected):
                if not include_self_reports and record["provenance"] == Provenance.SELF_REPORT:
                    continue
                if wanted is not None and record["type"] not in wanted:
                    continue
                started = parse_moment(record["started_at"], "started_at")
                if lower is not None and started < lower:
                    continue
                if upper is not None and started > upper:
                    continue
                yield started, record

        return [record for _, record in nlargest(limit, matches(), key=itemgetter(0))]

    def get_observation(self, user_id: str, observation_id: str) -> dict[str, Any] | None:
        """Return one observation of the account, or ``None`` when it holds no such record."""
        record = self._load_owned("observation", observation_id, user_id)
        return dict(record) if record is not None else None

    def delete_observation(self, user_id: str, observation_id: str) -> bool:
        """Delete one observation of the account; report whether it held one."""
        with self._writer(user_id):
            record = self.get_observation(user_id, observation_id)
            if record is None:
                return False
            key = record.get("dedupe_key")
            if key:
                return self._suppress_import(user_id, observation_id, key)
            return self._delete_owned("observation", observation_id, user_id)

    def _suppress_import(self, user_id: str, observation_id: str, key: str) -> bool:
        """Transform the owned row in place so erasure cannot leave a new marker behind."""
        marker = self._marker(user_id, key)
        payload = {"digest": key}
        if self._db is None:
            self._delete_owned("observation", observation_id, user_id)
            self._store("suppression", marker, payload, user_id=user_id)
            return True
        changed = (
            self._db.query(GenericStore)
            .filter_by(
                engine=self._engine_name,
                entity_type="observation",
                entity_id=observation_id,
                user_id=user_id,
            )
            .update(
                {
                    GenericStore.entity_type: "suppression",
                    GenericStore.entity_id: marker,
                    GenericStore.data_json: self._encode_payload(payload),
                    GenericStore.version: GenericStore.version + 1,
                }
            )
        )
        self._commit()
        return bool(changed)

    def count_observations(self, user_id: str, *, include_self_reports: bool = True) -> int:
        """Count records for a source receipt without disclosing hidden reports."""
        if not include_self_reports:
            return sum(
                item["provenance"] != Provenance.SELF_REPORT
                for item in self._all_observations(user_id)
            )
        return self._count_entities("observation", user_id)


__all__ = [
    "MAX_CONSENTS_PER_ACCOUNT",
    "MAX_GOOGLE_OBSERVATIONS",
    "ObservationSuppressed",
    "MAX_OBSERVATIONS_PER_ACCOUNT",
    "ConsentLimitReached",
    "ConsentMissing",
    "HealthDataStore",
    "ObservationLimitReached",
    "ObservationRefused",
]
