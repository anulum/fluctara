# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Questionnaire catalogue and scoring tests
"""The questionnaire catalogue and scoring against each instrument's published rules."""

from __future__ import annotations

import pytest

from fluctara.wellness.questionnaires.catalogue import (
    GAD7,
    ISI,
    PHQ9,
    PSQI,
    PSS10,
    QUESTIONNAIRES,
    WEMWBS,
    ScoreDirection,
    questionnaire,
)
from fluctara.wellness.questionnaires.scoring import (
    QuestionnaireUnavailableError,
    ResponseError,
    require_available,
    score_responses,
    validate_responses,
)


class TestCatalogue:
    """What each entry records."""

    def test_identifiers_and_lookup(self) -> None:
        """Every questionnaire is found by id; an unknown id raises KeyError."""
        assert [q.id for q in QUESTIONNAIRES] == [
            "phq9",
            "gad7",
            "pss10",
            "isi",
            "wemwbs",
            "psqi",
        ]
        assert questionnaire("gad7") is GAD7
        with pytest.raises(KeyError):
            questionnaire("pcl5")

    def test_ranges_follow_item_count_and_options(self) -> None:
        """Totals range over the item count times the lowest and highest answer."""
        assert (PHQ9.min_score, PHQ9.max_score) == (0, 27)
        assert (GAD7.min_score, GAD7.max_score) == (0, 21)
        assert (PSS10.min_score, PSS10.max_score) == (0, 40)
        assert (ISI.min_score, ISI.max_score) == (0, 28)
        # Nineteen questions produce the seven scored components of the PSQI global score.
        assert (PSQI.min_score, PSQI.max_score) == (0, 21)
        assert (WEMWBS.min_score, WEMWBS.max_score) == (14, 70)

    def test_bands_cover_the_whole_range_without_gaps(self) -> None:
        """Published bands are contiguous from the lowest to the highest total."""
        for measure in QUESTIONNAIRES:
            if not measure.bands:
                continue
            assert measure.bands[0].min_score == measure.min_score
            assert measure.bands[-1].max_score == measure.max_score
            for lower, upper in zip(measure.bands, measure.bands[1:], strict=False):
                assert upper.min_score == lower.max_score + 1

    def test_instruments_without_published_cut_offs_have_no_bands(self) -> None:
        """PSS-10 and WEMWBS carry no bands, and say why."""
        assert PSS10.bands == () and "no score cut-offs" in PSS10.bands_basis
        assert WEMWBS.bands == () and "no cut-off points" in WEMWBS.bands_basis
        assert WEMWBS.direction is ScoreDirection.BETTER

    def test_only_freely_reproducible_instruments_are_available(self) -> None:
        """PHQ-9 and GAD-7 are available with their wording; the others are withheld."""
        for measure in (PHQ9, GAD7):
            assert measure.available and measure.unavailable_reason is None
            assert len(measure.items) == measure.item_count
            assert measure.instructions
            assert "No permission required" in measure.licence
        for measure in (PSS10, ISI, WEMWBS, PSQI):
            assert not measure.available
            assert measure.unavailable_reason
            assert measure.items == ()
            assert measure.instructions is None
            assert measure.licence_source.startswith("https://")

    def test_summary_and_definition(self) -> None:
        """The summary lists identity and availability; the definition adds the rules."""
        summary = PHQ9.summary()
        assert summary == {
            "id": "phq9",
            "name": "PHQ-9",
            "full_name": "Patient Health Questionnaire-9",
            "construct": "depression",
            "min": 0,
            "max": 27,
            "direction": "more_severe",
            "available": True,
            "unavailable_reason": None,
        }
        definition = PSS10.definition()
        assert definition["reverse_items"] == [4, 5, 7, 8]
        assert definition["options"][0] == {"value": 0, "label": "0"}
        assert definition["safety_items"] == []
        assert PHQ9.definition()["safety_items"] == [9]
        assert len(definition["sources"]) == 2


