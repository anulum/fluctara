// SPDX-License-Identifier: AGPL-3.0-or-later
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// Fluctara — Astrology Ephemeris

//! Chart positions, aspects, ascendant and coordinate conversions.
//!
//! Body positions come from [`crate::ephemeris`]: apparent geocentric longitudes of date with real
//! speeds, so retrograde motion and the Sun's elongation limits of Mercury and Venus are
//! reproduced. Orbital mechanics are astronomy; astrological interpretation is cultural tradition,
//! not evidence-based science.

use crate::ephemeris;

const J2000: f64 = 2451545.0;
const OBLIQUITY: f64 = 23.4393;

/// Aspect definitions: (name, angle, orb).
const ASPECTS: &[(&str, f64, f64)] = &[
    ("conjunction", 0.0, 8.0),
    ("opposition", 180.0, 8.0),
    ("trine", 120.0, 8.0),
    ("square", 90.0, 7.0),
    ("sextile", 60.0, 6.0),
    ("quincunx", 150.0, 3.0),
    ("semisextile", 30.0, 2.0),
];

const SIGNS: &[&str] = &[
    "aries",
    "taurus",
    "gemini",
    "cancer",
    "leo",
    "virgo",
    "libra",
    "scorpio",
    "sagittarius",
    "capricorn",
    "aquarius",
    "pisces",
];

/// Julian Day Number from (year, month, day, hour, minute, second).
pub fn julian_day(year: i32, month: u32, day: u32, hour: u32, minute: u32, second: u32) -> f64 {
    let (y, m) = if month <= 2 {
        (year - 1, month + 12)
    } else {
        (year, month)
    };
    let a = y / 100;
    let b = 2 - a + a / 4;
    let day_frac = (hour as f64 + minute as f64 / 60.0 + second as f64 / 3600.0) / 24.0;
    (365.25 * (y + 4716) as f64) as i64 as f64
        + (30.6001 * (m + 1) as f64) as i64 as f64
        + day as f64
        + b as f64
        - 1524.5
        + day_frac
}

fn sign_index(lon: f64) -> usize {
    ((lon / 30.0) as usize) % 12
}

/// Return the zodiac sign a given ecliptic longitude falls in.
///
/// The signs are the thirty-degree tropical divisions from the vernal point,
/// lowercase and in order from `aries`. The longitude is taken as already
/// normalised to `[0, 360)`: a negative one indexes from a negative division
/// and panics rather than wrapping.
pub fn sign_name(lon: f64) -> &'static str {
    SIGNS[sign_index(lon)]
}

/// Apparent geocentric ecliptic longitude of date of one chart body at a UTC Julian day.
///
/// Returns `None` for a name outside [`ephemeris::BODIES`].
pub fn planet_longitude(planet: &str, jd: f64) -> Option<f64> {
    ephemeris::approximate_states(jd)
        .into_iter()
        .find(|(name, _, _)| *name == planet)
        .map(|(_, longitude, _)| longitude)
}

/// All chart bodies at a UTC Julian day, in [`ephemeris::BODIES`] order.
///
/// Returns `(body, longitude, sign, degree_in_sign, speed)`; the speed is in degrees per day and
/// negative while the body is retrograde.
pub fn all_positions(jd: f64) -> Vec<(&'static str, f64, &'static str, f64, f64)> {
    ephemeris::approximate_states(jd)
        .into_iter()
        .map(|(name, longitude, speed)| {
            (
                name,
                longitude,
                sign_name(longitude),
                longitude % 30.0,
                speed,
            )
        })
        .collect()
}

/// Compute aspects between all planet pairs.
/// Returns Vec of (planet1, planet2, aspect_name, orb, strength).
pub fn compute_aspects(jd: f64) -> Vec<(&'static str, &'static str, &'static str, f64, f64)> {
    let positions = all_positions(jd);
    let mut results = Vec::new();
    for i in 0..positions.len() {
        for j in (i + 1)..positions.len() {
            let diff = (positions[i].1 - positions[j].1).abs();
            let diff = if diff > 180.0 { 360.0 - diff } else { diff };
            for &(asp_name, asp_angle, asp_orb) in ASPECTS {
                let error = (diff - asp_angle).abs();
                if error <= asp_orb {
                    let strength = 1.0 - error / asp_orb;
                    results.push((positions[i].0, positions[j].0, asp_name, error, strength));
                }
            }
        }
    }
    results
}

