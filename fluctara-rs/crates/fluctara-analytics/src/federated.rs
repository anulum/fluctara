// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Federated Learning for Global Protocol Evolution

//! Differentially private federated aggregation of protocol updates.
//!
//! Central-model DP-FedAvg (McMahan, Ramage, Talwar & Zhang 2018, *Learning
//! Differentially Private Recurrent Language Models*, ICLR): every client
//! update is norm-clipped, the clipped updates are averaged **uniformly**,
//! and calibrated noise is added to the released mean. Client-supplied
//! importance weights (EVS scores, sample counts) must not weight the mean —
//! an unbounded weight destroys the finite-sensitivity contract the noise
//! calibration relies on. The EVS score itself is released as one extra
//! clamped coordinate of the same query, so a single (ε, δ) budget covers
//! the whole response.
//!
//! Sensitivity under replace-one adjacency with `n` participants, parameter
//! clip bound `C`, and EVS clamped to `[0, 1]`:
//! `Δ₁ = (2C + 1)/n` (Laplace, L1 clipping) and
//! `Δ₂ = √(4C² + 1)/n` (Gaussian, L2 clipping).

use crate::dp::{DpMechanism, analytic_gaussian_sigma, clip_l1, clip_l2, laplace_sample};
use rand::{Rng, RngExt};
use rand_distr::StandardNormal;
use serde::{Deserialize, Serialize};
use std::collections::{BTreeSet, HashMap};

/// One client's contribution to a federated round, before any clipping.
///
/// This is the untrusted side of the boundary: every field arrives from a
/// participant and none is bounded on the way in. The aggregator's clipping is
/// what makes the sensitivity finite, so a value read from here before that
/// clipping has no bound the privacy calibration relies on.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ProtocolWeights {
    /// Names the protocol this update is for. The aggregator does **not** group
    /// by it: a released result carries the first update's id and every other
    /// update is averaged into it regardless of what its own id said. Ensuring
    /// a batch is about one protocol is the caller's job, and getting it wrong
    /// is silent.
    pub protocol_id: String,
    /// The update itself, keyed by parameter name. Keys absent from one client
    /// and present in another are treated as zero for the client that omitted
    /// them, which is the same as that client voting for no change.
    pub parameters: HashMap<String, f64>,
    /// The client's own quality score for this update, released as one extra
    /// clamped coordinate of the same query. It deliberately does **not** weight
    /// the mean: an unbounded client-supplied weight would destroy the
    /// finite-sensitivity contract the noise calibration depends on.
    pub evs_score: f64,
}

/// Central-model DP aggregator for protocol updates.
pub struct FederatedAggregator {
    epsilon: f64,
    delta: f64,
    clip_norm: f64,
    mechanism: DpMechanism,
}

impl FederatedAggregator {
    /// Build an aggregator for one privacy budget and clipping bound.
    ///
    /// `epsilon` and `delta` are the `(ε, δ)` of a **single** release. Nothing
    /// here accounts across releases: calling the aggregator twice spends twice,
    /// and tracking that total is the caller's, not this type's. `clip_norm` is
    /// the per-client bound `C` that the sensitivity formulas in the module
    /// documentation are written against, and `mechanism` selects which of
    /// those two formulas applies.
    ///
    /// No argument is validated. A non-positive `epsilon` or a `delta` outside
    /// `(0, 1)` is not a privacy guarantee, and it will not be refused here.
    pub fn new(epsilon: f64, delta: f64, clip_norm: f64, mechanism: DpMechanism) -> Self {
        Self {
            epsilon,
            delta,
            clip_norm,
            mechanism,
        }
    }

    /// Per-coordinate noise scale for a release over `n` participants.
    ///
    /// Laplace: `b = Δ₁/ε` with `Δ₁ = (2C + 1)/n` (Dwork & Roth 2014,
    /// Theorem 3.6). Gaussian: the analytic `(ε, δ)` calibration of
    /// Balle & Wang (2018) at `Δ₂ = √(4C² + 1)/n`. `None` when the privacy
    /// parameters or `n` are outside the valid domain — the caller must then
    /// refuse the release rather than emit unprotected data.
    pub fn noise_scale(&self, n: usize) -> Option<f64> {
        if n == 0 {
            return None;
        }
        if !crate::dp::positive_finite(self.epsilon) {
            return None;
        }
        if !crate::dp::positive_finite(self.clip_norm) {
            return None;
        }
        let c = self.clip_norm;
        match self.mechanism {
            DpMechanism::Laplace => {
                let l1_sensitivity = (2.0 * c + 1.0) / n as f64;
                Some(l1_sensitivity / self.epsilon)
            }
            DpMechanism::Gaussian => {
                let l2_sensitivity = (4.0 * c * c + 1.0).sqrt() / n as f64;
                analytic_gaussian_sigma(self.epsilon, self.delta, l2_sensitivity)
            }
        }
    }

