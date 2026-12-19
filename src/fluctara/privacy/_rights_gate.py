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
        restriction = self._store.active_restriction(subject_id, purpose_id)
        if restriction is not None:
            return self._deny(purpose_id, action, restriction)
        if purpose.optional:
            grant_status = self._store.grant_status(subject_id, purpose_id, notice_version)
            if grant_status == GrantStatus.WITHDRAWN:
                return self._deny(purpose_id, action, "withdrawn")
            if grant_status == GrantStatus.EXPIRED:
                return self._deny(purpose_id, action, "expired")
            if grant_status == GrantStatus.MISSING:
                return self._deny(purpose_id, action, "missing_grant")
        return ProcessingDecision(True, "allow", purpose_id, action.value)

    @staticmethod
    def _deny(
        purpose_id: str,
        action: ProcessingAction,
        reason: str,
    ) -> ProcessingDecision:
        """Return a denial carrying only the coded reason."""
        return ProcessingDecision(False, reason, purpose_id, action.value)