/// Latitude from which some ecliptic degrees never rise or set.
pub const POLAR_CIRCLE_LATITUDE: f64 = 90.0 - OBLIQUITY;

/// Ascendant from the Julian day (UT), east longitude and latitude, in degrees.
///
/// Within the polar circles the horizon formula can return the setting point; there the
/// Ascendant is kept within 180° after the Midheaven, as Swiss Ephemeris does. The Python
/// fallback in `fluctara.cosmic.astrology._ascendant` evaluates the same expressions.
pub fn ascendant(jd: f64, longitude_deg: f64, latitude_deg: f64) -> f64 {
    let d = jd - J2000;
    let gst = (280.46061837 + 360.98564736629 * d) % 360.0;
    let lst = ((gst + longitude_deg) % 360.0) / 15.0;
    let lst_rad = (lst * 15.0).to_radians();
    let lat_rad = latitude_deg.to_radians();
    let obl_rad = OBLIQUITY.to_radians();
    // atan2(cos, -(…)) places the ascendant on the eastern (rising) horizon; the
    // earlier atan2(-cos, +(…)) returned the descendant (180° away), confirmed
    // against Swiss Ephemeris `swe.houses`.
    let asc = (lst_rad
        .cos()
        .atan2(-(lst_rad.sin() * obl_rad.cos() + lat_rad.tan() * obl_rad.sin()))
        .to_degrees()
        + 360.0)
        % 360.0;
    if latitude_deg.abs() < POLAR_CIRCLE_LATITUDE {
        return asc;
    }
    let midheaven = (lst_rad
        .sin()
        .atan2(lst_rad.cos() * obl_rad.cos())
        .to_degrees()
        + 360.0)
        % 360.0;
    let from_midheaven = (asc - midheaven + 540.0) % 360.0 - 180.0;
    if from_midheaven < 0.0 {
        (asc + 180.0) % 360.0
    } else {
        asc
    }
}

/// Equatorial to ecliptic coordinate conversion.
pub fn equatorial_to_ecliptic(ra_deg: f64, dec_deg: f64) -> (f64, f64) {
    let ra = ra_deg.to_radians();
    let dec = dec_deg.to_radians();
    let obl = OBLIQUITY.to_radians();
    let lon = (ra.sin() * obl.cos() + dec.tan() * obl.sin()).atan2(ra.cos());
    let lat = (dec.sin() * obl.cos() - dec.cos() * obl.sin() * ra.sin()).asin();
    (lon.to_degrees() % 360.0, lat.to_degrees())
}

/// Right ascension of the north galactic pole, degrees (J2000; Reid & Brunthaler 2004).
pub const GALACTIC_NORTH_RA: f64 = 192.859508;
/// Declination of the north galactic pole, degrees (J2000; Reid & Brunthaler 2004).
pub const GALACTIC_NORTH_DEC: f64 = 27.128336;
/// Galactic longitude of the north celestial pole, degrees (J2000; Reid & Brunthaler 2004).
pub const GALACTIC_LONGITUDE_OF_NCP: f64 = 122.932;

