# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cosmic Ephemeris
"""Apparent geocentric positions against independent references.

The approximate model is checked against Swiss Ephemeris (Moshier, apparent places of the true
equinox of date) over 1800–2200 and in two distant eras, and Chiron against JPL Horizons samples
kept as a fixture, because Swiss Ephemeris needs an asteroid file for it. The JPL-file path runs
real Skyfield code on a DE421 excerpt. The tolerances are the measured worst residuals of the
model, rounded up; they are what the module docstring promises, not a target to loosen.
"""

from __future__ import annotations

import gc
import importlib
import json
import logging
import math
import re
import sys
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from fluctara.cosmic import ephemeris as eph
from fluctara.cosmic import ephemeris_data as data

# Swiss Ephemeris ships no type information; the oracle is used through ``Any``.
swe: Any = importlib.import_module("swisseph")
_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ephemeris"
_KERNEL = _FIXTURES / "de421_2025-12-15_2026-04-15.bsp"
_RUST_DATA = (
    Path(__file__).resolve().parents[2]
    / "fluctara-rs"
    / "crates"
    / "fluctara-analytics"
    / "src"
    / "ephemeris_data.rs"
)

_SWISS_BODIES = {
    "sun": swe.SUN,
    "moon": swe.MOON,
    "mercury": swe.MERCURY,
    "venus": swe.VENUS,
    "mars": swe.MARS,
    "jupiter": swe.JUPITER,
    "saturn": swe.SATURN,
    "uranus": swe.URANUS,
    "neptune": swe.NEPTUNE,
    "pluto": swe.PLUTO,
    "north_node": swe.MEAN_NODE,
}

# Worst longitude residual (arcseconds) and speed residual (degrees/day) against Swiss Ephemeris,
# 1800–2200, measured on 4.9-day steps and rounded up. The Moon's 181″ is mostly the difference
# between the two ΔT models; against JPL Horizons it is 19″ before 2050. Speeds are compared
# away from solar conjunction: within 3° of the Sun, gravitational light deflection gives Swiss
# Ephemeris hour-scale speed spikes (up to 0.019°/day for Neptune in 1838) that the approximate
# model, which leaves deflection out, does not reproduce.
_TOLERANCE_1800_2200: dict[str, tuple[float, float]] = {
    "sun": (55.0, 0.0002),
    "moon": (190.0, 0.003),
    "mercury": (75.0, 0.001),
    "venus": (175.0, 0.001),
    "mars": (490.0, 0.002),
    "jupiter": (700.0, 0.0007),
    "saturn": (1360.0, 0.0007),
    "uranus": (950.0, 0.0003),
    "neptune": (350.0, 0.0001),
    "pluto": (20.0, 0.00005),
    "north_node": (1.0, 0.00003),
}
_NO_DEFLECTION_CHECK = frozenset({"sun", "moon", "north_node"})


@pytest.fixture(autouse=True)
def _reset_ephemeris_caches() -> Any:
    eph.spk_ephemeris.cache_clear()
    eph.engine_positions.cache_clear()
    yield
    eph.spk_ephemeris.cache_clear()
    eph.engine_positions.cache_clear()


def _swiss(body: str, jd_ut: float) -> tuple[float, float]:
    values, _ = swe.calc_ut(jd_ut, _SWISS_BODIES[body], swe.FLG_MOSEPH | swe.FLG_SPEED)
    return values[0], values[3]


def _arcsec(a: float, b: float) -> float:
    return abs(math.remainder(a - b, 360.0)) * 3600.0


# --- Time scales ---


def test_julian_day_of_j2000_and_offsets() -> None:
    assert eph.julian_day_ut(datetime(2000, 1, 1, 12)) == 2451545.0
    assert eph.julian_day_ut(datetime(2000, 1, 1, 12, tzinfo=UTC)) == 2451545.0
    plus_two = timezone(timedelta(hours=2))
    assert eph.julian_day_ut(datetime(2000, 1, 1, 14, tzinfo=plus_two)) == 2451545.0
    half_second = eph.julian_day_ut(datetime(2000, 1, 1, 12, 0, 0, 500_000))
    assert half_second - 2451545.0 == pytest.approx(0.5 / 86400.0, abs=1e-9)


