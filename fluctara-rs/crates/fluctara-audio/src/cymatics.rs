// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Cymatics

//! Cymatics pattern generation: Chladni plates and Faraday waves at high resolution.

use rayon::prelude::*;
use std::f64::consts::PI;

/// Generate a Chladni plate pattern at given resolution.
/// Returns a 2D grid of amplitudes (0.0 to 1.0) as a flat Vec.
/// `n` and `m` are the mode numbers (integer resonance modes).
pub fn chladni_pattern(resolution: usize, n: u32, m: u32, frequency: f64) -> Vec<f64> {
    let size = resolution * resolution;
    let mut pattern = vec![0.0; size];
    let res_f = resolution as f64;
    let freq_scale = frequency / 100.0;
    let n_f = n as f64;
    let m_f = m as f64;

    pattern
        .par_chunks_mut(resolution)
        .enumerate()
        .for_each(|(y, row)| {
            let yn = (y as f64 / res_f - 0.5) * 2.0 * PI;
            let sin_myn = (m_f * yn * freq_scale).sin();
            let sin_nyn = (n_f * yn * freq_scale).sin();
            for (x, val_out) in row.iter_mut().enumerate() {
                let xn = (x as f64 / res_f - 0.5) * 2.0 * PI;
                let val = (n_f * xn * freq_scale).cos() * sin_myn
                    + (m_f * xn * freq_scale).cos() * sin_nyn;
                *val_out = val.abs().min(1.0);
            }
        });
    pattern
}

/// Generate a Faraday wave pattern (concentric ripples modulated by frequency).
pub fn faraday_pattern(resolution: usize, frequency: f64, damping: f64) -> Vec<f64> {
    let size = resolution * resolution;
    let mut pattern = vec![0.0; size];
    let center = resolution as f64 / 2.0;
    let res_f = resolution as f64;

    pattern
        .par_chunks_mut(resolution)
        .enumerate()
        .for_each(|(y, row)| {
            let dy = y as f64 - center;
            let dy2 = dy * dy;
            for (x, val_out) in row.iter_mut().enumerate() {
                let dx = x as f64 - center;
                let r = (dx * dx + dy2).sqrt();
                let wave = (2.0 * PI * frequency * r / res_f).cos();
                let envelope = (-damping * r / res_f).exp();
                *val_out = ((wave * envelope + 1.0) / 2.0).clamp(0.0, 1.0);
            }
        });
    pattern
}

/// Generate a Lissajous figure as a 2D pattern.
pub fn lissajous_pattern(
    _resolution: usize,
    freq_x: f64,
    freq_y: f64,
    phase_offset: f64,
    n_points: usize,
) -> Vec<(f64, f64)> {
    (0..n_points)
        .map(|i| {
            let t = 2.0 * PI * i as f64 / n_points as f64;
            let x = (freq_x * t).sin();
            let y = (freq_y * t + phase_offset).sin();
            (x, y)
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_chladni_dimensions() {
        let pattern = chladni_pattern(64, 3, 5, 440.0);
        assert_eq!(pattern.len(), 64 * 64);
    }

    #[test]
    fn test_chladni_bounded() {
        let pattern = chladni_pattern(32, 2, 3, 300.0);
        assert!(pattern.iter().all(|&v| (0.0..=1.0).contains(&v)));
    }

    #[test]
    fn test_faraday_dimensions() {
        let pattern = faraday_pattern(64, 10.0, 0.5);
        assert_eq!(pattern.len(), 64 * 64);
    }

    #[test]
    fn test_faraday_bounded() {
        let pattern = faraday_pattern(32, 5.0, 1.0);
        assert!(pattern.iter().all(|&v| (0.0..=1.0).contains(&v)));
    }

    #[test]
    fn test_lissajous_points() {
        let points = lissajous_pattern(256, 3.0, 2.0, PI / 2.0, 1000);
        assert_eq!(points.len(), 1000);
        assert!(points.iter().all(|(x, y)| x.abs() <= 1.0 && y.abs() <= 1.0));
    }

    #[test]
    fn test_chladni_symmetry() {
        let pattern = chladni_pattern(64, 2, 2, 200.0);
        // Symmetric modes should have equal corners
        let tl = pattern[0];
        let tr = pattern[63];
        assert!((tl - tr).abs() < 0.01);
    }
}
