// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Fluctara Engine Configuration

use serde::{Deserialize, Serialize};

use crate::error::{FluctaraError, FluctaraResult};

/// Runtime configuration for the Fluctara Engine.
///
/// Contains only the parameters needed for the hot-path safety gate.
/// The full `DirectorConfig` stays in Python; this is the subset
/// that crosses the FFI boundary.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FluctaraConfig {
    /// Approval threshold: coherence must be >= this to pass.
    /// Default: 0.6 (from Python DirectorConfig.coherence_threshold).
    pub coherence_threshold: f64,

    /// Absolute safety floor: token stream severed if score drops below.
    /// Default: 0.5 (from Python DirectorConfig.hard_limit).
    pub hard_limit: f64,

    /// Weight for logical divergence in composite score.
    /// Default: 0.6 (from Python CoherenceScorer.W_LOGIC).
    pub w_logic: f64,

    /// Weight for factual divergence in composite score.
    /// Default: 0.4 (from Python CoherenceScorer.W_FACT).
    pub w_fact: f64,

    /// Number of tokens in sliding coherence window.
    /// Default: 10 (from Python StreamingKernel.window_size).
    pub window_size: usize,

    /// Halt if sliding window average drops below this.
    /// Default: 0.55 (from Python StreamingKernel.window_threshold).
    pub window_threshold: f64,

    /// Tokens to check for downward trend.
    /// Default: 5 (from Python StreamingKernel.trend_window).
    pub trend_window: usize,

    /// Halt if coherence drops more than this over trend window.
    /// Default: 0.15 (from Python StreamingKernel.trend_threshold).
    pub trend_threshold: f64,

    /// Scoring history window size.
    /// Default: 5 (from Python CoherenceScorer.history_window).
    pub history_window: usize,

    /// Maximum scoring deadline in milliseconds.
    /// Default: 50 (from Fluctara Prevention Protocols §2.2).
    pub deadline_ms: u64,

    /// Logit entropy limit (bits per token). Stream terminated above this.
    /// Default: 1.2 (from Fluctara Prevention Protocols §2.1).
    pub logit_entropy_limit: f64,
}

impl Default for FluctaraConfig {
    fn default() -> Self {
        Self {
            coherence_threshold: 0.6,
            hard_limit: 0.5,
            w_logic: 0.6,
            w_fact: 0.4,
            window_size: 10,
            window_threshold: 0.55,
            trend_window: 5,
            trend_threshold: 0.15,
            history_window: 5,
            deadline_ms: 50,
            logit_entropy_limit: 1.2,
        }
    }
}

impl FluctaraConfig {
    /// Check the hot-path threshold, weight-sum, window, trend and deadline constraints.
    ///
    /// Returns FluctaraError::Config on the first failed check. This is not an
    /// exhaustive finite-value/range check: window_threshold, history_window
    /// and logit_entropy_limit are not checked, individual weights are not
    /// bounded, and NaN can pass the weight-sum/trend-threshold comparisons.
    pub fn validate(&self) -> FluctaraResult<()> {
        if !(0.0..=1.0).contains(&self.coherence_threshold) {
            return Err(FluctaraError::Config(format!(
                "coherence_threshold must be in [0, 1], got {}",
                self.coherence_threshold
            )));
        }
        if !(0.0..=1.0).contains(&self.hard_limit) {
            return Err(FluctaraError::Config(format!(
                "hard_limit must be in [0, 1], got {}",
                self.hard_limit
            )));
        }
        if (self.w_logic + self.w_fact - 1.0).abs() > 1e-9 {
            return Err(FluctaraError::Config(format!(
                "w_logic + w_fact must equal 1.0, got {} + {} = {}",
                self.w_logic,
                self.w_fact,
                self.w_logic + self.w_fact
            )));
        }
        if self.window_size < 1 {
            return Err(FluctaraError::Config(format!(
                "window_size must be >= 1, got {}",
                self.window_size
            )));
        }
        if self.trend_window < 2 {
            return Err(FluctaraError::Config(format!(
                "trend_window must be >= 2, got {}",
                self.trend_window
            )));
        }
        if self.trend_threshold <= 0.0 {
            return Err(FluctaraError::Config(format!(
                "trend_threshold must be > 0, got {}",
                self.trend_threshold
            )));
        }
        if self.deadline_ms == 0 {
            return Err(FluctaraError::Config("deadline_ms must be > 0".to_string()));
        }
        Ok(())
    }

