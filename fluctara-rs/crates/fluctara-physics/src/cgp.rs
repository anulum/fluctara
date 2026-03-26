// Fluctara Engine
// Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
// Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
// ORCID: https://orcid.org/0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// License: GNU AGPL v3 | Commercial licensing available

//! Cosmic Geometry Protocol: simplified orbital mechanics for CGP frequency mapping.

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

/// Convert Julian Day Number to approximate ecliptic longitude (degrees).
/// Simplified circular orbit model — sufficient for CGP frequency mapping.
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

/// Compute angular separation between two ecliptic longitudes.
pub fn angular_separation(lon1: f64, lon2: f64) -> f64 {
    let diff = (lon1 - lon2).abs() % 360.0;
    if diff > 180.0 {
        360.0 - diff
    } else {
        diff
    }
}

/// Map a planetary frequency to Hz using the Kepler-based octave reduction.
/// planet_period_days → Hz via f = 1 / (period_seconds) × 2^N to bring into audible range.
pub fn planetary_frequency_hz(period_days: f64) -> f64 {
    let period_seconds = period_days * 86400.0;
    let base_freq = 1.0 / period_seconds;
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
        assert!(lon >= 0.0 && lon < 360.0);
    }

    #[test]
    fn test_moon_longitude_range() {
        let lon = moon_longitude(2460000.0);
        assert!(lon >= 0.0 && lon < 360.0);
    }

    #[test]
    fn test_ecliptic_known_planet() {
        let lon = ecliptic_longitude("mars", 2460000.0);
        assert!(lon.is_some());
        assert!(lon.unwrap() >= 0.0 && lon.unwrap() < 360.0);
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
        assert!(freq >= 100.0 && freq <= 1000.0);
    }

    #[test]
    fn test_planetary_frequency_mercury() {
        let freq = planetary_frequency_hz(87.969);
        assert!(freq >= 100.0 && freq <= 1000.0);
    }
}
