// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Cymatics

//! Deterministic mathematical studies on bounded inclusive parameter grids.
//!
//! These fields do not model material dispersion or measured fluid dynamics.

use rayon::prelude::*;
use std::f64::consts::PI;

/// Numerical contract shared by the reference implementation and Python extension.
pub const MODEL_VERSION: &str = "fluctara.cymatics.v2";

fn inclusive_position(index: usize, count: usize, end: f64) -> f64 {
    if index == count - 1 {
        end
    } else {
        index as f64 * (end / (count - 1) as f64)
    }
}

fn validate_grid(resolution: usize, frequency: f64) -> Result<(), &'static str> {
    if !(8..=256).contains(&resolution) {
        return Err("Resolution must be an integer from 8 to 256");
    }
    if !frequency.is_finite() || !(0.0..=20000.0).contains(&frequency) {
        return Err("Frequency must be finite and between 0 and 20000");
    }
    Ok(())
}

/// Return a row-major signed Chladni modal difference on inclusive unit axes.
///
/// Rows represent y, columns x. The field is
/// cos(m*pi*x)cos(n*pi*y)-cos(n*pi*x)cos(m*pi*y), normalised by its
/// maximum absolute value. Equal modes remain zero. Frequency is a retained
/// annotation, not a material resonance calculation.
///
/// # Errors
/// Refuses resolution outside 8..=256, modes outside 1..=20, or a nonfinite
/// frequency or frequency outside 0..=20000 before allocating the grid.
pub fn chladni_pattern(
    resolution: usize,
    n: u32,
    m: u32,
    frequency: f64,
) -> Result<Vec<f64>, &'static str> {
    validate_grid(resolution, frequency)?;
    if !(1..=20).contains(&m) || !(1..=20).contains(&n) {
        return Err("Mode numbers must be integers from 1 to 20");
    }
    let a: Vec<f64> = (0..resolution)
        .map(|i| (m as f64 * PI * inclusive_position(i, resolution, 1.0)).cos())
        .collect();
    let b: Vec<f64> = (0..resolution)
        .map(|i| (n as f64 * PI * inclusive_position(i, resolution, 1.0)).cos())
        .collect();
    let mut pattern = vec![0.0; resolution * resolution];
    pattern
        .par_chunks_mut(resolution)
        .enumerate()
        .for_each(|(y, row)| {
            for (x, value) in row.iter_mut().enumerate() {
                *value = a[x] * b[y] - b[x] * a[y];
            }
        });
    let peak = pattern.iter().map(|value| value.abs()).fold(0.0, f64::max);
    if peak > 0.0 {
        for value in &mut pattern {
            *value /= peak;
        }
    }
    Ok(pattern)
}

/// Return a signed unit-amplitude polar J0 artistic study, not a fluid solver.
///
/// Rows sample theta in 0..=2*pi, columns radius in 0..=1. The field is
/// J0(2*pi*frequency*10*r/343)*cos(3*theta)*exp(-damping*r).
/// Damping is dimensionless. Amplitude multiplication belongs to the caller.
///
/// # Errors
/// Refuses the same resolution/frequency bounds as [`chladni_pattern`] and
/// nonfinite damping or damping outside 0..=100 before allocating the grid.
pub fn faraday_pattern(
    resolution: usize,
    frequency: f64,
    damping: f64,
) -> Result<Vec<f64>, &'static str> {
    validate_grid(resolution, frequency)?;
    if !damping.is_finite() || !(0.0..=100.0).contains(&damping) {
        return Err("Damping must be finite and between 0 and 100");
    }
    let radial: Vec<f64> = (0..resolution)
        .map(|i| {
            let radius = inclusive_position(i, resolution, 1.0);
            libm::j0(2.0 * PI * frequency * 10.0 * radius / 343.0) * (-damping * radius).exp()
        })
        .collect();
    let mut pattern = vec![0.0; resolution * resolution];
    pattern
        .par_chunks_mut(resolution)
        .enumerate()
        .for_each(|(y, row)| {
            let angular = (3.0 * inclusive_position(y, resolution, 2.0 * PI)).cos();
            for (value, radius) in row.iter_mut().zip(&radial) {
                *value = angular * radius;
            }
        });
    Ok(pattern)
}

