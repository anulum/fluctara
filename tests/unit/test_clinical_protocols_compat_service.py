# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical protocols compatibility service tests
"""GENUS tracking, recommendations, eligibility and render delegation of the service.

The service takes a clock, so every date-dependent rule is checked on a fixed day.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from fluctara.protocols.clinical_protocols_compat import (
    ClinicalProtocolsCompatService,
    GenusConsistencyTracker,
    get_clinical_protocols_compat_service,
)

_NOW = datetime(2026, 9, 13, 9, 30, tzinfo=UTC)
_TODAY = _NOW.date()


def _clock() -> datetime:
    """Return the fixed test instant."""
    return _NOW


def _day(offset: int) -> str:
    """Return the ISO date ``offset`` days before the fixed test day."""
    return (_TODAY - timedelta(days=offset)).isoformat()


def _service() -> ClinicalProtocolsCompatService:
    """Return a service at 8 kHz on the fixed clock."""
    return ClinicalProtocolsCompatService(sample_rate=8000, clock=_clock)


def _record_days(
    service: ClinicalProtocolsCompatService,
    offsets: list[int],
    *,
    duration: float = 60.0,
    modality: str = "audiovisual",
) -> None:
    """Record one completed session for each day offset."""
    for offset in offsets:
        service.record_genus_session(
            user_id="genus-user",
            session_id=f"session-{offset}",
            duration_minutes=duration,
            completed=True,
            modality=modality,
            date_value=_day(offset),
        )


def _recommendation_types(service: ClinicalProtocolsCompatService) -> list[str]:
    """Return the recommendation types for the test account in order."""
    result = service.get_genus_recommendations("genus-user")
    return [item["type"] for item in result["recommendations"]]


def test_service_rejects_a_non_positive_sample_rate() -> None:
    """Audio cannot be rendered at zero samples per second."""
    with pytest.raises(ValueError, match="sample_rate must be positive"):
        ClinicalProtocolsCompatService(sample_rate=0)


def test_process_wide_service_is_created_once() -> None:
    """Routes share one service so GENUS history is not split between requests."""
    assert get_clinical_protocols_compat_service() is get_clinical_protocols_compat_service()


def test_renders_use_the_service_sample_rate() -> None:
    """Each audio method returns a measured stream at the service's sample rate."""
    service = _service()
    streams = [
        service.generate_gamma_wav(0.01, 40.0, "pulsed"),
        service.generate_vagus_wav(0.01, "digestive", "gentle"),
        service.generate_hrv_wav(0.01, 6.0, 0.8),
        service.generate_tinnitus_wav(0.01, 2000.0, "masking"),
    ]
    assert [stream.sample_rate for stream in streams] == [8000] * 4
    assert [stream.frame_count for stream in streams] == [4800] * 4


def test_vagus_render_passes_the_carrier_and_delivery_through() -> None:
    """A binaural request renders two channels; the default renders one."""
    service = _service()
    assert service.generate_vagus_wav(0.01, "digestive", "gentle").channels == 1
    binaural = service.generate_vagus_wav(0.01, "digestive", "gentle", 300, "binaural")
    assert binaural.channels == 2


def test_session_without_a_date_is_dated_by_the_service_clock() -> None:
    """An undated session belongs to the clock's day and carries its timestamp."""
    tracker = GenusConsistencyTracker("genus-user", _clock)
    record = tracker.record_session("session-now", 45.0, True)
    assert record.date == _TODAY.isoformat()
    assert record.started_at == _NOW.isoformat()
    assert record.modality == "audiovisual"


def test_session_with_a_malformed_date_is_refused_before_it_is_stored() -> None:
    """A bad date never enters the history, so later metrics still work."""
    tracker = GenusConsistencyTracker("genus-user", _clock)
    with pytest.raises(ValueError, match="expected ISO format YYYY-MM-DD"):
        tracker.record_session("bad", 60.0, True, date_value="13/09/2026")
    assert tracker.get_efficacy_metrics()["total_sessions"] == 0


def test_empty_history_has_no_streak_and_zero_metrics() -> None:
    """A new account starts with an empty streak and zero metrics."""
    tracker = GenusConsistencyTracker("genus-user", _clock)
    assert tracker.get_streak() == {
        "current_streak": 0,
        "longest_streak": 0,
        "streak_start_date": None,
        "last_session_date": None,
    }
    metrics = tracker.get_efficacy_metrics()
    assert metrics["total_sessions"] == 0
    assert metrics["modality_breakdown"] == {}
    assert "streak" not in metrics


def test_short_or_incomplete_sessions_do_not_start_a_streak() -> None:
    """Only completed sessions of at least 30 minutes count towards a streak."""
    tracker = GenusConsistencyTracker("genus-user", _clock)
    tracker.record_session("short", 29.0, True, date_value=_day(0))
    tracker.record_session("abandoned", 60.0, False, date_value=_day(0))
    assert tracker.get_streak()["current_streak"] == 0
    assert tracker.get_streak()["last_session_date"] is None
    metrics = tracker.get_efficacy_metrics()
    assert metrics["completed_sessions"] == 1
    assert metrics["completion_rate"] == 50.0


def test_streak_ending_yesterday_is_still_current() -> None:
    """A run that ended yesterday counts; today's session can still extend it."""
    service = _service()
    _record_days(service, [1, 2, 3])
    streak = service.get_streak("genus-user")
    assert streak["current_streak"] == 3
    assert streak["streak_start_date"] == _day(3)
    assert streak["last_session_date"] == _day(1)