def test_julian_day_does_not_overflow_at_calendar_edges() -> None:
    early = datetime(1, 1, 1, tzinfo=timezone(timedelta(hours=14)))
    late = datetime(9999, 12, 31, 23, 59, tzinfo=timezone(timedelta(hours=-12)))
    assert eph.julian_day_ut(early) == pytest.approx(1721425.5 - 14.0 / 24.0)
    assert eph.julian_day_ut(late) > eph.julian_day_ut(datetime(9999, 12, 31))


def _jd(year: int) -> float:
    return eph.julian_day_ut(datetime(year, 1, 1)) + 182.62


@pytest.mark.parametrize(
    ("year", "expected"),
    [
        # Segment constants at their origin years (NASA GSFC polynomial expressions).
        (0, 10583.6),
        (1000, 1574.2),
        (1600, 120.0),
        (1700, 8.83),
        (1800, 13.72),
        (1860, 7.62),
        (1900, -2.79),
        (1920, 21.20),
        (1950, 29.07),
        (1975, 45.45),
        (2000, 63.86),
    ],
)
def test_delta_t_segment_constants(year: int, expected: float) -> None:
    # January 2 keeps each moment just inside its segment (decimal year = origin + 0.0027).
    jd = eph.julian_day_ut(datetime(year, 1, 2)) if year else 1721059.5
    assert eph.delta_t_seconds(jd) == pytest.approx(expected, abs=0.05)


def test_delta_t_open_ended_and_late_segments() -> None:
    def published(year: float) -> float:
        u = (year - 1820.0) / 100.0
        return -20.0 + 32.0 * u * u

    for jd, year in ((0.0, -4712.0), (3000000.0, 3501.5)):
        decimal_year = 2000.0 + (jd - 2451544.5) / 365.2425
        assert year == pytest.approx(decimal_year, abs=1.0)
        assert eph.delta_t_seconds(jd) == pytest.approx(published(decimal_year), rel=1e-9)
    y2025 = 2000.0 + (_jd(2025) - 2451544.5) / 365.2425
    assert eph.delta_t_seconds(_jd(2025)) == pytest.approx(
        62.92 + 0.32217 * (y2025 - 2000) + 0.005589 * (y2025 - 2000) ** 2, rel=1e-9
    )
    y2100 = 2000.0 + (_jd(2100) - 2451544.5) / 365.2425
    assert eph.delta_t_seconds(_jd(2100)) == pytest.approx(
        published(y2100) - 0.5628 * (2150 - y2100), rel=1e-9
    )


def test_delta_t_agrees_with_skyfield_over_modern_centuries() -> None:
    timescale = importlib.import_module("skyfield.api").load.timescale(builtin=True)
    for year in range(1700, 2021, 20):
        jd = _jd(year)
        skyfield_delta = float(timescale.ut1_jd(jd).delta_t)
        assert eph.delta_t_seconds(jd) == pytest.approx(skyfield_delta, abs=6.0), year


# --- Tables ---


def test_table_parsers_reject_lost_numbers() -> None:
    with pytest.raises(ValueError, match="not a multiple of 4"):
        data.table_rows("1 2 3", 4)
    with pytest.raises(ValueError, match="element table holds 1 rows"):
        data.element_rates("1 2 3 4 5 6")
    with pytest.raises(ValueError, match="mean-anomaly table holds 1 rows"):
        data.mean_anomaly_terms("1 2 3 4")


def test_tables_have_their_published_shapes() -> None:
    assert len(data.ELEMENTS_1800_2050) == len(data.MAJOR_BODIES) == 8
    assert len(data.ELEMENTS_3000BC_3000AD) == 8
    assert set(data.MEAN_ANOMALY_TERMS_3000BC_3000AD) == set(data.MEAN_ANOMALY_BODIES)
    assert len(data.LUNAR_LONGITUDE_DISTANCE_TERMS) == 60
    assert data.LUNAR_LONGITUDE_DISTANCE_TERMS[0] == (0, 0, 1, 0, 6288774, -20905355)
    for table in (data.CHIRON_OSCULATING_ELEMENTS, data.PLUTO_OSCULATING_ELEMENTS):
        epochs = [row.epoch_tdb for row in table]
        assert len(epochs) == 101
        assert epochs == sorted(epochs)
        assert (epochs[0], epochs[-1]) == eph.OSCULATING_SPAN_TDB


