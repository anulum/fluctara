<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — cosmic ephemeris API documentation
-->

# COSMIC Ephemeris

Every chart, transit, return, lunation scan and realtime position in the COSMIC surfaces reads body positions from `fluctara.cosmic.ephemeris`. The positions are astronomy. What the product derives from them — signs, aspects, houses, dignities, entrainment or audio profiles — is cultural tradition or openly speculative, unvalidated exploration. It is never presented as evidence-based science and must not inform clinical decisions.

## What a position is

A longitude is the apparent geocentric ecliptic longitude referred to the true equinox of date: the tropical zodiac, as a chart reader expects it. Speed is that longitude's rate in degrees per day, and a negative speed is retrograde motion. A naive datetime is read as UTC; an aware datetime is converted by its offset.

Until 2026-09-14 the module took heliocentric mean longitudes for geocentric positions. Mercury appeared up to 179.8° from the Sun (the real limit is about 28°), Venus up to 179.9° (about 47°), and no planet was ever retrograde. Charts, aspects and scans computed before that date carry those errors.

## Sources

**JPL development ephemeris.** When an SPK file is present, Skyfield observes the Sun, Moon and planets from the Earth with light time, aberration, gravitational deflection, precession and nutation. The file is found at `FLUCTARA_SKYFIELD_EPHEMERIS`, or as `de421.bsp` inside `FLUCTARA_SKYFIELD_CACHE` (default `~/.cgp_ephemeris`). Against JPL Horizons apparent longitudes sampled every 37 days over 1900–2052, DE421 through this path is within 1.2″ for the Sun and planets and 1.8″ for the Moon, and DE440s within 0.6″ and 1.7″. DE421 covers 1899-07-29 to 2053-10-09, DE440s 1849-12-26 to 2150-01-22. After 2052 the difference grows because the rotation of the Earth can only be predicted: by 2149 it is 47″ for the Moon and at most 6.7″ for the others. DE430, DE440 and DE441 leave out the centre of Mars. The barycentre of Mars and its moons, a few centimetres away, stands in for it. A request whose moments fall outside the file is answered entirely by the approximate model, so one response never mixes sources. The server downloads nothing while serving requests unless `FLUCTARA_ENABLE_SKYFIELD_DOWNLOAD=1`.

**Approximate model.** Used without the file, or outside its coverage:

- planets from the JPL approximate Keplerian elements of E. M. Standish (Table 1 for 1800–2050, Tables 2a and 2b otherwise), with the Earth taken as the Earth–Moon barycentre less the lunar offset;
- the Moon from the ELP-2000/82 longitude and distance series in Meeus, *Astronomical Algorithms*, chapter 47;
- Pluto and Chiron from JPL Horizons osculating elements every four years, 1800–2200, propagated as two-body orbits from the nearest epoch;
- light time, annual aberration, IAU 1976 precession, the four largest IAU 1980 nutation terms, and ΔT from the Espenak–Meeus polynomials.

Chiron is absent from the JPL planetary files, and the lunar node is a defined point rather than a body, so both always come from the approximate model. The node is the mean ascending node with nutation added.

Worst residuals of the approximate model against JPL Horizons, sampled every 37 days over 1800–2200:

| Body    | Worst residual            | Body    | Worst residual |
|---------|---------------------------|---------|----------------|
| Sun     | 53″                       | Jupiter | 694″           |
| Moon    | 19″ to 2050, 237″ by 2200 | Saturn  | 1343″          |
| Mercury | 55″                       | Uranus  | 944″           |
| Venus   | 155″                      | Neptune | 343″           |
| Mars    | 480″                      | Pluto   | 18″            |
| Chiron  | 104″                      |         |                |

The largest, Saturn's 1343″, is 0.37°. Outside 1800–2200 the Pluto and Chiron orbits are extrapolated from the end epochs and degrade quickly: Pluto is 8.7° off around AD 600. The planetary tables are published as valid for 3000 BC–AD 3000.

The compiled engine (`fluctara_engine.py_all_positions`) implements the same approximate model and returns identical numbers. On first use in each process the Python side compares one engine result with its own computation. An engine built from older sources fails that check, is logged, and is not used.

## Provenance in responses

Chart payloads (`POST /api/v1/cosmic/chart`, `POST /api/v1/cgp/temporal/natal-chart` and the charts inside progressions), returns and the realtime position, lunar, aspect and bundle routes carry an `ephemeris` object:

