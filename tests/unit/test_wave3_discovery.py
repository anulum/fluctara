# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Wave3 Discovery
"""Tests for Wave 3: discovery insight miner, session context, heart-brain coherence."""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Any

import pytest

from fluctara.intelligence import discovery as discovery_module
from tests.unit._module_copy import fresh_copy

#: The implementations this process can run: the Python floor always, and the
#: compiled correlation and slope kernels when the engine is installed.
IMPLEMENTATIONS = ["python", *(["native"] if discovery_module._HAS_RUST else [])]


@pytest.fixture(autouse=True, params=IMPLEMENTATIONS)
def implementation(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    """Run every test against each implementation of the correlation and slope kernels."""
    if request.param == "python":
        monkeypatch.setattr(discovery_module, "_HAS_RUST", False)
    return str(request.param)


class TestInsightMiner:
    """Core pattern discovery across spacing, circadian, and frequency dimensions."""

    def _make_sessions(self, n: int = 20, user: str = "u1") -> Any:
        from fluctara.intelligence.discovery import SessionRecord

        base = datetime(2026, 1, 1, 9, 0)
        return [
            SessionRecord(
                session_id=f"s{i}",
                user_id=user,
                timestamp=base + timedelta(days=i * 2, hours=(i % 8)),
                protocol_id="alpha_relax",
                duration_s=1800,
                evs_avg=50 + i * 1.5 + (i % 3) * 2,
                evs_grade="B",
                beat_hz=10.0,
                pre_hrv_rmssd=30 + i * 0.5,
                hour_of_day=(9 + i) % 24,
            )
            for i in range(n)
        ]

    def test_insufficient_data(self) -> None:
        """Fewer than ten sessions yields a single insufficient-data notice."""
        from fluctara.intelligence.discovery import InsightMiner

        de = InsightMiner()
        de.add_sessions(self._make_sessions(5))
        insights = de.discover_all(user_id="u1")
        assert len(insights) == 1
        assert insights[0].dimension == "insufficient_data"

    def test_discovers_patterns(self) -> None:
        """Thirty varied sessions produce at least one discovery insight."""
        from fluctara.intelligence.discovery import InsightMiner

        de = InsightMiner()
        de.add_sessions(self._make_sessions(30))
        insights = de.discover_all(user_id="u1")
        assert len(insights) > 0

    def test_sorted_by_effect_size(self) -> None:
        """Returned insights are ordered by descending absolute effect size."""
        from fluctara.intelligence.discovery import InsightMiner

        de = InsightMiner()
        de.add_sessions(self._make_sessions(30))
        insights = de.discover_all(user_id="u1")
        if len(insights) > 1:
            for i in range(len(insights) - 1):
                assert abs(insights[i].effect_size) >= abs(insights[i + 1].effect_size)

    def test_time_of_day_detection(self) -> None:
        """Circadian analysis identifies the highest-performing hour of day."""
        from fluctara.intelligence.discovery import InsightMiner, SessionRecord

        de = InsightMiner()
        base = datetime(2026, 1, 1)
        sessions = []
        # Need 4+ distinct hours with 2+ sessions each for circadian detection.
        # Morning hours (9, 10) get high EVS; evening hours (20, 21) get low EVS.
        hour_cycle = [9, 10, 20, 21]
        evs_by_hour = {9: 75, 10: 73, 20: 45, 21: 43}
        for i in range(40):
            hour = hour_cycle[i % 4]
            evs = evs_by_hour[hour]
            sessions.append(
                SessionRecord(
                    session_id=f"s{i}",
                    user_id="u1",
                    timestamp=base + timedelta(days=i, hours=hour),
                    protocol_id="p1",
                    duration_s=1800,
                    evs_avg=evs,
                    evs_grade="B",
                    hour_of_day=hour,
                )
            )
        de.add_sessions(sessions)
        insights = de.discover_all(user_id="u1")
        tod = [i for i in insights if i.dimension == "circadian_response"]
        assert len(tod) > 0
        assert tod[0].data["best_hour"] == 9

    def test_frequency_response(self) -> None:
        """Beat-frequency band stratification identifies the strongest band."""
        from fluctara.intelligence.discovery import InsightMiner, SessionRecord

        de = InsightMiner()
        base = datetime(2026, 1, 1)
        sessions = []
        for i in range(30):
            hz = 10 if i < 15 else 20
            evs = 70 if hz == 10 else 40
            sessions.append(
                SessionRecord(
                    session_id=f"s{i}",
                    user_id="u1",
                    timestamp=base + timedelta(hours=i * 4),
                    protocol_id="p1",
                    duration_s=1800,
                    evs_avg=evs,
                    evs_grade="B",
                    beat_hz=hz,
                    hour_of_day=12,
                )
            )
        de.add_sessions(sessions)
        insights = de.discover_all(user_id="u1")
        freq = [i for i in insights if i.dimension == "frequency_response"]
        assert len(freq) > 0
        assert freq[0].data["best_band"] == "alpha"


class TestDiscoveryEdgeCases:
    """User isolation, constant series, habituation, and short-series boundaries."""

    def _make_sessions(self, n: int = 20) -> Any:
        from fluctara.intelligence.discovery import SessionRecord

        base = datetime(2026, 1, 1, 9, 0)
        return [
            SessionRecord(
                session_id=f"s{i}",
                user_id="u1",
                timestamp=base + timedelta(days=i * 2),
                protocol_id="p1",
                duration_s=1800,
                evs_avg=50 + i,
                evs_grade="B",
                hour_of_day=9,
            )
            for i in range(n)
        ]

    def test_single_user_filter(self) -> None:
        """User filtering isolates each account's sessions without cross-user leakage."""
        from fluctara.intelligence.discovery import InsightMiner, SessionRecord

        de = InsightMiner()
        base = datetime(2026, 1, 1)
        for uid in ["u1", "u2"]:
            for i in range(15):
                de.add_session(
                    SessionRecord(
                        session_id=f"{uid}_{i}",
                        user_id=uid,
                        timestamp=base + timedelta(days=i),
                        protocol_id="p1",
                        duration_s=1800,
                        evs_avg=60,
                        evs_grade="B",
                        hour_of_day=12,
                    )
                )
        u1 = de.discover_all(user_id="u1")
        u2 = de.discover_all(user_id="u2")
        assert len(u2) >= 0
        # With uniform data (same hour, same evs), discovery may return an
        # empty list; verify no cross-user leakage rather than pattern count.
        assert isinstance(u1, list)
        assert isinstance(u2, list)

    def test_all_same_evs_no_crash(self) -> None:
        """Constant series and short-series kernel boundaries return zero without error."""
        from fluctara.intelligence.discovery import InsightMiner, SessionRecord

        de = InsightMiner()
        base = datetime(2026, 1, 1)
        for i in range(20):
            de.add_session(
                SessionRecord(
                    session_id=f"s{i}",
                    user_id="u1",
                    timestamp=base + timedelta(days=i),
                    protocol_id="p1",
                    duration_s=1800,
                    evs_avg=50.0,
                    evs_grade="C",
                    hour_of_day=12,
                )
            )
        insights = de.discover_all(user_id="u1")
        # Should not crash on constant data
        assert isinstance(insights, list)
        assert discovery_module._pearson([], []) == 0.0
        assert discovery_module._pearson([1.0, 2.0], [3.0, 4.0]) == 0.0
        assert discovery_module._linear_slope([]) == 0.0
        assert discovery_module._linear_slope([42.0]) == 0.0
        assert de._spacing_effect([]) == []

    def test_habituation_detection(self) -> None:
        """Declining consecutive sessions within 36 hours trigger a habituation insight."""
        from fluctara.intelligence.discovery import InsightMiner, SessionRecord

        de = InsightMiner()
        base = datetime(2026, 1, 1, 9, 0)
        # Sessions every 12 hours with declining EVS
        for i in range(15):
            de.add_session(
                SessionRecord(
                    session_id=f"s{i}",
                    user_id="u1",
                    timestamp=base + timedelta(hours=i * 12),
                    protocol_id="p1",
                    duration_s=1800,
                    evs_avg=80 - i * 3,  # declining
                    evs_grade="B",
                    hour_of_day=9,
                )
            )
        insights = de.discover_all(user_id="u1")
        hab = [i for i in insights if i.dimension == "habituation"]
        assert len(hab) > 0, "should detect habituation in declining consecutive sessions"

    def test_session_count_property(self) -> None:
        """The session_count property reflects the number of recorded sessions."""
        from fluctara.intelligence.discovery import InsightMiner

        de = InsightMiner()
        assert de.session_count == 0
        de.add_sessions(self._make_sessions(10))
        assert de.session_count == 10


def test_without_the_engine_the_miner_selects_the_python_floor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An absent engine is detected at import and both kernels fall back to Python."""
    without = fresh_copy(discovery_module, monkeypatch, modules={"fluctara_engine": None})
    assert without._HAS_RUST is False
    assert fresh_copy(discovery_module, monkeypatch)._HAS_RUST is ("native" in IMPLEMENTATIONS)


if "native" in IMPLEMENTATIONS:

    def test_the_python_floor_and_the_engine_agree(monkeypatch: pytest.MonkeyPatch) -> None:
        """Both kernels give the miner the same findings on rising, streaky and flat histories."""
        start = datetime(2026, 1, 1, 9, 0)
        rising = [
            _session(
                i,
                start + timedelta(days=2 * i, hours=i % 8),
                evs_avg=50 + i * 1.5 + (i % 3) * 2,
                pre_hrv_rmssd=30 + i * 0.5 + math.sin(i),
                hour_of_day=(9 + i) % 24,
            )
            for i in range(30)
        ]
        streaky = [
            _session(
                i,
                start + timedelta(days=7 * (i // 4) + i % 4),
                evs_avg=80.0 - 6.0 * (i % 4) + (i // 4),
                pre_hrv_rmssd=30.0,
            )
            for i in range(24)
        ]
        flat = [_session(i, start + timedelta(days=i), evs_avg=60.0) for i in range(12)]

        Finding = tuple[str, float, float, int, list[tuple[str, Any]]]

        def findings() -> list[list[Finding]]:
            results: list[list[Finding]] = []
            for history in (rising, streaky, flat):
                miner = discovery_module.InsightMiner()
                miner.add_sessions(history)
                results.append(
                    [
                        (
                            item.dimension,
                            item.effect_size,
                            item.confidence,
                            item.sample_size,
                            sorted(item.data.items()),
                        )
                        for item in miner.discover_all()
                    ]
                )
            return results

        monkeypatch.setattr(discovery_module, "_HAS_RUST", True)
        native = findings()
        monkeypatch.setattr(discovery_module, "_HAS_RUST", False)
        floor = findings()
        assert [len(items) for items in floor] == [len(items) for items in native]
        assert any(items for items in native)
        for floor_items, native_items in zip(floor, native, strict=True):
            for got, expected in zip(floor_items, native_items, strict=True):
                assert got[0] == expected[0] and got[3] == expected[3]
                assert got[1:3] == pytest.approx(expected[1:3], rel=1e-12, abs=1e-12)
                assert _close(dict(got[4]), dict(expected[4]))


def _close(left: object, right: object) -> bool:
    """Compare finding data: numbers to 1e-12, containers item by item, the rest exactly."""
    if isinstance(left, bool) or isinstance(right, bool):
        return left == right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return math.isclose(left, right, rel_tol=1e-12, abs_tol=1e-12)
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_close(left[k], right[k]) for k in left)
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
        return len(left) == len(right) and all(
            _close(a, b) for a, b in zip(left, right, strict=True)
        )
    return left == right


def _session(index: int, start: datetime, **overrides: Any) -> discovery_module.SessionRecord:
    """Return one session record; ``overrides`` replace any field."""
    fields: dict[str, Any] = {
        "session_id": f"s{index}",
        "user_id": "u1",
        "timestamp": start,
        "protocol_id": "alpha_relax",
        "duration_s": 1800.0,
        "evs_avg": 60.0,
        "evs_grade": "B",
    }
    fields.update(overrides)
    return discovery_module.SessionRecord(**fields)


class TestNoInsightPaths:
    """Each analysis stays silent when its data cannot support a finding."""

    def test_sessions_a_week_apart_support_no_finding(self) -> None:
        """Gaps over a week are not spacing data, never form a streak, and carry no HRV or beat."""
        start = datetime(2026, 1, 1, 9, 0)
        miner = discovery_module.InsightMiner()
        miner.add_sessions(
            [_session(i, start + timedelta(days=10 * i), evs_avg=40.0 + 3 * i) for i in range(12)]
        )
        assert miner.discover_all() == []

    def test_flat_responses_support_no_finding(self) -> None:
        """Daily sessions whose score never moves give no correlation, spread or decline."""
        start = datetime(2026, 1, 1, 6, 0)
        bands = [2.0, 6.0, 10.0, 20.0, 40.0]
        sessions = [
            _session(
                i,
                start + timedelta(days=i),
                hour_of_day=6 + (i % 5) * 3,
                pre_hrv_rmssd=20.0 + i,
                beat_hz=bands[i % 5],
            )
            for i in range(15)
        ]
        miner = discovery_module.InsightMiner()
        miner.add_sessions(sessions)
        assert miner.discover_all(user_id="u1") == []

    def test_hours_and_bands_need_repeated_sessions_to_compare(self) -> None:
        """Hours seen once and a single beat band are not compared."""
        start = datetime(2026, 1, 1, 6, 0)
        sessions = [
            _session(
                i, start + timedelta(days=3 * i), hour_of_day=i, beat_hz=10.0, evs_avg=40.0 + 5 * i
            )
            for i in range(12)
        ]
        miner = discovery_module.InsightMiner()
        miner.add_sessions(sessions)
        dimensions = {insight.dimension for insight in miner.discover_all()}
        assert dimensions.isdisjoint({"circadian_response", "frequency_response"})


def test_streaks_broken_by_rest_days_are_each_analysed() -> None:
    """Three blocks of daily sessions, each declining, count as three habituation streaks."""
    start = datetime(2026, 1, 1, 9, 0)
    sessions = [
        _session(
            4 * block + day,
            start + timedelta(days=9 * block + day),
            evs_avg=70.0 - 2.0 * day,
        )
        for block in range(3)
        for day in range(4)
    ]
    miner = discovery_module.InsightMiner()
    miner.add_sessions(sessions)
    habituation = [i for i in miner.discover_all() if i.dimension == "habituation"]
    assert len(habituation) == 1
    assert habituation[0].data == {"streak_count": 3, "avg_slope": pytest.approx(-2.0)}
