# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Final gap closure tests

from __future__ import annotations

from datetime import datetime

# --- CGP ---


def test_cgp_score():
    from fluctara.cosmic.cgp import calculate_cgp

    score = calculate_cgp(datetime(2024, 6, 15, 12, 0))
    assert score.total is not None
    assert score.dominant_planet is not None
    assert score.dominant_element in ("fire", "water", "air", "earth")


def test_cgp_temporal():
    from fluctara.cosmic.cgp import calculate_temporal_cgp

    scores = calculate_temporal_cgp(datetime(2024, 6, 15), hours=6, step_hours=2)
    assert len(scores) == 3


def test_cgp_transits():
    from fluctara.cosmic.cgp import interpret_transits

    transits = interpret_transits(datetime(2024, 6, 15, 12, 0))
    assert isinstance(transits, list)
    if transits:
        assert transits[0].recommended_protocol is not None


# --- Space Weather Alerts ---


def test_alert_quiet():
    from fluctara.spaceweather.alerts import evaluate_alerts

    alerts = evaluate_alerts(2.0)
    assert alerts[0].severity == "info"


def test_alert_storm():
    from fluctara.spaceweather.alerts import evaluate_alerts

    alerts = evaluate_alerts(7.5)
    assert any(a.severity == "alert" for a in alerts)


def test_alert_solar_wind():
    from fluctara.spaceweather.alerts import evaluate_alerts

    alerts = evaluate_alerts(3.0, solar_wind_speed=700.0)
    assert any(a.event_type == "solar_wind" for a in alerts)


def test_hrv_correlation():
    from fluctara.spaceweather.alerts import correlate_hrv_kp

    readings = [(2.0, 45.0), (4.0, 38.0), (6.0, 30.0), (3.0, 42.0)]
    result = correlate_hrv_kp(readings)
    assert result is not None
    assert -1.0 <= result.correlation_coefficient <= 1.0


def test_hrv_correlation_insufficient():
    from fluctara.spaceweather.alerts import correlate_hrv_kp

    assert correlate_hrv_kp([(1.0, 40.0)]) is None


# --- Error Recovery ---


def test_circuit_breaker_closed():
    from fluctara.middleware.error_recovery import CircuitBreaker

    cb = CircuitBreaker(failure_threshold=3)
    assert cb.is_available is True
    cb.record_success()
    assert cb.state == "closed"


def test_circuit_breaker_opens():
    from fluctara.middleware.error_recovery import CircuitBreaker

    cb = CircuitBreaker(failure_threshold=3)
    for _ in range(3):
        cb.record_failure()
    assert cb.state == "open"
    assert cb.is_available is False


def test_circuit_breaker_stats():
    from fluctara.middleware.error_recovery import CircuitBreaker

    cb = CircuitBreaker()
    cb.record_failure()
    stats = cb.stats()
    assert stats.failure_count == 1


def test_retry_policy():
    from fluctara.middleware.error_recovery import RetryPolicy

    policy = RetryPolicy(max_attempts=3, base_delay_s=1.0)
    assert policy.should_retry(0) is True
    assert policy.should_retry(3) is False
    assert policy.get_delay(0) == 1.0
    assert policy.get_delay(2) == 4.0


def test_fallback_registry():
    from fluctara.middleware.error_recovery import FallbackRegistry

    reg = FallbackRegistry()
    reg.register("audio", {"status": "degraded"})
    assert reg.has("audio") is True
    assert reg.get("audio") == {"status": "degraded"}
    assert reg.has("unknown") is False


# --- Audiovisual Generator ---


def test_av_frames():
    from fluctara.visualization.av_sync import AudioVisualGenerator

    gen = AudioVisualGenerator()
    frames = gen.generate_frames(10.0, 1.0, fps=10.0)
    assert len(frames) >= 10
    assert all(0 <= f.audio_amplitude <= 1.0 for f in frames)


def test_av_sync_config():
    from fluctara.visualization.av_sync import AudioVisualGenerator

    cfg = AudioVisualGenerator().sync_config(40.0, "gamma")
    assert cfg["recommended_fps"] == 60.0
    assert cfg["primary_color"] == "#e74c3c"


# --- CGM Reports ---


def test_cgm_summary():
    from fluctara.devices.metabolic.cgm_reports import CGMReportEngine, GlucoseReading

    readings = [
        GlucoseReading(120.0, "2024-06-15T08:00:00"),
        GlucoseReading(150.0, "2024-06-15T12:00:00"),
        GlucoseReading(90.0, "2024-06-15T18:00:00"),
    ]
    summary = CGMReportEngine().summarize(readings)
    assert summary is not None
    assert summary.mean_mg_dl == 120.0
    assert summary.time_in_range_pct == 100.0


def test_cgm_hourly():
    from fluctara.devices.metabolic.cgm_reports import CGMReportEngine, GlucoseReading

    readings = [
        GlucoseReading(100.0, "2024-06-15T08:30:00"),
        GlucoseReading(140.0, "2024-06-15T08:45:00"),
    ]
    profile = CGMReportEngine().hourly_profile(readings)
    assert profile[8] == 120.0


def test_cgm_csv_export():
    from fluctara.devices.metabolic.cgm_reports import CGMReportEngine, GlucoseReading

    readings = [GlucoseReading(100.0, "2024-06-15T08:00:00", "dexcom")]
    csv = CGMReportEngine().export_csv(readings)
    assert "dexcom" in csv
    assert "100.0" in csv


# --- Educational Content ---


def test_list_lessons():
    from fluctara.content.educational import EducationalEngine

    eng = EducationalEngine()
    lessons = eng.list_lessons()
    assert len(lessons) == 5


def test_lesson_by_category():
    from fluctara.content.educational import EducationalEngine

    eng = EducationalEngine()
    safety = eng.list_lessons(category="safety")
    assert len(safety) >= 1


def test_complete_and_progress():
    from fluctara.content.educational import EducationalEngine

    eng = EducationalEngine()
    eng.complete_lesson("u1", "intro_brainwaves", quiz_score=90.0)
    progress = eng.get_progress("u1")
    assert len(progress) == 1
    assert progress[0].quiz_score == 90.0


def test_completion_pct():
    from fluctara.content.educational import EducationalEngine

    eng = EducationalEngine()
    eng.complete_lesson("u1", "intro_brainwaves")
    assert eng.completion_pct("u1") == 20.0


def test_next_lesson():
    from fluctara.content.educational import EducationalEngine

    eng = EducationalEngine()
    first = eng.next_lesson("u1")
    assert first is not None
    assert first.prerequisites == []


# --- Knowledge Base ---


def test_knowledge_search():
    from fluctara.intelligence.knowledge import KnowledgeBase

    kb = KnowledgeBase()
    results = kb.search("binaural")
    assert len(results) >= 1
    assert results[0].entry_id == "k_binaural"


def test_knowledge_category_filter():
    from fluctara.intelligence.knowledge import KnowledgeBase

    kb = KnowledgeBase()
    results = kb.search("entrainment", category="safety")
    assert all(r.category == "safety" for r in results)


def test_knowledge_get():
    from fluctara.intelligence.knowledge import KnowledgeBase

    kb = KnowledgeBase()
    entry = kb.get("k_evs")
    assert entry is not None
    assert "EVS" in entry.title


def test_knowledge_categories():
    from fluctara.intelligence.knowledge import KnowledgeBase

    kb = KnowledgeBase()
    cats = kb.list_categories()
    assert "entrainment" in cats
    assert "safety" in cats
