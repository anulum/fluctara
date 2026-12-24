# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Consent-bound tracker connections
"""Serialise provider authorization, refresh and imports against a sealed account."""

from __future__ import annotations

import secrets
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import httpx
from sqlalchemy.orm import Session

from fluctara.db.field_seal import phi_seal_enabled
from fluctara.health_data.connectors.change_inbox import ChangeInbox, IdentityInUse
from fluctara.health_data.connectors.core import (
    ConnectorAccountStore,
    ConnectorRefused,
    SyncReceipt,
    sync_incremental,
)
from fluctara.health_data.consent import is_active
from fluctara.health_data.store import ConsentMissing, HealthDataStore

if TYPE_CHECKING:
    from fluctara.health_data.connectors.google_oauth import GoogleHealthOAuth, GoogleTokens
    from fluctara.health_data.connectors.google_records import GoogleHealthAdapter
    from fluctara.health_data.connectors.oura_oauth import OuraOAuth, OuraTokens
    from fluctara.health_data.connectors.oura_records import OuraAdapter
    from fluctara.health_data.connectors.whoop_oauth import WhoopOAuth, WhoopTokens
    from fluctara.health_data.connectors.whoop_records import WhoopAdapter
    from fluctara.health_data.connectors.withings_oauth import WithingsOAuth, WithingsTokens
    from fluctara.health_data.connectors.withings_records import WithingsAdapter


def _expiry(tokens: GoogleTokens | OuraTokens | WhoopTokens | WithingsTokens) -> str:
    return (datetime.now(UTC) + timedelta(seconds=tokens.expires_in)).isoformat()


