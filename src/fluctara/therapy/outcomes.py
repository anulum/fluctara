# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Questionnaire scores and progress by account
"""Questionnaire scores and progress by account."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.wellness.crisis_support import crisis_support
from fluctara.wellness.questionnaires.catalogue import ScoreDirection, questionnaire
from fluctara.wellness.questionnaires.scoring import (
    ResponseError,
    require_available,
    score_responses,
)


class OutcomeScorer(PersistentEngineMixin):
    """Scores standardised outcome measures and reports progress trends.

    Scored assessments persist as one ``outcome`` row per user (engine
    ``"therapy"``); the measure catalogue itself is static.
    """

    _engine_name = "therapy"

    _seal_at_rest = True

    """These rows describe a person's body or mind; they are sealed at rest."""

    def __init__(self, db: Session | None = None) -> None:
        """Bind to ``db``, or keep state in memory when no session is given."""
        self._init_persistent(db)

    def get_assessment(self, measure_id: str) -> dict[str, Any]:
        """Return the definition of questionnaire ``measure_id``.

        Parameters
        ----------
        measure_id : str
            Measurement represented by the replay channel.

        Returns
        -------
        dict[str, Any]
            Assessment details for the selected identifier.

        Notes
        -----
        ``KeyError`` — If no questionnaire has that identifier.
        """
        return questionnaire(measure_id).definition()

    def score_assessment(
        self,
        measure_id: str,
        responses: list[int],
        user_id: str,
        *,
        before_write: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        """Score one response set for ``user_id`` and store it.

        A result with a safety flag carries ``crisis_support``. The HTTP
        caller rechecks consent in ``before_write`` on each persistence attempt.

        Parameters
        ----------
        measure_id : str
            Measurement represented by the replay channel.
        responses : list[int]
            Answers to score with the selected assessment instrument.
        user_id : str
            Account identifier used to scope the operation.
        before_write : Callable[[], None] | None
            Hook called before persisting the assessment.

        Returns
        -------
        dict[str, Any]
            Assessment results calculated from the submitted answers.

        Notes
        -----
        ``KeyError`` — If no questionnaire has that identifier.

        ``QuestionnaireUnavailableError`` — If Fluctara may not use the questionnaire.

        ``ResponseError`` — If the responses do not fit it; nothing is stored.
        """
        measure = questionnaire(measure_id)
        require_available(measure)
        result = score_responses(measure, responses)
        record = {
            "measure_id": measure_id,
            "score": result["score"],
            "band": result["band"],
            "severity": result["severity"],
            "responses": result["responses"],
            "safety_flags": result["safety_flags"],
            "date": datetime.now(UTC).isoformat(),
        }

        def _append(data: dict[str, Any]) -> dict[str, Any]:
            """Check permission again after any optimistic write conflict."""
            if before_write is not None:
                before_write()
            data["records"].append(record)
            return data

        self._mutate(
            "outcome",
            user_id,
            _append,
            user_id=user_id,
            create_default=lambda: {"records": []},
        )
        answer = {
            **record,
            "item_scores": result["item_scores"],
            "bands_basis": result["bands_basis"],
        }
        if result["safety_flags"]:
            answer["crisis_support"] = crisis_support()
        return answer

    def get_progress(self, user_id: str, measure_id: str) -> dict[str, Any]:
        """Return the user's results for ``measure_id``, rescored by the current rules.

        Stored responses are scored again, so results recorded before a scoring correction
        read correctly; records whose responses no longer fit the questionnaire are left out
        and counted in ``excluded_records``.

        Parameters
        ----------
        user_id : str
            Account identifier used to scope the operation.
        measure_id : str
            Measurement represented by the replay channel.

        Returns
        -------
        dict[str, Any]
            Progress recorded for the current account.

        Notes
        -----
        ``KeyError`` — If no questionnaire has that identifier.
        """
        measure = questionnaire(measure_id)
        row = self._load("outcome", user_id)
        records = row["records"] if row is not None else []
        entries: list[dict[str, Any]] = []
        excluded = 0
        for stored in (r for r in records if r["measure_id"] == measure_id):
            try:
                scored = score_responses(measure, stored.get("responses", []))
            except ResponseError:
                excluded += 1
                continue
            entries.append(
                {
                    "score": scored["score"],
                    "band": scored["band"],
                    "severity": scored["severity"],
                    "date": stored["date"],
                }
            )
        if len(entries) < 2:
            return {"entries": entries, "trend": "insufficient_data", "excluded_records": excluded}
        delta = entries[-1]["score"] - entries[0]["score"]
        if measure.direction is ScoreDirection.BETTER:
            trend = "improving" if delta > 0 else "declining" if delta < 0 else "stable"
        else:
            trend = "improving" if delta < 0 else "declining" if delta > 0 else "stable"
        return {"entries": entries, "trend": trend, "delta": delta, "excluded_records": excluded}
