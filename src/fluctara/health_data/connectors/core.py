# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Provider-independent health connector core
"""Sealed credential custody and bounded, resumable, consent-checked import.

This does not authenticate to a provider or claim that one is connected. A provider adapter
must supply its documented API, OAuth callback/refresh and external revocation; only then
may a public route expose a connection. Every imported row goes through the existing
``HealthDataStore`` validation and de-duplication pipeline.

The provider-specific worker must serialize sync for each account/provider across
processes. This core checks live connection versions and cursors, but does not install a
distributed lease or claim cross-process exactly-once import.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from fluctara.db.orm.shared import GenericStore
from fluctara.db.persistent import PersistentEngineMixin
from fluctara.devices.provider_endpoints import ProviderAccess, endpoints
from fluctara.health_data.consent import is_active, normalise_source
from fluctara.health_data.store import ConsentMissing, HealthDataStore, ObservationSuppressed

MAX_PAGE_RECORDS = 500
MAX_PAGES_PER_RUN = 20
MAX_CURSOR_CHARS = 512


class ConnectorRefused(ValueError):
    """A local connection or sync cannot proceed without a required invariant."""


@dataclass(frozen=True)
class ImportRecord:
    """One provider observation, before the existing tracker validates it."""

    type_id: str
    source_record_id: str
    started_at: str
    value: float | None = None
    ended_at: str | None = None


@dataclass(frozen=True)
class SyncPage:
    """One bounded provider page and the cursor to persist after all its rows."""

    records: tuple[ImportRecord, ...]
    next_cursor: str | None
    has_more: bool
    skipped: int = 0


class ProviderAdapter(Protocol):
    """Provider-specific read implementation, kept outside this core."""

    provider: str

    def fetch_page(self, access_token: str, cursor: str | None) -> SyncPage:
        """Fetch one page using only documented provider endpoints."""
        ...


@dataclass(frozen=True)
class SyncReceipt:
    """Token-free result of one bounded incremental run."""

    provider: str
    processed: int
    pages: int
    has_more: bool
    skipped: int = 0


def _require_provider(provider: str) -> None:
    """Reject inaccessible endpoints before accepting or reading any credential."""
    entry = endpoints(provider)
    if entry is None or entry.access is ProviderAccess.NO_PUBLIC_API:
        raise ConnectorRefused("provider has no published connector access")
    if entry.access is ProviderAccess.RETIRED:
        raise ConnectorRefused(entry.requirement)
    if entry.access is ProviderAccess.PARTNER_APPROVAL:
        raise ConnectorRefused("provider partnership is required")


class ConnectorAccountStore(PersistentEngineMixin):
    """Owner-scoped credentials and cursor, AES-GCM sealed with the existing PHI key."""

    _engine_name = "health_connectors"
    _seal_at_rest = True

    def __init__(self, db: Session) -> None:
        """Bind connector credentials and cursors to the supplied session."""
        self._init_persistent(db)

    @staticmethod
    def _id(user_id: str, provider: str) -> str:
        return f"{user_id}:{provider}"

    def status(self, user_id: str, provider: str) -> dict[str, str | bool] | None:
        """Return non-secret metadata only, even to the account holder."""
        state = self._load_owned("connection", self._id(user_id, provider), user_id)
        if state is None:
            return None
        return {
            "provider": str(state["provider"]),
            "consent_id": str(state["consent_id"]),
            "has_cursor": state.get("cursor_token") is not None,
            "connected_at": str(state["connected_at"]),
        }

    def connected_count(self, user_id: str) -> int:
        """Count the services an account has connected.

        Parameters
        ----------
        user_id : str
            Account that owns the connections.

        Returns
        -------
        int
            Services with stored credentials.
        """
        return self._count_entities("connection", user_id)

    def _credentials(self, user_id: str, provider: str) -> dict[str, str | None] | None:
        """Read this mapping for internal use only. Keep it out of public routes and receipts."""
        return self._load_owned("connection", self._id(user_id, provider), user_id)

    def bind(
        self,
        user_id: str,
        provider: str,
        *,
        consent_id: str,
        access_token: str,
        refresh_token: str = "",
        expires_at: str | None = None,
        health_user_id: str | None = None,
    ) -> dict[str, str | bool]:
        """Keep a token only after provider OAuth and the account's own active consent.

        This internal method must be called by a qualified provider adapter, not by a route
        accepting a caller-supplied bearer token as evidence of provider access.
        """
        provider = normalise_source(provider)
        _require_provider(provider)
        if not access_token or len(access_token) > 8192 or len(refresh_token) > 8192:
            raise ConnectorRefused("provider credentials are missing or oversized")
        if expires_at is not None:
            try:
                expiry = datetime.fromisoformat(expires_at)
            except ValueError:
                raise ConnectorRefused("credential expiry must be an offset-aware moment") from None
            if expiry.tzinfo is None or expiry <= datetime.now(UTC):
                raise ConnectorRefused("provider credential is already expired")
        consent = next(
            (
                item
                for item in HealthDataStore(self._db).list_consents(user_id)
                if item["id"] == consent_id
            ),
            None,
        )
        if consent is None or not is_active(consent) or consent["source"] != provider:
            raise ConnectorRefused("active consent for this provider is required")
        state: dict[str, str | None] = {
            "user_id": user_id,
            "provider": provider,
            "consent_id": consent_id,
            "access_token": access_token,
            "refresh_token": refresh_token,
            "expires_at": expires_at,
            "cursor_token": None,
            "binding_id": uuid4().hex,
            "connected_at": datetime.now(UTC).isoformat(),
        }
        if health_user_id is not None:
            state["health_user_id"] = health_user_id
        identity = self._id(user_id, provider)
        with self._key_lock("connection", identity):
            self._store("connection", identity, state, user_id=user_id)
        status = self.status(user_id, provider)
        if status is None:
            raise ConnectorRefused("connection changed during bind")
        return status

    def _write_refresh(
        self,
        user_id: str,
        provider: str,
        expected: dict[str, str | None],
        changes: dict[str, str | None] | None,
    ) -> None:
        """Update a locked binding without releasing the caller's consent reservation.

        A missing change set retires only the credentials that failed verification.
        A concurrent replacement or newer rotation must survive either outcome.
        """
        assert self._db is not None
        row = self._db.scalar(
            select(GenericStore)
            .where(
                GenericStore.engine == self._engine_name,
                GenericStore.entity_type == "connection",
                GenericStore.entity_id == self._id(user_id, provider),
                GenericStore.user_id == user_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        current = self._decode_payload(row.data_json) if row is not None else {}
        if row is None or any(
            current.get(key) != expected.get(key)
            for key in (
                "binding_id",
                "consent_id",
                "access_token",
                "refresh_token",
                "identity_pending",
            )
        ):
            raise ConnectorRefused("connection changed during refresh")
        if changes is None:
            self._db.delete(row)
        else:
            row.data_json = self._encode_payload({**current, **changes})
            row.version += 1
        self._commit()

    def advance(
        self,
        user_id: str,
        provider: str,
        *,
        expected: str | None,
        expected_binding: str,
        cursor: str | None,
    ) -> None:
        """Keep progress only when this connection still has the expected cursor."""

        def update(state: dict[str, str | None]) -> dict[str, str | None]:
            if (
                state.get("user_id") != user_id
                or state.get("cursor_token") != expected
                or state.get("binding_id") != expected_binding
            ):
                raise ConnectorRefused("connection changed during sync")
            return {**state, "cursor_token": cursor}

        if self._mutate("connection", self._id(user_id, provider), update) is None:
            raise ConnectorRefused("connection was removed during sync")

    def disconnect_local(self, user_id: str, provider: str) -> bool:
        """Delete local credentials/cursor, not prior observations or provider OAuth grant."""
        identity = self._id(user_id, provider)
        with self._key_lock("connection", identity):
            return self._delete_owned("connection", identity, user_id)


def _import_page(
    observations: HealthDataStore, user_id: str, provider: str, consent_id: str, page: SyncPage
) -> int:
    """Count suppressed rows and stop immediately if the bound grant is withdrawn."""
    suppressed = 0
    for row in page.records:
        try:
            observations.import_observation(
                user_id,
                type_id=row.type_id,
                source=provider,
                consent_id=consent_id,
                source_record_id=row.source_record_id,
                started_at=row.started_at,
                value=row.value,
                ended_at=row.ended_at,
            )
        except ObservationSuppressed:
            suppressed += 1
        except ConsentMissing:
            raise ConnectorRefused("connection consent has been withdrawn") from None
    return suppressed


def sync_incremental(
    user_id: str,
    adapter: ProviderAdapter,
    *,
    connections: ConnectorAccountStore,
    observations: HealthDataStore,
) -> SyncReceipt:
    """Import a bounded number of pages, advancing only after each page is committed.

    A failed page leaves its cursor unchanged. Earlier observations in that page may have
    committed, but re-fetching them is safe via the tracker's source-record de-duplication.
    """
    provider = normalise_source(adapter.provider)
    _require_provider(provider)
    state = connections._credentials(user_id, provider)
    if state is None:
        raise ConnectorRefused("no local connection for this account and provider")
    if state.get("identity_pending"):
        raise ConnectorRefused("provider identity verification pending")
    consent_id = str(state["consent_id"])
    binding_id = str(state["binding_id"])
    consent = next(
        (item for item in observations.list_consents(user_id) if item["id"] == consent_id),
        None,
    )
    if consent is None or not is_active(consent) or consent["source"] != provider:
        raise ConnectorRefused("connection consent has been withdrawn")
    expiry_text = state.get("expires_at")
    if expiry_text and datetime.fromisoformat(expiry_text) <= datetime.now(UTC):
        raise ConnectorRefused("provider credential expired; reauthorization required")
    cursor = state.get("cursor_token")
    processed = 0
    skipped = 0
    pages = 0
    more = False
    for _ in range(MAX_PAGES_PER_RUN):
        try:
            page = adapter.fetch_page(str(state["access_token"]), cursor)
        except Exception:
            # A provider/HTTP exception may contain a credential-bearing request URL.
            raise ConnectorRefused("provider fetch failed") from None
        live = connections._credentials(user_id, provider)
        current_consent = next(
            (item for item in observations.list_consents(user_id) if item["id"] == consent_id),
            None,
        )
        if (
            live is None
            or live.get("consent_id") != consent_id
            or live.get("cursor_token") != cursor
            or live.get("binding_id") != binding_id
            or current_consent is None
            or not is_active(current_consent)
        ):
            raise ConnectorRefused("connection or consent changed during sync")
        if len(page.records) > MAX_PAGE_RECORDS:
            raise ConnectorRefused("provider page exceeds the import bound")
        if page.next_cursor is not None and len(page.next_cursor) > MAX_CURSOR_CHARS:
            raise ConnectorRefused("provider cursor exceeds the storage bound")
        if page.has_more and (not page.next_cursor or page.next_cursor == cursor):
            raise ConnectorRefused("provider page does not advance its cursor")
        if page.records and (not page.next_cursor or page.next_cursor == cursor):
            raise ConnectorRefused("provider page has no advancing resume cursor")
        for row in page.records:
            if not row.source_record_id or row.type_id not in consent["scope"]:
                raise ConnectorRefused("provider row is outside consent or lacks a source id")
        suppressed = _import_page(observations, user_id, provider, consent_id, page)
        processed += len(page.records) - suppressed
        skipped += page.skipped + suppressed
        next_cursor = page.next_cursor if page.next_cursor is not None else cursor
        connections.advance(
            user_id,
            provider,
            expected=cursor,
            expected_binding=binding_id,
            cursor=next_cursor,
        )
        cursor = next_cursor
        pages += 1
        more = page.has_more
        if not more:
            break
    return SyncReceipt(provider, processed, pages, more, skipped)