    /// Deserialize JSON without calling validate.
    ///
    /// Parsing errors become FluctaraError::Config. Call validate explicitly
    /// before handing the result to a text-engine safety gate.
    pub fn from_json(json: &str) -> FluctaraResult<Self> {
        serde_json::from_str(json)
            .map_err(|e| FluctaraError::Config(format!("JSON parse error: {e}")))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn default_validates() {
        assert!(FluctaraConfig::default().validate().is_ok());
    }

    #[test]
    fn invalid_coherence_threshold() {
        let c = FluctaraConfig {
            coherence_threshold: 1.5,
            ..Default::default()
        };
        assert!(c.validate().is_err());
        let c = FluctaraConfig {
            coherence_threshold: -0.1,
            ..Default::default()
        };
        assert!(c.validate().is_err());
    }

    #[test]
    fn invalid_hard_limit() {
        let c = FluctaraConfig {
            hard_limit: 2.0,
            ..Default::default()
        };
        assert!(c.validate().is_err());
    }

    #[test]
    fn invalid_weights() {
        let c = FluctaraConfig {
            w_logic: 0.7,
            w_fact: 0.5,
            ..Default::default()
        };
        assert!(c.validate().is_err());
    }

    #[test]
    fn smallest_supported_windows_validate() {
        let config = FluctaraConfig {
            window_size: 1,
            trend_window: 2,
            ..Default::default()
        };
        assert!(config.validate().is_ok());
    }

    #[test]
    fn closest_representable_sums_straddle_weight_tolerance() {
        // Subtracting 1.0 near this threshold produces multiples of the
        // spacing immediately below 1.0. That spacing cannot represent 1e-9.
        let spacing = 1.0_f64 - 1.0_f64.next_down();
        assert_ne!((1e-9 / spacing).fract(), 0.0);
        let acceptable = (1.0_f64 + 1e-9).next_down();
        let rejected = acceptable.next_up();
        let config = FluctaraConfig {
            w_logic: acceptable,
            w_fact: 0.0,
            ..Default::default()
        };
        assert!(config.validate().is_ok());
        assert!(
            FluctaraConfig {
                w_logic: rejected,
                ..config
            }
            .validate()
            .is_err()
        );
    }

    #[test]
    fn invalid_window_size() {
        let c = FluctaraConfig {
            window_size: 0,
            ..Default::default()
        };
        assert!(c.validate().is_err());
    }

    #[test]
    fn invalid_trend_window() {
        let c = FluctaraConfig {
            trend_window: 1,
            ..Default::default()
        };
        assert!(c.validate().is_err());
    }

    #[test]
    fn invalid_trend_threshold() {
        let c = FluctaraConfig {
            trend_threshold: 0.0,
            ..Default::default()
        };
        assert!(c.validate().is_err());
        let c = FluctaraConfig {
            trend_threshold: -0.1,
            ..Default::default()
        };
        assert!(c.validate().is_err());
    }

    #[test]
    fn invalid_deadline() {
        let c = FluctaraConfig {
            deadline_ms: 0,
            ..Default::default()
        };
        assert!(c.validate().is_err());
    }

    #[test]
    fn from_json_valid() {
        let json = serde_json::to_string(&FluctaraConfig::default()).unwrap();
        let c = FluctaraConfig::from_json(&json).unwrap();
        assert!(c.validate().is_ok());
    }

    #[test]
    fn from_json_invalid() {
        assert!(FluctaraConfig::from_json("{bad-json").is_err());
    }

    #[test]
    fn serde_roundtrip() {
        let c = FluctaraConfig::default();
        let json = serde_json::to_string(&c).unwrap();
        let c2: FluctaraConfig = serde_json::from_str(&json).unwrap();
        assert!((c.coherence_threshold - c2.coherence_threshold).abs() < 1e-10);
    }
}
