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
from typing import Any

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
        primary_endpoints=["PHQ-9"],
        blinding=BlindingType.OPEN_LABEL,
        randomization=RandomizationType.SIMPLE,
        target_n=10,
    )
    other = engine.create_study(
        title="Sibling",
        arms=[{"name": "Control"}],
        primary_endpoints=["PHQ-9"],
        blinding=BlindingType.OPEN_LABEL,
        randomization=RandomizationType.SIMPLE,
        target_n=10,
    )
    p = engine.enroll_participant(study["study_id"], {"age": 40}, consent_version="2.0")
    engine.record_assessment(p["participant_id"], "PHQ-9", [1] * 9)
    ae = engine.report_ae(
        p["participant_id"],
        description="Headache",
        severity="mild",
        seriousness="non-serious",
        relatedness="possibly related",
    )
    assert ae["description"] == "Headache"
    assert ae["severity"] == "mild"
    fetched = engine.get_study(study["study_id"])
    assert fetched["arms"][0]["current_n"] == 1
    assert len(fetched["assessments"]) == 1
    assert engine.analyze_study(study["study_id"])["ae_count"] == 1
    other_fetched = engine.get_study(other["study_id"])
    assert other_fetched["arms"][0]["current_n"] == 0
    assert other_fetched["assessments"] == []
    assert other_fetched["adverse_events"] == []
    assert engine.analyze_study(other["study_id"])["ae_count"] == 0


