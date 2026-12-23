# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Fail-closed processing decisions for personal data
"""Fail-closed processing decisions for personal data."""

from __future__ import annotations

from fluctara.privacy._rights_jobs import RightsJobStore
from fluctara.privacy._rights_types import (
    GrantStatus,
    ProcessingDecision,
)
from fluctara.privacy.registry import (
    PURPOSES,
    RETENTION_PROFILES,
    ProcessingAction,
)


class ProcessingGate:
    """One fail-closed decision point for personal-data actions."""

    def __init__(self, store: RightsJobStore) -> None:
        """Decide against the grants and restrictions held by ``store``."""
        self._store = store

    def check(
        self,
        subject_id: str,
        purpose_id: str,
        notice_version: str,
        action: ProcessingAction,
        *,
        requested_subject_id: str | None = None,
    ) -> ProcessingDecision:
        """Evaluate grants and restrictions for one processing request."""
        if requested_subject_id is not None and requested_subject_id != subject_id:
            return self._deny(purpose_id, action, "subject_mismatch")
        refusal = self._policy_refusal(purpose_id, notice_version, action)
        if refusal is not None:
            return refusal
        restriction = self._store.active_restriction(subject_id, purpose_id)
        status = None
        if restriction is None and PURPOSES[purpose_id].optional:
            status = self._store.grant_status(subject_id, purpose_id, notice_version)
        return self._decision(purpose_id, action, restriction, status)

    def biometric_write(
        self, subject_id: str, notice_version: str
    ) -> tuple[ProcessingDecision, int | None]:
        """Evaluate a biometric upload and identify the last withdrawal or denial.

        Parameters
        ----------
        subject_id : str
            Authenticated account submitting the readings.
        notice_version : str
            Notice version for the submitted operation.

        Returns
        -------
        tuple[ProcessingDecision, int | None]
            Processing decision and the last denial sequence for this account.
        """
        purpose_id = "PUR-BIOMETRIC"
        action = ProcessingAction.COLLECT
        refusal = self._policy_refusal(purpose_id, notice_version, action)
        if refusal is not None:
            return refusal, None
        status, restriction, denial = self._store.write_choice(
            subject_id, purpose_id, notice_version
        )
        return self._decision(purpose_id, action, restriction, status), denial

    def _policy_refusal(
        self, purpose_id: str, notice_version: str, action: ProcessingAction
    ) -> ProcessingDecision | None:
        """Check the registry before consulting an account's journal."""
        purpose = PURPOSES.get(purpose_id)
        if purpose is None:
            return self._deny(purpose_id, action, "unknown_purpose")
        if action not in purpose.allowed_actions:
            return self._deny(purpose_id, action, "unsupported_action")
        if notice_version != purpose.notice_version:
            return self._deny(purpose_id, action, "missing_or_stale_notice")
        retention = RETENTION_PROFILES[purpose.retention_profile]
        if purpose.optional and not retention.approved:
            return self._deny(purpose_id, action, "unapproved_retention")
        return None

    @staticmethod
    def _decision(
        purpose_id: str,
        action: ProcessingAction,
        restriction: str | None,
        grant_status: GrantStatus | None,
    ) -> ProcessingDecision:
        """Apply restrictions before evaluating the current grant."""
        if restriction is not None:
            return ProcessingGate._deny(purpose_id, action, restriction)
        if grant_status is not None:
            if grant_status == GrantStatus.WITHDRAWN:
                return ProcessingGate._deny(purpose_id, action, "withdrawn")
            if grant_status == GrantStatus.EXPIRED:
                return ProcessingGate._deny(purpose_id, action, "expired")
            if grant_status == GrantStatus.MISSING:
                return ProcessingGate._deny(purpose_id, action, "missing_grant")
        return ProcessingDecision(True, "allow", purpose_id, action.value)

    @staticmethod
    def _deny(
        purpose_id: str,
        action: ProcessingAction,
        reason: str,
    ) -> ProcessingDecision:
        """Return a denial carrying only the coded reason."""
        return ProcessingDecision(False, reason, purpose_id, action.value)
