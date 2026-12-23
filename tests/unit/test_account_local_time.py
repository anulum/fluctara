# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test account local time
"""The account's time zone drives ARSIS, and chronotype averages on the clock circle.

ARSIS runs with an injected clock, so one UTC instant is checked in several zones and across
a daylight-saving change. The account zone is read from a real in-memory user store.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

import fluctara.platform.account_time as account_time
import fluctara.platform.user_store_provider as provider
from fluctara.advancedai.suite import SessionRecommender
from fluctara.intelligence.arsis import ARSISService
from fluctara.intelligence.arsis_profiles import _ARSISProfileStore
from fluctara.platform.account_time import (
    DEFAULT_TIME_ZONE,
    TIME_ZONE_PREFERENCE,
    account_time_zone,
    require_time_zone,
    valid_time_zone,
)
from fluctara.platform.store import UserStore
from fluctara.protocols.chronotype import (
    Chronotype,
    circular_mean_hour,
    profile_from_sleep_logs,
)
from tests.account_clock import create_clock_account, set_local_hour


def _arsis_at(instant: datetime) -> ARSISService:
    """An ARSIS service on a private in-memory store whose clock reads ``instant``."""
    return ARSISService(profile_store=_ARSISProfileStore(), clock=lambda: instant)


def _goal(service: ARSISService, zone: str | None) -> tuple[str, str, str]:
    """``(target_goal, time_zone, local_time)`` of a recommendation without context."""
    result = service.get_recommendations(
        "tz-user", time_zone=None if zone is None else ZoneInfo(zone)
    )
    return result["target_goal"], result["time_zone"], result["local_time"]


@pytest.fixture
def users() -> Iterator[UserStore]:
    """A fresh in-memory user store installed as the shared one."""
    previous = provider._store
    store = UserStore(":memory:")
    provider._store = store
    try:
        yield store
    finally:
        provider._store = previous


class TestTimeZoneName:
    """Which names count as an IANA zone."""

    def test_valid_and_invalid_names(self) -> None:
        """IANA names qualify; empty, unknown, path-like, over-long and non-string ones do not."""
        assert valid_time_zone("America/Los_Angeles") == ZoneInfo("America/Los_Angeles")
        assert valid_time_zone("UTC") == ZoneInfo("UTC")
        for bad in (
            "",
            "Mars/Olympus",
            "../../etc/passwd",
            "/etc/localtime",
            "A" * 65,
            None,
            7,
            "posixrules",
            "localtime",
            "Factory",
        ):
            assert valid_time_zone(bad) is None, bad
        assert require_time_zone("Europe/Zurich") == "Europe/Zurich"
        with pytest.raises(ValueError, match="not an IANA time-zone name"):
            require_time_zone("Mars/Olympus")

    @pytest.mark.parametrize(
        ("browser_name", "canonical_name"),
        [
            ("Africa/Asmera", "Africa/Nairobi"),
            ("America/Buenos_Aires", "America/Argentina/Buenos_Aires"),
            ("America/Catamarca", "America/Argentina/Catamarca"),
            ("America/Cordoba", "America/Argentina/Cordoba"),
            ("America/Godthab", "America/Nuuk"),
            ("America/Indianapolis", "America/Indiana/Indianapolis"),
            ("America/Jujuy", "America/Argentina/Jujuy"),
            ("America/Louisville", "America/Kentucky/Louisville"),
            ("America/Mendoza", "America/Argentina/Mendoza"),
            ("Asia/Calcutta", "Asia/Kolkata"),
            ("Asia/Katmandu", "Asia/Kathmandu"),
            ("Asia/Rangoon", "Asia/Yangon"),
            ("Asia/Saigon", "Asia/Ho_Chi_Minh"),
            ("Atlantic/Faeroe", "Atlantic/Faroe"),
            ("Europe/Kiev", "Europe/Kyiv"),
            ("Pacific/Enderbury", "Pacific/Kanton"),
            ("Pacific/Ponape", "Pacific/Pohnpei"),
            ("Pacific/Truk", "Pacific/Chuuk"),
        ],
    )
    def test_the_legacy_names_browsers_offer_are_accepted(
        self, browser_name: str, canonical_name: str
    ) -> None:
        """Resolve legacy IANA link names browsers emit even when tzdata-legacy is absent."""
        zone = valid_time_zone(browser_name)
        assert zone is not None
        canonical = ZoneInfo(canonical_name)
        for sample in (
            datetime(2026, 1, 15, 12, tzinfo=UTC),
            datetime(2026, 7, 15, 12, tzinfo=UTC),
        ):
            assert sample.astimezone(zone).utcoffset() == sample.astimezone(canonical).utcoffset()

    def test_a_listed_name_without_a_readable_zone_is_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A name the database lists but cannot load is refused rather than raised."""
        monkeypatch.setattr(
            account_time, "_portable_zone_names", lambda: frozenset({"Mars/Olympus"})
        )
        assert valid_time_zone("Mars/Olympus") is None

    def test_the_account_zone_is_read_from_its_preferences(self, users: UserStore) -> None:
        """A stored zone is used; an invalid, missing or unknown account falls back to UTC."""
        user = users.create_user("tz@example.test", "Tz", "secret123")
        assert account_time_zone(user.id) == ZoneInfo(DEFAULT_TIME_ZONE)
        users.update_preferences(user.id, {TIME_ZONE_PREFERENCE: "Asia/Tokyo"})
        assert account_time_zone(user.id) == ZoneInfo("Asia/Tokyo")
        users.update_preferences(user.id, {TIME_ZONE_PREFERENCE: "Mars/Olympus"})
        assert account_time_zone(user.id) == ZoneInfo("UTC")
        assert account_time_zone("no-such-account") == ZoneInfo("UTC")
        assert account_time_zone(None) == ZoneInfo("UTC")


