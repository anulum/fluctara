# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withings account lifecycle
"""Keep notification subscriptions tied to the exact local Withings grant."""

from __future__ import annotations

import hashlib
import secrets
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urljoin

from fluctara.health_data.connectors.change_inbox import ChangeInbox
from fluctara.health_data.connectors.lifecycle import BoundConnection
from fluctara.health_data.connectors.withings_notifications import (
    WithingsWebhook,
    WithingsWebhookError,
    parse_event,
    subscribe,
    unsubscribe,
    validate_callback,
)
from fluctara.health_data.connectors.withings_oauth import WithingsOAuth
from fluctara.health_data.connectors.withings_records import (
    WITHINGS_TYPES,
    WithingsAdapter,
    withings_scopes,
)


def _token(binding: str) -> str:
    """Derive a distinct callback secret from the sealed random binding identifier."""
    return hashlib.sha256(("withings-webhook:" + binding).encode()).hexdigest()


class WithingsInbox(ChangeInbox):
    """Verify the callback against the same binding used to enqueue a change."""

    _provider = "withings"
    _entity = "withings_inbox"
    _types = WITHINGS_TYPES

    def deliver(self, token: str | None, body: bytes) -> None:
        """Use the claimed ID for lookup only and authenticate before any mutation."""
        event = parse_event(body)

        def authenticate(binding: str | None) -> None:
            """Use an unpredictable fallback to avoid confirming unknown identifiers."""
            WithingsWebhook(_token(binding or secrets.token_hex(16))).verify(token, body)

        # A correction can reuse a previously notified date range. Coalesce while
        # pending, but allow a later change to the same range to trigger a new scan.
        # The worker adds a one-day margin for timezone offsets and intervals.
        earliest = (
            datetime.fromisoformat(event.start).replace(tzinfo=UTC)
            if event.data_type == "16"
            else datetime.fromtimestamp(int(event.start), UTC)
        )
        self._route(
            event.health_user_id,
            [(event.data_type, secrets.token_hex(16), earliest)],
            verify_binding=authenticate,
        )


class WithingsConnection(BoundConnection):
    """Subscribe only the selected categories and retire this binding's callbacks."""

    _provider = "withings"
    _label = "Withings"
    _pending = "withings_pending"
    _inbox_type = WithingsInbox
    _adapter = WithingsAdapter
    _oauth_type = WithingsOAuth
    _scopes = staticmethod(withings_scopes)

    def _callback(self, binding: str) -> str:
        """Use the configured return origin, independent of the caller's Host header."""
        url = urljoin(self._config[2], "/api/v1/health-data/withings/webhook")
        return validate_callback(url + "?token=" + _token(binding))

    def begin(self, user_id: str, consent_id: str) -> str:
        """Check that the registered return origin can receive notifications."""
        self._callback(secrets.token_hex(16))
        return super().begin(user_id, consent_id)

    def _register(self, owner: str, identity: str, grant: dict[str, Any]) -> None:
        """Do not keep a connection if subscriptions fail or permission changes."""
        super()._register(owner, identity, grant)
        try:
            account = self._account(owner)
            url = self._callback(account["binding_id"])
            groups = tuple(sorted({WITHINGS_TYPES[key] for key in grant["scope"]}))
            self._grant(owner, grant["id"])
            subscribe(self._client, account["access_token"], url, groups)
            try:
                self._grant(owner, grant["id"])
            except Exception:
                with suppress(WithingsWebhookError):
                    unsubscribe(self._client, account["access_token"], url, groups)
                raise
        except Exception:
            self._inbox.unregister(owner, identity)
            raise

    def _retire(self, account: dict[str, str | None]) -> None:
        """Remove exact callbacks even after withdrawal. Withings owns app unlinking."""
        unsubscribe(
            self._client,
            str(account["access_token"]),
            self._callback(str(account["binding_id"])),
            tuple(sorted(set(WITHINGS_TYPES.values()))),
        )
