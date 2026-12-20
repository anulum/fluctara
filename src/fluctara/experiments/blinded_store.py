# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Playback of the periods of a double-blind personal study
"""Issue today's ticket, play the concealed arm, and confirm the playback of a period.

Only an active double-blind study's current intervention period, on its current study day,
gets a ticket. The sound fetched with the ticket is the period's arm from the sealed
allocation, rendered by :func:`fluctara.experiments.active_sham.render_arm`, and nothing in
the answer names the arm. A confirmed playback is stored sealed with the period; the period's
observation is accepted only after it (:meth:`SelfTrackingStudyStore.record_observation`).
"""

from __future__ import annotations

from sqlalchemy import update

from fluctara.contracts.blinded_study import (
    AllocationReveal,
    PlaybackReceipt,
    PlaybackReceiptCreate,
    PlaybackTicket,
)
from fluctara.contracts.self_tracking_study import (
    ConditionCode,
    PeriodPhase,
    StudyProtocol,
    StudyStatus,
)
from fluctara.db import field_seal
from fluctara.db.models import SelfTrackingPeriodRecord, SelfTrackingStudyRecord
from fluctara.experiments.active_sham import render_arm
from fluctara.experiments.blinded_tickets import (
    current_intervention,
    study_day,
    ticket_expiry,
    ticket_id,
    ticket_matches,
)
from fluctara.experiments.persistence import StudyConflictError, canonical_json, seal_phi_json
from fluctara.experiments.store import SelfTrackingStudyStore


class BlindedStudyStore(SelfTrackingStudyStore):
    """The study store with the playback steps of a double-blind study."""

    def issue_ticket(self, owner_id: str, study_id: str, period_index: int) -> PlaybackTicket:
        """Return today's opaque ticket for the study's current intervention period.

        Parameters
        ----------
        owner_id : str
            Identifier of the account requesting the export.
        study_id : str
            Study to which the adverse event belongs.
        period_index : int
            Accounting period to which the ticket belongs.

        Returns
        -------
        PlaybackTicket
            Ticket bound to the selected playback period.

        Notes
        -----
        ``StudyConflictError`` — If the study is not an active double-blind study or the
        period is not today's.
        """
        study, protocol = self._blinded(owner_id, study_id)
        day = self._today(protocol, period_index)
        assert protocol.audio is not None
        return PlaybackTicket(
            ticket_id=ticket_id(study_id, period_index, day),
            period_index=period_index,
            study_day=day,
            session_minutes=protocol.audio.session_minutes,
            expires_at=ticket_expiry(protocol, day),
        )

    def arm_audio(self, owner_id: str, study_id: str, period_index: int, ticket: str) -> bytes:
        """Return the period's concealed arm as a seamless WAV loop for today's ticket.

        Parameters
        ----------
        owner_id : str
            Identifier of the account requesting the export.
        study_id : str
            Study to which the adverse event belongs.
        period_index : int
            Accounting period to which the ticket belongs.
        ticket : str
            Admission ticket authorising playback.

        Returns
        -------
        bytes
            Seamless WAV loop for the ticket's concealed arm.

        Raises
        ------
        StudyConflictError
            If the ticket is not today's ticket for this period of an active blinded study.
        """
        study, protocol = self._blinded(owner_id, study_id)
        day = self._today(protocol, period_index)
        if not ticket_matches(study_id, period_index, day, ticket):
            raise StudyConflictError("the ticket does not open this period today")
        assert protocol.audio is not None and study.allocation_json is not None
        allocation = AllocationReveal.model_validate_json(field_seal.unseal(study.allocation_json))
        return render_arm(protocol.audio, _arm(protocol, allocation, period_index)).wav()

    def confirm_playback(
        self,
        owner_id: str,
        study_id: str,
        period_index: int,
        request: PlaybackReceiptCreate,
    ) -> PlaybackReceipt:
        """Store today's playback confirmation for the period, once, and return it.

        Parameters
        ----------
        owner_id : str
            Identifier of the account requesting the export.
        study_id : str
            Study to which the adverse event belongs.
        period_index : int
            Accounting period to which the ticket belongs.
        request : PlaybackReceiptCreate
            Request carrying the caller's operation details.

        Returns
        -------
        PlaybackReceipt
            Receipt for the confirmed playback.

        Raises
        ------
        StudyConflictError
            If the ticket is not today's or the period already holds another confirmation.
        """
        study, protocol = self._blinded(owner_id, study_id)
        day = self._today(protocol, period_index)
        if not ticket_matches(study_id, period_index, day, request.ticket_id):
            raise StudyConflictError("the ticket does not open this period today")
        period = self._period_row(owner_id, study_id, period_index)
        receipt = PlaybackReceipt(
            **request.model_dump(mode="python"),
            period_index=period_index,
            confirmed_at=self._now(),
        )
        result = self._db.execute(
            update(SelfTrackingPeriodRecord)
            .where(
                SelfTrackingPeriodRecord.row_id == period.row_id,
                SelfTrackingPeriodRecord.playback_json.is_(None),
            )
            .values(playback_json=seal_phi_json(canonical_json(receipt)))
        )
        if int(getattr(result, "rowcount", 0)) != 1:
            self._db.rollback()
            stored = self._period_row(owner_id, study_id, period_index).playback_json
            assert stored is not None
            prior = PlaybackReceipt.model_validate_json(field_seal.unseal(stored))
            if prior.ticket_id != request.ticket_id:
                raise StudyConflictError("this period's playback is already confirmed")
            return prior
        study.updated_at = receipt.confirmed_at
        self._commit("concurrent playback confirmation")
        return receipt

    def _blinded(
        self, owner_id: str, study_id: str
    ) -> tuple[SelfTrackingStudyRecord, StudyProtocol]:
        """Return an active double-blind study's row and protocol, or refuse."""
        study = self._study_row(owner_id, study_id)
        if study.allocation_json is None:
            raise StudyConflictError("only a double-blind study plays concealed periods")
        if study.status != StudyStatus.ACTIVE.value:
            raise StudyConflictError("study is not active")
        return study, StudyProtocol.model_validate_json(study.protocol_json)

    def _today(self, protocol: StudyProtocol, period_index: int) -> int:
        """Return today's study day if ``period_index`` is today's intervention period."""
        now = self._now()
        current = current_intervention(protocol, now)
        if current is None or current.period_index != period_index:
            raise StudyConflictError("this period is not today's intervention period")
        return study_day(protocol, now)


def _arm(protocol: StudyProtocol, allocation: AllocationReveal, period_index: int) -> ConditionCode:
    """Return the arm the allocation gives an intervention period, in schedule order."""
    interventions = [
        p.period_index for p in protocol.schedule if p.phase is PeriodPhase.INTERVENTION
    ]
    return allocation.conditions[interventions.index(period_index)]