```json
{"source": "approximate", "kernel": "", "extrapolated_bodies": []}
```

`source` is `jpl_spk` or `approximate`. `kernel` names the SPK file when one served the request. `extrapolated_bodies` lists every body served outside the span its model is validated for: Pluto and Chiron outside 1800–2200 (only Chiron when a JPL file is in use), and every body after AD 3000. `GET /api/v1/cgp/realtime/status` reports the source currently configured (`method`), the kernel and its state (`kernel_state`).

## Derived results

- **Aspects** are computed from the positions the chart shows. `applying` means the orb is shrinking at that moment, judged from both bodies' real daily motion, including across 0°/360° and near 180°.
- **Fixed stars** are tabulated at the J2000 equinox from SIMBAD positions with proper motion and precessed to the chart's moment, so they share the chart's equinox. Stellar proper motion after J2000 is ignored; for Arcturus, the fastest of them, that is 0.064° per century.
- **Returns** scan from one step after the birth moment. Earlier, the birth moment itself matched with orb 0 and was reported as the return.
- **Significant dates** report new moons as minima of the Sun–Moon separation and full moons as minima of its distance from 180°. Earlier, full moons were never reported.

## Observatory routes

All moments are ISO 8601 datetimes with a UTC offset, between 1000-01-01 and 2999-12-31. A time without an offset is rejected with 422, so a birth time cannot silently lose its time zone. Every response carries the `ephemeris` record and the experimental disclaimer.

| Method | Path | Returns |
|--------|------|---------|
| GET | `/api/v1/cosmic/sky?at=&latitude=&longitude=&house_system=&include_minor=` | Snapshot at `at` (default now). Includes every body's longitude, sign, speed, retrograde state and traditional dignity (none for the node and Chiron), plus aspects, patterns, lunar phase and fixed-star contacts. With a place (`latitude` and `longitude` together), also the Ascendant, Midheaven, houses (`whole_sign`, `equal` or `placidus`), each body's house and the Arabic Parts. |
| POST | `/api/v1/cosmic/natal` | The same snapshot for `{moment, latitude, longitude, house_system = "placidus", include_minor}`. |
| POST | `/api/v1/cosmic/natal/transits` | Contacts from the bodies at `transit_moment` to the natal bodies (`orb_factor` 0–2). Carries the ephemeris records of both moments. |
| GET | `/api/v1/cosmic/lunations?start=&days=` | New moons, first quarters, full moons and last quarters over 1–366 days. Each is solved by Newton steps on the Moon's elongation. |

Each body in a sky or natal response also carries a `record` using the existing
`fluctara.cosmic-record.v1` schema. Transit responses carry `natal_records` and
`transit_records` for all chart bodies, not only those forming a contact. These
records bind the computed longitude to its UTC instant, source ID, kernel name
where applicable, Earth-centre observer, generation time and calculation path.
The SPK source applies only to bodies actually served by the file; Chiron and
the mean lunar node retain the approximate source even in an SPK-backed chart.
The coordinate kind is `ecliptic_longitude`: the solver does **not** supply
latitude or a calibrated per-body numerical uncertainty, so both remain absent
or explicitly unknown. A geographic chart place affects houses and angles, not
the geocentric body positions. The transformation step describes the calculation
performed; it is not an additional measured coordinate. The existing top-level
`ephemeris` object remains for older consumers. A generated-at time describes
the response calculation, not when the JPL source file was retrieved or updated.

### Polar observers

Within the polar circles (|latitude| ≥ 90° − 23.4393° ≈ 66.56°) some ecliptic degrees never rise or set, so Placidus houses do not exist. A Placidus request there uses Porphyry houses, as Swiss Ephemeris does: `place.house_system` is `porphyry` and `place.requested_house_system` stays `placidus` (on `POST /api/v1/cosmic/chart`, `house_system` and `requested_house_system`). The horizon formula can return the setting point there, so the Ascendant is kept within 180° after the Midheaven, again as Swiss Ephemeris does. Ascendants and Porphyry cusps agree with Swiss Ephemeris within 0.05° at latitudes ±66.6°, ±70°, 78.22°, −77.85°, ±89.9° and at both poles.

Until 2026-09-14 southern polar charts had the Ascendant 180° wrong (−70°: 305° instead of 125°), and Placidus cusps within the polar circles came out of order and repeated. `POST /api/v1/cosmic/chart` and `/api/v1/cosmic/transits` also accepted latitudes and longitudes off the globe; they now answer 422.

