# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session history and prediction features
"""Calculate session features incrementally in chronological order."""

from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo

from fluctara.session_time import as_utc, session_instant


@dataclass
class SessionFeatures:
    """Feature vector for session prediction."""

    user_session_count: int = 0
    protocol_session_count: int = 0
    avg_prior_evs: float = 50.0
    best_prior_evs: float = 50.0
    trend_slope: float = 0.0  # EVS improvement rate over recent sessions
    hour_of_day: int = 12
    is_morning: bool = False
    is_evening: bool = False
    duration_min: float = 30.0
    has_biometric_device: bool = False
    experience_sessions: int = 0
    days_since_last_session: float = 7.0


def _trend(recent: deque[float]) -> float:
    """Fit points per session over the last ten known scores, once three exist."""
    n = len(recent)
    if n < 3:
        return 0.0
    x_mean = (n - 1) / 2.0
    y_mean = sum(recent) / n
    numerator = sum((i - x_mean) * (y - y_mean) for i, y in enumerate(recent))
    # For positions 0 to n - 1 the sum of squared deviations is n(n² - 1) / 12.
    # All terms are exact for this window of at most ten observations.
    denominator = n * (n * n - 1) / 12
    return numerator / denominator


def _account_hour(instant: datetime, zone: tzinfo) -> int:
    """Read the account hour when the local date would fall outside years 1 to 9999."""
    try:
        return instant.astimezone(zone).hour
    except OverflowError:
        # IANA offsets are constant across the first and last two calendar days.
        # Move one day inwards for the clock only. Keep the original UTC interval.
        step = timedelta(days=1 if instant.year == 1 else -1)
        return (instant + step).astimezone(zone).hour


class SessionHistory:
    """Summarise the preceding sessions for one account on one clock.

    Each observation advances the counts and last timestamp. Only a supplied
    score changes the mean, maximum or trend. A snapshot excludes the session
    about to be predicted.
    """

    def __init__(self, zone: tzinfo) -> None:
        """Use one account time zone for the entire replay."""
        self._zone = zone
        self._protocols: Counter[str | None] = Counter()
        self._count = 0
        self._scored = 0
        self._total = 0.0
        self._correction = 0.0
        self._best = 50.0
        self._recent: deque[float] = deque(maxlen=10)
        self._last: datetime | str | None = None

    def observe(
        self, protocol_id: str | None, score: float | None, created_at: datetime | str | None
    ) -> None:
        """Append a session after its own features have been read."""
        self._count += 1
        self._protocols[protocol_id] += 1
        self._last = created_at
        if score is not None:
            self._best = max(self._best, score) if self._scored else score
            self._scored += 1
            self._add_score(score)
            self._recent.append(score)

    def _add_score(self, score: float) -> None:
        """Keep the low bits that Python's batch sum preserves on decimal EVS inputs."""
        # Neumaier summation keeps each update constant-time even on a long history.
        total = self._total + score
        if abs(self._total) >= abs(score):
            self._correction += (self._total - total) + score
        else:
            self._correction += (score - total) + self._total
        self._total = total

    def features(
        self,
        protocol_id: str,
        instant: datetime,
        duration_min: float,
        has_biometric: bool = False,
    ) -> SessionFeatures:
        """Use the account hour for time of day and UTC for elapsed 24-hour periods."""
        now = as_utc(instant)
        hour = _account_hour(now, self._zone)
        last = session_instant(self._last)
        days = 7.0 if last is None else max(0.0, (now - last).total_seconds() / 86400.0)
        return SessionFeatures(
            user_session_count=self._count,
            protocol_session_count=self._protocols[protocol_id],
            avg_prior_evs=(self._total + self._correction) / self._scored if self._scored else 50.0,
            best_prior_evs=self._best,
            trend_slope=_trend(self._recent),
            hour_of_day=hour,
            is_morning=5 <= hour < 12,
            is_evening=hour >= 20,
            duration_min=duration_min,
            has_biometric_device=has_biometric,
            experience_sessions=self._count,
            days_since_last_session=days,
        )