/// Return inclusive-turn Lissajous points with the phase offset on x.
///
/// x=sin(freq_x*t+phase_offset), y=sin(freq_y*t), t in 0..=2*pi.
/// Frequencies are positive cycles per parameter turn, not a sample clock.
/// The legacy resolution argument is unused: this returns points, not a grid.
///
/// # Errors
/// Refuses point counts outside 2..=4096, nonfinite/nonpositive frequencies or
/// frequencies above 20000, and nonfinite phase or phase outside +/-1e6 radians.
pub fn lissajous_pattern(
    _resolution: usize,
    freq_x: f64,
    freq_y: f64,
    phase_offset: f64,
    n_points: usize,
) -> Result<Vec<(f64, f64)>, &'static str> {
    if !(2..=4096).contains(&n_points) {
        return Err("Point count must be an integer from 2 to 4096");
    }
    if !freq_x.is_finite()
        || freq_x <= 0.0
        || freq_x > 20000.0
        || !freq_y.is_finite()
        || freq_y <= 0.0
        || freq_y > 20000.0
    {
        return Err("Lissajous frequencies must be finite, positive and at most 20000");
    }
    if !phase_offset.is_finite() || phase_offset.abs() > 1e6 {
        return Err("Phase must be finite and between -1000000 and 1000000");
    }
    Ok((0..n_points)
        .map(|i| {
            let t = inclusive_position(i, n_points, 2.0 * PI);
            ((freq_x * t + phase_offset).sin(), (freq_y * t).sin())
        })
        .collect())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn chladni_signed_orientation_normalisation_and_annotation() {
        let pattern = chladni_pattern(9, 3, 2, 440.0).unwrap();
        assert_eq!(pattern.len(), 81);
        assert_eq!(pattern[8], 1.0);
        assert_eq!(pattern[72], -1.0);
        for y in 0..9 {
            for x in 0..9 {
                assert!((pattern[y * 9 + x] + pattern[x * 9 + y]).abs() < 1e-15);
            }
        }
        assert_eq!(pattern, chladni_pattern(9, 3, 2, 0.0).unwrap());
        assert!(
            chladni_pattern(256, 20, 20, 20000.0)
                .unwrap()
                .iter()
                .all(|v| *v == 0.0)
        );
        assert_eq!(chladni_pattern(8, 1, 2, 0.0).unwrap().len(), 64);
    }

    #[test]
    fn faraday_polar_special_values_and_damping() {
        let plain = faraday_pattern(9, 0.0, 0.0).unwrap();
        let damped = faraday_pattern(9, 0.0, 1.0).unwrap();
        assert_eq!(plain.len(), 81);
        assert_eq!(plain[0], 1.0);
        assert_eq!(plain[4 * 9], -1.0);
        assert_eq!(plain[8 * 9], 1.0);
        assert!((damped[8] - (-1.0_f64).exp()).abs() < 1e-15);
        // At the first zero of J0 the outer radial sample is a nodal point.
        let first_zero_frequency = 2.404_825_557_695_773 * 343.0 / (2.0 * PI * 10.0);
        assert!(faraday_pattern(9, first_zero_frequency, 0.0).unwrap()[8].abs() < 2e-15);
        assert!(
            faraday_pattern(256, 20000.0, 100.0)
                .unwrap()
                .iter()
                .all(|v| v.is_finite() && v.abs() <= 1.0)
        );
        assert_eq!(faraday_pattern(8, 0.0, 0.0).unwrap().len(), 64);
        for resolution in 8..=256 {
            let field = faraday_pattern(resolution, 0.0, 1.0).unwrap();
            assert_eq!(field[resolution - 1], (-1.0_f64).exp());
            assert_eq!(&field[..resolution], &field[field.len() - resolution..]);
        }
    }

    #[test]
    fn lissajous_phase_on_x_and_inclusive_parameter_endpoints() {
        let points = lissajous_pattern(0, 1.0, 1.0, PI / 2.0, 5).unwrap();
        let expected = [(1.0, 0.0), (0.0, 1.0), (-1.0, 0.0), (0.0, -1.0), (1.0, 0.0)];
        for ((x, y), (ex, ey)) in points.into_iter().zip(expected) {
            assert!((x - ex).abs() < 1e-15 && (y - ey).abs() < 1e-15);
        }
        let extremes = lissajous_pattern(0, 20000.0, 20000.0, 1e6, 4096).unwrap();
        assert_eq!(extremes.len(), 4096);
        assert!(extremes.iter().all(|(x, y)| x.is_finite() && y.is_finite()));
        assert_eq!(lissajous_pattern(0, 0.1, 0.1, -1e6, 2).unwrap().len(), 2);
    }

    #[test]
    fn grids_refuse_invalid_inputs_before_allocating() {
        for resolution in [0, 7, 257, usize::MAX] {
            assert_eq!(
                chladni_pattern(resolution, 2, 3, 440.0),
                Err("Resolution must be an integer from 8 to 256")
            );
            assert!(faraday_pattern(resolution, 80.0, 0.1).is_err());
        }
        for frequency in [f64::NAN, f64::INFINITY, f64::NEG_INFINITY, -0.1, 20000.1] {
            assert!(chladni_pattern(8, 2, 3, frequency).is_err());
            assert!(faraday_pattern(8, frequency, 0.1).is_err());
        }
        for (n, m) in [(0, 2), (21, 2), (2, 0), (2, 21)] {
            assert_eq!(
                chladni_pattern(8, n, m, 440.0),
                Err("Mode numbers must be integers from 1 to 20")
            );
        }
        for damping in [f64::NAN, f64::INFINITY, -0.1, 100.1] {
            assert!(faraday_pattern(8, 80.0, damping).is_err());
        }
    }

    #[test]
    fn lissajous_refuses_invalid_input_before_allocating() {
        for count in [0, 1, 4097, usize::MAX] {
            assert!(lissajous_pattern(0, 3.0, 4.0, 0.0, count).is_err());
        }
        for frequency in [f64::NAN, f64::INFINITY, -0.1, 0.0, 20000.1] {
            assert!(lissajous_pattern(0, frequency, 4.0, 0.0, 2).is_err());
            assert!(lissajous_pattern(0, 3.0, frequency, 0.0, 2).is_err());
        }
        for phase in [f64::NAN, f64::INFINITY, -1000000.1, 1000000.1] {
            assert!(lissajous_pattern(0, 3.0, 4.0, phase, 2).is_err());
        }
    }
}
