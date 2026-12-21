// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Ephemeris

//! Approximate apparent geocentric positions of the chart bodies.
//!
//! This is the approximate model of `fluctara.cosmic.ephemeris`, operation for operation, so the
//! engine and the pure-Python path return the same numbers; the Python parity tests compare them.
//! Longitudes are apparent geocentric ecliptic longitudes of the true equinox of date, in degrees
//! on `[0, 360)`; speeds are degrees per day, negative while retrograde. Times are Julian days on
//! the UTC scale.
//!
//! * Planets: JPL approximate Keplerian elements (Table 1 for 1800–2050, Tables 2a and 2b
//!   otherwise); the Earth is the Earth–Moon barycentre less the lunar offset.
//! * Moon: the ELP-2000/82 longitude and distance series of Meeus, chapter 47.
//! * Pluto and Chiron: JPL Horizons osculating elements every four years, 1800–2200, propagated
//!   as two-body orbits from the nearest epoch.
//! * Lunar node: the mean ascending node (Meeus 47.7).
//! * Light time, annual aberration, IAU 1976 precession, the four largest IAU 1980 nutation terms,
//!   and ΔT from the Espenak–Meeus polynomials.
//!
//! Against JPL Horizons, sampled every 37 days over 1800–2200, the worst residuals are 53″ (Sun),
//! 19″ before 2050 and 237″ by 2200 (Moon), 55″ (Mercury), 155″ (Venus), 480″ (Mars), 694″
//! (Jupiter), 1343″ (Saturn), 944″ (Uranus), 343″ (Neptune), 18″ (Pluto) and 104″ (Chiron).

use std::f64::consts::PI;
use std::sync::OnceLock;

use crate::ephemeris_data;

