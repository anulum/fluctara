// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Adaptation

//! Threshold-based adaptation rules for closed-loop feedback.
//!
//! Ported from CCW's closed_loop_orchestrator.py AdaptationRule.

/// Which side of its threshold a metric must be on for a rule to trigger.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Condition {
    /// The metric is strictly greater than the threshold.
    Above,
    /// The metric is strictly less than the threshold.
    Below,
}

/// One threshold rule: when a metric crosses its threshold, adjust one entrainment parameter.
#[derive(Debug, Clone)]
pub struct AdaptationRule {
    /// Stable rule name, reported in every outcome it produces.
    pub name: &'static str,
    /// Index of the metric this rule reads in the slice passed to [`AdaptationRuleEvaluator::evaluate`].
    pub metric_index: usize,
    /// Side of the threshold that triggers the rule.
    pub condition: Condition,
    /// Threshold the metric is compared with, in the metric's own units (0–1 for the default rules).
    pub threshold: f64,
    /// Index of the entrainment parameter the adjustment applies to (0 = primary frequency).
    pub target_param_index: usize,
    /// Signed change to apply to that parameter, in its own units (Hz for the primary frequency).
    pub adjustment: f64,
    /// Minimum session time, in seconds, between two triggers of this rule.
    pub cooldown_s: f64,
    last_triggered_s: f64,
}

impl AdaptationRule {
    /// Build a rule that has never triggered, so its first evaluation is not held by the cooldown.
    pub fn new(
        name: &'static str,
        metric_index: usize,
        condition: Condition,
        threshold: f64,
        target_param_index: usize,
        adjustment: f64,
        cooldown_s: f64,
    ) -> Self {
        Self {
            name,
            metric_index,
            condition,
            threshold,
            target_param_index,
            adjustment,
            cooldown_s,
            last_triggered_s: f64::NEG_INFINITY,
        }
    }

    fn evaluate(&self, metric_value: f64) -> bool {
        match self.condition {
            Condition::Above => metric_value > self.threshold,
            Condition::Below => metric_value < self.threshold,
        }
    }
}

/// A rule that triggered in one evaluation, with the adjustment it asks for.
#[derive(Debug, Clone)]
pub struct RuleOutcome {
    /// Name of the rule that triggered.
    pub rule_name: &'static str,
    /// Index of the entrainment parameter to adjust.
    pub param_index: usize,
    /// Signed change to apply to that parameter, copied from the rule.
    pub adjustment: f64,
    /// How far the metric is past the threshold, `|value − threshold| / (0.5·|threshold| + 0.1)`, capped at 1.
    pub confidence: f64,
}

/// Evaluates a fixed set of adaptation rules and keeps each rule's cooldown.
pub struct AdaptationRuleEvaluator {
    rules: Vec<AdaptationRule>,
}

impl AdaptationRuleEvaluator {
    /// Build an evaluator over `rules`, evaluated in the given order.
    pub fn new(rules: Vec<AdaptationRule>) -> Self {
        Self { rules }
    }

    /// Evaluate all rules against current metrics. Returns triggered adjustments.
    /// `metrics` is a flat slice indexed by each rule's `metric_index`; a NaN entry
    /// marks an unavailable metric and never triggers a rule (no comparison with NaN
    /// passes). `current_time_s` is the session clock for cooldown tracking.
    pub fn evaluate(&mut self, metrics: &[f64], current_time_s: f64) -> Vec<RuleOutcome> {
        let mut outcomes = Vec::new();

        for rule in &mut self.rules {
            if rule.metric_index >= metrics.len() {
                continue;
            }
            if current_time_s - rule.last_triggered_s < rule.cooldown_s {
                continue;
            }

            let value = metrics[rule.metric_index];
            if rule.evaluate(value) {
                let distance = (value - rule.threshold).abs();
                let confidence = (distance / (rule.threshold.abs() * 0.5 + 0.1)).min(1.0);

                outcomes.push(RuleOutcome {
                    rule_name: rule.name,
                    param_index: rule.target_param_index,
                    adjustment: rule.adjustment,
                    confidence,
                });
                rule.last_triggered_s = current_time_s;
            }
        }

        outcomes
    }

    /// Number of rules this evaluator holds.
    pub fn rule_count(&self) -> usize {
        self.rules.len()
    }

