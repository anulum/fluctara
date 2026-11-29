# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Solar Day & Ultradian BRAC Timing
"""NOAA / Meeus solar-day timing and Kleitman 90-minute ultradian BRAC scheduling.

Computes apparent sunrise, solar noon, and sunset for any calendar date, latitude,
longitude, and IANA time zone using the solar ephemeris of Jean Meeus (*Astronomical
Algorithms*, 2nd ed., chapters 15 and 25) and the standard NOAA apparent zenith angle
of ``90.833°`` (34′ atmospheric refraction plus 16′ solar semi-diameter), anchored to
:func:`fluctara.cosmic.ephemeris.julian_day_ut`.

Also constructs deterministic local-timezone 90-minute Basic Rest-Activity Cycle (BRAC)
focus, recovery, and wind-down blocks (Kleitman 1963, 1982) for personal planning.
This module provides astronomy and transparent time-block planning only; it does not
make medical or diagnostic claims.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fluctara.cosmic.ephemeris import DAYS_PER_CENTURY, J2000_JD, julian_day_ut

SOLAR_APPARENT_ZENITH_DEG = 90.833
"""Standard NOAA / USNO apparent sunrise/sunset zenith angle in degrees."""

BRAC_CYCLE_MINUTES = 90
"""Canonical Kleitman ultradian Basic Rest-Activity Cycle length in minutes."""

BRAC_ACTIVE_MINUTES = 70
"""Focused activity span within each 90-minute BRAC cycle."""

BRAC_RECOVERY_MINUTES = 20
"""Restorative break span within each 90-minute BRAC cycle."""

PRE_SLEEP_WIND_DOWN_MINUTES = 60
"""Pre-sleep wind-down horizon before usual local sleep time."""

SolarRegime = Literal["normal", "polar_day", "polar_night"]
BracPhase = Literal["focus", "recovery", "wind_down"]
SolarWindow = Literal[
    "pre_dawn",
    "morning_light",
    "midday",
    "afternoon",
    "evening_after_sunset",
    "polar_day",
    "polar_night",
    "uncalibrated",
]


@dataclass(frozen=True, slots=True)
class SolarDay:
    """Computed local-timezone solar day events for a geographic location.

    Attributes
    ----------
    day : date
        Local civil calendar date in ``time_zone``.
    time_zone : str
        IANA time zone name.
    latitude_deg : float
        Observer latitude in degrees north ``[-90, 90]``.
    longitude_deg : float
        Observer longitude in degrees east ``[-180, 180]``.
    regime : SolarRegime
        ``"normal"``, ``"polar_day"``, or ``"polar_night"``.
    solar_noon : datetime
        Local-timezone apparent solar transit moment.
    sunrise : datetime | None
        Local-timezone apparent sunrise, or ``None`` during polar day/night.
    sunset : datetime | None
        Local-timezone apparent sunset, or ``None`` during polar day/night.
    daylight_minutes : float
        Daylight duration in minutes (``1440.0`` on polar day, ``0.0`` on polar night).
    declination_deg : float
        Apparent solar declination at solar noon in degrees.
    equation_of_time_minutes : float
        Equation of time at solar noon in minutes.
    """

    day: date
    time_zone: str
    latitude_deg: float
    longitude_deg: float
    regime: SolarRegime
    solar_noon: datetime
    sunrise: datetime | None
    sunset: datetime | None
    daylight_minutes: float
    declination_deg: float
    equation_of_time_minutes: float

    def to_dict(self) -> dict[str, Any]:
        """Serialise this solar day record to JSON-compatible primitives.

        Returns
        -------
        dict[str, Any]
            JSON-ready dictionary with ISO 8601 local timestamps and rounded metrics.
        """
        return {
            "day": self.day.isoformat(),
            "time_zone": self.time_zone,
            "latitude_deg": round(self.latitude_deg, 5),
            "longitude_deg": round(self.longitude_deg, 5),
            "regime": self.regime,
            "solar_noon": self.solar_noon.isoformat(),
            "sunrise": self.sunrise.isoformat() if self.sunrise is not None else None,
            "sunset": self.sunset.isoformat() if self.sunset is not None else None,
            "daylight_minutes": round(self.daylight_minutes, 2),
            "declination_deg": round(self.declination_deg, 4),
            "equation_of_time_minutes": round(self.equation_of_time_minutes, 3),
            "model": "meeus_noaa_zenith_90_833",
        }


@dataclass(frozen=True, slots=True)
class UltradianBlock:
    """One deterministic Kleitman 90-minute BRAC focus, recovery, or wind-down block.

    Attributes
    ----------
    cycle_index : int
        One-based ultradian cycle number (``0`` for the pre-sleep wind-down block).
    phase : BracPhase
        ``"focus"``, ``"recovery"``, or ``"wind_down"``.
    start : datetime
        Local-timezone block start time.
    end : datetime
        Local-timezone block end time.
    duration_minutes : int
        Exact elapsed duration in minutes.
    solar_window : SolarWindow
        Daylight window label relative to :class:`SolarDay` (or ``"uncalibrated"``).
    """

    cycle_index: int
    phase: BracPhase
    start: datetime
    end: datetime
    duration_minutes: int
    solar_window: SolarWindow

    def to_dict(self) -> dict[str, Any]:
        """Serialise this ultradian planning block to JSON-compatible primitives.

        Returns
        -------
        dict[str, Any]
            Dictionary containing ISO timestamps, phase, cycle index, and solar window.
        """
        return {
            "cycle_index": self.cycle_index,
            "phase": self.phase,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "duration_minutes": self.duration_minutes,
            "solar_window": self.solar_window,
        }


def _solar_angles_at_jd(jd: float) -> tuple[float, float]:
    """Compute apparent solar declination (rad) and equation of time (min) at a Julian Day.

    Follows Meeus (*Astronomical Algorithms*, 2nd ed., Ch. 25) and the NOAA Solar
    Calculation equations.

    Parameters
    ----------
    jd : float
        Julian Day in Universal Time.

    Returns
    -------
    tuple[float, float]
        ``(declination_rad, equation_of_time_minutes)``.
    """
    t = (jd - J2000_JD) / DAYS_PER_CENTURY
    geom_mean_lon = (280.46646 + t * (36000.76983 + 0.0003032 * t)) % 360.0
    geom_mean_anom = 357.52911 + t * (35999.05029 - 0.0001537 * t)
    eccent = 0.016708634 - t * (0.000042037 + 0.0000001267 * t)

    m_rad = math.radians(geom_mean_anom)
    l0_rad = math.radians(geom_mean_lon)
    eq_center = (
        math.sin(m_rad) * (1.914602 - t * (0.004817 + 0.000014 * t))
        + math.sin(2.0 * m_rad) * (0.019993 - 0.000101 * t)
        + math.sin(3.0 * m_rad) * 0.000289
    )
    true_lon = geom_mean_lon + eq_center
    omega_rad = math.radians(125.04 - 1934.136 * t)
    app_lon_rad = math.radians(true_lon - 0.00569 - 0.00478 * math.sin(omega_rad))

    mean_obliq = (
        23.0 + (26.0 + (21.448 - t * (46.815 + t * (0.00059 - t * 0.001813))) / 60.0) / 60.0
    )
    obliq_rad = math.radians(mean_obliq + 0.00256 * math.cos(omega_rad))

    decl_rad = math.asin(max(-1.0, min(1.0, math.sin(obliq_rad) * math.sin(app_lon_rad))))

    y = math.tan(obliq_rad * 0.5) ** 2
    eq_time_rad = (
        y * math.sin(2.0 * l0_rad)
        - 2.0 * eccent * math.sin(m_rad)
        + 4.0 * eccent * y * math.sin(m_rad) * math.cos(2.0 * l0_rad)
        - 0.5 * y * y * math.sin(4.0 * l0_rad)
        - 1.25 * eccent * eccent * math.sin(2.0 * m_rad)
    )
    eq_time_min = 4.0 * math.degrees(eq_time_rad)
    return decl_rad, eq_time_min


def _hour_angle_deg(latitude_deg: float, decl_rad: float) -> tuple[SolarRegime, float]:
    """Solve the sunrise/sunset hour angle in degrees or identify polar day/night."""
    lat_rad = math.radians(latitude_deg)
    cos_lat = math.cos(lat_rad)
    cos_decl = math.cos(decl_rad)
    cos_zenith = math.cos(math.radians(SOLAR_APPARENT_ZENITH_DEG))
    denom = cos_lat * cos_decl
    if abs(denom) < 1e-12:
        # Observer at geographic pole: sun altitude equals sign(lat) * decl.
        alt_deg = math.degrees(decl_rad) if latitude_deg >= 0.0 else -math.degrees(decl_rad)
        return (
            "polar_day" if alt_deg >= -(SOLAR_APPARENT_ZENITH_DEG - 90.0) else "polar_night",
            0.0,
        )
    cos_ha = (cos_zenith - math.sin(lat_rad) * math.sin(decl_rad)) / denom
    if cos_ha < -1.0:
        return ("polar_day", 180.0)
    if cos_ha > 1.0:
        return ("polar_night", 0.0)
    return ("normal", math.degrees(math.acos(cos_ha)))


def compute_solar_day(
    day: date,
    latitude_deg: float,
    longitude_deg: float,
    time_zone: str | ZoneInfo,
) -> SolarDay:
    """Compute apparent sunrise, solar noon, and sunset for a local civil date.

    Parameters
    ----------
    day : date
        Local civil date in ``time_zone``.
    latitude_deg : float
        Observer latitude in degrees north ``[-90, 90]``.
    longitude_deg : float
        Observer longitude in degrees east ``[-180, 180]``.
    time_zone : str | ZoneInfo
        IANA time zone name or :class:`zoneinfo.ZoneInfo`.

    Returns
    -------
    SolarDay
        Computed local-timezone solar day events and polar regime metadata.

    Raises
    ------
    ValueError
        If ``latitude_deg`` or ``longitude_deg`` is non-finite or out of bounds.
    """
    if not math.isfinite(latitude_deg) or latitude_deg < -90.0 or latitude_deg > 90.0:
        raise ValueError("latitude_deg must be finite and within [-90, 90]")
    if not math.isfinite(longitude_deg) or longitude_deg < -180.0 or longitude_deg > 180.0:
        raise ValueError("longitude_deg must be finite and within [-180, 180]")
    zone = ZoneInfo(time_zone) if isinstance(time_zone, str) else time_zone

    # Start from local noon converted to UTC so solar transit lands on the requested local day.
    local_noon_ref = datetime(day.year, day.month, day.day, 12, 0, tzinfo=zone)
    utc_ref = local_noon_ref.astimezone(UTC)
    utc_midnight = datetime(utc_ref.year, utc_ref.month, utc_ref.day, 0, 0, tzinfo=UTC)

    # First-pass transit estimate, shifted by whole days if needed to match local civil date.
    jd_est = julian_day_ut(utc_ref)
    decl_rad, eq_time = _solar_angles_at_jd(jd_est)
    noon_utc_min = 720.0 - 4.0 * longitude_deg - eq_time
    noon_utc = utc_midnight + timedelta(minutes=noon_utc_min)
    while noon_utc.astimezone(zone).date() < day:
        utc_midnight += timedelta(days=1)
        noon_utc += timedelta(days=1)
    while noon_utc.astimezone(zone).date() > day:
        utc_midnight -= timedelta(days=1)
        noon_utc -= timedelta(days=1)

    # Two refinement passes at the actual transit Julian Day (< 1 second residual).
    for _ in range(2):
        decl_rad, eq_time = _solar_angles_at_jd(julian_day_ut(noon_utc))
        noon_utc_min = 720.0 - 4.0 * longitude_deg - eq_time
        noon_utc = utc_midnight + timedelta(minutes=noon_utc_min)

    regime, ha_deg = _hour_angle_deg(latitude_deg, decl_rad)
    if regime == "polar_day":
        return SolarDay(
            day=day,
            time_zone=zone.key,
            latitude_deg=latitude_deg,
            longitude_deg=longitude_deg,
            regime="polar_day",
            solar_noon=noon_utc.astimezone(zone),
            sunrise=None,
            sunset=None,
            daylight_minutes=1440.0,
            declination_deg=math.degrees(decl_rad),
            equation_of_time_minutes=eq_time,
        )
    if regime == "polar_night":
        return SolarDay(
            day=day,
            time_zone=zone.key,
            latitude_deg=latitude_deg,
            longitude_deg=longitude_deg,
            regime="polar_night",
            solar_noon=noon_utc.astimezone(zone),
            sunrise=None,
            sunset=None,
            daylight_minutes=0.0,
            declination_deg=math.degrees(decl_rad),
            equation_of_time_minutes=eq_time,
        )

    # Refine sunrise and sunset individually at their respective solar declinations.
    rise_utc = noon_utc - timedelta(minutes=4.0 * ha_deg)
    set_utc = noon_utc + timedelta(minutes=4.0 * ha_deg)
    for _ in range(2):
        r_decl, r_eq = _solar_angles_at_jd(julian_day_ut(rise_utc))
        r_regime, r_ha = _hour_angle_deg(latitude_deg, r_decl)
        if r_regime == "normal":
            rise_utc = utc_midnight + timedelta(minutes=720.0 - 4.0 * (longitude_deg + r_ha) - r_eq)
        s_decl, s_eq = _solar_angles_at_jd(julian_day_ut(set_utc))
        s_regime, s_ha = _hour_angle_deg(latitude_deg, s_decl)
        if s_regime == "normal":
            set_utc = utc_midnight + timedelta(minutes=720.0 - 4.0 * (longitude_deg - s_ha) - s_eq)

    daylight_min = max(0.0, (set_utc - rise_utc).total_seconds() / 60.0)
    return SolarDay(
        day=day,
        time_zone=zone.key,
        latitude_deg=latitude_deg,
        longitude_deg=longitude_deg,
        regime="normal",
        solar_noon=noon_utc.astimezone(zone),
        sunrise=rise_utc.astimezone(zone),
        sunset=set_utc.astimezone(zone),
        daylight_minutes=daylight_min,
        declination_deg=math.degrees(decl_rad),
        equation_of_time_minutes=eq_time,
    )


def _solar_window_for_moment(moment: datetime, solar: SolarDay | None) -> SolarWindow:
    """Classify a local moment against sunrise, solar noon, and sunset."""
    if solar is None:
        return "uncalibrated"
    if solar.regime == "polar_day":
        return "polar_day"
    if solar.regime == "polar_night":
        return "polar_night"
    assert solar.sunrise is not None and solar.sunset is not None
    if moment < solar.sunrise:
        return "pre_dawn"
    if moment < solar.sunrise + timedelta(hours=3):
        return "morning_light"
    if moment < solar.solar_noon + timedelta(hours=1, minutes=30):
        return "midday"
    if moment < solar.sunset:
        return "afternoon"
    return "evening_after_sunset"


def _local_wall_exists(day: date, clock: time, zone: ZoneInfo) -> datetime | None:
    """Return an aware local datetime when ``clock`` exists on ``day`` in ``zone``, else ``None``.

    Skips nonexistent wall times during a spring-forward DST jump rather than silently
    shifting them, matching :func:`fluctara.scheduling.audio_schedule._local`.
    """
    candidate = datetime.combine(day, clock, tzinfo=zone)
    if candidate.astimezone(UTC).astimezone(zone).replace(tzinfo=None) != datetime.combine(
        day, clock
    ):
        return None
    return candidate


def build_brac_ultradian_day(
    day: date,
    time_zone: str | ZoneInfo,
    wake_time: time,
    sleep_time: time,
    solar_day: SolarDay | None = None,
    *,
    solar_day_lookup: Callable[[date], SolarDay] | None = None,
) -> list[UltradianBlock]:
    """Generate deterministic Kleitman 90-minute BRAC focus/recovery/wind-down blocks.

    Skips days whose saved ``wake_time`` or ``sleep_time`` falls in a nonexistent
    spring-forward DST gap (matching :mod:`fluctara.scheduling.audio_schedule`), and
    uses UTC-epoch stepping converted back into ``time_zone`` so autumn fold
    transitions preserve exact elapsed durations. Each block's ``solar_window`` is
    classified against the solar record for that block's own local start date so
    night shifts that cross midnight transition cleanly into ``pre_dawn`` and
    ``morning_light`` on the following civil date.

    Parameters
    ----------
    day : date
        Local civil date starting the waking span.
    time_zone : str | ZoneInfo
        IANA time zone name or :class:`zoneinfo.ZoneInfo`.
    wake_time : time
        Local wall wake time.
    sleep_time : time
        Local wall sleep time (rolls onto ``day + 1`` when ``sleep_time <= wake_time``).
    solar_day : SolarDay | None
        Optional :class:`SolarDay` for ``day``; supplies coordinates when computing
        post-midnight local dates if ``solar_day_lookup`` is omitted.
    solar_day_lookup : Callable[[date], SolarDay] | None
        Optional per-date lookup returning the :class:`SolarDay` for any local date
        spanned by the shift (including spillover after the final day of a week).

    Returns
    -------
    list[UltradianBlock]
        Ordered local-timezone focus, recovery, and pre-sleep wind-down blocks.
    """
    zone = ZoneInfo(time_zone) if isinstance(time_zone, str) else time_zone
    wake_dt = _local_wall_exists(day, wake_time, zone)
    sleep_date = day + timedelta(days=1 if sleep_time <= wake_time else 0)
    sleep_dt = _local_wall_exists(sleep_date, sleep_time, zone)
    if wake_dt is None or sleep_dt is None:
        return []

    wake_utc = wake_dt.astimezone(UTC)
    sleep_utc = sleep_dt.astimezone(UTC)
    total_wake_min = int((sleep_utc - wake_utc).total_seconds() // 60)
    if total_wake_min <= 0:
        return []

    solar_by_date: dict[date, SolarDay] = {}
    if solar_day is not None:
        solar_by_date[solar_day.day] = solar_day

    def _solar_for_block(local_start: datetime) -> SolarDay | None:
        local_day = local_start.date()
        cached = solar_by_date.get(local_day)
        if cached is not None:
            return cached
        if solar_day_lookup is not None:
            resolved = solar_day_lookup(local_day)
            solar_by_date[local_day] = resolved
            return resolved
        if solar_day is None:
            return None
        resolved = compute_solar_day(
            local_day,
            solar_day.latitude_deg,
            solar_day.longitude_deg,
            zone,
        )
        solar_by_date[local_day] = resolved
        return resolved

    wind_down_start_utc = max(wake_utc, sleep_utc - timedelta(minutes=PRE_SLEEP_WIND_DOWN_MINUTES))
    blocks: list[UltradianBlock] = []
    cursor = wake_utc
    cycle = 1
    while cursor < wind_down_start_utc:
        focus_end = min(cursor + timedelta(minutes=BRAC_ACTIVE_MINUTES), wind_down_start_utc)
        focus_dur = int((focus_end - cursor).total_seconds() // 60)
        if focus_dur >= 15:
            local_start = cursor.astimezone(zone)
            local_end = focus_end.astimezone(zone)
            blocks.append(
                UltradianBlock(
                    cycle_index=cycle,
                    phase="focus",
                    start=local_start,
                    end=local_end,
                    duration_minutes=focus_dur,
                    solar_window=_solar_window_for_moment(
                        local_start, _solar_for_block(local_start)
                    ),
                )
            )
        cursor = focus_end
        if cursor >= wind_down_start_utc:
            break
        rec_end = min(cursor + timedelta(minutes=BRAC_RECOVERY_MINUTES), wind_down_start_utc)
        rec_dur = int((rec_end - cursor).total_seconds() // 60)
        if rec_dur >= 10:
            local_start = cursor.astimezone(zone)
            local_end = rec_end.astimezone(zone)
            blocks.append(
                UltradianBlock(
                    cycle_index=cycle,
                    phase="recovery",
                    start=local_start,
                    end=local_end,
                    duration_minutes=rec_dur,
                    solar_window=_solar_window_for_moment(
                        local_start, _solar_for_block(local_start)
                    ),
                )
            )
        cursor = rec_end
        cycle += 1

    wind_dur = int((sleep_utc - wind_down_start_utc).total_seconds() // 60)
    if wind_dur >= 15:
        local_start = wind_down_start_utc.astimezone(zone)
        local_end = sleep_utc.astimezone(zone)
        blocks.append(
            UltradianBlock(
                cycle_index=0,
                phase="wind_down",
                start=local_start,
                end=local_end,
                duration_minutes=wind_dur,
                solar_window=_solar_window_for_moment(local_start, _solar_for_block(local_start)),
            )
        )
    return blocks
