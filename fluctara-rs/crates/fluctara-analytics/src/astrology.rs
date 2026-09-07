// SPDX-License-Identifier: AGPL-3.0-or-later
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// Fluctara — Astrology Ephemeris

//! Simplified Meeus ephemeris: planet longitudes, aspects, houses.
//! Orbital mechanics are valid astronomy; astrological interpretation is cultural.

const J2000: f64 = 2451545.0;
const OBLIQUITY: f64 = 23.4393;

/// Mean orbital elements: (L0_deg, rate_deg_per_day) at J2000.
const ELEMENTS: &[(&str, f64, f64)] = &[
    ("mercury", 252.251, 4.09233),
    ("venus", 181.980, 1.60217),
    ("mars", 355.433, 0.52403),
    ("jupiter", 34.351, 0.08309),
    ("saturn", 50.077, 0.03346),
    ("uranus", 314.055, 0.01173),
    ("neptune", 304.349, 0.00598),
    ("pluto", 238.929, 0.00397),
    ("chiron", 209.0, 0.01971),
];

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

fn days_j2000(jd: f64) -> f64 {
    jd - J2000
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

/// Apparent ecliptic longitude of the Sun at a Julian Day, in degrees.
///
/// The low-precision series of the *Astronomical Almanac*: mean longitude and
/// mean anomaly linear in time, with the first two terms of the equation of
/// centre. Good to roughly a hundredth of a degree over the years around J2000
/// and degrading away from it, which is accurate enough to name a sign and not
/// to predict an occultation.
pub fn sun_longitude(jd: f64) -> f64 {
    let d = days_j2000(jd);
    let l = (280.460 + 0.9856474 * d) % 360.0;
    let g = (357.528 + 0.9856003 * d) % 360.0;
    let g_rad = g.to_radians();
    ((l + 1.915 * g_rad.sin() + 0.020 * (2.0 * g_rad).sin()) % 360.0 + 360.0) % 360.0
}

/// Ecliptic longitude of the Moon at a Julian Day, in degrees.
///
/// Mean longitude plus the single largest periodic term, the equation of the
/// centre. The lunar theory this truncates has hundreds of terms, and the ones
/// dropped here — evection and variation foremost — reach on the order of a
/// degree, so this places the Moon in a sign and is not an ephemeris.
pub fn moon_longitude(jd: f64) -> f64 {
    let d = days_j2000(jd);
    let l = (218.316 + 13.176396 * d) % 360.0;
    let m = (134.963 + 13.064993 * d).to_radians();
    ((l + 6.289 * m.sin()) % 360.0 + 360.0) % 360.0
}

/// Ecliptic longitude of the Moon's mean ascending node, in degrees.
///
/// Linear regression of the mean node, westward at about 0.053° per day, one
/// full circuit in roughly 18.6 years. This is the *mean* node: the true node
/// oscillates around it by up to about 1.5°, and that oscillation is not
/// modelled here.
pub fn north_node_longitude(jd: f64) -> f64 {
    let d = days_j2000(jd);
    ((125.044 - 0.0529539 * d) % 360.0 + 360.0) % 360.0
}

/// Planet ecliptic longitude at given JD.
pub fn planet_longitude(planet: &str, jd: f64) -> Option<f64> {
    match planet {
        "sun" => Some(sun_longitude(jd)),
        "moon" => Some(moon_longitude(jd)),
        "north_node" => Some(north_node_longitude(jd)),
        _ => {
            let elem = ELEMENTS.iter().find(|(name, _, _)| *name == planet)?;
            let d = days_j2000(jd);
            Some(((elem.1 + elem.2 * d) % 360.0 + 360.0) % 360.0)
        }
    }
}

/// All planet longitudes at given JD.
/// Returns Vec of (planet_name, longitude, sign, degree_in_sign, speed).
pub fn all_positions(jd: f64) -> Vec<(&'static str, f64, &'static str, f64, f64)> {
    let planets = [
        "sun",
        "moon",
        "mercury",
        "venus",
        "mars",
        "jupiter",
        "saturn",
        "uranus",
        "neptune",
        "pluto",
        "north_node",
        "chiron",
    ];
    planets
        .iter()
        .filter_map(|&p| {
            let lon = planet_longitude(p, jd)?;
            let speed = planet_speed(p);
            Some((p, lon, sign_name(lon), lon % 30.0, speed))
        })
        .collect()
}

fn planet_speed(planet: &str) -> f64 {
    match planet {
        "sun" => 0.9856,
        "moon" => 13.176,
        "north_node" => -0.0530,
        _ => ELEMENTS
            .iter()
            .find(|(n, _, _)| *n == planet)
            .map_or(0.0, |e| e.2),
    }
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

/// Ascendant calculation from local sidereal time and latitude.
pub fn ascendant(jd: f64, longitude_deg: f64, latitude_deg: f64) -> f64 {
    let d = days_j2000(jd);
    let gst = (280.46061837 + 360.98564736629 * d) % 360.0;
    let lst = ((gst + longitude_deg) % 360.0) / 15.0;
    let lst_rad = (lst * 15.0).to_radians();
    let lat_rad = latitude_deg.to_radians();
    let obl_rad = OBLIQUITY.to_radians();
    // atan2(cos, -(…)) places the ascendant on the eastern (rising) horizon; the
    // earlier atan2(-cos, +(…)) returned the descendant (180° away), confirmed
    // against Swiss Ephemeris `swe.houses`.
    (lst_rad
        .cos()
        .atan2(-(lst_rad.sin() * obl_rad.cos() + lat_rad.tan() * obl_rad.sin()))
        .to_degrees()
        + 360.0)
        % 360.0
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

/// Equatorial to galactic coordinate conversion.
pub fn equatorial_to_galactic(ra_deg: f64, dec_deg: f64) -> (f64, f64) {
    let ra = ra_deg.to_radians();
    let dec = dec_deg.to_radians();
    let ra0 = 192.859508_f64.to_radians();
    let dec0 = 27.128336_f64.to_radians();
    let b = (dec.sin() * dec0.sin() + dec.cos() * dec0.cos() * (ra - ra0).cos()).asin();
    let l = (ra - ra0)
        .sin()
        .atan2((ra - ra0).cos() * dec0.sin() - dec.tan() * dec0.cos());
    (l.to_degrees() % 360.0, b.to_degrees())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_sun_longitude_range() {
        let jd = julian_day(2026, 3, 30, 12, 0, 0);
        let lon = sun_longitude(jd);
        assert!((0.0..360.0).contains(&lon));
    }

    #[test]
    fn test_all_positions_count() {
        let jd = julian_day(2026, 3, 30, 12, 0, 0);
        let pos = all_positions(jd);
        assert_eq!(pos.len(), 12);
    }

    #[test]
    fn test_aspects_not_empty() {
        let jd = julian_day(2026, 3, 30, 12, 0, 0);
        let aspects = compute_aspects(jd);
        assert!(!aspects.is_empty());
    }

    #[test]
    fn test_ascendant_range() {
        let jd = julian_day(2026, 3, 30, 12, 0, 0);
        let asc = ascendant(jd, 9.27, 47.27); // Marbach SG
        assert!((0.0..360.0).contains(&asc));
    }

    #[test]
    fn test_equatorial_to_ecliptic() {
        let (lon, lat) = equatorial_to_ecliptic(0.0, 0.0);
        assert!(lon.abs() < 1.0);
        assert!(lat.abs() < 1.0);
    }
}
