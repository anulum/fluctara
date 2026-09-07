// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — NLI Backend Interface

//! The natural-language-inference boundary, and a model-free stand-in for it.
//!
//! [`NliBackend`] scores how far a hypothesis diverges from a premise. The
//! implementations here do no inference: [`HeuristicNli`] matches three fixed
//! phrases and otherwise counts word overlap, and [`ExternalNli`] forwards to a
//! caller-supplied function, which is how the PyO3 layer reaches the model that
//! lives on the Python side.
//!
//! A divergence from [`HeuristicNli`] is a lexical statistic. It is not a
//! judgement about entailment and must not be reported as one.

/// Trait for NLI backends.
///
/// Returns logical divergence ∈ [0, 1]:
/// - 0.0 = entailment (fully consistent)
/// - 0.5 = neutral
/// - 1.0 = contradiction
pub trait NliBackend: Send + Sync {
    /// Score how far `hypothesis` diverges from `premise`, in `[0, 1]`.
    ///
    /// Implementations are expected to return 0 for entailment, 0.5 for
    /// neutral and 1 for contradiction. Nothing clamps the result on the way
    /// out, so a caller relying on the range is relying on the backend.
    fn score(&self, premise: &str, hypothesis: &str) -> f64;
}

/// Deterministic heuristic NLI scorer (no model required).
///
/// Mirrors `NLIScorer._heuristic_score()` from `nli.py:133-149`.
/// Used for testing and as a fallback when no model is available.
pub struct HeuristicNli;

impl NliBackend for HeuristicNli {
    fn score(&self, _premise: &str, hypothesis: &str) -> f64 {
        let h_lower = hypothesis.to_lowercase();

        if h_lower.contains("consistent with reality") {
            return 0.1;
        }
        if h_lower.contains("opposite is true") {
            return 0.9;
        }
        if h_lower.contains("depends on your perspective") {
            return 0.5;
        }

        // Simple keyword overlap heuristic. The lowercased strings are bound
        // to locals and borrowed from; `String::leak` was used here to satisfy
        // the borrow checker and it does what it says — every call permanently
        // surrendered both allocations, about 156 bytes a call.
        let p_lower = _premise.to_lowercase();
        let p_words: std::collections::HashSet<&str> = p_lower.split_whitespace().collect();
        let h_words: std::collections::HashSet<&str> = h_lower.split_whitespace().collect();

        if p_words.is_empty() {
            return 0.5;
        }

        let overlap = p_words.intersection(&h_words).count() as f64;
        let max_len = p_words.len().max(1) as f64;
        (0.5 - (overlap / max_len) * 0.3).clamp(0.1, 0.9)
    }
}

/// External NLI backend that calls a scoring function pointer.
///
/// Used by the PyO3 FFI layer to delegate NLI scoring back to Python
/// (where the DeBERTa model lives) while keeping the rest of the
/// hot path in Rust.
pub struct ExternalNli {
    #[allow(clippy::type_complexity)]
    score_fn: Box<dyn Fn(&str, &str) -> f64 + Send + Sync>,
}

impl ExternalNli {
    /// Wrap a scoring function as an [`NliBackend`].
    ///
    /// Called once per scored claim on whichever thread is scoring, which is
    /// why the closure must be `Send + Sync`. When it delegates to Python it
    /// must acquire the GIL itself, and its latency is paid inside the token
    /// stream waiting on the score.
    pub fn new(score_fn: impl Fn(&str, &str) -> f64 + Send + Sync + 'static) -> Self {
        Self {
            score_fn: Box::new(score_fn),
        }
    }
}

impl NliBackend for ExternalNli {
    fn score(&self, premise: &str, hypothesis: &str) -> f64 {
        (self.score_fn)(premise, hypothesis)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_heuristic_entailment() {
        let nli = HeuristicNli;
        assert!((nli.score("test", "consistent with reality") - 0.1).abs() < 1e-9);
    }

    #[test]
    fn test_heuristic_contradiction() {
        let nli = HeuristicNli;
        assert!((nli.score("test", "the opposite is true") - 0.9).abs() < 1e-9);
    }

    #[test]
    fn test_heuristic_neutral() {
        let nli = HeuristicNli;
        assert!((nli.score("test", "it depends on your perspective") - 0.5).abs() < 1e-9);
    }

    #[test]
    fn test_heuristic_default_range() {
        let nli = HeuristicNli;
        let score = nli.score("the sky is blue", "something unrelated");
        assert!((0.1..=0.9).contains(&score));
    }

    #[test]
    fn test_external_nli() {
        let nli = ExternalNli::new(|_p, _h| 0.42);
        assert!((nli.score("a", "b") - 0.42).abs() < 1e-9);
    }
}