def _text_blocks(source: str, pattern: str) -> dict[str, list[str]]:
    return {name: body.split() for name, body in re.findall(pattern, source, flags=re.S | re.M)}


def test_rust_tables_carry_the_same_numbers() -> None:
    python_blocks = _text_blocks(
        Path(data.__file__).read_text(encoding="utf-8"),
        r'^([A-Z0-9_]+) = \w+\(\n    """\n(.*?)"""\n\)',
    )
    rust_blocks = _text_blocks(
        _RUST_DATA.read_text(encoding="utf-8"),
        r'^pub const ([A-Z0-9_]+): &str = "\n(.*?)";',
    )
    assert len(python_blocks) == 6
    assert python_blocks == rust_blocks


# --- Approximate model against Swiss Ephemeris ---


def test_approximate_model_within_measured_residuals_1800_2200() -> None:
    worst = {body: [0.0, 0.0] for body in _TOLERANCE_1800_2200}
    jd = 2378496.5
    while jd < 2524593.5:
        states = eph.approximate_states(jd)
        for body in _TOLERANCE_1800_2200:
            longitude, speed = _swiss(body, jd)
            worst[body][0] = max(worst[body][0], _arcsec(states[body].longitude, longitude))
            elongation = abs(math.remainder(longitude - states["sun"].longitude, 360.0))
            if body in _NO_DEFLECTION_CHECK or elongation >= 3.0:
                worst[body][1] = max(worst[body][1], abs(states[body].speed - speed))
            if abs(speed) > 0.02:
                assert (states[body].speed < 0) is (speed < 0), (body, jd)
        jd += 97.3
    for body, (longitude_limit, speed_limit) in _TOLERANCE_1800_2200.items():
        assert worst[body][0] <= longitude_limit, (body, worst[body])
        assert worst[body][1] <= speed_limit, (body, worst[body])


@pytest.mark.parametrize(
    ("start_year", "limits"),
    [
        (500, {"sun": 40.0, "moon": 120.0, "mars": 260.0, "saturn": 1340.0, "neptune": 400.0}),
        (2600, {"sun": 100.0, "moon": 740.0, "mars": 240.0, "saturn": 1700.0, "neptune": 540.0}),
    ],
)
def test_table_2_serves_distant_eras(start_year: int, limits: dict[str, float]) -> None:
    jd = eph.julian_day_ut(datetime(start_year, 1, 1))
    for step in range(0, 200 * 365, 1733):
        states = eph.approximate_states(jd + step)
        for body, limit in limits.items():
            assert _arcsec(states[body].longitude, _swiss(body, jd + step)[0]) <= limit, body


def test_chiron_within_measured_residual_of_horizons() -> None:
    fixture = json.loads(
        (_FIXTURES / "horizons_chiron_apparent_longitude.json").read_text(encoding="utf-8")
    )
    worst = 0.0
    for moment, longitude in fixture["samples"]:
        jd = eph.julian_day_ut(datetime.fromisoformat(moment))
        chiron = eph.approximate_states(jd, ("chiron",))["chiron"]
        worst = max(worst, _arcsec(chiron.longitude, longitude))
    assert len(fixture["samples"]) == 790
    assert worst <= 105.0


def test_inner_planets_keep_their_elongation_limits() -> None:
    # The heliocentric mean longitudes this model replaced put Mercury 179.8° from the Sun.
    jd = eph.julian_day_ut(datetime(2020, 1, 1))
    retrograde_seen: set[str] = set()
    for day in range(0, 6 * 366, 3):
        states = eph.approximate_states(jd + day)
        sun = states["sun"].longitude
        assert abs(math.remainder(states["mercury"].longitude - sun, 360.0)) < 28.5
        assert abs(math.remainder(states["venus"].longitude - sun, 360.0)) < 47.5
        retrograde_seen.update(body for body, state in states.items() if state.speed < 0)
    assert {"mercury", "venus", "mars", "jupiter", "saturn", "north_node"} <= retrograde_seen


