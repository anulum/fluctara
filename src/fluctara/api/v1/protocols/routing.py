# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocols router and its shared request pieces
"""The one router every protocol family registers on, with the pieces several families share.

The families register their routes on :data:`router` when :mod:`fluctara.api.v1.protocols`
imports them, in a fixed order, so the route objects and their order are those of the former
single module. The shared pieces are the strict numeric input type and the EEG sample-rate
bound of the biometric requests, and the request-scoped ORM session store of the info and
session routes, imported only when a request needs it.
"""

from __future__ import annotations

from typing import Any, Protocol

from fastapi import APIRouter, Depends
from pydantic import StrictFloat, StrictInt

from fluctara.db.deps import Session, get_db

#: URL prefix of every protocol route.
PROTOCOLS_PREFIX = "/api/v1/protocols"


def family_router() -> APIRouter:
    """Return a router for one protocol family, under the shared prefix and tag.

    Each family registers on its own router; :mod:`fluctara.api.v1.protocols` includes them
    in a fixed order. The prefix is set here, not on the including router, so an audio
    generator route is accounted and queued under its full path when it is created.

    Returns
    -------
    APIRouter
        An empty router with prefix ``/api/v1/protocols`` and tag ``protocols``.
    """
    return APIRouter(prefix=PROTOCOLS_PREFIX, tags=["protocols"])


class ProtocolSessionStore(Protocol):
    """ORM session-store operations used without importing the storage layer eagerly."""

    def get_protocol_info(self, protocol_type: str) -> dict[str, Any]:
        """Return metadata for a built-in protocol type."""
        ...

    def start_session(
        self,
        protocol_type: str,
        config: dict[str, Any] | None = None,
        owner: str | None = None,
    ) -> dict[str, Any]:
        """Create and persist a protocol session owned by ``owner``."""
        ...

    def stop_session(self, session_id: str, owner: str | None = None) -> dict[str, Any] | None:
        """Stop ``owner``'s protocol session, or return ``None`` if absent."""

    def list_sessions(self, limit: int = 20, owner: str | None = None) -> list[dict[str, Any]]:
        """List up to ``limit`` protocol sessions owned by ``owner``."""
        ...


def protocol_engine(db: Session = Depends(get_db)) -> ProtocolSessionStore:
    """Request-scoped ORM-backed clinical protocol session store."""
    from fluctara.protocols.orm_sessions import ORMProtocolSessionStore

    return ORMProtocolSessionStore(db=db)


#: Highest EEG sample rate accepted by ``/iaf/from-eeg`` and ``/theta-gamma/pac`` (Hz).
MAX_EEG_SAMPLE_RATE_HZ = 100_000.0


#: Non-boolean finite numeric input for EEG signal samples and parameters.
StrictNumber = StrictFloat | StrictInt
