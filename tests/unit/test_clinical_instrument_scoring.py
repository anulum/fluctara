# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests for clinical instrument scoring through the questionnaire catalogue
"""The shared scorer every clinical surface uses: catalogue rules, licence and crisis contacts."""

from __future__ import annotations

import pytest

from fluctara.clinicalvalidation.instrument_scoring import (
    VALIDATION_CATALOGUE_IDS,
    catalogue_terms,
    score_catalogued,
)
from fluctara.wellness.crisis_support import crisis_support
from fluctara.wellness.questionnaires.scoring import QuestionnaireUnavailableError, ResponseError


def test_phq9_item_nine_above_zero_carries_crisis_contacts_whatever_the_total() -> None:
    result = score_catalogued("phq9", [0, 0, 0, 0, 0, 0, 0, 0, 1])
    assert result["score"] == 1
    assert result["band"] == "minimal"
    assert result["safety_flags"] != []
    assert result["crisis_support"] == crisis_support()


def test_a_result_without_a_safety_flag_carries_no_crisis_contacts() -> None:
    result = score_catalogued("gad7", [3, 3, 3, 3, 3, 3, 3])
    assert result["score"] == 21
    assert result["band"] == "severe"
    assert result["safety_flags"] == []
    assert "crisis_support" not in result


def test_unknown_unlicensed_and_unfit_instruments_are_refused() -> None:
    with pytest.raises(KeyError):
        score_catalogued("not-catalogued", [1])
    with pytest.raises(QuestionnaireUnavailableError):
        score_catalogued("pss10", [0] * 10)
    with pytest.raises(ResponseError):
        score_catalogued("phq9", [1, 2, 3])


def test_every_validation_instrument_is_catalogued_with_its_terms() -> None:
    terms = {
        wire: catalogue_terms(catalogued) for wire, catalogued in VALIDATION_CATALOGUE_IDS.items()
    }
    assert terms["PHQ-9"]["available"] is True
    assert terms["GAD-7"]["available"] is True
    assert terms["PSS-10"]["available"] is False
    assert terms["ISI"]["unavailable_reason"]
    assert all(term["licence"] and term["licence_source"] for term in terms.values())
    with pytest.raises(KeyError):
        catalogue_terms("not-catalogued")
