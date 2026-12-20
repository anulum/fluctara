# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical instrument scoring through the shared questionnaire catalogue
"""Score a clinical instrument by the questionnaire catalogue's rules.

Every clinical surface that scores an instrument (the validation study store, the
in-process validation suite and the compatibility study routes) goes through
:func:`score_catalogued`, so none of them sums raw answers. Reverse-scored items are
reversed; an instrument Fluctara may not use is refused with the catalogue's reason;
answers outside the instrument's options are refused; and an answer above the lowest
value on a safety item (PHQ-9 item 9) carries the verified crisis contacts, whatever
the total.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any

from fluctara.wellness.crisis_support import crisis_support
from fluctara.wellness.questionnaires.catalogue import questionnaire
from fluctara.wellness.questionnaires.scoring import require_available, score_responses

VALIDATION_CATALOGUE_IDS: Mapping[str, str] = MappingProxyType(
    {"PHQ-9": "phq9", "GAD-7": "gad7", "PSS-10": "pss10", "ISI": "isi"}
)
"""Catalogue identifier of each instrument the validation library names."""


def score_catalogued(catalogue_id: str, responses: Sequence[object]) -> dict[str, Any]:
    """Score ``responses`` for the catalogued instrument ``catalogue_id``.

    Parameters
    ----------
    catalogue_id : str
        Identifier in :mod:`fluctara.wellness.questionnaires.catalogue`.
    responses : Sequence[object]
        One answer per scored item, in item order.

    Returns
    -------
    dict[str, Any]
        The catalogue's result (``measure_id``, ``score``, ``band``, ``severity``,
        ``item_scores``, ``responses``, ``safety_flags``, ``bands_basis``), plus
        ``crisis_support`` when a safety item is flagged.

    Notes
    -----
    ``KeyError`` — If the catalogue has no such instrument.

    ``QuestionnaireUnavailableError`` — If Fluctara may not present or score it.

    ``ResponseError`` — If the responses do not fit it.
    """
    measure = questionnaire(catalogue_id)
    require_available(measure)
    result = score_responses(measure, responses)
    if result["safety_flags"]:
        result["crisis_support"] = crisis_support()
    return result


def catalogue_terms(catalogue_id: str) -> dict[str, Any]:
    """Return the licence and availability of the catalogued instrument ``catalogue_id``.

    Parameters
    ----------
    catalogue_id : str
        Identifier of the catalogue whose terms are requested.

    Returns
    -------
    dict[str, Any]
        Terms associated with the selected catalogue.

    Notes
    -----
    ``KeyError`` — If the catalogue has no such instrument.
    """
    measure = questionnaire(catalogue_id)
    return {
        "licence": measure.licence,
        "licence_source": measure.licence_source,
        "available": measure.available,
        "unavailable_reason": measure.unavailable_reason,
    }
