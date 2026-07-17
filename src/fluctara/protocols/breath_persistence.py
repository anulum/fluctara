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
``"breath_resonance"``), read on first use and written whenever a test settles
on a new value or a caller sets one explicitly.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fluctara.db.persistent import PersistentEngineMixin

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


class BreathResonanceStore(PersistentEngineMixin):
    """ORM persistence of the per-user resonance frequency (engine ``"breath_resonance"``)."""

    _engine_name = "breath_resonance"

    def __init__(self, db: Session | None = None) -> None:
        self._init_persistent(db)

    def get(self, user_id: str) -> float | None:
        """The user's stored resonance frequency in Hz, or ``None`` if unset."""
        data = self._load_owned("resonance", user_id, user_id)
        if data is None:
            return None
        return float(data["frequency_hz"])

    def set(self, user_id: str, frequency_hz: float) -> None:
        """Persist the user's resonance frequency (Hz)."""
        self._store("resonance", user_id, {"frequency_hz": float(frequency_hz)}, user_id=user_id)