/// Chart bodies in output order.
pub const BODIES: [&str; 12] = [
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

/// Half-width of the central difference that yields speeds, in days.
pub const SPEED_STEP_DAYS: f64 = 1.0 / 24.0;

const J2000_JD: f64 = 2451545.0;
const DAYS_PER_CENTURY: f64 = 36525.0;
/// Speed of light in vacuum in metres per second (SI, exact; CODATA 2022).
const SPEED_OF_LIGHT_M_S: f64 = 299_792_458.0;
/// Astronomical unit in metres (exact; IAU 2012 Resolution B2).
const ASTRONOMICAL_UNIT_M: f64 = 149_597_870_700.0;
/// Light travel per day in astronomical units, derived exactly as `fluctara.constants` does.
const LIGHT_AU_PER_DAY: f64 = SPEED_OF_LIGHT_M_S * 86_400.0 / ASTRONOMICAL_UNIT_M;
const AU_KM: f64 = ASTRONOMICAL_UNIT_M / 1_000.0;
const EARTH_MOON_MASS_RATIO: f64 = 81.30056;
const OBLIQUITY_J2000_ARCSEC: f64 = 84381.448;
const ARCSEC: f64 = PI / (180.0 * 3600.0);
const LIGHT_TIME_ITERATIONS: usize = 3;
const KEPLER_ITERATIONS: usize = 12;
const TABLE_1_CENTURIES: (f64, f64) = (-2.0, 0.5);

const MAJOR_BODIES: [&str; 8] = [
    "mercury",
    "venus",
    "earth_moon_barycenter",
    "mars",
    "jupiter",
    "saturn",
    "uranus",
    "neptune",
];
const EARTH_MOON_BARYCENTER: usize = 2;
const FIRST_MEAN_ANOMALY_BODY: usize = 4;

/// Espenak–Meeus ΔT segments: (first decimal year, origin year, scale in years, coefficients from
/// the constant term up). Mirrors `_DELTA_T_SEGMENTS` in the Python module.
const DELTA_T_SEGMENTS: [(f64, f64, f64, &[f64]); 15] = [
    (f64::NEG_INFINITY, 1820.0, 100.0, &[-20.0, 0.0, 32.0]),
    (
        -500.0,
        0.0,
        100.0,
        &[
            10583.6,
            -1014.41,
            33.78311,
            -5.952053,
            -0.1798452,
            0.022174192,
            0.0090316521,
        ],
    ),
    (
        500.0,
        1000.0,
        100.0,
        &[
            1574.2,
            -556.01,
            71.23472,
            0.319781,
            -0.8503463,
            -0.005050998,
            0.0083572073,
        ],
    ),
    (
        1600.0,
        1600.0,
        1.0,
        &[120.0, -0.9808, -0.01532, 1.0 / 7129.0],
    ),
    (
        1700.0,
        1700.0,
        1.0,
        &[8.83, 0.1603, -0.0059285, 0.00013336, -1.0 / 1174000.0],
    ),
    (
        1800.0,
        1800.0,
        1.0,
        &[
            13.72,
            -0.332447,
            0.0068612,
            0.0041116,
            -0.00037436,
            0.0000121272,
            -0.0000001699,
            0.000000000875,
        ],
    ),
    (
        1860.0,
        1860.0,
        1.0,
        &[
            7.62,
            0.5737,
            -0.251754,
            0.01680668,
            -0.0004473624,
            1.0 / 233174.0,
        ],
    ),
    (
        1900.0,
        1900.0,
        1.0,
        &[-2.79, 1.494119, -0.0598939, 0.0061966, -0.000197],
    ),
    (1920.0, 1920.0, 1.0, &[21.20, 0.84493, -0.076100, 0.0020936]),
    (
        1941.0,
        1950.0,
        1.0,
        &[29.07, 0.407, -1.0 / 233.0, 1.0 / 2547.0],
    ),
    (
        1961.0,
        1975.0,
        1.0,
        &[45.45, 1.067, -1.0 / 260.0, -1.0 / 718.0],
    ),
    (
        1986.0,
        2000.0,
        1.0,
        &[
            63.86,
            0.3345,
            -0.060374,
            0.0017275,
            0.000651814,
            0.00002373599,
        ],
    ),
    (2005.0, 2000.0, 1.0, &[62.92, 0.32217, 0.005589]),
    (2050.0, 1820.0, 100.0, &[-205.724, 56.28, 32.0]),
    (2150.0, 1820.0, 100.0, &[-20.0, 0.0, 32.0]),
];

type Vector = [f64; 3];

struct ElementRates {
    base: [f64; 6],
    rate: [f64; 6],
}

struct Tables {
    table_1: Vec<ElementRates>,
    table_2: Vec<ElementRates>,
    mean_anomaly_terms: Vec<[f64; 4]>,
    lunar_terms: Vec<[f64; 6]>,
    chiron: Vec<[f64; 8]>,
    pluto: Vec<[f64; 8]>,
}

/// Parse a whitespace-separated table into rows of `W` numbers.
///
/// # Panics
///
/// Panics when an item is not a number or the count is not a multiple of `W`; the tables are
/// compiled-in constants, so either is a build defect that the unit tests catch.
fn table_rows<const W: usize>(text: &str) -> Vec<[f64; W]> {
    let numbers: Vec<f64> = text
        .split_whitespace()
        .map(|item| {
            item.parse::<f64>()
                .expect("ephemeris tables hold only numbers")
        })
        .collect();
    assert!(
        numbers.len().is_multiple_of(W),
        "ephemeris table count is not a multiple of {W}"
    );
    (0..numbers.len() / W)
        .map(|index| {
            let mut row = [0.0; W];
            row.copy_from_slice(&numbers[index * W..(index + 1) * W]);
            row
        })
        .collect()
}

fn element_rates(text: &str) -> Vec<ElementRates> {
    let rows: Vec<[f64; 6]> = table_rows(text);
    assert!(
        rows.len() == 2 * MAJOR_BODIES.len(),
        "element table row count"
    );
    (0..MAJOR_BODIES.len())
        .map(|index| ElementRates {
            base: rows[2 * index],
            rate: rows[2 * index + 1],
        })
        .collect()
}

fn tables() -> &'static Tables {
    static TABLES: OnceLock<Tables> = OnceLock::new();
    TABLES.get_or_init(|| {
        let mean_anomaly_terms: Vec<[f64; 4]> =
            table_rows(ephemeris_data::MEAN_ANOMALY_TERMS_3000BC_3000AD);
        assert!(
            mean_anomaly_terms.len() == 4,
            "mean-anomaly table row count"
        );
        Tables {
            table_1: element_rates(ephemeris_data::ELEMENTS_1800_2050),
            table_2: element_rates(ephemeris_data::ELEMENTS_3000BC_3000AD),
            mean_anomaly_terms,
            lunar_terms: table_rows(ephemeris_data::LUNAR_LONGITUDE_DISTANCE_TERMS),
            chiron: table_rows(ephemeris_data::CHIRON_OSCULATING_ELEMENTS),
            pluto: table_rows(ephemeris_data::PLUTO_OSCULATING_ELEMENTS),
        }
    })
}

