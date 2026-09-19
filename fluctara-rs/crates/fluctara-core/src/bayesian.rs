// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Bayesian

//! Bayesian optimization via Upper Confidence Bound (UCB) acquisition.
//! Used by the SCIP adaptive protocol engine for parameter tuning.

/// Single observation: parameter vector + observed score.
#[derive(Clone, Debug)]
pub struct Observation {
    /// The parameter vector that was evaluated, ordered to match the optimiser's
    /// bounds. A vector shorter than the bounds is silently truncated by the
    /// distance metric rather than rejected.
    pub params: Vec<f64>,
    /// What that vector scored. Higher is better — the optimiser maximises, and
    /// a caller minimising a cost must negate it before recording.
    pub score: f64,
}

/// Parameter bounds: (min, max) per dimension.
pub type Bounds = Vec<(f64, f64)>;

/// UCB-based optimiser over an inverse-distance surrogate.
///
/// "Bayesian" names the acquisition strategy, not the surrogate: there is no
/// Gaussian process here. [`Self::suggest`] predicts from an inverse-distance
/// weighting of the observations, and the "variance" its confidence bound uses
/// is the weighted spread of nearby scores. That falls near recorded points and
/// rises between them, which is the behaviour exploration needs, but it is
/// bounded by the spread of the scores already seen rather than growing without
/// limit away from them. A region nothing has visited is therefore not
/// distinguished from one visited by points that happened to agree, and a
/// single observation gives zero variance everywhere.
pub struct BayesianOptimizer {
    bounds: Bounds,
    observations: Vec<Observation>,
    best_score: f64,
    best_params: Option<Vec<f64>>,
}

impl BayesianOptimizer {
    /// Build an optimiser over the given per-dimension `(min, max)` bounds.
    ///
    /// The bounds define both the sampling range and the scale the distance
    /// metric normalises by, so a dimension given an unrealistically wide bound
    /// is treated as nearer to everything than it should be. They are not
    /// validated: a reversed or zero-width bound normalises by one instead.
    pub fn new(bounds: Bounds) -> Self {
        Self {
            bounds,
            observations: Vec::new(),
            best_score: f64::NEG_INFINITY,
            best_params: None,
        }
    }

    /// Record an evaluated parameter vector and update the running best.
    ///
    /// Every observation is kept. Both the surrogate and each `suggest` call
    /// walk the whole set twice, so the cost of a suggestion grows linearly
    /// with the number of observations recorded and nothing here bounds it.
    pub fn add_observation(&mut self, params: Vec<f64>, score: f64) {
        if score > self.best_score {
            self.best_score = score;
            self.best_params = Some(params.clone());
        }
        self.observations.push(Observation { params, score });
    }

    /// How many observations have been recorded.
    ///
    /// Below five, [`Self::suggest`] ignores them and samples at random.
    pub fn observation_count(&self) -> usize {
        self.observations.len()
    }

    /// Return the best parameters seen and their score.
    ///
    /// The parameters are `None` and the score `f64::NEG_INFINITY` until the
    /// first observation arrives. This reports the best **observed** point, not
    /// an optimum: it is whichever recorded evaluation scored highest.
    pub fn best(&self) -> (Option<&[f64]>, f64) {
        (self.best_params.as_deref(), self.best_score)
    }

    /// Suggest next parameters using UCB acquisition over random candidates.
    pub fn suggest(&self, exploration: f64, n_candidates: usize, rng_seed: u64) -> Vec<f64> {
        if self.observations.len() < 5 {
            return self.random_sample(rng_seed);
        }

        let mut best_ucb = f64::NEG_INFINITY;
        let mut best_candidate = self.random_sample(rng_seed);

        for i in 0..n_candidates {
            let candidate = self.random_sample(rng_seed.wrapping_add(i as u64 + 1));
            let (mean, var) = self.predict(&candidate);
            let ucb = mean + exploration * (var + 0.01).sqrt();
            if ucb > best_ucb {
                best_ucb = ucb;
                best_candidate = candidate;
            }
        }
        best_candidate
    }

