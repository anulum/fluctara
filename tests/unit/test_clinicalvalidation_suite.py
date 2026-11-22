# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Clinical Validation Suite
"""Tests for the clinical validation suite: instruments, randomization, stats, regulatory."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from fluctara.clinicalvalidation import statistics_inputs as checks
from fluctara.clinicalvalidation.statistics_inputs import StatisticsInputError
from fluctara.clinicalvalidation.suite import (
    BlindingType,
    ClinicalValidationSuite,
    InstrumentLibrary,
    RandomizationType,
    Randomizer,
    RegulatoryStatus,
    RegulatoryTracker,
    StatisticalAnalyzer,
    StudyArm,
)


def test_instrument_library_list_all() -> None:
    lib = InstrumentLibrary()
    instruments = lib.list()
    assert len(instruments) == 4
    ids = {i["instrument_id"] for i in instruments}
    assert ids == {"PHQ-9", "GAD-7", "PSS-10", "ISI"}


def test_instrument_library_filter_by_domain() -> None:
    lib = InstrumentLibrary()
    depression = lib.list(domain="depression")
    assert len(depression) == 1
    assert depression[0]["abbreviation"] == "PHQ-9"


def test_instrument_get() -> None:
    lib = InstrumentLibrary()
    phq = lib.get("PHQ-9")
    assert phq is not None
    assert phq.items == 9
    assert phq.score_range == (0, 27)
    assert lib.get("NONEXISTENT") is None


def test_instrument_score_phq9() -> None:
    lib = InstrumentLibrary()
    result = lib.score("PHQ-9", [1, 2, 1, 2, 1, 2, 1, 2, 1])
    assert result["score"] == 13
    assert result["interpretation"] == "moderate"
    assert result["mcid"] == 5


def test_instrument_score_minimal() -> None:
    lib = InstrumentLibrary()
    result = lib.score("PHQ-9", [0, 0, 0, 0, 0, 0, 0, 0, 0])
    assert result["score"] == 0
    assert result["interpretation"] == "minimal"


def test_instrument_score_severe() -> None:
    lib = InstrumentLibrary()
    result = lib.score("PHQ-9", [3, 3, 3, 3, 3, 3, 3, 3, 3])
    assert result["score"] == 27
    assert result["interpretation"] == "severe"


def test_instrument_score_unknown_raises() -> None:
    lib = InstrumentLibrary()
    with pytest.raises(KeyError):
        lib.score("FAKE", [1, 2, 3])


def test_randomization_simple() -> None:
    eng = Randomizer()
    arms = [
        StudyArm("a", "Treatment", "", "active", 30),
        StudyArm("b", "Control", "", "sham", 30),
    ]
    assignments = {eng.randomize(RandomizationType.SIMPLE, arms) for _ in range(50)}
    assert "a" in assignments or "b" in assignments


def test_randomization_block() -> None:
    eng = Randomizer()
    arms = [
        StudyArm("a", "Treatment", "", "active", 30),
        StudyArm("b", "Control", "", "sham", 30),
    ]
    results = [eng.randomize(RandomizationType.BLOCK, arms) for _ in range(20)]
    assert "a" in results and "b" in results


def test_randomization_stratified() -> None:
    eng = Randomizer()
    arms = [
        StudyArm("a", "Treatment", "", "active", 30),
        StudyArm("b", "Control", "", "sham", 30),
    ]
    strata = {"sex": "F", "age_group": "adult"}
    results = [eng.randomize(RandomizationType.STRATIFIED, arms, strata) for _ in range(10)]
    assert "a" in results and "b" in results


def test_randomization_adaptive() -> None:
    eng = Randomizer()
    arms = [
        StudyArm("a", "Treatment", "", "active", 30, current_n=5),
        StudyArm("b", "Control", "", "sham", 30, current_n=3),
    ]
    result = eng.randomize(RandomizationType.ADAPTIVE, arms)
    assert result == "b"


def test_randomization_unknown_raises() -> None:
    eng = Randomizer()
    arms = [StudyArm("a", "Treatment", "", "active", 30)]
    with pytest.raises(ValueError):
        eng.randomize("bogus", arms)


def test_stats_effect_size() -> None:
    stats = StatisticalAnalyzer()
    g1 = [10.0, 12.0, 11.0, 13.0, 14.0]
    g2 = [8.0, 9.0, 7.0, 10.0, 11.0]
    result = stats.effect_size(g1, g2)
    assert "cohens_d" in result
    assert result["cohens_d"] > 0
    assert len(result["ci_95"]) == 2


def test_stats_independent_t_test() -> None:
    stats = StatisticalAnalyzer()
    g1 = [15.0, 16.0, 14.0, 17.0, 18.0]
    g2 = [10.0, 11.0, 12.0, 9.0, 13.0]
    result = stats.independent_t_test(g1, g2)
    assert result["t_statistic"] > 0
    assert result["df"] == 8
    assert result["mean_diff"] > 0


def test_stats_paired_t_test() -> None:
    stats = StatisticalAnalyzer()
    pre = [20.0, 18.0, 22.0, 19.0, 21.0]
    post = [15.0, 14.0, 16.0, 13.0, 17.0]
    result = stats.paired_t_test(pre, post)
    assert result["t_statistic"] > 0
    assert result["mean_diff"] > 0
    assert result["df"] == 4


def test_stats_responder_rate() -> None:
    stats = StatisticalAnalyzer()
    pre = [20.0, 18.0, 15.0, 22.0]
    post = [10.0, 12.0, 14.0, 8.0]
    result = stats.responder_rate(pre, post, mcid=5)
    assert result["total"] == 4
    assert result["responders"] >= 2
    assert 0 <= result["responder_rate"] <= 1.0


def test_stats_sample_size() -> None:
    stats = StatisticalAnalyzer()
    result = stats.sample_size(effect_size=0.5)
    assert result["n_per_arm"] > 0
    assert result["total_n"] == result["n_per_arm"] * 2
    assert result["alpha"] == 0.05
    assert result["power"] == 0.80


def test_regulatory_tracker_register_and_report() -> None:
    tracker = RegulatoryTracker()
    reg = tracker.register_study("S1", "US")
    assert reg["study_id"] == "S1"
    assert "IRB approval" in reg["requirements"]

    report = tracker.get_compliance_report("S1")
    assert report["approved_count"] == 0
    assert report["compliance_pct"] == 0.0


def test_regulatory_tracker_update_status() -> None:
    tracker = RegulatoryTracker()
    tracker.register_study("S1", "EU")
    tracker.update_status("S1", "Ethics committee approval", RegulatoryStatus.APPROVED)
    report = tracker.get_compliance_report("S1")
    assert report["approved_count"] == 1
    assert report["compliance_pct"] > 0


def test_regulatory_tracker_audit_log() -> None:
    tracker = RegulatoryTracker()
    tracker.register_study("S1", "CA")
    tracker.update_status("S1", "REB approval", RegulatoryStatus.UNDER_REVIEW)
    log = tracker.audit_log("S1")
    assert len(log) == 2
    assert log[0]["action"] == "registered"
    assert log[1]["action"] == "status_update"


def test_regulatory_tracker_unknown_study() -> None:
    tracker = RegulatoryTracker()
    with pytest.raises(KeyError):
        tracker.update_status("MISSING", "IRB", "approved")
    with pytest.raises(KeyError):
        tracker.get_compliance_report("MISSING")


def test_regulatory_get_requirements_unknown_region() -> None:
    tracker = RegulatoryTracker()
    reqs = tracker.get_requirements("XX")
    assert reqs == ["Ethics approval", "Trial registration"]


def test_engine_create_and_get_study() -> None:
    engine = ClinicalValidationSuite()
    arms = [
        {"name": "Treatment", "intervention_type": "active"},
        {"name": "Sham", "intervention_type": "sham"},
    ]
    study = engine.create_study(
        title="Entrainment vs Sham",
        arms=arms,
        primary_endpoints=["PHQ-9 change"],
        blinding=BlindingType.DOUBLE_BLIND,
        randomization=RandomizationType.SIMPLE,
        target_n=60,
    )
    assert study["title"] == "Entrainment vs Sham"
    assert len(study["arms"]) == 2

    fetched = engine.get_study(study["study_id"])
    assert fetched["study_id"] == study["study_id"]


def test_engine_enroll_and_assess() -> None:
    engine = ClinicalValidationSuite()
    study = engine.create_study(
        title="Test",
        arms=[{"name": "Active"}, {"name": "Control"}],
        primary_endpoints=["PHQ-9"],
        blinding=BlindingType.SINGLE_BLIND,
        randomization=RandomizationType.BLOCK,
        target_n=40,
    )
    sid = study["study_id"]
    p = engine.enroll_participant(sid, {"age": 35, "sex": "F"}, consent_version="1.0")
    assert p["study_id"] == sid

    assessment = engine.record_assessment(p["participant_id"], "PHQ-9", [1] * 9)
    assert assessment["score"] == 9
    assert assessment["interpretation"] == "mild"


def test_engine_report_ae() -> None:
    engine = ClinicalValidationSuite()
    study = engine.create_study(
        title="AE test",
        arms=[{"name": "Active"}],
        primary_endpoints=["ISI"],
        blinding=BlindingType.OPEN_LABEL,
        randomization=RandomizationType.SIMPLE,
        target_n=10,
    )
    p = engine.enroll_participant(study["study_id"], {"age": 40}, consent_version="2.0")
    ae = engine.report_ae(
        p["participant_id"],
        description="Headache",
        severity="mild",
        seriousness="non-serious",
        relatedness="possibly related",
    )
    assert ae["description"] == "Headache"
    assert ae["severity"] == "mild"


def test_engine_analyze_study() -> None:
    """Two arms with two assessments each are summarised and compared exactly.

    Block randomisation with equal allocation fills a block of two per arm, so four
    enrolments give each arm exactly two participants whatever the shuffle. Simple
    randomisation left one arm short in about 37 % of runs, which skipped the
    comparison and made the combined coverage total vary between CI runs.
    """
    engine = ClinicalValidationSuite()
    study = engine.create_study(
        title="Analyze",
        arms=[{"name": "Active", "arm_id": "act"}, {"name": "Sham", "arm_id": "sham"}],
        primary_endpoints=["GAD-7"],
        blinding=BlindingType.DOUBLE_BLIND,
        randomization=RandomizationType.BLOCK,
        target_n=20,
    )
    sid = study["study_id"]
    responses = {
        "act": [[0, 0, 0, 0, 0, 0, 1], [0, 0, 0, 0, 0, 1, 1]],
        "sham": [[2, 2, 2, 2, 2, 2, 2], [3, 2, 2, 2, 2, 2, 2]],
    }
    for _ in range(4):
        p = engine.enroll_participant(sid, {"age": 30}, consent_version="1.0")
        engine.record_assessment(p["participant_id"], "GAD-7", responses[p["arm_id"]].pop())
    assert responses == {"act": [], "sham": []}

    result = engine.analyze_study(sid)
    assert result["enrolled"] == 4
    assert result["ae_count"] == 0
    assert result["arm_summaries"] == {
        "act": {"arm_name": "Active", "n_assessments": 2, "mean": 1.5, "sd": 0.707},
        "sham": {"arm_name": "Sham", "n_assessments": 2, "mean": 14.5, "sd": 0.707},
    }
    assert result["comparisons"] == [
        {
            "arm1": "Active",
            "arm2": "Sham",
            "cohens_d": -18.3848,
            "ci_95": [-31.2747, -5.4949],
            "t_statistic": -18.3848,
            "df": 2,
            "mean_diff": -13.0,
        }
    ]


def test_engine_analyze_study_skips_comparison_without_two_scored_arms() -> None:
    """An arm with fewer than two assessments is summarised but never compared."""
    engine = ClinicalValidationSuite()
    study = engine.create_study(
        title="Sparse",
        arms=[{"name": "Active", "arm_id": "act"}, {"name": "Sham", "arm_id": "sham"}],
        primary_endpoints=["GAD-7"],
        blinding=BlindingType.DOUBLE_BLIND,
        randomization=RandomizationType.BLOCK,
        target_n=20,
    )
    sid = study["study_id"]
    first = engine.enroll_participant(sid, {"age": 30}, consent_version="1.0")
    engine.record_assessment(first["participant_id"], "GAD-7", [1, 1, 1, 1, 1, 1, 1])

    result = engine.analyze_study(sid)
    assert result["comparisons"] == []
    scored = result["arm_summaries"][first["arm_id"]]
    assert scored["n_assessments"] == 1
    assert scored["mean"] == 7
    assert scored["sd"] is None


def test_engine_list_studies() -> None:
    engine = ClinicalValidationSuite()
    assert engine.list_studies() == []
    engine.create_study(
        title="S1",
        arms=[{"name": "A"}],
        primary_endpoints=["PHQ-9"],
        blinding=BlindingType.OPEN_LABEL,
        randomization=RandomizationType.SIMPLE,
        target_n=10,
    )
    assert len(engine.list_studies()) == 1


def test_engine_unknown_study_raises() -> None:
    engine = ClinicalValidationSuite()
    with pytest.raises(KeyError):
        engine.get_study("nope")
    with pytest.raises(KeyError):
        engine.enroll_participant("nope", {}, "1.0")
    with pytest.raises(KeyError):
        engine.analyze_study("nope")


def test_engine_unknown_participant_raises() -> None:
    engine = ClinicalValidationSuite()
    with pytest.raises(KeyError):
        engine.record_assessment("nope", "PHQ-9", [0] * 9)
    with pytest.raises(KeyError):
        engine.report_ae("nope", "x", "mild", "non-serious", "unrelated")


def test_stats_refuse_input_they_cannot_answer_honestly() -> None:
    stats = StatisticalAnalyzer()
    cases: list[tuple[Callable[[], object], str]] = [
        (lambda: stats.effect_size([1.0], [2.0, 3.0]), checks.NEEDS_TWO_VALUES),
        (lambda: stats.effect_size([5.0, 5.0], [7.0, 7.0]), checks.NO_GROUP_SPREAD_D),
        (lambda: stats.independent_t_test([5.0, 5.0], [7.0, 7.0]), checks.NO_GROUP_SPREAD_T),
        (lambda: stats.independent_t_test([5.0], [7.0, 8.0]), checks.NEEDS_TWO_VALUES),
        (lambda: stats.paired_t_test([1.0, 2.0], [1.0]), checks.NEEDS_SAME_LENGTH),
        (lambda: stats.paired_t_test([1.0], [2.0]), checks.NEEDS_TWO_VALUES),
        (lambda: stats.paired_t_test([3.0, 4.0], [1.0, 2.0]), checks.NO_DIFFERENCE_SPREAD),
        (lambda: stats.responder_rate([10.0], [5.0, 6.0], mcid=5), checks.NEEDS_SAME_LENGTH),
        (lambda: stats.responder_rate([], [], mcid=5), checks.NEEDS_A_PAIR),
        (lambda: stats.responder_rate([10.0], [5.0], mcid=0), checks.THRESHOLD_ABOVE_ZERO),
        (lambda: stats.sample_size(effect_size=0.0), checks.EFFECT_ABOVE_ZERO),
        (lambda: stats.sample_size(effect_size=0.5, alpha=1.0), checks.ALPHA_BETWEEN),
        (lambda: stats.sample_size(effect_size=0.5, power=0.0), checks.POWER_BETWEEN),
    ]
    for calculate, message in cases:
        with pytest.raises(StatisticsInputError) as refused:
            calculate()
        assert str(refused.value) == message


def test_stats_sample_size_uses_a_small_effect_as_given() -> None:
    stats = StatisticalAnalyzer()
    floor = stats.sample_size(effect_size=0.01)["n_per_arm"]
    smaller = stats.sample_size(effect_size=0.005)["n_per_arm"]
    assert smaller > floor
    assert smaller == pytest.approx(4 * floor, rel=1e-3)


def test_engine_analysis_marks_a_comparison_of_arms_that_do_not_vary() -> None:
    engine = ClinicalValidationSuite()
    study = engine.create_study(
        title="Flat",
        arms=[{"name": "Active", "arm_id": "act"}, {"name": "Sham", "arm_id": "sham"}],
        primary_endpoints=["GAD-7"],
        blinding=BlindingType.DOUBLE_BLIND,
        randomization=RandomizationType.BLOCK,
        target_n=20,
    )
    sid = study["study_id"]
    for _ in range(4):
        p = engine.enroll_participant(sid, {"age": 30}, consent_version="1.0")
        engine.record_assessment(p["participant_id"], "GAD-7", [1] * 7)
    result = engine.analyze_study(sid)
    assert result["comparisons"] == [
        {"arm1": "Active", "arm2": "Sham", "undefined": checks.NO_GROUP_SPREAD_D}
    ]


def test_engine_list_studies_filters_by_status() -> None:
    """list_studies(status=...) returns only studies in the requested phase."""
    engine = ClinicalValidationSuite()
    created = engine.create_study(
        title="Phase Filter",
        arms=[{"name": "Active"}],
        primary_endpoints=["PHQ-9"],
        blinding=BlindingType.OPEN_LABEL,
        randomization=RandomizationType.SIMPLE,
        target_n=10,
    )
    matching = engine.list_studies(status="design")
    assert [study["study_id"] for study in matching] == [created["study_id"]]
    assert engine.list_studies(status="completed") == []