fn horner(value: f64, coefficients: &[f64]) -> f64 {
    let mut result = 0.0;
    for coefficient in coefficients.iter().rev() {
        result = result * value + coefficient;
    }
    result
}

/// ΔT = TT − UT in seconds from the Espenak–Meeus polynomials.
pub fn delta_t_seconds(jd_ut: f64) -> f64 {
    let year = 2000.0 + (jd_ut - 2451544.5) / 365.2425;
    let index = DELTA_T_SEGMENTS.partition_point(|segment| segment.0 <= year) - 1;
    let (_, origin, scale, coefficients) = DELTA_T_SEGMENTS[index];
    horner((year - origin) / scale, coefficients)
}

fn kepler_position(
    semi_major_axis: f64,
    eccentricity: f64,
    inclination_deg: f64,
    node_deg: f64,
    perihelion_argument_deg: f64,
    mean_anomaly_deg: f64,
) -> Vector {
    let mean_anomaly = mean_anomaly_deg.rem_euclid(360.0).to_radians();
    let mut eccentric = mean_anomaly + eccentricity * mean_anomaly.sin();
    for _ in 0..KEPLER_ITERATIONS {
        eccentric -= (eccentric - eccentricity * eccentric.sin() - mean_anomaly)
            / (1.0 - eccentricity * eccentric.cos());
    }
    let in_plane_x = semi_major_axis * (eccentric.cos() - eccentricity);
    let in_plane_y = semi_major_axis * (1.0 - eccentricity * eccentricity).sqrt() * eccentric.sin();
    let cos_w = perihelion_argument_deg.to_radians().cos();
    let sin_w = perihelion_argument_deg.to_radians().sin();
    let cos_node = node_deg.to_radians().cos();
    let sin_node = node_deg.to_radians().sin();
    let cos_i = inclination_deg.to_radians().cos();
    let sin_i = inclination_deg.to_radians().sin();
    [
        (cos_w * cos_node - sin_w * sin_node * cos_i) * in_plane_x
            + (-sin_w * cos_node - cos_w * sin_node * cos_i) * in_plane_y,
        (cos_w * sin_node + sin_w * cos_node * cos_i) * in_plane_x
            + (-sin_w * sin_node + cos_w * cos_node * cos_i) * in_plane_y,
        sin_w * sin_i * in_plane_x + cos_w * sin_i * in_plane_y,
    ]
}

fn major_heliocentric(index: usize, jd_tt: f64, table_1: bool) -> Vector {
    let centuries = (jd_tt - J2000_JD) / DAYS_PER_CENTURY;
    let data = tables();
    let elements = if table_1 {
        &data.table_1[index]
    } else {
        &data.table_2[index]
    };
    let (base, rate) = (&elements.base, &elements.rate);
    let semi_major_axis = base[0] + rate[0] * centuries;
    let eccentricity = base[1] + rate[1] * centuries;
    let inclination = base[2] + rate[2] * centuries;
    let mean_longitude = base[3] + rate[3] * centuries;
    let perihelion = base[4] + rate[4] * centuries;
    let node = base[5] + rate[5] * centuries;
    let mut mean_anomaly = mean_longitude - perihelion;
    if !table_1 && index >= FIRST_MEAN_ANOMALY_BODY {
        let [b, c, s, f] = data.mean_anomaly_terms[index - FIRST_MEAN_ANOMALY_BODY];
        let angle = (f * centuries).to_radians();
        mean_anomaly += b * centuries * centuries + c * angle.cos() + s * angle.sin();
    }
    kepler_position(
        semi_major_axis,
        eccentricity,
        inclination,
        node,
        perihelion - node,
        mean_anomaly,
    )
}

