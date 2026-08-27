// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Causal adaptation numerical kernels

//! Deterministic kernels for bounded randomisation and constant-effect WCLS.
//!
//! The WCLS kernel uses a frozen centring probability and stabilised treatment
//! weights, followed by a Newey-West sandwich covariance with Bartlett weights.
//! It returns a numerical estimate only. Protocol integrity, missingness,
//! analysis-look, carryover, authority, and interpretation gates remain with
//! the Python causal domain package.

use sha2::{Digest, Sha256};
use thiserror::Error;

/// Validation failure from a causal numerical kernel.
#[derive(Debug, Error, PartialEq)]
pub enum CausalKernelError {
    /// Input vectors do not describe the same decisions.
    #[error("input vectors must have equal length")]
    LengthMismatch,
    /// Too few complete decisions were supplied for a two-parameter fit.
    #[error("at least three complete decisions are required")]
    InsufficientDecisions,
    /// A scalar or vector element was non-finite.
    #[error("all numerical inputs must be finite")]
    NonFinite,
    /// A probability was not strictly inside the unit interval.
    #[error("probabilities must be strictly between zero and one")]
    InvalidProbability,
    /// Baseline probability or adaptation strength violates its frozen bound.
    #[error("baseline and strength must respect their frozen bounds")]
    InvalidPolicyParameter,
    /// Feature and coefficient dimensions do not match.
    #[error("features and coefficients must have equal non-zero length")]
    InvalidFeatureDimension,
    /// Exploration bounds are incoherent.
    #[error("probability bounds must satisfy 0 < minimum < maximum < 1")]
    InvalidBounds,
    /// The weighted design matrix cannot identify an effect.
    #[error("weighted design matrix is singular")]
    SingularDesign,
}

/// Constant marginal proximal-effect WCLS estimate and diagnostics.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct WclsEstimate {
    /// Estimated intervention-minus-baseline effect in outcome units.
    pub effect: f64,
    /// Newey-West standard error of `effect`.
    pub standard_error: f64,
    /// Smallest recorded intervention probability.
    pub minimum_propensity: f64,
    /// Largest recorded intervention probability.
    pub maximum_propensity: f64,
    /// Largest stabilised assignment weight.
    pub maximum_weight: f64,
}

/// Compute a bounded intervention probability from a fixed linear score.
pub fn bounded_probability(
    features: &[f64],
    coefficients: &[f64],
    baseline: f64,
    strength: f64,
    minimum: f64,
    maximum: f64,
) -> Result<f64, CausalKernelError> {
    if features.is_empty() || features.len() != coefficients.len() {
        return Err(CausalKernelError::InvalidFeatureDimension);
    }
    if !(baseline.is_finite()
        && strength.is_finite()
        && minimum.is_finite()
        && maximum.is_finite()
        && features
            .iter()
            .chain(coefficients)
            .all(|value| value.is_finite()))
    {
        return Err(CausalKernelError::NonFinite);
    }
    if !(0.0 < minimum && minimum < maximum && maximum < 1.0) {
        return Err(CausalKernelError::InvalidBounds);
    }
    if !(minimum..=maximum).contains(&baseline) || !(0.0..=1.0).contains(&strength) {
        return Err(CausalKernelError::InvalidPolicyParameter);
    }
    let score = features
        .iter()
        .zip(coefficients)
        .map(|(feature, coefficient)| feature * coefficient)
        .sum::<f64>();
    Ok((baseline + strength * libm::tanh(score)).clamp(minimum, maximum))
}

fn update_hash(hasher: &mut Sha256, value: &[u8]) {
    hasher.update((value.len() as u64).to_be_bytes());
    hasher.update(value);
}

/// Derive a counter-based uniform draw in `[0, 1)` from immutable identifiers.
pub fn deterministic_draw(
    assignment_seed_sha256: &str,
    protocol_sha256: &str,
    participant_sha256: &str,
    decision_index: u64,
    history_sha256: &str,
    policy_state_sha256: &str,
) -> f64 {
    let mut hasher = Sha256::new();
    for value in [
        assignment_seed_sha256,
        protocol_sha256,
        participant_sha256,
        history_sha256,
        policy_state_sha256,
    ] {
        update_hash(&mut hasher, value.as_bytes());
    }
    hasher.update(decision_index.to_be_bytes());
    let digest = hasher.finalize();
    let bits = u64::from_be_bytes(
        digest[..8]
            .try_into()
            .expect("SHA-256 prefix is eight bytes"),
    );
    (bits as f64) / ((u64::MAX as f64) + 1.0)
}

