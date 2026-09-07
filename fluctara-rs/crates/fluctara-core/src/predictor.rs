// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Predictor

//! Session outcome predictor: linear regression on session history.

/// Observation for regression: features → target EVS.
#[derive(Clone, Debug)]
pub struct SessionFeatures {
    /// Session length in minutes, divided by 60 before it reaches the model.
    pub duration_min: f64,
    /// Binaural beat frequency in hertz, divided by 40 before it reaches the
    /// model.
    pub beat_hz: f64,
    /// Carrier frequency in hertz, divided by 1 000 before it reaches the model.
    pub carrier_hz: f64,
    /// Amplitude scale, used as given because it is already around unity.
    ///
    /// The three divisors above are fixed constants, not statistics of the
    /// training data. They put typical values near one so a single learning
    /// rate suits every feature; a session outside those ranges is not rescaled
    /// or rejected, it simply enters the model larger than the fit expected.
    pub intensity: f64,
}

/// Simple linear regression weights (no intercept, features normalized).
pub struct LinearPredictor {
    weights: Vec<f64>,
    bias: f64,
    trained: bool,
}

impl LinearPredictor {
    /// Build an untrained predictor with zero weights and a bias of 50.
    ///
    /// Before [`Self::train`] runs, [`Self::predict`] returns that bias for
    /// every input — the midpoint of the 0-to-100 EVS range, chosen so an
    /// untrained model is uninformative rather than confidently wrong. Check
    /// [`Self::is_trained`] rather than reading a constant prediction as one.
    pub fn new() -> Self {
        Self {
            weights: vec![0.0; 4],
            bias: 50.0,
            trained: false,
        }
    }

    /// Train on (features, evs_score) pairs using gradient descent.
    pub fn train(&mut self, data: &[(SessionFeatures, f64)], learning_rate: f64, epochs: usize) {
        if data.is_empty() {
            return;
        }
        let n = data.len() as f64;

        for _ in 0..epochs {
            let mut grad_w = [0.0; 4];
            let mut grad_b = 0.0;

            for (feat, target) in data {
                let pred = self.predict_raw(feat);
                let err = pred - target;
                let x = Self::to_vec(feat);
                for (j, gw) in grad_w.iter_mut().enumerate() {
                    *gw += err * x[j] / n;
                }
                grad_b += err / n;
            }

            for (j, w) in self.weights.iter_mut().enumerate() {
                *w -= learning_rate * grad_w[j];
            }
            self.bias -= learning_rate * grad_b;
        }
        self.trained = true;
    }

    /// Predict EVS score for given features.
    pub fn predict(&self, features: &SessionFeatures) -> f64 {
        self.predict_raw(features).clamp(0.0, 100.0)
    }

    /// Report whether [`Self::train`] has completed at least once.
    ///
    /// This says training ran, not that it converged or that it fitted
    /// anything: `train` on an empty slice returns without setting this, but
    /// any non-empty slice sets it however poor the fit.
    pub fn is_trained(&self) -> bool {
        self.trained
    }

    fn predict_raw(&self, features: &SessionFeatures) -> f64 {
        let x = Self::to_vec(features);
        let mut sum = self.bias;
        for (w, xi) in self.weights.iter().zip(x.iter()) {
            sum += w * xi;
        }
        sum
    }

    fn to_vec(f: &SessionFeatures) -> [f64; 4] {
        [
            f.duration_min / 60.0,
            f.beat_hz / 40.0,
            f.carrier_hz / 1000.0,
            f.intensity,
        ]
    }
}

impl Default for LinearPredictor {
    fn default() -> Self {
        Self::new()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_untrained_predicts_bias() {
        let pred = LinearPredictor::new();
        let feat = SessionFeatures {
            duration_min: 30.0,
            beat_hz: 10.0,
            carrier_hz: 300.0,
            intensity: 0.7,
        };
        let score = pred.predict(&feat);
        assert!((score - 50.0).abs() < 1.0);
    }

    #[test]
    fn test_train_improves() {
        let mut pred = LinearPredictor::new();
        let data: Vec<(SessionFeatures, f64)> = (0..20)
            .map(|i| {
                let dur = 20.0 + i as f64;
                (
                    SessionFeatures {
                        duration_min: dur,
                        beat_hz: 10.0,
                        carrier_hz: 300.0,
                        intensity: 0.7,
                    },
                    50.0 + dur * 0.5,
                )
            })
            .collect();

        let before = pred.predict(&data[10].0);
        pred.train(&data, 0.1, 100);
        let after = pred.predict(&data[10].0);
        assert!(pred.is_trained());
        // After training, prediction should be closer to target
        let target = data[10].1;
        assert!(
            (after - target).abs() < (before - target).abs(),
            "Before: {before}, After: {after}, Target: {target}"
        );
    }

    #[test]
    fn test_predict_clamped() {
        let mut pred = LinearPredictor::new();
        pred.bias = 200.0;
        let feat = SessionFeatures {
            duration_min: 30.0,
            beat_hz: 10.0,
            carrier_hz: 300.0,
            intensity: 0.7,
        };
        assert_eq!(pred.predict(&feat), 100.0);
    }

    #[test]
    fn test_default() {
        let pred = LinearPredictor::default();
        assert!(!pred.is_trained());
    }
}