fn nearest_elements(table: &[[f64; 8]], jd_tt: f64) -> &[f64; 8] {
    let after = table.partition_point(|row| row[0] <= jd_tt);
    if after == 0 {
        return &table[0];
    }
    if after == table.len() {
        return &table[table.len() - 1];
    }
    let before = &table[after - 1];
    let later = &table[after];
    if later[0] - jd_tt < jd_tt - before[0] {
        later
    } else {
        before
    }
}

/// Element table and osculating sets chosen at a central instant and reused by the neighbouring
/// samples and the light-time retardation, so no table or epoch switch can jump into a speed.
struct ModelChoice {
    table_1: bool,
    pluto: &'static [f64; 8],
    chiron: &'static [f64; 8],
}

fn model_choice(jd_tt: f64) -> ModelChoice {
    let centuries = (jd_tt - J2000_JD) / DAYS_PER_CENTURY;
    let data = tables();
    ModelChoice {
        table_1: TABLE_1_CENTURIES.0 <= centuries && centuries <= TABLE_1_CENTURIES.1,
        pluto: nearest_elements(&data.pluto, jd_tt),
        chiron: nearest_elements(&data.chiron, jd_tt),
    }
}

fn osculating_heliocentric(row: &[f64; 8], jd_tt: f64) -> Vector {
    kepler_position(
        row[1],
        row[2],
        row[3],
        row[4],
        row[5],
        row[6] + row[7] * (jd_tt - row[0]),
    )
}

/// Geocentric lunar longitude (mean equinox of date, degrees) and distance (km) at a TT Julian
/// day, from every term of Meeus Table 47.A.
pub fn lunar_longitude_distance(jd_tt: f64) -> (f64, f64) {
    let t = (jd_tt - J2000_JD) / DAYS_PER_CENTURY;
    let t2 = t * t;
    let t3 = t2 * t;
    let t4 = t3 * t;
    let mean_longitude =
        218.3164477 + 481267.88123421 * t - 0.0015786 * t2 + t3 / 538841.0 - t4 / 65194000.0;
    let elongation =
        297.8501921 + 445267.1114034 * t - 0.0018819 * t2 + t3 / 545868.0 - t4 / 113065000.0;
    let solar_anomaly = 357.5291092 + 35999.0502909 * t - 0.0001535 * t2 + t3 / 24490000.0;
    let lunar_anomaly =
        134.9633964 + 477198.8675055 * t + 0.0087414 * t2 + t3 / 69699.0 - t4 / 14712000.0;
    let latitude_argument =
        93.272095 + 483202.0175233 * t - 0.0036539 * t2 - t3 / 3526000.0 + t4 / 863310000.0;
    let venus_term = 119.75 + 131.849 * t;
    let jupiter_term = 53.09 + 479264.29 * t;
    let eccentricity = 1.0 - 0.002516 * t - 0.0000074 * t2;
    let weights = [1.0, eccentricity, eccentricity * eccentricity];
    let mut longitude_sum = 3958.0 * venus_term.to_radians().sin()
        + 1962.0 * (mean_longitude - latitude_argument).to_radians().sin()
        + 318.0 * jupiter_term.to_radians().sin();
    let mut distance_sum = 0.0;
    for [
        d,
        m,
        m_prime,
        f,
        longitude_coefficient,
        distance_coefficient,
    ] in &tables().lunar_terms
    {
        let argument =
            (d * elongation + m * solar_anomaly + m_prime * lunar_anomaly + f * latitude_argument)
                .to_radians();
        let weight = weights[m.abs() as usize];
        longitude_sum += longitude_coefficient * argument.sin() * weight;
        distance_sum += distance_coefficient * argument.cos() * weight;
    }
    let longitude = (mean_longitude + longitude_sum * 1e-6).rem_euclid(360.0);
    (longitude, 385000.56 + distance_sum * 1e-3)
}