fn invert_symmetric_2x2(a: f64, b: f64, d: f64) -> Option<[[f64; 2]; 2]> {
    let determinant = a * d - b * b;
    if !determinant.is_finite() || determinant <= f64::EPSILON * (a * d).abs().max(1.0) {
        return None;
    }
    Some([
        [d / determinant, -b / determinant],
        [-b / determinant, a / determinant],
    ])
}

fn quadratic_form(matrix: [[f64; 2]; 2], covariance: [[f64; 2]; 2]) -> f64 {
    let row = [matrix[1][0], matrix[1][1]];
    let left = [
        row[0] * covariance[0][0] + row[1] * covariance[1][0],
        row[0] * covariance[0][1] + row[1] * covariance[1][1],
    ];
    left[0] * row[0] + left[1] * row[1]
}

/// Estimate a constant marginal proximal effect with WCLS and HAC uncertainty.
pub fn wcls_constant_effect(
    actions: &[bool],
    propensities: &[f64],
    outcomes: &[f64],
    centring_probability: f64,
    hac_lag: usize,
) -> Result<WclsEstimate, CausalKernelError> {
    let n = actions.len();
    if propensities.len() != n || outcomes.len() != n {
        return Err(CausalKernelError::LengthMismatch);
    }
    if n < 3 {
        return Err(CausalKernelError::InsufficientDecisions);
    }
    if !centring_probability.is_finite() || outcomes.iter().any(|value| !value.is_finite()) {
        return Err(CausalKernelError::NonFinite);
    }
    if !(0.0 < centring_probability && centring_probability < 1.0)
        || propensities
            .iter()
            .any(|value| !value.is_finite() || *value <= 0.0 || *value >= 1.0)
    {
        return Err(CausalKernelError::InvalidProbability);
    }

    let rows: Vec<([f64; 2], f64, f64)> = actions
        .iter()
        .zip(propensities)
        .zip(outcomes)
        .map(|((action, propensity), outcome)| {
            let action_value = if *action { 1.0 } else { 0.0 };
            let weight = if *action {
                centring_probability / propensity
            } else {
                (1.0 - centring_probability) / (1.0 - propensity)
            };
            ([1.0, action_value - centring_probability], weight, *outcome)
        })
        .collect();

    let mut gram = [[0.0; 2]; 2];
    let mut rhs = [0.0; 2];
    for (x, weight, outcome) in &rows {
        for j in 0..2 {
            rhs[j] += weight * x[j] * outcome;
            for k in 0..2 {
                gram[j][k] += weight * x[j] * x[k];
            }
        }
    }
    let inverse = invert_symmetric_2x2(gram[0][0], gram[0][1], gram[1][1])
        .ok_or(CausalKernelError::SingularDesign)?;
    let coefficients = [
        inverse[0][0] * rhs[0] + inverse[0][1] * rhs[1],
        inverse[1][0] * rhs[0] + inverse[1][1] * rhs[1],
    ];
    let scores: Vec<[f64; 2]> = rows
        .iter()
        .map(|(x, weight, outcome)| {
            let residual = outcome - coefficients[0] * x[0] - coefficients[1] * x[1];
            [weight * x[0] * residual, weight * x[1] * residual]
        })
        .collect();

    let mut meat = [[0.0; 2]; 2];
    for score in &scores {
        for j in 0..2 {
            for k in 0..2 {
                meat[j][k] += score[j] * score[k];
            }
        }
    }
    for lag in 1..=hac_lag.min(n - 1) {
        let bartlett = 1.0 - (lag as f64) / ((hac_lag + 1) as f64);
        for index in lag..n {
            for j in 0..2 {
                for k in 0..2 {
                    meat[j][k] += bartlett
                        * (scores[index][j] * scores[index - lag][k]
                            + scores[index - lag][j] * scores[index][k]);
                }
            }
        }
    }
    let variance = quadratic_form(inverse, meat) * (n as f64) / ((n - 2) as f64);
    let maximum_weight = rows
        .iter()
        .map(|(_, weight, _)| *weight)
        .fold(0.0_f64, f64::max);
    Ok(WclsEstimate {
        effect: coefficients[1],
        standard_error: variance.max(0.0).sqrt(),
        minimum_propensity: propensities.iter().copied().fold(f64::INFINITY, f64::min),
        maximum_propensity: propensities
            .iter()
            .copied()
            .fold(f64::NEG_INFINITY, f64::max),
        maximum_weight,
    })
}

#[cfg(test)]
mod tests;