class TestScoring:
    """Scoring rules."""

    def test_phq9_band_boundaries(self) -> None:
        """PHQ-9 totals land in the published bands at every boundary."""
        expectations = {
            4: "minimal",
            5: "mild",
            9: "mild",
            10: "moderate",
            14: "moderate",
            15: "moderately_severe",
            19: "moderately_severe",
            20: "severe",
            27: "severe",
        }
        for total, band in expectations.items():
            answers = [3] * (total // 3) + ([total % 3] if total % 3 else [])
            answers += [0] * (9 - len(answers))
            result = score_responses(PHQ9, answers)
            assert (result["score"], result["band"]) == (total, band)

    def test_phq9_item_nine_raises_the_safety_flag_at_any_total(self) -> None:
        """Any answer above zero on item 9 flags self-harm thoughts, even at a minimal total."""
        result = score_responses(PHQ9, [0, 0, 0, 0, 0, 0, 0, 0, 1])
        assert result["band"] == "minimal"
        assert result["safety_flags"] == ["self_harm_thoughts_reported"]
        assert score_responses(PHQ9, [3] * 8 + [0])["safety_flags"] == []

    def test_gad7_severe(self) -> None:
        """GAD-7 15 and above is severe."""
        assert score_responses(GAD7, [3, 3, 3, 3, 3, 0, 0])["band"] == "severe"

    def test_pss10_reverses_the_positively_stated_items(self) -> None:
        """PSS-10 items 4, 5, 7 and 8 are mirrored before summing."""
        answers = [4, 4, 4, 0, 0, 4, 0, 0, 4, 4]
        result = score_responses(PSS10, answers)
        assert result["item_scores"] == [4, 4, 4, 4, 4, 4, 4, 4, 4, 4]
        assert result["score"] == 40
        assert result["band"] is None and result["severity"] is None
        assert score_responses(PSS10, [0] * 10)["score"] == 16

    def test_isi_bands_and_wemwbs_range(self) -> None:
        """ISI bands follow the guidelines; WEMWBS answers run from 1 to 5."""
        assert (
            score_responses(ISI, [1, 1, 1, 1, 1, 1, 1])["band"]
            == "no_clinically_significant_insomnia"
        )
        assert score_responses(ISI, [4, 4, 4, 4, 4, 2, 0])["band"] == "clinical_insomnia_severe"
        assert score_responses(WEMWBS, [5] * 14)["score"] == 70
        with pytest.raises(ResponseError):
            score_responses(WEMWBS, [0] * 14)

    @pytest.mark.parametrize(
        ("answers", "message"),
        [
            ([1] * 8, "PHQ-9 needs 9 answers, got 8"),
            ([1] * 10, "PHQ-9 needs 9 answers, got 10"),
            ([1] * 8 + [4], "PHQ-9 answer 9 must be one of: 0, 1, 2, 3"),
            ([-1] + [0] * 8, "PHQ-9 answer 1 must be one of: 0, 1, 2, 3"),
            ([True] + [0] * 8, "PHQ-9 answer 1 must be one of: 0, 1, 2, 3"),
            (["1"] + [0] * 8, "PHQ-9 answer 1 must be one of: 0, 1, 2, 3"),
            ([1.0] + [0] * 8, "PHQ-9 answer 1 must be one of: 0, 1, 2, 3"),
        ],
    )
    def test_invalid_response_sets_are_refused(self, answers: list[object], message: str) -> None:
        """Wrong counts, out-of-range values, booleans, strings and floats are refused.

        The sentence names the allowed values as words and never echoes the caller's value.
        """
        with pytest.raises(ResponseError) as refused:
            validate_responses(PHQ9, answers)
        assert str(refused.value) == message

    def test_require_available(self) -> None:
        """An unavailable questionnaire is refused with its reason; an available one passes."""
        require_available(PHQ9)
        with pytest.raises(QuestionnaireUnavailableError, match="licence"):
            require_available(ISI)