The lunar phase's illumination is `(1 − cos elongation) / 2`, which ignores the Moon's latitude. Lunation times agree with Skyfield's almanac on DE421 within 1 second through the JPL file, and within about 45 seconds through the approximate model.

In the provenance catalogue (`/api/v1/cosmic/catalogue/provenance/sources`), the computed-ephemeris layer lists the two sources above. It used to appear as an unconfigured, blocked provider. It has no static records, because positions are computed per request and each response carries its own record.

## Deep-sky catalogue sources

The deep-sky catalogue (`/api/v1/cosmic/catalogue/*`) and the `/api/v3/cosmic` compatibility tables share one set of positions, checked on 2026-09-14:

- Equatorial J2000 coordinates and V magnitudes from SIMBAD; clusters at their SIMBAD centres; the Great Attractor at its core, the Norma Cluster ACO 3627 (Kraan-Korteweg et al., *Nature* 379, 519, 1996); the Shapley Supercluster at its core cluster ACO 3558; galactic poles and anticentre from the IAU galactic frame. The Laniakea barycentre has no SIMBAD position and is unverified.
- Distances from parallaxes better than 5 %; the seven Pleiades at the cluster's Gaia distance (443 light years); other distances from the literature values already in the catalogue.
- Pulsar timing from the ATNF Pulsar Catalogue v2.6.1.
- `zodiac_tradition` is the J2000 tropical position computed from the coordinates, as `26° Sagittarius`.

Galactic coordinates follow Reid & Brunthaler (2004): north galactic pole at RA 192.859508°, Dec +27.128336°, and the north celestial pole at galactic longitude 122.932°. Until 2026-09-14 the conversion left that longitude out, putting Sagittarius A* at 57° instead of 359.94°. The lean body list of `/api/v1/cosmic/bodies` and the alignment routes reads its positions from the same catalogue.

The compatibility tables' ecliptic longitudes are those J2000 positions rounded to 0.01°. Until 2026-09-14 both sets were typed by hand: the Great Attractor stood 28° from any published position, the Crab pulsar's frequency was 1 % off, zodiac labels were up to 26° wrong and compatibility longitudes up to 300° wrong. The reference values are stored in `tests/fixtures/cosmic/catalogue_sources_2026-09-14.json`.

## CGP score helpers

`GET /api/v1/cgp/score`, `/temporal` and `/transits` read the same positions. The score, its harmony and tension weights and the protocol mapped to each aspect are speculative design carried over from the predecessor application. `dominant_element` is the element of the dominant body's modern domicile (`unassigned` for the lunar node and Chiron). `fluctara.cosmic.cgp.planetary_frequency_hz` transposes `1 / period` by whole octaves into 100–1000 Hz (a sidereal year gives 136.10 Hz), the same with and without the compiled engine.

The period is measured in days. Its seconds must be finite and positive, with a finite reciprocal. The Python facade raises `ValueError` for invalid seconds or reciprocal overflow before selecting a backend; native Rust and the raw compiled export return NaN. Representable subnormal seconds with a finite reciprocal remain valid. The mapping is arithmetic, not a planetary emission or a biological effect.

## CGP modulation and cosmic context

`GET /api/v1/cgp/modulation`, `/cosmic-context`, `/ccw-modulation` and `/alignments` are exploratory mappings from
the sky and from measured space weather to carrier and beat adjustments. No physiological effect of them has been shown.

**Sources.** Only measured inputs enter them:

- **Kp and the solar wind** come from the shared NOAA SWPC observation, the same one `/api/v1/spaceweather/current`
  returns. It reads only the rows of the spacecraft NOAA marks as operational and refuses observations older than
  2 h.
- **F10.7 and the sunspot number** come from the monthly solar-cycle product, read only when
  `FLUCTARA_SPACEWEATHER_LIVE` is set.
- **The seismic index** normally comes from the USGS day feed. Only finite
  numeric magnitudes count. A catalogue with no usable magnitudes leaves
  the index unset. The index combines the largest magnitude with the
  number of valid events in the feed. It does not estimate local risk.

**Without a measurement:**

- the quantity is `null`, `space_weather.unavailable` names why, and `last_observed` gives the time and age of the last
  measurement the process saw;
- its influence is absent, its alignment is `null`, and a warning says no geomagnetic modulation was applied;
- the space-weather multiplier is neutral (1.0).

