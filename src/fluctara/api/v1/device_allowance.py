# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device allowance of a plan
"""Compare the devices an account has connected with the number its plan includes.

A device integration is a connection that brings measurements in: an account at a health
service, a device this server opened, or a sensor whose frames a browser sends over a
socket. Simulated sources, disconnecting and reading stored measurements are open on every
plan. A connection that exists stays when a plan ends; the next one asks again.
"""

from __future__ import annotations

import time
from typing import Annotated

from fastapi import Depends, HTTPException

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.plan_access import account_tier, plan_refusal, refusal_frame
from fluctara.contracts.frames import SourceIdentity
from fluctara.db.deps import Session, get_db
from fluctara.db.engine import get_session
from fluctara.platform.membership import Tier, get_limits

_FEATURE = "device_integration"
_ASK_AGAIN_S = 10.0


def connected_devices(user_id: str, db: Session) -> int:
    """Count the health services and the opened devices of an account.

    Parameters
    ----------
    user_id : str
        Account that owns the connections.
    db : Session
        Session on the application database.

    Returns
    -------
    int
        Connections that count against the plan, without the sensors of a browser.
    """
    from fluctara.api.v1 import devices as rest_devices
    from fluctara.health_data.connectors.core import ConnectorAccountStore
    from fluctara.ws import devices as socket_devices

    return (
        ConnectorAccountStore(db).connected_count(user_id)
        + rest_devices.physical_device_count(user_id)
        + socket_devices.physical_device_count(user_id)
    )


def device_refusal(user_id: str, db: Session, *, sensors: int = 0) -> dict[str, str] | None:
    """Describe why an account may not connect one more device, or return None.

    Parameters
    ----------
    user_id : str
        Account that connects.
    db : Session
        Session on the application database.
    sensors : int
        Browser sensors that the calling socket already feeds.

    Returns
    -------
    dict[str, str] | None
        ``membership_required`` without the item, ``device_limit_reached`` when every
        included connection is in use.

    Raises
    ------
    HTTPException
        Status 503 when the plan cannot be confirmed.
    """
    tier = account_tier(user_id)
    refusal = plan_refusal(_FEATURE, tier)
    if refusal is not None:
        return refusal
    allowed = get_limits(tier).device_integrations
    if allowed is None or connected_devices(user_id, db) + sensors < allowed:
        return None
    larger = next(plan for plan in Tier if get_limits(plan).device_integrations is None)
    return {
        "code": "device_limit_reached",
        "feature": _FEATURE,
        "minimum_tier": larger.name,
        "message": (
            f"Your plan connects {allowed} devices at a time. Disconnect one, "
            f"or choose the {larger.name.title()} plan."
        ),
    }


def require_device_slot(
    user_id: Annotated[str, Depends(get_current_user_id)], db: Annotated[Session, Depends(get_db)]
) -> None:
    """Answer 402 when the plan has no room for one more device.

    Parameters
    ----------
    user_id : str
        Authenticated account.
    db : Session
        Session on the application database.

    Raises
    ------
    HTTPException
        Status 402 with the reason and the plan that has room, or 503 when the plan
        cannot be confirmed.
    """
    refusal = device_refusal(user_id, db)
    if refusal is not None:
        raise HTTPException(402, detail=refusal, headers={"Cache-Control": "no-store"})


class SensorSources:
    """The browser sensors that one socket feeds into the service."""

    def __init__(self, user_id: str) -> None:
        """Start without a sensor.

        Parameters
        ----------
        user_id : str
            Account that authenticated the socket.
        """
        self._user_id = user_id
        self._admitted: set[str] = set()
        self._refusal: dict[str, str] | None = None
        self._refused_at = 0.0

    def refusal(self, source: SourceIdentity) -> dict[str, str] | None:
        """Admit the source of a frame, or return the error frame that refuses it.

        Sensors send many frames a second, so an admitted source is not asked again and a
        refusal is repeated for ten seconds before the plan is read again.

        Parameters
        ----------
        source : SourceIdentity
            Source that the frame names.

        Returns
        -------
        dict[str, str] | None
            Error frame with the reason, or None for a simulated or admitted source.
        """
        if source.simulated or source.source_id in self._admitted:
            return None
        now = time.monotonic()
        if self._refusal is None or now - self._refused_at >= _ASK_AGAIN_S:
            self._refusal = self.refused_now()
            self._refused_at = now
        if self._refusal is None:
            self._admitted.add(source.source_id)
        return self._refusal

    def refused_now(self) -> dict[str, str] | None:
        """Read the plan and the connections as they are now.

        Returns
        -------
        dict[str, str] | None
            Error frame when there is no room for one more device, or None.
        """
        return refusal_frame(self._decide)

    def _decide(self) -> dict[str, str] | None:
        """Count the admitted sensors with the stored and the opened connections."""
        with get_session() as db:
            return device_refusal(self._user_id, db, sensors=len(self._admitted))
