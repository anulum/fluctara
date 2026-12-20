# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Breath resonance-frequency persistence
"""Durable per-user persistence for the learned HRV resonance frequency.

A resonance-frequency test sweeps breathing rates and records the one that
maximises HRV coherence — a genuine, slowly-learned personalisation that then
retunes every future breathing session. The breath-pacer services held it only
in a process-global ``_user_resonance_frequencies`` dict, so that hard-won value
was thrown away on every restart (the next session fell back to the 0.1 Hz
default until the user re-ran the whole test).

Only the resonance frequency is persisted here. A live breathing session or an
in-flight resonance test is deliberately NOT stored: its timing is a
``time.monotonic`` clock with no meaning across a process boundary, and a
session interrupted by a redeploy is simply restarted. The frequency is one
owner-keyed ``resonance`` row in the shared ``GenericStore`` (engine
``"breath_resonance"``), refreshed on each durable lookup so a withdrawal
on another worker takes effect. An authorized sweep or an explicit user
setting writes the row.

Each row says where its value came from. A value a sweep derived from heart-beat
intervals (``measured_hrv_sweep``) is biometric-derived: it is written only with
the account's biometric and personalisation choices and is deleted when the
biometric choice is withdrawn (``RET-BIOMETRIC``). A value the user typed
(``user_entered``) is a preference and stays. Rows written before the source was
recorded carry none and are treated as measured, the conservative reading.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from fluctara.db.persistent import PersistentEngineMixin

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


ResonanceSource = Literal["measured_hrv_sweep", "user_entered"]
"""Where a stored resonance frequency came from."""


class BreathResonanceStore(PersistentEngineMixin):
    """ORM persistence of the per-user resonance frequency (engine ``"breath_resonance"``)."""

    _engine_name = "breath_resonance"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Bind the store to ``db``, or keep the rates in memory without one."""
        self._init_persistent(db)

    def get(self, user_id: str) -> float | None:
        """Return the user's stored resonance frequency in Hz, or ``None`` if unset."""
        data = self._load_owned("resonance", user_id, user_id)
        if data is None:
            return None
        return float(data["frequency_hz"])

    def set(self, user_id: str, frequency_hz: float, source: ResonanceSource) -> None:
        """Persist the user's resonance frequency (Hz) with where it came from."""
        self._store(
            "resonance",
            user_id,
            {"frequency_hz": float(frequency_hz), "source": source},
            user_id=user_id,
        )

    def forget_measured(self, user_id: str) -> bool:
        """Delete the stored frequency unless the user entered it; ``True`` when one was deleted."""
        data = self._load_owned("resonance", user_id, user_id)
        if data is None or data.get("source") == "user_entered":
            return False
        return self._delete_owned("resonance", user_id, user_id)
