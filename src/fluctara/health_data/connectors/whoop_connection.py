# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WHOOP account lifecycle
"""Bind the WHOOP protocol to the shared tracker lifecycle."""

import hashlib
import json
from dataclasses import astuple
from datetime import UTC, datetime

from fluctara.health_data.connectors.change_inbox import ChangeInbox
from fluctara.health_data.connectors.lifecycle import BoundConnection
from fluctara.health_data.connectors.whoop_notifications import WhoopEvent
from fluctara.health_data.connectors.whoop_oauth import (
    WhoopOAuth,
    WhoopOAuthError,
    revoke_whoop_token,
)
from fluctara.health_data.connectors.whoop_records import WHOOP_TYPES, WhoopAdapter, whoop_scopes


class WhoopInbox(ChangeInbox):
    """Coalesce verified changes without storing provider document identifiers."""

    _provider = "whoop"
    _entity = "whoop_inbox"
    _types = WHOOP_TYPES

    def deliver(self, event: WhoopEvent) -> None:
        """Request a bounded replay from consent as event time is not measurement time."""
        digest = hashlib.sha256(json.dumps(astuple(event)).encode()).hexdigest()
        self._route(
            event.health_user_id, [(event.data_type, digest, datetime(1970, 1, 1, tzinfo=UTC))]
        )


class WhoopConnection(BoundConnection):
    """Run WHOOP imports under their original grant."""

    _provider = "whoop"
    _label = "WHOOP"
    _pending = "whoop_pending"
    _inbox_type = WhoopInbox
    _state_bytes = 6  # WHOOP requires exactly eight URL-safe characters.
    _oauth_type = WhoopOAuth
    _scopes = staticmethod(whoop_scopes)
    _revoke = staticmethod(revoke_whoop_token)
    _revocation_field = "access_token"
    _oauth_error = WhoopOAuthError

    def _reader(self, scope: tuple[str, ...], start: datetime, identity: str) -> WhoopAdapter:
        """Check every collection row against the identity verified at exchange."""
        return WhoopAdapter(self._client, scope, start, datetime.now(UTC), identity=identity)