def test_speed_ignores_osculating_epoch_switches() -> None:
    # Midway between two Horizons epochs the element set changes; the central difference must
    # not see that jump (it once produced 0.06°/day of false Pluto speed).
    first, second = data.PLUTO_OSCULATING_ELEMENTS[50], data.PLUTO_OSCULATING_ELEMENTS[51]
    midpoint_tt = (first.epoch_tdb + second.epoch_tdb) / 2.0
    midpoint_ut = midpoint_tt - eph.delta_t_seconds(midpoint_tt) / 86400.0
    for offset in (-eph.SPEED_STEP_DAYS / 2, 0.0, eph.SPEED_STEP_DAYS / 2):
        pluto = eph.approximate_states(midpoint_ut + offset, ("pluto",))["pluto"]
        assert pluto.speed == pytest.approx(_swiss("pluto", midpoint_ut + offset)[1], abs=5e-4)


def test_nearest_elements_clamps_and_breaks_ties_early() -> None:
    table = data.PLUTO_OSCULATING_ELEMENTS
    assert eph._nearest_elements(table, 0.0) is table[0]
    assert eph._nearest_elements(table, 9e9) is table[-1]
    midpoint = (table[3].epoch_tdb + table[4].epoch_tdb) / 2.0
    assert eph._nearest_elements(table, midpoint) is table[3]
    assert eph._nearest_elements(table, midpoint + 1.0) is table[4]


# --- Engine selection and parity ---


def test_engine_function_is_none_without_the_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "fluctara_engine", None)
    assert eph.engine_function("py_all_positions") is None