def test_gap_ends_the_current_streak_but_not_the_longest() -> None:
    """A missed day stops the current streak; the longer earlier run is still reported."""
    service = _service()
    _record_days(service, [0, 1, 5, 6, 7, 8])
    streak = service.get_streak("genus-user")
    assert streak["current_streak"] == 2
    assert streak["streak_start_date"] == _day(1)
    assert streak["longest_streak"] == 4


def test_old_run_is_not_current() -> None:
    """A run that ended two days ago has no current streak but keeps its length."""
    service = _service()
    _record_days(service, [2, 3, 4])
    streak = service.get_streak("genus-user")
    assert streak["current_streak"] == 0
    assert streak["streak_start_date"] is None
    assert streak["longest_streak"] == 3


def test_week_and_month_counts_follow_the_service_clock() -> None:
    """Sessions within 7 and 30 days of the clock's day are counted separately."""
    service = _service()
    _record_days(service, [0, 7, 8, 30, 31])
    metrics = service.get_consistency("genus-user")["metrics"]
    assert metrics["sessions_this_week"] == 2
    assert metrics["sessions_this_month"] == 4


def test_new_account_is_told_to_start_a_streak() -> None:
    """Without a current streak the first recommendation is to start one."""
    assert _recommendation_types(_service())[0] == "start_streak"


def test_first_week_is_encouraged_to_reach_seven_days() -> None:
    """A streak of one to six days is encouraged towards a week."""
    service = _service()
    _record_days(service, [0, 1, 2])
    assert _recommendation_types(service) == ["build_streak"]


def test_streak_of_one_to_four_weeks_is_encouraged_to_continue() -> None:
    """A streak of seven to twenty-nine days gets the maintenance message."""
    service = _service()
    _record_days(service, list(range(10)))
    assert _recommendation_types(service) == ["maintain_streak"]


def test_streak_of_thirty_days_is_celebrated() -> None:
    """Thirty consecutive days get the celebration message."""
    service = _service()
    _record_days(service, list(range(30)))
    result = service.get_genus_recommendations("genus-user")
    assert result["recommendations"][0]["type"] == "celebrate_streak"
    assert "30-day streak" in result["recommendations"][0]["message"]


def test_mostly_short_sessions_are_asked_to_run_the_full_hour() -> None:
    """Fewer than half of completed sessions at 60 minutes adds the duration advice."""
    service = _service()
    _record_days(service, [0, 1], duration=45.0)
    assert _recommendation_types(service) == ["build_streak", "increase_duration"]


def test_mostly_audio_only_sessions_are_pointed_to_audiovisual() -> None:
    """Fewer than half audiovisual sessions adds the audiovisual suggestion."""
    service = _service()
    _record_days(service, [0, 1, 2], modality="audio_only")
    assert _recommendation_types(service) == ["build_streak", "try_audiovisual"]


def test_trackers_are_kept_per_account() -> None:
    """One account's sessions never appear in another account's history."""
    service = _service()
    _record_days(service, [0])
    assert service.get_consistency("genus-user")["sessions"]
    assert service.get_consistency("other-user")["sessions"] == []


def test_prevention_eligibility_requires_age_and_no_absolute_contraindication() -> None:
    """An adult over 55 without blockers is eligible; epilepsy blocks, anxiety warns."""
    service = _service()
    assert service.assess_prevention_eligibility(60)["eligible"] is True
    assert service.assess_prevention_eligibility(50)["eligible"] is False

    blocked = service.assess_prevention_eligibility(60, [" Photosensitive_Epilepsy "])
    assert blocked["eligible"] is False
    assert blocked["safety_check"]["blockers"][0]["condition"] == "photosensitive_epilepsy"

    cautioned = service.assess_prevention_eligibility(60, ["severe_anxiety"])
    assert cautioned["eligible"] is True
    assert cautioned["safety_check"]["requires_medical_clearance"] is True


def test_prevention_session_is_named_after_the_clock_and_spans_65_minutes() -> None:
    """The session identifier comes from the clock and the phases total 65 minutes."""
    started = _service().start_prevention_session(60)
    assert started["session"]["session_id"] == "gamma_20260913_093000"
    assert started["session"]["remaining_seconds"] == 3900
    assert started["session"]["config"]["total_duration_minutes"] == 65.0


def test_status_lists_every_catalogue_protocol() -> None:
    """The status report names exactly the protocols of the catalogue."""
    service = _service()
    assert service.get_status()["protocols"] == list(service.get_available_protocols())
    assert service.get_prevention_info()["duration_minutes"] == 65.0


def test_today_is_recognised_from_the_clock_not_the_host() -> None:
    """Streak recency uses the injected clock even when the host date differs."""
    later = datetime(2030, 1, 2, tzinfo=UTC)
    service = ClinicalProtocolsCompatService(sample_rate=8000, clock=lambda: later)
    service.record_genus_session("genus-user", "late", 60.0, True, "audiovisual", None)
    assert service.get_streak("genus-user")["last_session_date"] == date(2030, 1, 2).isoformat()
    assert service.get_streak("genus-user")["current_streak"] == 1


def test_default_clock_is_the_wall_clock_in_utc() -> None:
    """Without an injected clock, an undated session is dated by the current UTC day."""
    service = ClinicalProtocolsCompatService(sample_rate=8000)
    before = datetime.now(UTC).date().isoformat()
    result = service.record_genus_session("wall-user", "now", 60.0, True, "audiovisual", None)
    after = datetime.now(UTC).date().isoformat()
    assert result["session"]["date"] in {before, after}