/// Equatorial (J2000, degrees) to galactic longitude in [0°, 360°) and latitude, in degrees.
///
/// `l = l_NCP − atan2(cos δ sin(α − α_G), sin δ cos δ_G − cos δ sin δ_G cos(α − α_G))`. Before
/// 2026-09-14 the longitude left out `l_NCP` and its sign (Sgr A* came out at 57° instead of
/// 359.94°) and was not wrapped. The Python fallback in `fluctara.cosmic.geometry` evaluates the
/// same expressions.
pub fn equatorial_to_galactic(ra_deg: f64, dec_deg: f64) -> (f64, f64) {
    let ra = ra_deg.to_radians();
    let dec = dec_deg.to_radians();
    let ra0 = GALACTIC_NORTH_RA.to_radians();
    let dec0 = GALACTIC_NORTH_DEC.to_radians();
    // Keep the sine of the latitude inside asin's domain against rounding near the poles.
    let b = (dec.sin() * dec0.sin() + dec.cos() * dec0.cos() * (ra - ra0).cos())
        .clamp(-1.0, 1.0)
        .asin();
    let x = dec.cos() * (ra - ra0).sin();
    let y = dec.sin() * dec0.cos() - dec.cos() * dec0.sin() * (ra - ra0).cos();
    let l = (GALACTIC_LONGITUDE_OF_NCP - x.atan2(y).to_degrees()).rem_euclid(360.0);
    (l, b.to_degrees())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_planet_longitude_matches_all_positions() {
        let jd = julian_day(2026, 3, 30, 12, 0, 0);
        let positions = all_positions(jd);
        for (name, longitude, _, _, _) in &positions {
            assert_eq!(planet_longitude(name, jd), Some(*longitude));
        }
        assert_eq!(planet_longitude("vulcan", jd), None);
    }

    #[test]
    fn test_all_positions_count_and_signs() {
        let jd = julian_day(2026, 3, 30, 12, 0, 0);
        let pos = all_positions(jd);
        assert_eq!(pos.len(), 12);
        for (_, longitude, sign, degree, _) in &pos {
            assert_eq!(*sign, sign_name(*longitude));
            assert!((0.0..30.0).contains(degree));
        }
    }

    #[test]
    fn test_aspects_not_empty() {
        let jd = julian_day(2026, 3, 30, 12, 0, 0);
        let aspects = compute_aspects(jd);
        assert!(!aspects.is_empty());
    }

    #[test]
    fn test_polar_ascendant_follows_the_midheaven() {
        // Swiss Ephemeris (Porphyry) for 2026-06-21 12:00 UT at 18.95° E: −70° → 124.95°,
        // +70° → 189.257°, and 180° at both poles.
        let jd = julian_day(2026, 6, 21, 12, 0, 0);
        assert!((ascendant(jd, 18.95, -70.0) - 124.95).abs() < 0.05);
        assert!((ascendant(jd, 18.95, 70.0) - 189.257).abs() < 0.05);
        assert!((ascendant(jd, 18.95, -90.0) - 180.0).abs() < 0.05);
        assert!((ascendant(jd, 18.95, 90.0) - 180.0).abs() < 0.05);
    }

    #[test]
    fn test_ascendant_range() {
        let jd = julian_day(2026, 3, 30, 12, 0, 0);
        let asc = ascendant(jd, 9.27, 47.27); // Marbach SG
        assert!((0.0..360.0).contains(&asc));
    }

    #[test]
    fn test_equatorial_to_galactic_reference_points() {
        // Sgr A* (Reid & Brunthaler 2004: l = 359.944°, b = −0.046°), Sirius (227.23°, −8.89°),
        // Deneb (84.28°, 2.00°) and the north galactic pole (b = 90°).
        let (l, b) = equatorial_to_galactic(266.416_816_6, -29.007_825);
        assert!((l - 359.944).abs() < 0.01 && (b + 0.046).abs() < 0.01);
        let (l, b) = equatorial_to_galactic(101.287_155, -16.716_116);
        assert!((l - 227.23).abs() < 0.01 && (b + 8.89).abs() < 0.01);
        let (l, b) = equatorial_to_galactic(310.357_980, 45.280_339);
        assert!((l - 84.28).abs() < 0.01 && (b - 2.00).abs() < 0.01);
        let (_, b) = equatorial_to_galactic(GALACTIC_NORTH_RA, GALACTIC_NORTH_DEC);
        assert!((b - 90.0).abs() < 1e-5);
    }

    #[test]
    fn test_equatorial_to_ecliptic() {
        let (lon, lat) = equatorial_to_ecliptic(0.0, 0.0);
        assert!(lon.abs() < 1.0);
        assert!(lat.abs() < 1.0);
    }
}