/// Nutation in longitude Δψ in degrees at a TT Julian day, from the four largest IAU 1980 terms.
pub fn nutation_in_longitude_deg(jd_tt: f64) -> f64 {
    let t = (jd_tt - J2000_JD) / DAYS_PER_CENTURY;
    let node = (125.04452 - 1934.136261 * t).to_radians();
    let solar = (280.4665 + 36000.7698 * t).to_radians();
    let lunar = (218.3165 + 481267.8813 * t).to_radians();
    let arcseconds = -17.20 * node.sin() - 1.32 * (2.0 * solar).sin() - 0.23 * (2.0 * lunar).sin()
        + 0.21 * (2.0 * node).sin();
    arcseconds / 3600.0
}

/// Longitude of the Moon's mean ascending node, mean equinox of date (Meeus 47.7).
pub fn mean_lunar_node_deg(jd_tt: f64) -> f64 {
    let t = (jd_tt - J2000_JD) / DAYS_PER_CENTURY;
    let t2 = t * t;
    (125.0445479 - 1934.1362891 * t + 0.0020754 * t2 + t2 * t / 467441.0 - t2 * t2 / 60616000.0)
        .rem_euclid(360.0)
}

fn longitude_of_date(vector: Vector, jd_tt: f64) -> f64 {
    let t = (jd_tt - J2000_JD) / DAYS_PER_CENTURY;
    let t2 = t * t;
    let t3 = t2 * t;
    let obliquity_j2000 = OBLIQUITY_J2000_ARCSEC * ARCSEC;
    let x = vector[0];
    let y = vector[1] * obliquity_j2000.cos() - vector[2] * obliquity_j2000.sin();
    let z = vector[1] * obliquity_j2000.sin() + vector[2] * obliquity_j2000.cos();
    let zeta = (2306.2181 * t + 0.30188 * t2 + 0.017998 * t3) * ARCSEC;
    let zed = (2306.2181 * t + 1.09468 * t2 + 0.018203 * t3) * ARCSEC;
    let theta = (2004.3109 * t - 0.42665 * t2 - 0.041833 * t3) * ARCSEC;
    let (cos_zeta, sin_zeta) = (zeta.cos(), zeta.sin());
    let (cos_zed, sin_zed) = (zed.cos(), zed.sin());
    let (cos_theta, sin_theta) = (theta.cos(), theta.sin());
    let x_date = (cos_zeta * cos_zed * cos_theta - sin_zeta * sin_zed) * x
        + (-sin_zeta * cos_zed * cos_theta - cos_zeta * sin_zed) * y
        - cos_zed * sin_theta * z;
    let y_date = (cos_zeta * sin_zed * cos_theta + sin_zeta * cos_zed) * x
        + (-sin_zeta * sin_zed * cos_theta + cos_zeta * cos_zed) * y
        - sin_zed * sin_theta * z;
    let z_date = cos_zeta * sin_theta * x - sin_zeta * sin_theta * y + cos_theta * z;
    let obliquity = (OBLIQUITY_J2000_ARCSEC - 46.8150 * t - 0.00059 * t2 + 0.001813 * t3) * ARCSEC;
    let ecliptic_y = y_date * obliquity.cos() + z_date * obliquity.sin();
    ecliptic_y.atan2(x_date).to_degrees().rem_euclid(360.0)
}

fn earth_heliocentric(jd_tt: f64, table_1: bool) -> Vector {
    let barycenter = major_heliocentric(EARTH_MOON_BARYCENTER, jd_tt, table_1);
    let t = (jd_tt - J2000_JD) / DAYS_PER_CENTURY;
    let (longitude, distance_km) = lunar_longitude_distance(jd_tt);
    let longitude_j2000 = (longitude - (5029.0966 * t + 1.11113 * t * t) / 3600.0).to_radians();
    let offset = distance_km / AU_KM / (1.0 + EARTH_MOON_MASS_RATIO);
    [
        barycenter[0] - offset * longitude_j2000.cos(),
        barycenter[1] - offset * longitude_j2000.sin(),
        barycenter[2],
    ]
}

