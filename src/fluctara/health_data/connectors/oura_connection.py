# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Oura account lifecycle
"""Bind the Oura protocol to the shared tracker lifecycle."""

import hashlib
import json
from dataclasses import astuple
from datetime import UTC, datetime

from fluctara.health_data.connectors.change_inbox import ChangeInbox
from fluctara.health_data.connectors.lifecycle import BoundConnection
from fluctara.health_data.connectors.oura_notifications import OuraEvent
from fluctara.health_data.connectors.oura_oauth import OuraOAuth, OuraOAuthError, revoke_oura_token
from fluctara.health_data.connectors.oura_records import OURA_TYPES, OuraAdapter, oura_scopes


class OuraInbox(ChangeInbox):
    """Coalesce verified changes without storing provider document identifiers."""

    _provider = "oura"
    _entity = "oura_inbox"
    _types = OURA_TYPES

    def deliver(self, event: OuraEvent) -> None:
        """Request a bounded replay from consent as event time is not measurement time."""
        digest = hashlib.sha256(json.dumps(astuple(event)).encode()).hexdigest()
        self._route(
            event.health_user_id, [(event.data_type, digest, datetime(1970, 1, 1, tzinfo=UTC))]
        )


class OuraConnection(BoundConnection):
    """Run Oura imports under their original grant."""

    _provider = "oura"
    _label = "Oura"
    _pending = "oura_pending"
    _inbox_type = OuraInbox
    _adapter = OuraAdapter
    _oauth_type = OuraOAuth
    _scopes = staticmethod(oura_scopes)
    _revoke = staticmethod(revoke_oura_token)
    _revocation_field = "access_token"
    _oauth_error = OuraOAuthError