    /// Default CCW adaptation rules.
    /// Metric indices: 0=stress, 1=coherence, 2=focus, 3=arousal, each in 0–1
    /// (`fluctara.closedloop.state_metrics` builds them). Param indices: 0=primary_frequency.
    pub fn default_rules() -> Self {
        Self::new(vec![
            // High stress → lower frequency by 2 Hz
            AdaptationRule::new(
                "stress_high_reduce_freq",
                0,
                Condition::Above,
                0.7,
                0,
                -2.0,
                45.0,
            ),
            // Low coherence → set to Schumann 7.83 Hz (expressed as adjustment to be applied)
            AdaptationRule::new(
                "coherence_low_schumann",
                1,
                Condition::Below,
                0.4,
                0,
                -2.17,
                60.0,
            ),
            // Low focus → nudge toward SMR 14 Hz
            AdaptationRule::new("focus_low_smr", 2, Condition::Below, 0.4, 0, 4.0, 45.0),
            // High arousal → nudge toward alpha 10 Hz
            AdaptationRule::new(
                "arousal_high_alpha",
                3,
                Condition::Above,
                0.8,
                0,
                -4.0,
                30.0,
            ),
        ])
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_above_condition_triggers() {
        let mut engine = AdaptationRuleEvaluator::new(vec![AdaptationRule::new(
            "test",
            0,
            Condition::Above,
            0.5,
            0,
            -1.0,
            0.0,
        )]);
        let outcomes = engine.evaluate(&[0.8], 0.0);
        assert_eq!(outcomes.len(), 1);
        assert!((outcomes[0].adjustment - (-1.0)).abs() < 1e-10);
    }

    #[test]
    fn test_below_condition_triggers() {
        let mut engine = AdaptationRuleEvaluator::new(vec![AdaptationRule::new(
            "test",
            0,
            Condition::Below,
            0.5,
            0,
            2.0,
            0.0,
        )]);
        let outcomes = engine.evaluate(&[0.3], 0.0);
        assert_eq!(outcomes.len(), 1);
    }

    #[test]
    fn test_nan_metric_never_triggers() {
        // The coordinator passes NaN for a metric whose inputs are unavailable.
        let mut engine = AdaptationRuleEvaluator::default_rules();
        assert!(engine.evaluate(&[f64::NAN; 4], 0.0).is_empty());
    }

    #[test]
    fn test_no_trigger_when_not_met() {
        let mut engine = AdaptationRuleEvaluator::new(vec![AdaptationRule::new(
            "test",
            0,
            Condition::Above,
            0.5,
            0,
            -1.0,
            0.0,
        )]);
        let outcomes = engine.evaluate(&[0.3], 0.0);
        assert!(outcomes.is_empty());
    }

    #[test]
    fn test_cooldown_prevents_retrigger() {
        let mut engine = AdaptationRuleEvaluator::new(vec![AdaptationRule::new(
            "test",
            0,
            Condition::Above,
            0.5,
            0,
            -1.0,
            10.0,
        )]);
        let outcomes = engine.evaluate(&[0.8], 0.0);
        assert_eq!(outcomes.len(), 1);
        // Within cooldown
        let outcomes = engine.evaluate(&[0.8], 5.0);
        assert!(outcomes.is_empty());
        // After cooldown
        let outcomes = engine.evaluate(&[0.8], 11.0);
        assert_eq!(outcomes.len(), 1);
    }

    #[test]
    fn test_out_of_bounds_metric_skipped() {
        let mut engine = AdaptationRuleEvaluator::new(vec![AdaptationRule::new(
            "test",
            5,
            Condition::Above,
            0.5,
            0,
            -1.0,
            0.0,
        )]);
        let outcomes = engine.evaluate(&[0.8], 0.0);
        assert!(outcomes.is_empty());
    }

    #[test]
    fn test_default_rules_count() {
        let engine = AdaptationRuleEvaluator::default_rules();
        assert_eq!(engine.rule_count(), 4);
    }

    #[test]
    fn test_confidence_increases_with_distance() {
        let mut engine = AdaptationRuleEvaluator::new(vec![AdaptationRule::new(
            "test",
            0,
            Condition::Above,
            0.5,
            0,
            -1.0,
            0.0,
        )]);
        let outcomes_close = engine.evaluate(&[0.51], 0.0);
        let outcomes_far = engine.evaluate(&[0.9], 1.0);
        assert!(outcomes_far[0].confidence > outcomes_close[0].confidence);
    }
}
