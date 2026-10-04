// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Cgp

//! Legacy circular-orbit geometry and octave frequency mapping.
//! These exported estimates are distinct from the chart ephemeris used by
//! Python. Audible octave mappings describe arithmetic, not physiological
//! effects or an astronomical measurement.

use std::f64::consts::PI;

/// Mean orbital periods in days (J2000 epoch).
const _ORBITAL_PERIODS: &[(&str, f64)] = &[
    ("mercury", 87.969),
    ("venus", 224.701),
    ("earth", 365.256),
    ("mars", 686.980),
    ("jupiter", 4332.589),
    ("saturn", 10759.22),
];

/// Circular-orbit mean longitude (degrees) at Julian day `jd`: heliocentric for the planets,
/// a low-precision geocentric value for the Sun and a mean longitude for the Moon.
///
/// This is not the apparent geocentric position a chart shows, and no Python code calls it;
/// `fluctara.cosmic.cgp.ecliptic_longitude` uses `fluctara.cosmic.ephemeris` instead. It is kept
/// because it is part of the exported engine surface.
pub fn ecliptic_longitude(planet: &str, jd: f64) -> Option<f64> {
    // J2000 epoch offsets (approximate mean longitude at J2000.0)
    let (period, l0) = match planet {
        "mercury" => (87.969, 252.251),
        "venus" => (224.701, 181.980),
        "earth" => (365.256, 100.464),
        "mars" => (686.980, 355.433),
        "jupiter" => (4332.589, 34.351),
        "saturn" => (10759.22, 49.944),
        "sun" => return Some(sun_longitude(jd)),
        "moon" => return Some(moon_longitude(jd)),
        _ => return None,
    };

    let days = jd - 2451545.0; // days since J2000.0
    let mean_anomaly = (l0 + 360.0 * days / period) % 360.0;
    Some(if mean_anomaly < 0.0 {
        mean_anomaly + 360.0
    } else {
        mean_anomaly
    })
}

fn sun_longitude(jd: f64) -> f64 {
    let d = jd - 2451545.0;
    let g = (357.529 + 0.98560028 * d) % 360.0;
    let g_rad = g * PI / 180.0;
    let l = (280.459 + 0.98564736 * d) % 360.0;
    let lon = l + 1.915 * g_rad.sin() + 0.020 * (2.0 * g_rad).sin();
    ((lon % 360.0) + 360.0) % 360.0
}

fn moon_longitude(jd: f64) -> f64 {
    let d = jd - 2451545.0;
    let l = (218.316 + 13.176396 * d) % 360.0;
    ((l % 360.0) + 360.0) % 360.0
}

/// Return unsigned shorter separation `[0,180]` in degrees.
/// Longitudes must be finite; unchecked non-finite inputs yield NaN.
///
/// # Examples
///
/// ```
/// use fluctara_physics::cgp::{angular_separation, ecliptic_longitude};
/// assert_eq!(angular_separation(10.0, 350.0), 20.0);
/// assert!(ecliptic_longitude("pluto", 2451545.0).is_none());
/// assert!(ecliptic_longitude("mars", 2451545.0).unwrap().is_finite());
/// ```
pub fn angular_separation(lon1: f64, lon2: f64) -> f64 {
    let diff = (lon1 - lon2).abs() % 360.0;
    if diff > 180.0 { 360.0 - diff } else { diff }
}

/// Raise `1 / period` by whole octaves into the band [100 Hz, 1000 Hz].
///
/// A period of 365.256 days gives about 136.10 Hz. Seconds must be finite,
/// positive, and have a finite positive reciprocal. Invalid seconds or an
/// overflowing reciprocal return NaN before either octave loop. Representable
/// finite reciprocals of subnormal seconds remain accepted.
/// This arithmetic mapping does not establish an auditory or biological effect.
///
/// # Examples
///
/// ```
/// use fluctara_physics::cgp::planetary_frequency_hz;
/// assert!(planetary_frequency_hz(0.0).is_nan());
/// assert!(planetary_frequency_hz(f64::from_bits(1)).is_nan());
/// assert!((planetary_frequency_hz(365.256) - 136.10).abs() < 0.01);
/// ```
pub fn planetary_frequency_hz(period_days: f64) -> f64 {
    let period_seconds = period_days * 86400.0;
    if !(period_seconds.is_finite() && period_seconds > 0.0) {
        return f64::NAN;
    }
    let base_freq = 1.0 / period_seconds;
    if !base_freq.is_finite() {
        return f64::NAN;
    }
    // Octave shift into audible range (100-1000 Hz)
    let mut freq = base_freq;
    while freq < 100.0 {
        freq *= 2.0;
    }
    while freq > 1000.0 {
        freq /= 2.0;
    }
    freq
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_sun_longitude_range() {
        let lon = sun_longitude(2460000.0);
        assert!((0.0..360.0).contains(&lon));
    }

    #[test]
    fn test_moon_longitude_range() {
        let lon = moon_longitude(2460000.0);
        assert!((0.0..360.0).contains(&lon));
    }

    #[test]
    fn test_ecliptic_known_planet() {
        let lon = ecliptic_longitude("mars", 2460000.0);
        assert!(lon.is_some());
        assert!((0.0..360.0).contains(&lon.unwrap()));
    }

    #[test]
    fn test_ecliptic_unknown_planet() {
        assert!(ecliptic_longitude("pluto", 2460000.0).is_none());
    }

    #[test]
    fn test_angular_separation() {
        assert!((angular_separation(10.0, 350.0) - 20.0).abs() < 0.01);
        assert!((angular_separation(90.0, 270.0) - 180.0).abs() < 0.01);
        assert!((angular_separation(45.0, 45.0) - 0.0).abs() < 0.01);
    }

    #[test]
    fn test_planetary_frequency_audible() {
        let freq = planetary_frequency_hz(365.256); // Earth
        assert!((100.0..=1000.0).contains(&freq));
    }

    #[test]
    fn test_planetary_frequency_refuses_periods_that_never_settle() {
        assert!(planetary_frequency_hz(0.0).is_nan());
        assert!(planetary_frequency_hz(-1.0).is_nan());
        assert!(planetary_frequency_hz(f64::INFINITY).is_nan());
        assert!(planetary_frequency_hz(f64::NAN).is_nan());
        assert!((planetary_frequency_hz(365.256) - 136.10).abs() < 0.01);
    }

    #[test]
    fn test_planetary_frequency_mercury() {
        let freq = planetary_frequency_hz(87.969);
        assert!((100.0..=1000.0).contains(&freq));
    }

    /// Positive finite seconds cannot admit an infinite reciprocal into the octave loops.
    #[test]
    fn test_planetary_frequency_refuses_reciprocal_overflow() {
        assert!(planetary_frequency_hz(f64::from_bits(1)).is_nan());
        assert!(planetary_frequency_hz(f64::from_bits(0x308b91419)).is_nan());
    }

    /// Accepted subnormal/large periods and exact audible endpoints preserve baseline bits.
    #[test]
    fn test_planetary_frequency_valid_boundaries() {
        for (period_bits, frequency_bits) in [
            (0x0000000308b9141a, 0x407ffffffffdc800),
            (0x7ee845c8a0ce5128, 0x4060000000000000),
            (0x3e7f11a4a4df2035, 0x4059000000000000),
            (0x3e48daea1d7f4cf7, 0x408f400000000000),
        ] {
            assert_eq!(
                planetary_frequency_hz(f64::from_bits(period_bits)).to_bits(),
                frequency_bits
            );
        }
    }
}