    fn predict(&self, candidate: &[f64]) -> (f64, f64) {
        if self.observations.is_empty() {
            return (0.0, 1.0);
        }

        let mut total_weight = 0.0;
        let mut weighted_sum = 0.0;
        for obs in &self.observations {
            let dist = self.distance(candidate, &obs.params);
            let w = 1.0 / (dist + 0.1);
            weighted_sum += w * obs.score;
            total_weight += w;
        }
        let mean = weighted_sum / total_weight;

        let mut weighted_var = 0.0;
        for obs in &self.observations {
            let dist = self.distance(candidate, &obs.params);
            let w = 1.0 / (dist + 0.1);
            weighted_var += w * (obs.score - mean).powi(2);
        }
        let var = weighted_var / total_weight;
        (mean, var)
    }

    fn distance(&self, a: &[f64], b: &[f64]) -> f64 {
        let mut sum = 0.0;
        for ((lo, hi), (ai, bi)) in self.bounds.iter().zip(a.iter().zip(b.iter())) {
            let span = hi - lo;
            let span = if span > 0.0 { span } else { 1.0 };
            let diff = (ai - bi) / span;
            sum += diff * diff;
        }
        sum.sqrt()
    }

    fn random_sample(&self, seed: u64) -> Vec<f64> {
        // Simple LCG PRNG — deterministic for testing
        let mut state = seed;
        self.bounds
            .iter()
            .map(|(lo, hi)| {
                state = state
                    .wrapping_mul(6364136223846793005)
                    .wrapping_add(1442695040888963407);
                // Take the top 32 bits, not 33. Shifting by 33 leaves a
                // 31-bit value that divides into `u32::MAX` to at most 0.5, so
                // every candidate fell in the lower half of its bounds and the
                // optimiser could not propose a parameter above the midpoint.
                let t = ((state >> 32) as f64) / (u32::MAX as f64);
                lo + t * (hi - lo)
            })
            .collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_empty_optimizer() {
        let opt = BayesianOptimizer::new(vec![(0.0, 1.0), (0.0, 10.0)]);
        assert_eq!(opt.observation_count(), 0);
        let (best, score) = opt.best();
        assert!(best.is_none());
        assert!(score == f64::NEG_INFINITY);
    }

    #[test]
    fn test_tracks_best() {
        let mut opt = BayesianOptimizer::new(vec![(0.0, 10.0)]);
        opt.add_observation(vec![3.0], 0.5);
        opt.add_observation(vec![7.0], 0.9);
        opt.add_observation(vec![5.0], 0.7);
        let (best, score) = opt.best();
        assert_eq!(score, 0.9);
        assert_eq!(best.unwrap(), &[7.0]);
    }

    #[test]
    fn test_suggest_explores_below_threshold() {
        let opt = BayesianOptimizer::new(vec![(0.0, 1.0)]);
        let params = opt.suggest(0.2, 50, 42);
        assert!(params[0] >= 0.0 && params[0] <= 1.0);
    }

    #[test]
    fn test_suggest_exploits_with_data() {
        let mut opt = BayesianOptimizer::new(vec![(0.0, 10.0)]);
        for i in 0..10 {
            opt.add_observation(vec![i as f64], (10.0 - (i as f64 - 7.0).abs()) / 10.0);
        }
        let params = opt.suggest(0.1, 100, 99);
        assert!(params[0] >= 0.0 && params[0] <= 10.0);
    }

    #[test]
    fn sampling_reaches_the_upper_half_of_every_bound() {
        // The range assertions above pass for any generator confined to a
        // sub-interval of the bounds, which is how a candidate sampler that
        // could only ever reach the midpoint went unnoticed. Coverage of the
        // upper half is the property those assertions cannot express.
        let opt = BayesianOptimizer::new(vec![(0.0, 1.0), (-4.0, 4.0)]);
        let mut highest = [f64::NEG_INFINITY; 2];
        for seed in 0..512u64 {
            for (slot, value) in highest.iter_mut().zip(opt.suggest(0.2, 1, seed)) {
                *slot = slot.max(value);
            }
        }
        assert!(highest[0] > 0.9, "first bound reached only {}", highest[0]);
        assert!(highest[1] > 3.2, "second bound reached only {}", highest[1]);
    }

    #[test]
    fn test_deterministic_with_same_seed() {
        let opt = BayesianOptimizer::new(vec![(0.0, 1.0), (0.0, 1.0)]);
        let a = opt.suggest(0.2, 10, 42);
        let b = opt.suggest(0.2, 10, 42);
        assert_eq!(a, b);
    }
}
