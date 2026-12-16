# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Playback routes of a double-blind personal study
"""Today's ticket, the concealed sound and the playback confirmation of a blinded period.

Mounted under ``/api/v1/self-tracking-studies``. Only an active double-blind study's current
intervention period, on its current study day, opens: anything else answers 409 with a fixed
sentence. The sound is a seamless 20 s WAV loop of the period's arm that does not name the
arm; the player repeats it for the preset's session minutes. Its observation is accepted only
after the playback is confirmed.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from fluctara.api.v1.deps import get_current_user_id
from fluctara.contracts.blinded_study import (
    PlaybackReceipt,
    PlaybackReceiptCreate,
    PlaybackTicket,
    TicketId,
)
from fluctara.db.deps import Session, get_db
from fluctara.experiments.blinded_store import BlindedStudyStore
from fluctara.experiments.persistence import StudyConflictError, StudyNotFoundError

router = APIRouter()

UserId = Annotated[str, Depends(get_current_user_id)]
Db = Annotated[Session, Depends(get_db)]


def _refuse(exc: StudyConflictError | StudyNotFoundError) -> HTTPException:
    """Return the fixed answer for a refused playback step."""
    status = 404 if isinstance(exc, StudyNotFoundError) else 409
    return HTTPException(status_code=status, detail=str(exc))


@router.post("/{study_id}/periods/{period_index}/playback-ticket", response_model=PlaybackTicket)
def issue_playback_ticket(
    study_id: str, period_index: int, user_id: UserId, db: Db
) -> PlaybackTicket:
    """Issue today's opaque ticket for the current intervention period."""
    try:
        return BlindedStudyStore(db).issue_ticket(user_id, study_id, period_index)
    except (StudyConflictError, StudyNotFoundError) as exc:
        raise _refuse(exc) from None


@router.get(
    "/{study_id}/periods/{period_index}/blinded-audio",
    response_class=Response,
    responses={200: {"content": {"audio/wav": {}}}},
)
def blinded_audio(
    study_id: str,
    period_index: int,
    ticket: Annotated[TicketId, Query()],
    user_id: UserId,
    db: Db,
) -> Response:
    """Return the period's concealed arm as a seamless WAV loop for today's ticket."""
    try:
        wav = BlindedStudyStore(db).arm_audio(user_id, study_id, period_index, ticket)
    except (StudyConflictError, StudyNotFoundError) as exc:
        raise _refuse(exc) from None
    return Response(
        content=wav,
        media_type="audio/wav",
        headers={"Cache-Control": "no-store", "Content-Disposition": "inline"},
    )


@router.post("/{study_id}/periods/{period_index}/playback", response_model=PlaybackReceipt)
def confirm_playback(
    study_id: str,
    period_index: int,
    request: PlaybackReceiptCreate,
    user_id: UserId,
    db: Db,
) -> PlaybackReceipt:
    """Confirm today's playback of the period, which its observation then needs."""
    try:
        return BlindedStudyStore(db).confirm_playback(user_id, study_id, period_index, request)
    except (StudyConflictError, StudyNotFoundError) as exc:
        raise _refuse(exc) from None
