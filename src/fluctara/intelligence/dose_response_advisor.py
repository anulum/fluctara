# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Dose-Response Advisor
"""Turn the personal dose-response model into grounded, evidence-cited guidance.

A generic language-model coach cannot say *"your per-session response fell 30% over
three sessions — schedule a washout"* because it has no personal pharmacokinetic
model to read. This advisor does: it consumes
:class:`~fluctara.intelligence.dose_response.DoseResponseModel` (and nothing it did
not measure) and emits deterministic advisories, each carrying the numbers it was
derived from.

The cumulative-dose model tracks the effect *building* toward a ceiling; it does not
by itself reveal a *declining* per-session response. So the advisor adds one thing
the model lacks — a tolerance read over the response series — and grounds a washout
recommendation in the model's own effect half-life. Every message cites its
evidence; nothing is generated free-hand.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from fluctara.intelligence.dose_response import DoseResponseModel, DoseResponseState


class AdvisoryKind(StrEnum):
    """The distinct guidance categories the advisor can emit."""

    INSUFFICIENT_DATA = "insufficient_data"
    TOLERANCE = "tolerance"
    WASHOUT = "washout"
    CEILING = "ceiling"
    DOSING = "dosing"


class AdvisorySeverity(StrEnum):
    """How strongly the advisory should be surfaced."""

    INFO = "info"
    NOTICE = "notice"
    WARNING = "warning"


@dataclass(frozen=True)
class Advisory:
    """One grounded piece of guidance and the model numbers it was derived from."""

    kind: AdvisoryKind
    severity: AdvisorySeverity
    message: str
    evidence: tuple[tuple[str, float], ...]


class DoseResponseAdvisor:
    """Read a personal dose-response model and emit grounded dosing guidance.

    Parameters
    ----------
    mild_retention:
        Below this ratio of recent-to-baseline response, a mild tolerance is flagged.
    strong_retention:
        Below this ratio, the tolerance advisory is raised to a warning.
    ceiling_fraction:
        At or above this fraction of the effect ceiling, further dosing adds little.
    """

    def __init__(
        self,
        *,
        mild_retention: float = 0.85,
        strong_retention: float = 0.70,
        ceiling_fraction: float = 0.9,
    ) -> None:
        self.mild_retention = mild_retention
        self.strong_retention = strong_retention
        self.ceiling_fraction = ceiling_fraction

    def advise(self, model: DoseResponseModel) -> list[Advisory]:
        """Emit the grounded advisories for ``model``'s current state."""
        state = model.current_state()
        if state.session_count < 1:
            return [
                Advisory(
                    kind=AdvisoryKind.INSUFFICIENT_DATA,
                    severity=AdvisorySeverity.INFO,
                    message=(
                        "No sessions logged yet — I need at least one to model your dose-response."
                    ),
                    evidence=(("sessions", float(state.session_count)),),
                )
            ]

        advisories: list[Advisory] = []
        tolerance = self._tolerance(model.session_responses)
        if tolerance is not None:
            baseline, recent, retention = tolerance
            if retention < self.mild_retention:
                advisories.extend(self._tolerance_advisories(baseline, recent, retention, state))

        advisories.append(self._exposure_advisory(state, model.optimal_next_session_hours()))
        return advisories

    @staticmethod
    def _tolerance(responses: list[float]) -> tuple[float, float, float] | None:
        """Baseline, recent and retention of the response series, or ``None`` if unusable."""
        n = len(responses)
        if n < 3:
            return None
        half = n // 2
        baseline = sum(responses[:half]) / half
        recent = sum(responses[half:]) / (n - half)
        if baseline <= 0.0:
            return None
        return baseline, recent, recent / baseline

    def _tolerance_advisories(
        self, baseline: float, recent: float, retention: float, state: DoseResponseState
    ) -> list[Advisory]:
        drop_pct = (1.0 - retention) * 100.0
        severity = (
            AdvisorySeverity.WARNING
            if retention < self.strong_retention
            else AdvisorySeverity.NOTICE
        )
        half_life = state.estimated_half_life_h
        return [
            Advisory(
                kind=AdvisoryKind.TOLERANCE,
                severity=severity,
                message=(
                    f"Your per-session response eased from {baseline:.0f} to {recent:.0f} "
                    f"({drop_pct:.0f}% lower) — tolerance is building as cumulative dose rises."
                ),
                evidence=(
                    ("baseline_response", round(baseline, 2)),
                    ("recent_response", round(recent, 2)),
                    ("retention", round(retention, 3)),
                ),
            ),
            Advisory(
                kind=AdvisoryKind.WASHOUT,
                severity=AdvisorySeverity.NOTICE,
                message=(
                    f"Schedule a washout of about {half_life:.0f} h (your effect half-life) "
                    "before the next session to let sensitivity recover."
                ),
                evidence=(("effect_half_life_h", round(float(half_life), 1)),),
            ),
        ]

    def _exposure_advisory(self, state: DoseResponseState, next_hours: float) -> Advisory:
        ceiling = float(state.estimated_ceiling)
        current = float(state.current_effect)
        fraction = current / ceiling if ceiling > 0.0 else 0.0
        if fraction >= self.ceiling_fraction:
            return Advisory(
                kind=AdvisoryKind.CEILING,
                severity=AdvisorySeverity.INFO,
                message=(
                    f"You're at {fraction * 100:.0f}% of your effect ceiling "
                    f"({current:.0f}/{ceiling:.0f}); extra sessions add little — space them out."
                ),
                evidence=(("current_effect", round(current, 2)), ("ceiling", round(ceiling, 2))),
            )
        return Advisory(
            kind=AdvisoryKind.DOSING,
            severity=AdvisorySeverity.INFO,
            message=(
                f"Effect at {current:.0f} of a {ceiling:.0f} ceiling; a good next session is "
                f"in about {next_hours:.0f} h."
            ),
            evidence=(
                ("current_effect", round(current, 2)),
                ("next_session_h", round(next_hours, 1)),
            ),
        )
