# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Settings kept between the connections of an account
"""Keep the settings of a socket for its account, within a number and a size.

The compatibility sockets find their settings again after a reconnection, by the account and a
name that the client chooses. Without a limit an account could fill the memory of the server
with names it never uses again, or with one session that grows by every message.

Sessions are held by account first, so no name can lead to the session of another account.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

SESSIONS_PER_ACCOUNT = 16
"""Sessions of one kind that an account keeps. The one used longest ago makes room."""

SESSION_BYTES = 64 * 1024
"""Largest size of one session as JSON text."""


class KeptSessions:
    """Sessions of one kind, by account and by the name the client gave."""

    def __init__(self, initial: Callable[[], dict[str, Any]]) -> None:
        """Start without any session.

        Parameters
        ----------
        initial : Callable[[], dict[str, Any]]
            Makes the settings of a new session.
        """
        self._initial = initial
        self._accounts: dict[str, dict[str | None, dict[str, Any]]] = {}

    def open(self, user_id: str, client_id: str | None) -> dict[str, Any]:
        """Return the session, made on its first use, and mark it as the latest one used."""
        sessions = self._accounts.setdefault(user_id, {})
        session = sessions.pop(client_id, None)
        if session is None:
            session = self._initial()
            if len(sessions) >= SESSIONS_PER_ACCOUNT:
                del sessions[next(iter(sessions))]
        sessions[client_id] = session
        return session

    def change(self, user_id: str, client_id: str | None, changes: dict[str, Any]) -> bool:
        """Merge ``changes`` into the session, or leave it as it is when it would grow too large.

        Parameters
        ----------
        user_id : str
            Account that owns the session.
        client_id : str | None
            Name the client gave to the session.
        changes : dict[str, Any]
            Values that can be written as JSON.

        Returns
        -------
        bool
            Whether the session holds the changes.
        """
        session = self.open(user_id, client_id)
        merged = json.dumps({**session, **changes}, ensure_ascii=False)
        if len(merged.encode()) > SESSION_BYTES:
            return False
        session.update(changes)
        return True

    def of_account(self, user_id: str) -> list[dict[str, Any]]:
        """Return the sessions that the account keeps."""
        return list(self._accounts.get(user_id, {}).values())

    def forget(self, user_id: str) -> int:
        """Drop every session of the account and return how many there were."""
        return len(self._accounts.pop(user_id, {}))