def test_engine_function_reads_the_installed_module(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = SimpleNamespace(py_all_positions=len)
    monkeypatch.setitem(sys.modules, "fluctara_engine", fake)
    assert eph.engine_function("py_all_positions") is len
    assert eph.engine_function("missing") is None


def _python_backed_engine(calls: list[float]) -> SimpleNamespace:
    def py_all_positions(jd: float) -> list[tuple[str, float, str, float, float]]:
        calls.append(jd)
        states = eph.approximate_states(jd)
        return [(body, state.longitude, "", 0.0, state.speed) for body, state in states.items()]

    return SimpleNamespace(py_all_positions=py_all_positions)


def test_body_states_prefers_a_verified_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[float] = []
    monkeypatch.setitem(sys.modules, "fluctara_engine", _python_backed_engine(calls))
    monkeypatch.setattr(eph, "spk_ephemeris", lambda: None)
    moment = datetime(2026, 2, 1)
    series = eph.body_states([moment])
    assert series.source is eph.EphemerisSource.APPROXIMATE
    assert series.kernel == ""
    assert calls == [eph.ENGINE_CHECK_JD, eph.julian_day_ut(moment)]
    assert series.states[0] == eph.approximate_states(eph.julian_day_ut(moment))


def test_stale_engine_is_refused(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    rows = [(body, 12.5, "aries", 12.5, -0.25) for body in eph.BODIES]
    monkeypatch.setitem(
        sys.modules, "fluctara_engine", SimpleNamespace(py_all_positions=lambda jd: rows)
    )
    with caplog.at_level(logging.ERROR):
        assert eph.engine_positions() is None
    assert "rebuild the engine" in caplog.text


def test_body_states_pure_python_without_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "fluctara_engine", None)
    monkeypatch.setattr(eph, "spk_ephemeris", lambda: None)
    moment = datetime(2026, 1, 1)
    series = eph.body_states([moment])
    assert series.states[0] == eph.approximate_states(eph.julian_day_ut(moment))
    assert eph.body_states([]).states == ()


def test_engine_matches_python_bit_for_bit() -> None:
    engine = pytest.importorskip("fluctara_engine")
    for index in range(400):
        jd = 1721425.5 + index * 3319.7
        rows = {row[0]: row for row in engine.py_all_positions(jd)}
        for body, state in eph.approximate_states(jd).items():
            assert (rows[body][1], rows[body][4]) == (state.longitude, state.speed), (body, jd)
            assert engine.py_planet_longitude(body, jd) == state.longitude
    assert engine.py_planet_longitude("vulcan", 2451545.0) is None


# --- Extrapolation flags ---


def test_extrapolated_bodies_by_source_and_span() -> None:
    inside = [eph.julian_day_ut(datetime(1900, 1, 1)), eph.julian_day_ut(datetime(2100, 1, 1))]
    before = [eph.julian_day_ut(datetime(1700, 1, 1))]
    after_3000 = [eph.julian_day_ut(datetime(3001, 1, 1))]
    approximate, spk = eph.EphemerisSource.APPROXIMATE, eph.EphemerisSource.JPL_SPK
    assert eph.extrapolated_bodies(approximate, []) == ()
    assert eph.extrapolated_bodies(approximate, inside) == ()
    assert eph.extrapolated_bodies(approximate, before) == ("pluto", "chiron")
    assert eph.extrapolated_bodies(spk, before) == ("chiron",)
    assert eph.extrapolated_bodies(approximate, after_3000) == eph.BODIES
    assert eph.extrapolated_bodies(spk, after_3000) == ("chiron",)


def test_body_states_reports_extrapolation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(eph, "spk_ephemeris", lambda: None)
    assert eph.body_states([datetime(1650, 6, 1)]).extrapolated == ("pluto", "chiron")


# --- JPL file through Skyfield ---


def test_spk_states_match_swiss_ephemeris() -> None:
    ephemeris = eph.SpkEphemeris(_KERNEL)
    jds = [eph.julian_day_ut(datetime(2026, 1, 1) + timedelta(days=d)) for d in (0, 17, 45, 90)]
    for jd, states in zip(jds, ephemeris.states(jds), strict=True):
        for body in eph.SPK_BODIES:
            longitude, speed = _swiss(body, jd)
            assert _arcsec(states[body].longitude, longitude) < 10.0, body
            assert states[body].speed == pytest.approx(speed, abs=2e-4), body
        approximate = eph.approximate_states(jd, ("north_node", "chiron"))
        assert states["north_node"] == approximate["north_node"]
        assert states["chiron"] == approximate["chiron"]


def test_spk_observation_details_and_errors() -> None:
    ephemeris = eph.SpkEphemeris(_KERNEL)
    jd = eph.julian_day_ut(datetime(2026, 2, 1))
    moon = ephemeris.observation("moon", jd)
    values, _ = swe.calc_ut(jd, swe.MOON, swe.FLG_MOSEPH | swe.FLG_SPEED)
    assert _arcsec(moon.longitude, values[0]) < 10.0
    assert moon.latitude == pytest.approx(values[1], abs=10.0 / 3600.0)
    assert moon.distance_au == pytest.approx(values[2], rel=1e-4)
    assert 0.0 <= moon.ra_hours < 24.0
    with pytest.raises(KeyError):
        ephemeris.observation("chiron", jd)
    with pytest.raises(eph.range_error()):
        ephemeris.observation("moon", eph.julian_day_ut(datetime(2030, 1, 1)))


def _configure(monkeypatch: pytest.MonkeyPatch, **env: str) -> None:
    for name in (eph.EPHEMERIS_PATH_ENV, eph.EPHEMERIS_CACHE_ENV, eph.EPHEMERIS_DOWNLOAD_ENV):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    eph.spk_ephemeris.cache_clear()


def test_configured_path_prefers_explicit_file(monkeypatch: pytest.MonkeyPatch) -> None:
    _configure(monkeypatch, **{eph.EPHEMERIS_PATH_ENV: "~/kernels/de440s.bsp"})
    assert eph.configured_spk_path() == Path("~/kernels/de440s.bsp").expanduser()
    _configure(monkeypatch, **{eph.EPHEMERIS_CACHE_ENV: "/srv/ephemeris"})
    assert eph.configured_spk_path() == Path("/srv/ephemeris/de421.bsp")
    _configure(monkeypatch)
    assert eph.configured_spk_path() == Path("~/.cgp_ephemeris/de421.bsp").expanduser()


def test_missing_file_is_silent_and_approximate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    _configure(monkeypatch, **{eph.EPHEMERIS_CACHE_ENV: str(tmp_path)})
    with caplog.at_level(logging.WARNING):
        assert eph.spk_ephemeris() is None
    assert caplog.records == []


def test_configured_file_serves_series_inside_coverage(monkeypatch: pytest.MonkeyPatch) -> None:
    _configure(monkeypatch, **{eph.EPHEMERIS_PATH_ENV: str(_KERNEL)})
    series = eph.body_states([datetime(2026, 3, 1, tzinfo=UTC)])
    assert series.source is eph.EphemerisSource.JPL_SPK
    assert series.kernel == _KERNEL.name
    assert series.extrapolated == ()
    outside = eph.body_states([datetime(2026, 3, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC)])
    assert outside.source is eph.EphemerisSource.APPROXIMATE


def test_closing_the_reader_closes_its_kernel_file() -> None:
    """``close()`` releases the JPL file at once and may be called again."""
    reader = eph.SpkEphemeris(_KERNEL)
    kernel_file = reader._kernel.spk.daf.file
    assert not kernel_file.closed
    reader.close()
    assert kernel_file.closed
    reader.close()


def test_a_dropped_reader_closes_its_kernel_file() -> None:
    """A reader that is no longer referenced does not leave its file to the collector."""
    reader = eph.SpkEphemeris(_KERNEL)
    kernel_file = reader._kernel.spk.daf.file
    del reader
    gc.collect()
    assert kernel_file.closed


def test_clearing_the_cache_closes_the_configured_file(monkeypatch: pytest.MonkeyPatch) -> None:
    """Dropping the process-wide reader, as the tests and a reconfiguration do, closes it."""
    _configure(monkeypatch, **{eph.EPHEMERIS_PATH_ENV: str(_KERNEL)})
    reader = eph.spk_ephemeris()
    assert reader is not None
    kernel_file = reader._kernel.spk.daf.file
    del reader
    eph.spk_ephemeris.cache_clear()
    gc.collect()
    assert kernel_file.closed


def test_unusable_file_is_logged_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    junk = tmp_path / "de421.bsp"
    junk.write_bytes(b"not a kernel" * 100)
    _configure(monkeypatch, **{eph.EPHEMERIS_PATH_ENV: str(junk)})
    with caplog.at_level(logging.WARNING):
        assert eph.spk_ephemeris() is None
        assert eph.spk_ephemeris() is None
    assert len(caplog.records) == 1
    assert "unusable" in caplog.records[0].getMessage()


class _Loader:
    """Stands in for ``skyfield.api.Loader``: copies the excerpt instead of fetching."""

    calls: list[tuple[str, str, str]] = []
    fail = False

    def __init__(self, directory: str) -> None:
        self.directory = directory

    def download(self, url: str, filename: str) -> None:
        type(self).calls.append((self.directory, url, filename))
        if type(self).fail:
            raise OSError("network unreachable")
        (Path(self.directory) / filename).write_bytes(_KERNEL.read_bytes())


def test_opt_in_download_lands_in_the_configured_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _Loader.calls, _Loader.fail = [], False
    monkeypatch.setattr(importlib.import_module("skyfield.api"), "Loader", _Loader)
    target = tmp_path / "cache" / "kernel.bsp"
    _configure(
        monkeypatch, **{eph.EPHEMERIS_PATH_ENV: str(target), eph.EPHEMERIS_DOWNLOAD_ENV: "1"}
    )
    ephemeris = eph.spk_ephemeris()
    assert ephemeris is not None
    assert ephemeris.path == target
    assert _Loader.calls == [(str(target.parent), "de421.bsp", "kernel.bsp")]


def test_failed_download_falls_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    _Loader.calls, _Loader.fail = [], True
    monkeypatch.setattr(importlib.import_module("skyfield.api"), "Loader", _Loader)
    _configure(
        monkeypatch,
        **{eph.EPHEMERIS_CACHE_ENV: str(tmp_path), eph.EPHEMERIS_DOWNLOAD_ENV: "1"},
    )
    with caplog.at_level(logging.WARNING):
        assert eph.spk_ephemeris() is None
    assert "network unreachable" in caplog.text