    /// Aggregate local updates into one differentially private release.
    pub fn aggregate(&self, updates: Vec<ProtocolWeights>) -> Option<ProtocolWeights> {
        self.aggregate_with_rng(updates, &mut rand::rng())
    }

    /// Deterministic-RNG variant of [`Self::aggregate`] (testing, replay).
    ///
    /// Coordinate order of the release is the sorted union of parameter keys
    /// followed by the EVS coordinate; a key absent from an update
    /// contributes `0.0`. The noised EVS mean is clamped back to `[0, 1]`
    /// (post-processing preserves DP — Dwork & Roth 2014, Proposition 2.1).
    pub fn aggregate_with_rng<R: Rng + ?Sized>(
        &self,
        updates: Vec<ProtocolWeights>,
        rng: &mut R,
    ) -> Option<ProtocolWeights> {
        if updates.is_empty() {
            return None;
        }
        let n = updates.len();
        let scale = self.noise_scale(n)?;

        let keys: BTreeSet<String> = updates
            .iter()
            .flat_map(|u| u.parameters.keys().cloned())
            .collect();

        let mut param_sums = vec![0.0_f64; keys.len()];
        let mut evs_sum = 0.0_f64;
        for update in &updates {
            let raw: Vec<f64> = keys
                .iter()
                .map(|k| update.parameters.get(k).copied().unwrap_or(0.0))
                .collect();
            let clipped = match self.mechanism {
                DpMechanism::Laplace => clip_l1(&raw, self.clip_norm),
                DpMechanism::Gaussian => clip_l2(&raw, self.clip_norm),
            };
            for (sum, v) in param_sums.iter_mut().zip(&clipped) {
                *sum += v;
            }
            let evs = if update.evs_score.is_finite() {
                update.evs_score.clamp(0.0, 1.0)
            } else {
                0.0
            };
            evs_sum += evs;
        }

        let noise = |rng: &mut R| -> f64 {
            match self.mechanism {
                DpMechanism::Laplace => laplace_sample(rng, scale),
                DpMechanism::Gaussian => {
                    let z: f64 = rng.sample(StandardNormal);
                    z * scale
                }
            }
        };

        let global_params: HashMap<String, f64> = keys
            .iter()
            .zip(&param_sums)
            .map(|(k, sum)| (k.clone(), sum / n as f64 + noise(rng)))
            .collect();
        let evs_score = (evs_sum / n as f64 + noise(rng)).clamp(0.0, 1.0);

        Some(ProtocolWeights {
            protocol_id: updates[0].protocol_id.clone(),
            parameters: global_params,
            evs_score,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use rand::SeedableRng;
    use rand::rngs::StdRng;

    fn update(id: &str, params: &[(&str, f64)], evs: f64) -> ProtocolWeights {
        ProtocolWeights {
            protocol_id: id.to_string(),
            parameters: params.iter().map(|(k, v)| (k.to_string(), *v)).collect(),
            evs_score: evs,
        }
    }

    fn aggregator(mechanism: DpMechanism) -> FederatedAggregator {
        FederatedAggregator::new(1.0, 1e-5, 1.0, mechanism)
    }

    #[test]
    fn empty_updates_yield_none() {
        assert!(aggregator(DpMechanism::Laplace).aggregate(vec![]).is_none());
    }

    #[test]
    fn invalid_privacy_parameters_refuse_the_release() {
        let bad_eps = FederatedAggregator::new(0.0, 1e-5, 1.0, DpMechanism::Laplace);
        assert!(
            bad_eps
                .aggregate(vec![update("p", &[("a", 1.0)], 0.5)])
                .is_none()
        );
        let bad_clip = FederatedAggregator::new(1.0, 1e-5, 0.0, DpMechanism::Laplace);
        assert!(
            bad_clip
                .aggregate(vec![update("p", &[("a", 1.0)], 0.5)])
                .is_none()
        );
        let bad_delta = FederatedAggregator::new(1.0, 0.0, 1.0, DpMechanism::Gaussian);
        assert!(
            bad_delta
                .aggregate(vec![update("p", &[("a", 1.0)], 0.5)])
                .is_none()
        );
    }

    #[test]
    fn laplace_noise_scale_matches_the_sensitivity_contract() {
        // C = 1, n = 2, ε = 1 → Δ₁ = (2·1 + 1)/2 = 1.5 → b = 1.5.
        let agg = aggregator(DpMechanism::Laplace);
        assert!((agg.noise_scale(2).unwrap() - 1.5).abs() < 1e-12);
        // Doubling n halves the scale.
        assert!((agg.noise_scale(4).unwrap() - 0.75).abs() < 1e-12);
    }

    #[test]
    fn gaussian_noise_scale_uses_the_analytic_calibration() {
        let agg = aggregator(DpMechanism::Gaussian);
        let expected = analytic_gaussian_sigma(1.0, 1e-5, (4.0_f64 + 1.0).sqrt() / 2.0).unwrap();
        assert!((agg.noise_scale(2).unwrap() - expected).abs() < 1e-12);
    }

    #[test]
    fn seeded_aggregation_is_deterministic_and_reconstructible() {
        let agg = aggregator(DpMechanism::Laplace);
        let updates = vec![
            update("proto", &[("alpha", 0.4), ("beta", -0.2)], 0.8),
            update("proto", &[("alpha", 0.1)], 0.6),
        ];
        let a = agg
            .aggregate_with_rng(updates.clone(), &mut StdRng::seed_from_u64(7))
            .unwrap();
        let b = agg
            .aggregate_with_rng(updates.clone(), &mut StdRng::seed_from_u64(7))
            .unwrap();
        assert_eq!(a.parameters, b.parameters);
        assert_eq!(a.evs_score, b.evs_score);

        // Reconstruct: sorted keys (alpha, beta) then EVS, uniform clipped mean.
        let mut rng = StdRng::seed_from_u64(7);
        let scale = agg.noise_scale(2).unwrap();
        let c1 = clip_l1(&[0.4, -0.2], 1.0);
        let c2 = clip_l1(&[0.1, 0.0], 1.0);
        let alpha = (c1[0] + c2[0]) / 2.0 + laplace_sample(&mut rng, scale);
        let beta = (c1[1] + c2[1]) / 2.0 + laplace_sample(&mut rng, scale);
        let evs = ((0.8_f64 + 0.6) / 2.0 + laplace_sample(&mut rng, scale)).clamp(0.0, 1.0);
        assert_eq!(a.parameters["alpha"], alpha);
        assert_eq!(a.parameters["beta"], beta);
        assert_eq!(a.evs_score, evs);
        assert_eq!(a.protocol_id, "proto");
    }

    #[test]
    fn one_hostile_update_has_bounded_influence() {
        // Pre-noise means from a seeded run with and without a huge outlier
        // may differ by at most (2C + 1)/n per the sensitivity contract; with
        // C = 1, n = 2 the clipped outlier moves each mean by ≤ C/n = 0.5.
        let agg = aggregator(DpMechanism::Laplace);
        let benign = vec![
            update("proto", &[("a", 0.2)], 0.5),
            update("proto", &[("a", 0.4)], 0.5),
        ];
        let hostile = vec![
            update("proto", &[("a", 0.2)], 0.5),
            update("proto", &[("a", 1e9)], 0.5),
        ];
        let rb = agg
            .aggregate_with_rng(benign, &mut StdRng::seed_from_u64(3))
            .unwrap();
        let rh = agg
            .aggregate_with_rng(hostile, &mut StdRng::seed_from_u64(3))
            .unwrap();
        // Identical seed → identical noise; the difference is purely the
        // clipped-mean shift, which the clip bound caps at (1.0 − 0.4)/2.
        assert!((rh.parameters["a"] - rb.parameters["a"]).abs() <= 0.5 + 1e-12);
    }

    #[test]
    fn evs_release_is_clamped_and_non_finite_inputs_are_zeroed() {
        let agg = FederatedAggregator::new(100.0, 1e-5, 1.0, DpMechanism::Laplace);
        let updates = vec![
            update("proto", &[("a", 0.1)], f64::NAN),
            update("proto", &[("a", 0.1)], 9.0),
        ];
        for seed in 0..20 {
            let r = agg
                .aggregate_with_rng(updates.clone(), &mut StdRng::seed_from_u64(seed))
                .unwrap();
            assert!((0.0..=1.0).contains(&r.evs_score));
        }
    }

    #[test]
    fn gaussian_aggregation_releases_all_keys() {
        let agg = aggregator(DpMechanism::Gaussian);
        let updates = vec![
            update("proto", &[("x", 0.3), ("y", 0.1)], 0.7),
            update("proto", &[("y", 0.2), ("z", -0.1)], 0.9),
        ];
        let r = agg
            .aggregate_with_rng(updates, &mut StdRng::seed_from_u64(11))
            .unwrap();
        let mut released: Vec<&str> = r.parameters.keys().map(String::as_str).collect();
        released.sort_unstable();
        assert_eq!(released, vec!["x", "y", "z"]);
    }
}