class BoundConnection(ConnectorAccountStore):
    """Run one account operation at a time across workers sharing the tracker database."""

    _provider: str
    _label: str
    _pending: str
    _state_bytes = 32
    # Retain the existing reservation across upgrades. All cloud imports
    # share one user quota, so two providers must not index it concurrently.
    _worker = "google_worker"
    _inbox_type: type[ChangeInbox]
    _adapter: type[GoogleHealthAdapter] | type[OuraAdapter] | type[WithingsAdapter]
    _oauth_type: type[GoogleHealthOAuth] | type[OuraOAuth] | type[WhoopOAuth] | type[WithingsOAuth]
    _scopes: Callable[[tuple[str, ...]], tuple[str, ...]]
    _revoke: Callable[[httpx.Client, str], None] | None = None
    _revocation_field: str
    _oauth_error: type[ValueError]

    def __init__(
        self,
        db: Session,
        client: httpx.Client,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
    ) -> None:
        """Use the operator's dedicated client and registered redirect for every exchange."""
        super().__init__(db)
        self._client = client
        self._config = (client_id, client_secret, redirect_uri)
        self._tracker = HealthDataStore(db)
        self._inbox = self._inbox_type(db)

    @contextmanager
    def _exclusive(self, owner: str) -> Iterator[None]:
        """Use database compare-and-set across page commits, expiring abandoned workers."""
        if not phi_seal_enabled():
            raise ConnectorRefused(f"{self._label} requires encrypted storage")
        nonce = secrets.token_urlsafe(32)

        def acquire(row: dict[str, Any]) -> dict[str, Any]:
            now = datetime.now(UTC)
            if row and datetime.fromisoformat(row["until"]) > now:
                raise ConnectorRefused(f"{self._label} operation in progress")
            return {"worker_token": nonce, "until": (now + timedelta(minutes=15)).isoformat()}

        self._mutate(self._worker, owner, acquire, user_id=owner, create_default=dict)
        try:
            yield
        finally:
            self._mutate(
                self._worker, owner, lambda row: {} if row.get("worker_token") == nonce else None
            )

    def _grant(self, owner: str, consent: str) -> dict[str, Any]:
        """Never substitute another overlapping consent."""
        for item in self._tracker.list_consents(owner):
            if item["id"] == consent and item["source"] == self._provider and is_active(item):
                return item
        raise ConnectorRefused(f"active {self._label} consent required")

    def _oauth(
        self, grant: dict[str, Any]
    ) -> GoogleHealthOAuth | OuraOAuth | WhoopOAuth | WithingsOAuth:
        return self._oauth_type(self._client, *self._config, self._scopes(tuple(grant["scope"])))

    def begin(self, user_id: str, consent_id: str) -> str:
        """Replace any unfinished request with a ten-minute account-bound challenge."""
        with self._exclusive(user_id):
            if self.status(user_id, self._provider):
                raise ConnectorRefused(f"disconnect {self._label} first")
            grant = self._grant(user_id, consent_id)
            state, verifier = secrets.token_urlsafe(self._state_bytes), secrets.token_urlsafe(32)
            url = self._oauth(grant).authorization_url(state, verifier)
            self._store(
                self._pending,
                user_id,
                {
                    "state_token": state,
                    "verifier_secret": verifier,
                    "consent_id": consent_id,
                    "expires_at": (datetime.now(UTC) + timedelta(minutes=10)).isoformat(),
                },
                user_id=user_id,
            )
            return url

    def complete(self, user_id: str, state: str, code: str) -> dict[str, str | bool]:
        """Consume one-use state and preserve grants already bound to another owner."""
        with self._exclusive(user_id):
            request = self._load_owned(self._pending, user_id, user_id)
            if (
                not request
                or not secrets.compare_digest(request["state_token"].encode(), state.encode())
                or datetime.fromisoformat(request["expires_at"]) <= datetime.now(UTC)
                or not self._delete_owned(self._pending, user_id, user_id)
            ):
                raise ConnectorRefused(f"missing, expired or invalid {self._label} state")
            grant = self._grant(user_id, request["consent_id"])
            oauth = self._oauth(grant)
            tokens = oauth.exchange(code, request["verifier_secret"])
            try:
                identity = oauth.health_user_id(tokens.access_token)
                return self._attach(user_id, grant, tokens, identity)
            except IdentityInUse:
                # Revoking this grant could also disconnect the existing owner.
                raise
            except Exception:
                if self._revoke is not None:
                    with suppress(self._oauth_error):
                        self._revoke(self._client, getattr(tokens, self._revocation_field))
                raise

    def _attach(
        self,
        owner: str,
        grant: dict[str, Any],
        tokens: GoogleTokens | OuraTokens | WhoopTokens | WithingsTokens,
        identity: str,
    ) -> dict[str, str | bool]:
        """Serialise the final consent check and token write with withdrawal."""
        try:
            with self._tracker._writer(owner):
                self._tracker._import_consent(owner, self._provider, grant["scope"][0], grant["id"])
                status = self.bind(
                    owner,
                    self._provider,
                    consent_id=grant["id"],
                    access_token=tokens.access_token,
                    refresh_token=tokens.refresh_token,
                    expires_at=_expiry(tokens),
                    health_user_id=identity,
                )
        except ConsentMissing:
            raise ConnectorRefused(
                f"{self._label} consent withdrawn during authorization"
            ) from None
        try:
            self._register(owner, identity, grant)
        except Exception:
            self.disconnect_local(owner, self._provider)
            raise
        return status

    def _register(self, owner: str, identity: str, grant: dict[str, Any]) -> None:
        """Route verified changes only to the newly sealed account generation."""
        self._inbox.register(owner, identity, str(self._account(owner)["binding_id"]))

    def _account(self, owner: str) -> dict[str, Any]:
        account = self._credentials(owner, self._provider)
        if not account or not account.get("health_user_id"):
            raise ConnectorRefused(f"{self._label} is not connected")
        return account

    def _renew(self, owner: str, account: dict[str, Any], grant: dict[str, Any]) -> None:
        """Rotate credentials without rewinding pagination or replacing another binding."""
        oauth = self._oauth(grant)
        tokens = oauth.refresh(account["refresh_token"])
        if oauth.health_user_id(tokens.access_token) != account["health_user_id"]:
            raise ConnectorRefused(f"{self._label} identity changed")
        self._grant(owner, grant["id"])

        def rotate(current: dict[str, Any]) -> dict[str, Any] | None:
            if current["binding_id"] != account["binding_id"]:
                return None
            return {
                **current,
                "access_token": tokens.access_token,
                "refresh_token": tokens.refresh_token,
                "expires_at": _expiry(tokens),
            }

        if not self._mutate("connection", self._id(owner, self._provider), rotate):
            raise ConnectorRefused(f"{self._label} connection changed during refresh")

    def _reader(
        self, scope: tuple[str, ...], start: datetime, identity: str
    ) -> GoogleHealthAdapter | OuraAdapter | WhoopAdapter | WithingsAdapter:
        """Construct the provider reader after validating its binding and grant."""
        return self._adapter(self._client, scope, start, datetime.now(UTC))

    def sync(self, user_id: str) -> SyncReceipt:
        """Finish the saved window before handling a verified change notice."""
        with self._exclusive(user_id):
            account = self._account(user_id)
            grant = self._grant(user_id, account["consent_id"])
            if datetime.fromisoformat(account["expires_at"]) <= datetime.now(UTC) + timedelta(
                seconds=60
            ):
                self._renew(user_id, account, grant)
            binding = account["binding_id"]
            start = datetime.fromisoformat(grant["granted_at"])
            adapter = self._reader(tuple(grant["scope"]), start, account["health_user_id"])
            cursor = account["cursor_token"]
            pending = self._inbox.pending_since(user_id, binding)
            if pending and not adapter.in_progress(cursor):
                marker, earliest = pending
                margin = timedelta(days=1)
                since = max(earliest, start + margin) - margin
                self.advance(
                    user_id,
                    self._provider,
                    expected=cursor,
                    expected_binding=binding,
                    cursor=adapter.replay_cursor(since, cursor),
                )
                self._inbox.acknowledge(user_id, binding, marker)
            with self._tracker.index_import(user_id, self._provider):
                receipt = sync_incremental(
                    user_id, adapter, connections=self, observations=self._tracker
                )
            if self._inbox.pending(user_id, binding):
                return replace(receipt, has_more=True)
            return receipt

    def disconnect(self, user_id: str) -> bool:
        """Cancel pending authorization and drop local access even if revocation fails."""
        with self._exclusive(user_id):
            self._delete_owned(self._pending, user_id, user_id)
            account = self._credentials(user_id, self._provider)
            if not account:
                return False
            self.disconnect_local(user_id, self._provider)
            self._inbox.unregister(user_id, str(account["health_user_id"]))
            self._retire(account)
            return True

    def _retire(self, account: dict[str, str | None]) -> None:
        """Withdraw the remote grant after dropping all local access."""
        assert self._revoke is not None
        self._revoke(self._client, str(account[self._revocation_field]))
