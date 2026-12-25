# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Polar AccessLink tracker connection
"""Import Polar sleep and exercise records only under their original grant."""

from __future__ import annotations

import hashlib
import json
from contextlib import suppress
from dataclasses import astuple
from datetime import UTC, datetime
from typing import Any

from fluctara.health_data.connectors.change_inbox import ChangeInbox, IdentityInUse
from fluctara.health_data.connectors.lifecycle import BoundConnection
from fluctara.health_data.connectors.polar_notifications import PolarEvent
from fluctara.health_data.connectors.polar_oauth import (
    PolarOAuth,
    PolarOAuthError,
    deregister,
    register,
)
from fluctara.health_data.connectors.polar_records import POLAR_TYPES, PolarAdapter, polar_scopes


class PolarInbox(ChangeInbox):
    """Only verified events for selected collections can schedule a replay."""

    _provider = "polar"
    _entity = "polar_inbox"
    _types = POLAR_TYPES

    def deliver(self, event: PolarEvent) -> None:
        """Replay the available consent window without following any provider URL."""
        digest = hashlib.sha256(json.dumps(astuple(event)).encode()).hexdigest()
        kind = {"SLEEP": "sleep", "EXERCISE": "exercises"}[event.event_type]
        self._route(event.health_user_id, [(kind, digest, datetime(1970, 1, 1, tzinfo=UTC))])


class PolarConnection(BoundConnection):
    """Require v3 member registration before connecting the account."""

    _provider = "polar"
    _label = "Polar"
    _pending = "polar_pending"
    _inbox_type = PolarInbox
    _renewable = False

    def _polar(self, grant: dict[str, Any]) -> PolarOAuth:
        """Use only the operator settings and the original permission."""
        return PolarOAuth(self._client, *self._config, polar_scopes(tuple(grant["scope"])))

    def _authorization_url(self, grant: dict[str, Any], state: str, verifier: str) -> str:
        """Polar v3 supports state but does not advertise a PKCE exchange."""
        return self._polar(grant).authorization_url(state)

    def _exchange(
        self, user_id: str, grant: dict[str, Any], code: str, verifier: str
    ) -> dict[str, str | bool]:
        """Deregister only a fresh member if local consent is lost during registration."""
        tokens = self._polar(grant).exchange(code)
        self._grant(user_id, grant["id"])
        register(self._client, tokens)
        try:
            return self._attach(user_id, grant, tokens, tokens.health_user_id)
        except IdentityInUse:
            raise
        except Exception:
            with suppress(PolarOAuthError):
                deregister(self._client, tokens.access_token, tokens.health_user_id)
            raise

    def _reader(self, scope: tuple[str, ...], start: datetime, identity: str) -> PolarAdapter:
        """Bind access to the Polar identity returned with the grant."""
        return PolarAdapter(self._client, scope, start, datetime.now(UTC), identity)

    def _retire(self, account: dict[str, str | None]) -> None:
        """Revoke upstream only after local access and pending notifications are removed."""
        deregister(self._client, str(account["access_token"]), str(account["health_user_id"]))