class TestArsisLocalTime:
    """ARSIS chooses by the account's local hour."""

    def test_one_instant_gives_morning_and_night_goals_in_two_zones(self) -> None:
        """At 15:30 UTC it is 08:30 in Los Angeles (focus) and 00:30 in Tokyo (relaxation)."""
        service = _arsis_at(datetime(2026, 6, 1, 15, 30, tzinfo=UTC))
        assert _goal(service, "America/Los_Angeles") == (
            "focus",
            "America/Los_Angeles",
            "2026-06-01T08:30:00-07:00",
        )
        assert _goal(service, "Asia/Tokyo") == (
            "relaxation",
            "Asia/Tokyo",
            "2026-06-02T00:30:00+09:00",
        )

    def test_an_account_without_a_zone_uses_utc_and_says_so(self) -> None:
        """No zone: the UTC hour (15:30, afternoon, focus) and ``time_zone`` UTC."""
        service = _arsis_at(datetime(2026, 6, 1, 15, 30, tzinfo=UTC))
        assert _goal(service, None) == ("focus", "UTC", "2026-06-01T15:30:00+00:00")

    def test_daylight_saving_keeps_the_local_hour_right(self) -> None:
        """12:30 UTC is 05:30 PDT in July but 04:30 PST in January, across the bucket edge."""
        summer = _arsis_at(datetime(2026, 7, 1, 12, 30, tzinfo=UTC)).get_recommendations(
            "tz-user", time_zone=ZoneInfo("America/Los_Angeles")
        )
        winter = _arsis_at(datetime(2026, 1, 15, 12, 30, tzinfo=UTC)).get_recommendations(
            "tz-user", time_zone=ZoneInfo("America/Los_Angeles")
        )
        assert summer["local_time"] == "2026-07-01T05:30:00-07:00"
        assert winter["local_time"] == "2026-01-15T04:30:00-08:00"
        summer_reasons = {r for rec in summer["recommendations"] for r in rec["reasoning"]}
        winter_reasons = {r for rec in winter["recommendations"] for r in rec["reasoning"]}
        assert any("early morning" in r for r in summer_reasons)
        assert not any("early morning" in r for r in winter_reasons)

    def test_the_fall_back_hour_is_resolved_by_the_instant(self) -> None:
        """On 2026-11-01 01:30 occurs twice in Los Angeles; each instant keeps its offset."""
        zone = ZoneInfo("America/Los_Angeles")
        first = _arsis_at(datetime(2026, 11, 1, 8, 30, tzinfo=UTC))
        second = _arsis_at(datetime(2026, 11, 1, 9, 30, tzinfo=UTC))
        assert first.get_recommendations("tz", time_zone=zone)["local_time"] == (
            "2026-11-01T01:30:00-07:00"
        )
        assert second.get_recommendations("tz", time_zone=zone)["local_time"] == (
            "2026-11-01T01:30:00-08:00"
        )


