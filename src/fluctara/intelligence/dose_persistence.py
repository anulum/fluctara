# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Dose-response model persistence
"""Durable per-user persistence for the population-prior exposure model.

The dose routes accumulated each user's ``DoseResponseModel`` (the
uncalibrated scheduling hypothesis: cumulative exposure, its session log,
population priors and their uncertainty) in a process-global ``_dose_models``
dict, so a user's observed exposure reset on every restart.

Like the washout store, the dose endpoints are low-frequency (a handful of calls
per session, not a per-sample hot path), so this store is the **authority**: each
``add_session`` is an atomic read-modify-write of one owner-keyed ``model`` row
(via ``_mutate``, so two concurrent sessions cannot lose a dose), and each read
rebuilds the model from the row. The model's timestamps are wall-clock, so the
``hours since last session`` the decay depends on stays correct across a restart.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.intelligence.dose_response import DoseResponseModel, DoseResponseState
from fluctara.intelligence.dose_response_advisor import Advisory, DoseResponseAdvisor

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


class DoseStore(PersistentEngineMixin):
    """ORM persistence of per-user dose-response models (engine ``"intelligence_dose"``)."""

    _engine_name = "intelligence_dose"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Bind the store to ``db``, or keep models in memory without one."""
        self._init_persistent(db)

    def _load_model(self, user_id: str) -> DoseResponseModel:
        data = self._load_owned("model", user_id, user_id)
        return DoseResponseModel.from_dict(data or {})

    def add_session(self, user_id: str, evs_score: float, duration_min: float) -> DoseResponseState:
        """Atomically add one session's dose and return the resulting state."""
        captured: dict[str, DoseResponseState] = {}

        def mutate(current: dict[str, Any]) -> dict[str, Any]:
            model = DoseResponseModel.from_dict(current)
            captured["state"] = model.add_session(evs_score, duration_min)
            return model.to_dict()

        self._mutate(
            "model",
            user_id,
            mutate,
            user_id=user_id,
            create_default=lambda: DoseResponseModel().to_dict(),
        )
        return captured["state"]

    def current_state(self, user_id: str) -> DoseResponseState:
        """Return the owner's current dose-response state (an empty model's if none is stored)."""
        return self._load_model(user_id).current_state()

    def population_prior_next_session_interval_hours(self, user_id: str) -> float | None:
        """Return the unfitted prior interval, never a personalised optimum."""
        return self._load_model(user_id).population_prior_next_session_interval_hours()

    def guidance(
        self, user_id: str, *, advisor: DoseResponseAdvisor | None = None
    ) -> list[Advisory]:
        """Grounded dose-response advisories derived from the user's persisted model.

        The read authority for the moat surface: it rebuilds the owner's model from
        its row and hands it to :class:`~fluctara.intelligence.dose_response_advisor
        .DoseResponseAdvisor`, so a route (or the coach) gets evidence-cited dosing /
        prior-labelled guidance without re-deriving the exposure curve.
        """
        advisor = advisor or DoseResponseAdvisor()
        return advisor.advise(self._load_model(user_id))