**Other inputs.** The built-in space-weather feeds provide no Schumann
resonance, IMF Bz, Dst, ap index or particle and X-ray fluxes. These fields
remain `null` in the space-weather record.

The combined context can use a separate JSON source configured through
`FLUCTARA_BABYLON_COSMIC_URL`. A nonempty object takes precedence over
the USGS catalogue. Omitted measurements stay unset or retain their
space-weather values. A reported `schumann_frequency` in hertz can
contribute to the combined context without changing the space-weather
record. An empty object, failed request or non-object response falls
back to USGS.

**Earlier versions** substituted fixed values when NOAA failed: Kp 2, F10.7 100, sunspot 50, wind 400 km/s at
5 cm⁻³, Bz 0 and seismic 0.1. They also modelled a Schumann frequency from Kp and the time of day, and read
solar-wind rows from inactive spacecraft.

## Reusing a cosmic observation

The context timestamp identifies the sky snapshot. Consecutive requests
can reuse that snapshot for up to a minute while reading newer world-state
values. To compare two audio settings against exactly the same inputs,
collect once and reuse the context.

```python
from fluctara.cosmic.babylon_integration import get_cgp_babylon_integration


async def compare_carriers():
    integration = get_cgp_babylon_integration()
    context = await integration.get_cosmic_context()
    return [integration.modulation_from_context(context, base_carrier=hz) for hz in (432.0, 440.0)]
```

With an existing `CGPRealtimeData` and `BabylonWorldState`, call
`integration.context_from_snapshot(sky, world_state)` to rebuild the
context without any feed requests. To examine a selection of contributions
in isolation, use `integration.context_from_influences(selected, sky.timestamp)`.
The selection has no source records. Its warnings reflect only those
contributions. The derived settings are exploratory.

## Operating the JPL file

Without the file the approximate model serves. To provide it, download one of these files from `https://ssd.jpl.nasa.gov/ftp/eph/planets/bsp/`:

| File | Size in bytes | SHA-256 | Fetched |
|---|---|---|---|
| `de440s.bsp` | 32 726 016 | `c1c7feeab882263fc493a9d5a5b2ddd71b54826cdf65d8d17a76126b260a49f2` | 2026-12-31 |
| `de421.bsp` | 16 788 480 | `a20a7139da04cbc462454634918e9a9ca69127044e2cc9d4f9c16e238d2deedc` | 2026-09-14 |

Place it on the server outside `/home`, which the service cannot read. Set `FLUCTARA_SKYFIELD_EPHEMERIS` to its path and `FLUCTARA_SKYFIELD_EPHEMERIS_SHA256` to its digest. The server compares the digest once per process, when the first position is asked for. A file that is named and missing, that cannot be opened or that has another digest is logged once as an error, and the approximate model serves in its place. `GET /api/v1/cgp/realtime/status` then answers `kernel_state` `unusable`; it is `in_use` when the file serves and `absent` when none is installed.

## Python API

::: fluctara.cosmic.ephemeris

::: fluctara.cosmic.sky

## Solar day timing (`fluctara.cosmic.solar_day`)

`fluctara.cosmic.solar_day.compute_solar_day` computes apparent local sunrise, solar noon, sunset, daylight duration, and polar day/night regimes on top of `julian_day_ut` using the Meeus (*Astronomical Algorithms*, Ch. 15 & 25) / NOAA `90.833°` apparent horizon zenith equations. `build_brac_ultradian_day` pairs those daylight windows with DST-safe Kleitman 90-minute BRAC planning blocks.

## Standalone CGP transit compatibility (`/api/v2/cgp-enhanced`)

`/api/v2/cgp-enhanced/*` (`src/fluctara/api/v1/cgpenhancedcompat.py`) is a
closed-form cultural-tradition compatibility surface carrying
`TRADITION_DISCLAIMER`, with no ephemeris calculation or physiological claim.
Planet (`sun` to `pluto`) and aspect (`conjunction`, `sextile`, `square`,
`trine`, `opposition`, `quincunx`) path parameters are trimmed and matched
case-insensitively, returning HTTP 400 when unrecognised and HTTP 404 on
`/retrograde/sun` and `/retrograde/moon` because luminaries have no retrograde
catalogue entry. `POST /api/v2/cgp-enhanced/daily-forecast` forbids unknown
fields, requires strict JSON types and finite `transits` values, and filters
`current_retrogrades` to deduplicated retrograde-capable planets (`mercury` to
`pluto`). Catalogue endpoints return detached deep copies of the static tables.