def test_engine_analyze_study() -> None:
    """Two arms with two participants each are summarised by default change from baseline.

    Block randomisation with equal allocation fills a block of two per arm, so four
    enrolments give each arm exactly two participants whatever the shuffle.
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
    # Baseline score is 14 ([2]*7) for every participant; follow-up yields changes:
    # act: -13 (1 - 14) and -12 (2 - 14) -> mean -12.5, sd 0.707;
    # sham: 0 (14 - 14) and +1 (15 - 14) -> mean 0.5, sd 0.707.
    responses = {
        "act": [[0, 0, 0, 0, 0, 0, 1], [0, 0, 0, 0, 0, 1, 1]],
        "sham": [[2, 2, 2, 2, 2, 2, 2], [3, 2, 2, 2, 2, 2, 2]],
    }
    for _ in range(4):
        p = engine.enroll_participant(sid, {"age": 30}, consent_version="1.0")
        engine.record_assessment(p["participant_id"], "GAD-7", [2] * 7)
        engine.record_assessment(p["participant_id"], "GAD-7", responses[p["arm_id"]].pop())
    assert responses == {"act": [], "sham": []}

    result = engine.analyze_study(sid)
    assert result["study_id"] == sid
    assert result["method"] == "change_from_baseline"
    assert result["enrolled"] == 4
    assert result["ae_count"] == 0
    assert list(result["instruments"]) == ["GAD-7"]
    gad = result["instruments"]["GAD-7"]
    assert gad["arm_summaries"] == {
        "act": {
            "arm_name": "Active",
            "n_participants": 2,
            "n_assessments": 4,
            "mean": -12.5,
            "sd": 0.707,
        },
        "sham": {
            "arm_name": "Sham",
            "n_participants": 2,
            "n_assessments": 4,
            "mean": 0.5,
            "sd": 0.707,
        },
    }
    assert gad["comparisons"] == [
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


def test_engine_analyze_study_separates_instruments_and_deduplicates_repeated_measures() -> None:
    """Disparate instruments stay separate and repeated visits contribute one score per person."""
    engine = ClinicalValidationSuite()
    study = engine.create_study(
        title="Multi-instrument",
        arms=[{"name": "Active", "arm_id": "act"}, {"name": "Sham", "arm_id": "sham"}],
        primary_endpoints=["PHQ-9", "GAD-7"],
        blinding=BlindingType.DOUBLE_BLIND,
        randomization=RandomizationType.BLOCK,
        target_n=20,
    )
    sid = study["study_id"]
    by_arm: dict[str, list[str]] = {"act": [], "sham": []}
    for _ in range(4):
        p = engine.enroll_participant(sid, {"age": 32}, consent_version="1.0")
        by_arm[p["arm_id"]].append(p["participant_id"])

    act1, act2 = by_arm["act"]
    sham1, sham2 = by_arm["sham"]

    # PHQ-9 (0..27): act1 has 3 visits (18 -> 12 -> 6), act2 has 2 visits (16 -> 8)
    engine.record_assessment(act1, "PHQ-9", [2] * 9)
    engine.record_assessment(act1, "PHQ-9", [2, 2, 2, 1, 1, 1, 1, 1, 1])
    engine.record_assessment(act1, "PHQ-9", [1, 1, 1, 1, 1, 1, 0, 0, 0])
    engine.record_assessment(act2, "PHQ-9", [2, 2, 2, 2, 2, 2, 2, 1, 1])
    engine.record_assessment(act2, "PHQ-9", [1, 1, 1, 1, 1, 1, 1, 1, 0])

    # PHQ-9: sham1 has 2 visits (18 -> 17), sham2 has 2 visits (20 -> 19)
    engine.record_assessment(sham1, "PHQ-9", [2] * 9)
    engine.record_assessment(sham1, "PHQ-9", [2, 2, 2, 2, 2, 2, 2, 2, 1])
    engine.record_assessment(sham2, "PHQ-9", [3, 3, 2, 2, 2, 2, 2, 2, 2])
    engine.record_assessment(sham2, "PHQ-9", [3, 2, 2, 2, 2, 2, 2, 2, 2])

    # GAD-7 (0..21): act1 (14 -> 4), act2 (12 -> 6), sham1 (14 -> 13), sham2 (16 -> 15)
    engine.record_assessment(act1, "GAD-7", [2] * 7)
    engine.record_assessment(act1, "GAD-7", [1, 1, 1, 1, 0, 0, 0])
    engine.record_assessment(act2, "GAD-7", [2, 2, 2, 2, 2, 1, 1])
    engine.record_assessment(act2, "GAD-7", [1, 1, 1, 1, 1, 1, 0])
    engine.record_assessment(sham1, "GAD-7", [2] * 7)
    engine.record_assessment(sham1, "GAD-7", [2, 2, 2, 2, 2, 2, 1])
    engine.record_assessment(sham2, "GAD-7", [3, 3, 2, 2, 2, 2, 2])
    engine.record_assessment(sham2, "GAD-7", [3, 2, 2, 2, 2, 2, 2])

    # Latest-score analysis: df is 2 (2 + 2 - 2 participants), never inflated by visit count.
    latest = engine.analyze_study(sid, method="latest")
    assert list(latest["instruments"]) == ["GAD-7", "PHQ-9"]
    phq = latest["instruments"]["PHQ-9"]
    assert phq["arm_summaries"]["act"] == {
        "arm_name": "Active",
        "n_participants": 2,
        "n_assessments": 5,
        "mean": 7.0,
        "sd": 1.414,
    }
    assert phq["arm_summaries"]["sham"] == {
        "arm_name": "Sham",
        "n_participants": 2,
        "n_assessments": 4,
        "mean": 18.0,
        "sd": 1.414,
    }
    assert phq["comparisons"][0]["df"] == 2
    assert phq["comparisons"][0]["mean_diff"] == -11.0

    gad = latest["instruments"]["GAD-7"]
    assert gad["arm_summaries"]["act"] == {
        "arm_name": "Active",
        "n_participants": 2,
        "n_assessments": 4,
        "mean": 5.0,
        "sd": 1.414,
    }
    assert gad["arm_summaries"]["sham"] == {
        "arm_name": "Sham",
        "n_participants": 2,
        "n_assessments": 4,
        "mean": 14.0,
        "sd": 1.414,
    }
    assert gad["comparisons"][0]["df"] == 2
    assert gad["comparisons"][0]["mean_diff"] == -9.0

    # Default change-from-baseline analysis: PHQ-9 active changes (-12, -8) vs sham (-1, -1).
    # Add a single-visit participant; must be excluded from change-from-baseline stats.
    extra = engine.enroll_participant(sid, {"age": 40}, consent_version="1.0")
    engine.record_assessment(extra["participant_id"], "PHQ-9", [1] * 9)

    change = engine.analyze_study(sid)
    assert change["method"] == "change_from_baseline"
    phq_ch = change["instruments"]["PHQ-9"]
    assert phq_ch["arm_summaries"]["act"]["n_participants"] == 2
    assert phq_ch["arm_summaries"]["act"]["mean"] == -10.0
    assert phq_ch["arm_summaries"]["sham"]["n_participants"] == 2
    assert phq_ch["arm_summaries"]["sham"]["mean"] == -1.0
    assert phq_ch["arm_summaries"][extra["arm_id"]]["n_assessments"] == (
        6 if extra["arm_id"] == "act" else 5
    )
    assert phq_ch["comparisons"][0]["df"] == 2
    assert phq_ch["comparisons"][0]["mean_diff"] == -9.0


def test_engine_analyze_study_skips_comparison_without_two_independent_participants() -> None:
    """Repeated visits by a single participant per arm never form a two-participant comparison."""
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
    one_per_arm: dict[str, str] = {}
    for _ in range(4):
        p = engine.enroll_participant(sid, {"age": 30}, consent_version="1.0")
        one_per_arm.setdefault(p["arm_id"], p["participant_id"])
    # Three visits (21 -> 14 -> 7) for one participant per arm: n_participants=1, change=-14.
    for pid in one_per_arm.values():
        for score_vec in ([3] * 7, [2] * 7, [1] * 7):
            engine.record_assessment(pid, "GAD-7", score_vec)

    result = engine.analyze_study(sid)
    gad = result["instruments"]["GAD-7"]
    assert gad["comparisons"] == []
    for arm_id in ("act", "sham"):
        scored = gad["arm_summaries"][arm_id]
        assert scored["n_participants"] == 1
        assert scored["n_assessments"] == 3
        assert scored["mean"] == -14.0
        assert scored["sd"] is None

    # A single-visit instrument leaves both arms with None mean/sd under change_from_baseline,
    # while explicit method="latest" scores only the recorded arm and leaves the unscored arm None.
    engine.record_assessment(one_per_arm["act"], "PHQ-9", [1] * 9)
    with_single_visit = engine.analyze_study(sid)
    phq_change_arms = with_single_visit["instruments"]["PHQ-9"]["arm_summaries"]
    assert phq_change_arms["act"] == {
        "arm_name": "Active",
        "n_participants": 0,
        "n_assessments": 1,
        "mean": None,
        "sd": None,
    }
    assert phq_change_arms["sham"] == {
        "arm_name": "Sham",
        "n_participants": 0,
        "n_assessments": 0,
        "mean": None,
        "sd": None,
    }
    with_unscored_arm = engine.analyze_study(sid, method="latest")
    phq_arms = with_unscored_arm["instruments"]["PHQ-9"]["arm_summaries"]
    assert phq_arms["act"]["n_participants"] == 1
    assert phq_arms["sham"] == {
        "arm_name": "Sham",
        "n_participants": 0,
        "n_assessments": 0,
        "mean": None,
        "sd": None,
    }


def test_engine_analyze_study_empty_and_invalid_method() -> None:
    """A study without assessments has empty instruments; unknown method raises ValueError."""
    engine = ClinicalValidationSuite()
    study = engine.create_study(
        title="Empty",
        arms=[{"name": "Active", "arm_id": "act"}],
        primary_endpoints=["PHQ-9"],
        blinding=BlindingType.OPEN_LABEL,
        randomization=RandomizationType.SIMPLE,
        target_n=10,
    )
    sid = study["study_id"]
    assert engine.analyze_study(sid) == {
        "study_id": sid,
        "method": "change_from_baseline",
        "enrolled": 0,
        "ae_count": 0,
        "instruments": {},
    }
    bad_method: Any = "pooled"
    with pytest.raises(ValueError, match="Unknown analysis method"):
        engine.analyze_study(sid, method=bad_method)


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
        engine.record_assessment(p["participant_id"], "GAD-7", [2] * 7)
        engine.record_assessment(p["participant_id"], "GAD-7", [1] * 7)
    result = engine.analyze_study(sid)
    assert result["instruments"]["GAD-7"]["comparisons"] == [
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
