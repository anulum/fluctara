# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Account calibration access for SCPN compilation
"""Bind stored calibration and programme publication to the same account decisions."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fluctara.scpn.consent import ProgrammeWithdrawn

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from fluctara.contracts.calibration_passport import CalibrationPassport
    from fluctara.privacy.rights import RightsJobStore


@dataclass(frozen=True)
class AccountCalibrationSnapshot:
    """Server-owned per-account calibration snapshot resolved at compile time."""

    passport_sha256: str | None
    iaf_hz: float | None = None
    iaf_provenance: str | None = None
    iaf_source_record_id: str | None = None
    breath_resonance_hz: float | None = None
    breath_resonance_provenance: str | None = None
    breath_resonance_source_record_id: str | None = None
    left_ear_sl_gain: float | None = None
    right_ear_sl_gain: float | None = None
    cluster_focus_hz: float | None = None


_PassportLoader = Callable[[str], AccountCalibrationSnapshot | None]
_passport_loader: _PassportLoader | None = None


def register_calibration_passport_loader(loader: _PassportLoader | None) -> None:
    """Register or clear an isolated test override for passport snapshot lookup."""
    global _passport_loader
    _passport_loader = loader


def snapshot_from_calibration_passport(
    passport: CalibrationPassport,
) -> AccountCalibrationSnapshot:
    """Project a stored :class:`CalibrationPassport` into compiler anchor fields.

    Parameters
    ----------
    passport : CalibrationPassport
        Server-stored owner-scoped calibration passport revision.

    Returns
    -------
    AccountCalibrationSnapshot
        Compiler-ready snapshot preserving exact measurement provenance and
        symmetric relative per-ear linear gains when bilateral hearing thresholds
        are present.
    """
    comp = passport.components
    left_gain: float | None = None
    right_gain: float | None = None
    if comp.hearing is not None:
        left_vals = [t.threshold_dbfs for t in comp.hearing.thresholds if t.ear == "left"]
        right_vals = [t.threshold_dbfs for t in comp.hearing.thresholds if t.ear == "right"]
        if left_vals and right_vals:
            mean_left = sum(left_vals) / len(left_vals)
            mean_right = sum(right_vals) / len(right_vals)
            half_diff_db = 0.5 * (mean_left - mean_right)
            left_gain = min(2.0, max(0.1, 10.0 ** (half_diff_db / 20.0)))
            right_gain = min(2.0, max(0.1, 10.0 ** (-half_diff_db / 20.0)))

    return AccountCalibrationSnapshot(
        passport_sha256=passport.passport_sha256,
        iaf_hz=comp.iaf.iaf_hz if comp.iaf is not None else None,
        iaf_provenance=comp.iaf.provenance.value if comp.iaf is not None else None,
        iaf_source_record_id=comp.iaf.source_record_id if comp.iaf is not None else None,
        breath_resonance_hz=(
            comp.breath_resonance.frequency_hz if comp.breath_resonance is not None else None
        ),
        breath_resonance_provenance=(
            comp.breath_resonance.provenance.value if comp.breath_resonance is not None else None
        ),
        breath_resonance_source_record_id=(
            comp.breath_resonance.source_record_id if comp.breath_resonance is not None else None
        ),
        left_ear_sl_gain=left_gain,
        right_ear_sl_gain=right_gain,
    )


class CompileChoices:
    """Track permissions through compilation and use without locking during solver work."""

    def __init__(self, user_id: str, store: RightsJobStore | None = None) -> None:
        """Bind the programme to the authenticated account and its decision journal."""
        from fluctara.api.v1.privacy import get_rights_store

        self.user_id = user_id
        self.store = get_rights_store() if store is None else store
        self._used: dict[str, int | None] = {}

    def _allowed(self, purpose: str) -> bool:
        """Bind each permitted use to its original decision, including repeated checks."""
        from fluctara.privacy.registry import ProcessingAction, notice_version_for
        from fluctara.privacy.rights import ProcessingGate

        sequence = (
            self._used[purpose]
            if purpose in self._used
            else self.store.latest_grant_sequence(self.user_id, purpose)
        )
        decision = ProcessingGate(self.store).check(
            self.user_id,
            purpose,
            notice_version_for(purpose),
            ProcessingAction.USE,
            requested_subject_id=self.user_id,
        )
        if purpose in self._used and (
            not decision.allowed
            or self.store.latest_grant_sequence(self.user_id, purpose) != sequence
        ):
            raise ProgrammeWithdrawn(
                purpose, "choice_changed" if decision.allowed else decision.reason
            )
        if decision.allowed:
            self._used[purpose] = sequence
        return decision.allowed

    def bind_collection(self) -> None:
        """Remember the original decision before checking explicit sensor collection."""
        self._used["PUR-BIOMETRIC"] = self.store.latest_grant_sequence(
            self.user_id, "PUR-BIOMETRIC"
        )

    def observation_refusal(self) -> str | None:
        """Bind a late sensor to its collection decision without replacing an earlier grant."""
        from fluctara.api.v1.privacy import biometric_choice_refusal_reason

        purpose = "PUR-BIOMETRIC"
        sequence = self.store.latest_grant_sequence(self.user_id, purpose)
        reason = biometric_choice_refusal_reason(self.user_id)
        if reason is None:
            self._used.setdefault(purpose, sequence)
        return reason

    def require_biometrics(self) -> None:
        """Refuse explicit readings if their permission lapsed after the transport check."""
        if not self._allowed("PUR-BIOMETRIC"):
            raise ProgrammeWithdrawn("PUR-BIOMETRIC")

    def load(self, db: Session | None) -> AccountCalibrationSnapshot | None:
        """Keep separable hearing gains and manual breathing settings when biometrics are off."""
        from fluctara.personalization.calibration_passport import CalibrationPassportService

        if not self._allowed("PUR-PERSONALISE"):
            return None
        biometrics = self._allowed("PUR-BIOMETRIC")
        if _passport_loader is not None:
            snap = _passport_loader(self.user_id)
        else:
            passport = CalibrationPassportService(db).current(self.user_id)
            snap = snapshot_from_calibration_passport(passport) if passport else None
        self.verify()
        if snap is None or biometrics:
            return snap
        manual = snap.breath_resonance_provenance == "user_entered"
        return AccountCalibrationSnapshot(
            passport_sha256=None,
            breath_resonance_hz=snap.breath_resonance_hz if manual else None,
            breath_resonance_provenance="user_entered" if manual else None,
            left_ear_sl_gain=snap.left_ear_sl_gain,
            right_ear_sl_gain=snap.right_ear_sl_gain,
        )

    def verify(self) -> None:
        """Recheck permission, expiry, objections and grant identity for each purpose."""
        for purpose in self._used:
            self._allowed(purpose)

    @contextmanager
    def publishing(self) -> Iterator[None]:
        """Order installation against writers in every process sharing the journal."""
        if not self._used:
            yield
            return
        with self.store.hold_choices_for_write():
            self.verify()
            yield


def load_authorized_calibration_snapshot(
    user_id: str, *, db: Session | None = None, rights_store: RightsJobStore | None = None
) -> AccountCalibrationSnapshot | None:
    """Load a personalised snapshot with only the fields allowed for this account."""
    return CompileChoices(user_id, rights_store).load(db)