fn heliocentric(body: &str, jd_tt: f64, choice: &ModelChoice) -> Vector {
    match body {
        "sun" => [0.0, 0.0, 0.0],
        "pluto" => osculating_heliocentric(choice.pluto, jd_tt),
        "chiron" => osculating_heliocentric(choice.chiron, jd_tt),
        _ => {
            let index = MAJOR_BODIES
                .iter()
                .position(|name| *name == body)
                .expect("heliocentric is only asked for chart bodies");
            major_heliocentric(index, jd_tt, choice.table_1)
        }
    }
}

fn apparent_longitude(
    body: &str,
    jd_tt: f64,
    choice: &ModelChoice,
    earth: Vector,
    earth_velocity: Vector,
) -> f64 {
    let mut delay = 0.0;
    let mut geocentric = [0.0; 3];
    let mut distance = 0.0;
    for _ in 0..LIGHT_TIME_ITERATIONS {
        let position = heliocentric(body, jd_tt - delay, choice);
        geocentric = [
            position[0] - earth[0],
            position[1] - earth[1],
            position[2] - earth[2],
        ];
        distance = (geocentric[0] * geocentric[0]
            + geocentric[1] * geocentric[1]
            + geocentric[2] * geocentric[2])
            .sqrt();
        delay = distance / LIGHT_AU_PER_DAY;
    }
    let aberrated = [
        geocentric[0] + distance * earth_velocity[0] / LIGHT_AU_PER_DAY,
        geocentric[1] + distance * earth_velocity[1] / LIGHT_AU_PER_DAY,
        geocentric[2] + distance * earth_velocity[2] / LIGHT_AU_PER_DAY,
    ];
    longitude_of_date(aberrated, jd_tt)
}

fn approximate_longitudes(jd_tt: f64, choice: &ModelChoice, bodies: &[&str]) -> Vec<f64> {
    let earth = earth_heliocentric(jd_tt, choice.table_1);
    let ahead = major_heliocentric(EARTH_MOON_BARYCENTER, jd_tt + 0.5, choice.table_1);
    let behind = major_heliocentric(EARTH_MOON_BARYCENTER, jd_tt - 0.5, choice.table_1);
    let earth_velocity = [
        ahead[0] - behind[0],
        ahead[1] - behind[1],
        ahead[2] - behind[2],
    ];
    let nutation = nutation_in_longitude_deg(jd_tt);
    bodies
        .iter()
        .map(|body| {
            let mean = match *body {
                "moon" => lunar_longitude_distance(jd_tt).0,
                "north_node" => mean_lunar_node_deg(jd_tt),
                _ => apparent_longitude(body, jd_tt, choice, earth, earth_velocity),
            };
            (mean + nutation).rem_euclid(360.0)
        })
        .collect()
}

fn rate(behind: f64, ahead: f64) -> f64 {
    ((ahead - behind + 540.0).rem_euclid(360.0) - 180.0) / (2.0 * SPEED_STEP_DAYS)
}

