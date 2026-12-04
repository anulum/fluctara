// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — SSGF NodeSpace

//! Caller-owned phases, latent coordinates and row-major spectral state.
//! Constructors allocate Gram-layout storage; public mutation must preserve shape.

use fluctara_physics::SimpleRng;

/// Mutable numerical storage for one fixed oscillator count.
///
/// No shape/finiteness validation accompanies public fields. Preserve all lengths;
/// resizing or changing n does not resize a consuming engine's scratch buffers.
pub struct NodeSpace {
    /// Fixed oscillator count; use positive n, and n<=16 for the micro/outer engine.
    pub n: usize,
    /// Gram latents in upper-triangle i-then-j order, length n*(n-1)/2.
    /// RBF consumers instead interpret floor(z.len()/n) coordinates per point.
    pub z: Vec<f64>,
    /// n oscillator phases in radians; micro steps wrap them into `[0,2*pi)`.
    pub theta: Vec<f64>,
    /// n*n row-major decoded weights; symmetric with zero diagonal for shipped decoders.
    pub w: Vec<f64>,
    /// n*n row-major target basis with eigenvectors in columns, initially all zero.
    pub phi_target: Vec<f64>,
    /// Exactly n protection flags; randomisation resets all flags to false.
    pub protected_mask: Vec<bool>,
    /// n ordered normalised-Laplacian eigenvalues after a spectral update.
    pub eigvals: Vec<f64>,
    /// n*n row-major actual eigenvectors in columns after a spectral update.
    pub eigvecs: Vec<f64>,
}

impl NodeSpace {
    /// Allocate zero-filled arrays and a false mask for `n` oscillators.
    ///
    /// Returns an error if `n * n` overflows `usize`.
    pub fn try_new(n: usize) -> Result<Self, String> {
        let n_sq = n
            .checked_mul(n)
            .ok_or_else(|| format!("NodeSpace dimension {n} overflows n * n"))?;
        let dim_z = n
            .checked_mul(n.saturating_sub(1))
            .ok_or_else(|| format!("NodeSpace dimension {n} overflows triangular latent size"))?
            / 2;
        Ok(Self {
            n,
            z: vec![0.0; dim_z],
            theta: vec![0.0; n],
            w: vec![0.0; n_sq],
            phi_target: vec![0.0; n_sq],
            protected_mask: vec![false; n],
            eigvals: vec![0.0; n],
            eigvecs: vec![0.0; n_sq],
        })
    }

    /// Allocate zero-filled arrays and a false mask for `n` oscillators (`n == 0` yields empty arrays).
    pub fn new(n: usize) -> Self {
        Self::try_new(n).expect("NodeSpace dimension n overflows allocation size")
    }

    /// Seed z in [-0.5,0.5), theta in `[0,2*pi)`, identity target and false mask.
    ///
    /// Weights/eigenpairs remain untouched. Array dimensions must still match n.
    ///
    /// # Examples
    ///
    /// ```
    /// use fluctara_ssgf::NodeSpace;
    /// let mut ns = NodeSpace::new(3);
    /// ns.w[1] = 2.0;
    /// ns.randomise(42);
    /// assert_eq!(ns.z.len(), 3);
    /// assert_eq!(ns.w[1], 2.0); // randomisation is not a decoder
    /// assert_eq!(ns.phi_target, vec![1.,0.,0.,0.,1.,0.,0.,0.,1.]);
    /// ```
    pub fn randomise(&mut self, seed: u64) {
        let mut rng = SimpleRng::new(seed);

        // Random z in [-0.5, 0.5]
        for v in self.z.iter_mut() {
            *v = rng.next_f64() - 0.5;
        }

        // Random theta in [0, 2π)
        let tau = std::f64::consts::TAU;
        for v in self.theta.iter_mut() {
            *v = rng.next_f64() * tau;
        }

        // phi_target: identity-like (scaled Fiedler template)
        let n = self.n;
        for col in 0..n {
            for row in 0..n {
                self.phi_target[row * n + col] = if row == col { 1.0 } else { 0.0 };
            }
        }

        // Default: no boundary protection
        for v in self.protected_mask.iter_mut() {
            *v = false;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_node_space_dimensions() {
        let ns = NodeSpace::new(16);
        assert_eq!(ns.z.len(), 120); // 16*15/2
        assert_eq!(ns.theta.len(), 16);
        assert_eq!(ns.w.len(), 256);
        assert_eq!(ns.eigvals.len(), 16);
        assert_eq!(ns.eigvecs.len(), 256);
    }

    #[test]
    fn test_node_space_randomise() {
        let mut ns = NodeSpace::new(16);
        ns.randomise(42);
        // z should be in [-0.5, 0.5]
        assert!(ns.z.iter().all(|&v| (-0.5..=0.5).contains(&v)));
        // theta should be in [0, 2π)
        let tau = std::f64::consts::TAU;
        assert!(ns.theta.iter().all(|&v| v >= 0.0 && v < tau));
    }

    #[test]
    fn test_phi_target_identity() {
        let mut ns = NodeSpace::new(4);
        ns.randomise(1);
        // Diagonal should be 1.0
        for i in 0..4 {
            assert!((ns.phi_target[i * 4 + i] - 1.0).abs() < 1e-12);
        }
        // Off-diagonal should be 0.0
        assert!((ns.phi_target[1]).abs() < 1e-12);
    }

    #[test]
    fn test_small_node_space() {
        let ns = NodeSpace::new(2);
        assert_eq!(ns.z.len(), 1); // 2*1/2
        assert_eq!(ns.w.len(), 4);
    }
}
