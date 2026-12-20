# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Day-gated opaque playback tickets of a double-blind personal study
"""Day-gated, opaque playback tickets for the periods of a double-blind study.

A ticket is HMAC-SHA256 over the study, the period and the study day, so it names no arm and
cannot be computed by the client. Only the current study day's intervention period gets one,
and it stops matching when the day ends. The key is ``FLUCTARA_STUDY_BLINDING_SECRET`` when
set, otherwise a subkey of the auth secret derived for this purpose alone.
"""

from __future__ import annotations

import hashlib
import hmac
import os
from datetime import datetime, timedelta

from fluctara.contracts.self_tracking_study import PeriodPhase, PeriodPlan, StudyProtocol
from fluctara.platform.auth import get_auth_secret

_SUBKEY_LABEL = b"fluctara.study-blinding.v1"
_DAY = timedelta(days=1)


def blinding_key() -> bytes:
    """Return the key that signs playback tickets.

    Returns
    -------
    bytes
        ``FLUCTARA_STUDY_BLINDING_SECRET`` when set, else an HMAC-SHA256 subkey of the auth
        secret under a label used for nothing else.
    """
    explicit = os.environ.get("FLUCTARA_STUDY_BLINDING_SECRET")
    if explicit:
        return explicit.encode()
    return hmac.new(_SUBKEY_LABEL, get_auth_secret().encode(), hashlib.sha256).digest()


def study_day(protocol: StudyProtocol, now: datetime) -> int:
    """Return the study day ``now`` falls on, counted from the protocol's creation.

    Parameters
    ----------
    protocol : StudyProtocol
        The frozen protocol, whose ``created_at`` starts day 0.
    now : datetime
        An aware time.

    Returns
    -------
    int
        Whole days elapsed since creation; negative before it.
    """
    return (now - protocol.created_at) // _DAY


def current_intervention(protocol: StudyProtocol, now: datetime) -> PeriodPlan | None:
    """Return the intervention period whose days contain ``now``, if any.

    Parameters
    ----------
    protocol : StudyProtocol
        The frozen protocol.
    now : datetime
        An aware time.

    Returns
    -------
    PeriodPlan | None
        Today's intervention period, or ``None`` on baseline, washout or outside the schedule.
    """
    day = study_day(protocol, now)
    for plan in protocol.schedule:
        if plan.phase is PeriodPhase.INTERVENTION and plan.start_day <= day < plan.end_day:
            return plan
    return None


def ticket_id(study_id: str, period_index: int, day: int) -> str:
    """Return the opaque ticket for a period on a study day.

    Parameters
    ----------
    study_id : str
        The study the ticket opens.
    period_index : int
        The intervention period.
    day : int
        The study day the ticket is valid on.

    Returns
    -------
    str
        64 hex characters that name no arm.
    """
    message = f"{study_id}:{period_index}:{day}".encode()
    return hmac.new(blinding_key(), message, hashlib.sha256).hexdigest()


def ticket_expiry(protocol: StudyProtocol, day: int) -> datetime:
    """Return when a ticket issued on study day ``day`` stops being accepted."""
    return protocol.created_at + (day + 1) * _DAY


def ticket_matches(study_id: str, period_index: int, day: int, presented: str) -> bool:
    """Say whether ``presented`` is today's ticket for the period, in constant time."""
    return hmac.compare_digest(ticket_id(study_id, period_index, day), presented)