/// Apparent longitude and speed of every chart body at a UTC Julian day, in [`BODIES`] order.
///
/// One ΔT and one model choice (element table and osculating epochs, taken at the centre) serve
/// all three samples of the central difference, so no boundary can leak into a speed.
pub fn approximate_states(jd_ut: f64) -> Vec<(&'static str, f64, f64)> {
    let jd_tt = jd_ut + delta_t_seconds(jd_ut) / 86400.0;
    let choice = model_choice(jd_tt);
    let now = approximate_longitudes(jd_tt, &choice, &BODIES);
    let behind = approximate_longitudes(jd_tt - SPEED_STEP_DAYS, &choice, &BODIES);
    let ahead = approximate_longitudes(jd_tt + SPEED_STEP_DAYS, &choice, &BODIES);
    BODIES
        .iter()
        .enumerate()
        .map(|(index, body)| (*body, now[index], rate(behind[index], ahead[index])))
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn light_time_and_astronomical_unit_match_the_python_constants() {
        // fluctara.constants computes the same expressions; both must give these exact doubles.
        assert_eq!(
            LIGHT_AU_PER_DAY.to_bits(),
            173.144_632_674_240_34_f64.to_bits()
        );
        assert_eq!(AU_KM.to_bits(), 149_597_870.7_f64.to_bits());
    }

    fn state(states: &[(&'static str, f64, f64)], body: &str) -> (f64, f64) {
        let row = states
            .iter()
            .find(|row| row.0 == body)
            .expect("body present");
        (row.1, row.2)
    }

    fn separation(a: f64, b: f64) -> f64 {
        let diff = (a - b).rem_euclid(360.0);
        diff.min(360.0 - diff)
    }

    #[test]
    fn tables_parse_with_expected_shapes() {
        let data = tables();
        assert_eq!(data.table_1.len(), 8);
        assert_eq!(data.table_2.len(), 8);
        assert_eq!(data.mean_anomaly_terms.len(), 4);
        assert_eq!(data.lunar_terms.len(), 60);
        assert_eq!(data.chiron.len(), 101);
        assert_eq!(data.pluto.len(), 101);
    }

    #[test]
    #[should_panic(expected = "not a multiple")]
    fn table_rows_rejects_a_lost_number() {
        let _: Vec<[f64; 3]> = table_rows("1 2 3 4");
    }

    #[test]
    #[should_panic(expected = "only numbers")]
    fn table_rows_rejects_text() {
        let _: Vec<[f64; 2]> = table_rows("1 x");
    }

    #[test]
    #[should_panic(expected = "element table row count")]
    fn element_rates_rejects_a_short_table() {
        element_rates("1 2 3 4 5 6");
    }

    #[test]
    fn delta_t_follows_published_values() {
        // 2000.0: 63.86 s; 1900.0: -2.79 s; 1700.0: 8.83 s (segment constants at their origins).
        assert!((delta_t_seconds(2451544.5) - 63.86).abs() < 1e-9);
        assert!((delta_t_seconds(2415020.5) - -2.79).abs() < 0.01);
        assert!((delta_t_seconds(2341972.5) - 8.83).abs() < 0.01);
        // Far past and far future use the long-term parabola.
        assert!(delta_t_seconds(0.0) > 10000.0);
        assert!(delta_t_seconds(3000000.0) > 1000.0);
    }

    #[test]
    fn nearest_elements_clamps_and_breaks_ties_early() {
        let table = [
            [10.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
            [20.0, 2.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        ];
        assert_eq!(nearest_elements(&table, 0.0)[1], 1.0);
        assert_eq!(nearest_elements(&table, 30.0)[1], 2.0);
        assert_eq!(nearest_elements(&table, 15.0)[1], 1.0);
        assert_eq!(nearest_elements(&table, 16.0)[1], 2.0);
        assert_eq!(nearest_elements(&table, 14.0)[1], 1.0);
    }

    #[test]
    fn inner_planets_stay_near_the_sun() {
        // Real maximum elongations are about 28° (Mercury) and 47° (Venus).
        let mut jd = 2458849.5; // 2020-01-01
        while jd < 2460676.5 {
            let states = approximate_states(jd);
            let sun = state(&states, "sun").0;
            assert!(separation(state(&states, "mercury").0, sun) < 28.5);
            assert!(separation(state(&states, "venus").0, sun) < 47.5);
            jd += 5.0;
        }
    }

    #[test]
    fn outer_planets_retrograde_near_opposition() {
        // Jupiter opposition 2023-11-03: retrograde from early September to late December.
        let states = approximate_states(2460266.5); // 2023-11-18 00:00 UT
        assert!(state(&states, "jupiter").1 < 0.0);
        assert!(state(&states, "north_node").1 < 0.0);
        assert!(state(&states, "sun").1 > 0.9);
    }

    #[test]
    fn known_positions_match_horizons() {
        // JPL Horizons ObsEcLon (apparent, ecliptic of date), 2023-11-18 00:00 UT.
        let states = approximate_states(2460266.5);
        assert!(separation(state(&states, "sun").0, 235.37248) < 0.02);
        assert!(separation(state(&states, "moon").0, 293.3082161) < 0.02);
        assert!(separation(state(&states, "jupiter").0, 38.5556655) < 0.2);
    }

    #[test]
    fn early_and_late_dates_use_table_2() {
        for jd in [2268923.5, 2524593.5] {
            let states = approximate_states(jd);
            assert_eq!(states.len(), 12);
            assert!(
                states
                    .iter()
                    .all(|row| (0.0..360.0).contains(&row.1) && row.2.is_finite())
            );
        }
    }
}
