# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Questionnaire scoring
"""Score questionnaire responses by the rules in :mod:`fluctara.wellness.questionnaires.catalogue`.

A response set is refused unless it answers every item with a value the instrument accepts.
Reverse-scored items are mirrored within the response range before summing. The band is the
published range the total falls in, or ``None`` when the developers publish none. Safety
flags are raised by an item's answer alone, whatever the total.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from fluctara.wellness.questionnaires.catalogue import Questionnaire


class ResponseError(ValueError):
    """A response set that does not fit the questionnaire."""


class QuestionnaireUnavailableError(Exception):
    """The questionnaire may not be presented or scored; the message says why."""


def require_available(questionnaire: Questionnaire) -> None:
    """Refuse a questionnaire Fluctara may not use.

    Parameters
    ----------
    questionnaire : Questionnaire
        Questionnaire whose availability is being checked.

    Raises
    ------
    QuestionnaireUnavailableError
        With the catalogue's ``unavailable_reason`` when ``available`` is ``False``.
    """
    if not questionnaire.available:
        raise QuestionnaireUnavailableError(questionnaire.unavailable_reason)


def validate_responses(questionnaire: Questionnaire, responses: Sequence[object]) -> list[int]:
    """Return ``responses`` as integers after checking the count and every value.

    Parameters
    ----------
    questionnaire : Questionnaire
        Questionnaire whose availability is being checked.
    responses : Sequence[object]
        Answers to score with the selected assessment instrument.

    Returns
    -------
    list[int]
        Validated answers in question order.

    Raises
    ------
    ResponseError
        If the number of answers differs from the item count, or an answer is not one of
        the instrument's response values (booleans are refused).
    """
    if len(responses) != questionnaire.item_count:
        raise ResponseError(
            f"{questionnaire.name} needs {questionnaire.item_count} answers, got {len(responses)}"
        )
    allowed = [option.value for option in questionnaire.options]
    checked: list[int] = []
    for number, answer in enumerate(responses, start=1):
        if isinstance(answer, bool) or not isinstance(answer, int) or answer not in allowed:
            # The allowed values as words; the caller's own value is not echoed back.
            raise ResponseError(
                f"{questionnaire.name} answer {number} must be one of: "
                + ", ".join(str(value) for value in allowed)
            )
        checked.append(answer)
    return checked


def score_responses(questionnaire: Questionnaire, responses: Sequence[object]) -> dict[str, Any]:
    """Score one complete response set.

    Parameters
    ----------
    questionnaire : Questionnaire
        Questionnaire whose availability is being checked.
    responses : Sequence[object]
        Answers to score with the selected assessment instrument.

    Returns
    -------
    dict[str, Any]
        ``measure_id``, ``score``, ``band`` (identifier or ``None``), ``severity`` (band label
        or ``None``), ``item_scores`` (after reversal), ``responses``, ``safety_flags`` and
        ``bands_basis``.

    Notes
    -----
    ``ResponseError`` — If the responses do not fit the questionnaire.
    """
    answers = validate_responses(questionnaire, responses)
    lowest = questionnaire.options[0].value
    highest = questionnaire.options[-1].value
    item_scores = [
        lowest + highest - answer if number in questionnaire.reverse_items else answer
        for number, answer in enumerate(answers, start=1)
    ]
    total = sum(item_scores)
    band = next((b for b in questionnaire.bands if b.min_score <= total <= b.max_score), None)
    return {
        "measure_id": questionnaire.id,
        "score": total,
        "band": None if band is None else band.id,
        "severity": None if band is None else band.label,
        "item_scores": item_scores,
        "responses": answers,
        "safety_flags": [
            item.flag for item in questionnaire.safety_items if answers[item.item - 1] > lowest
        ],
        "bands_basis": questionnaire.bands_basis,
    }