class TestChronotypeCircularMean:
    """Mid-sleep is averaged on the clock circle."""

    def test_mid_sleeps_either_side_of_midnight_average_to_midnight(self) -> None:
        """23:30 and 00:30 average to 00:00, not 12:00."""
        assert circular_mean_hour([23.5, 0.5]) == pytest.approx(0.0, abs=1e-9)
        assert circular_mean_hour([23.0, 1.0, 0.0]) == pytest.approx(0.0, abs=1e-9)
        assert circular_mean_hour([2.0, 4.0]) == pytest.approx(3.0)
        assert circular_mean_hour([22.0]) == pytest.approx(22.0)

    def test_no_or_cancelling_hours_have_no_mean(self) -> None:
        """An empty list and opposite hours are refused instead of averaged."""
        with pytest.raises(ValueError, match="at least one"):
            circular_mean_hour([])
        with pytest.raises(ValueError, match="cancel out"):
            circular_mean_hour([0.0, 12.0])

    @pytest.mark.parametrize("hours", [[math.nan], [1.0, math.nan], [math.inf], [-math.inf, 2.0]])
    def test_non_finite_hours_are_refused(self, hours: list[float]) -> None:
        """A NaN or infinite hour has no place on the clock and is refused, not averaged."""
        with pytest.raises(ValueError, match="must be finite"):
            circular_mean_hour(hours)

    def test_a_non_finite_sleep_log_is_refused(self) -> None:
        """A NaN bedtime no longer collapses to a definite morning type."""
        with pytest.raises(ValueError, match="must be finite"):
            profile_from_sleep_logs([7.0], [math.nan])

    def test_a_midnight_sleeper_is_a_morning_type(self) -> None:
        """Mid-sleeps 23:30 and 00:30 (four hours before 04:00) give a morning chronotype."""
        profile = profile_from_sleep_logs([3.0, 4.0], [20.0, 21.0])
        assert profile.chronotype is Chronotype.DEFINITE_MORNING
        assert profile.meq_score == 86

    def test_a_mid_sleep_before_midnight_counts_as_early(self) -> None:
        """Mid-sleep 22:30 is 5.5 hours before 04:00 (morning), not 18.5 hours after it."""
        profile = profile_from_sleep_logs([1.5], [19.5])
        assert profile.chronotype is Chronotype.DEFINITE_MORNING
        assert profile.meq_score == 86

    def test_a_late_sleeper_is_an_evening_type(self) -> None:
        """Mid-sleep 07:00, three hours after 04:00, is a definite evening type (MEQ 21)."""
        profile = profile_from_sleep_logs([11.0], [3.0])
        assert profile.meq_score == pytest.approx(21.0)
        assert profile.chronotype is Chronotype.DEFINITE_EVENING


def test_rank_and_suggested_hour_follow_the_same_account_clock() -> None:
    """A zone change affects the next recommendation, even across UTC midnight."""
    owner = create_clock_account()
    engine = SessionRecommender()
    for target, goal in ((7, "meditation"), (21, "sleep")):
        before = datetime.now(UTC).hour
        set_local_hour(owner, before, target)
        result = engine.predict_optimal_session(owner, goals=["focus", "sleep", "meditation"])
        after = datetime.now(UTC).hour
        assert result.optimal_time in {
            f"{target:02d}:00",
            f"{(target + after - before) % 24:02d}:00",
        }
        assert result.recommended_goal == goal
        assert result.optimal_time in result.reasoning


def test_legacy_clock_is_utc_even_when_the_host_is_not() -> None:
    """Offset-free samples are UTC instants, including across a date boundary."""
    owner = create_clock_account()
    provider.get_user_store().update_preferences(owner, {TIME_ZONE_PREFERENCE: "America/New_York"})
    local = account_time.account_local_time(owner, datetime(2026, 1, 3, 2, 30))
    assert local.isoformat() == "2026-01-02T21:30:00-05:00"
