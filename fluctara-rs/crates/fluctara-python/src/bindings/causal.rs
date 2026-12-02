// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Python bindings for causal numerical kernels

//! PyO3 conversion for bounded randomisation and constant-effect WCLS.

use super::*;
use fluctara_analytics::causal;

/// Compute a bounded adaptive intervention probability.
#[pyfunction]
fn py_causal_bounded_probability(
    features: Vec<f64>,
    coefficients: Vec<f64>,
    baseline: f64,
    strength: f64,
    minimum: f64,
    maximum: f64,
) -> PyResult<f64> {
    causal::bounded_probability(
        &features,
        &coefficients,
        baseline,
        strength,
        minimum,
        maximum,
    )
    .map_err(|error| PyValueError::new_err(error.to_string()))
}

/// Derive a counter-based uniform assignment draw.
#[pyfunction]
fn py_causal_deterministic_draw(
    assignment_seed_sha256: &str,
    protocol_sha256: &str,
    participant_sha256: &str,
    decision_index: u64,
    history_sha256: &str,
    policy_state_sha256: &str,
) -> f64 {
    causal::deterministic_draw(
        assignment_seed_sha256,
        protocol_sha256,
        participant_sha256,
        decision_index,
        history_sha256,
        policy_state_sha256,
    )
}

/// Estimate a constant WCLS effect with Newey-West uncertainty.
#[pyfunction]
fn py_causal_wcls_constant_effect(
    py: Python<'_>,
    actions: Vec<bool>,
    propensities: Vec<f64>,
    outcomes: Vec<f64>,
    centring_probability: f64,
    hac_lag: usize,
) -> PyResult<(f64, f64, f64, f64, f64)> {
    py.detach(|| {
        causal::wcls_constant_effect(
            &actions,
            &propensities,
            &outcomes,
            centring_probability,
            hac_lag,
        )
    })
    .map(|estimate| {
        (
            estimate.effect,
            estimate.standard_error,
            estimate.minimum_propensity,
            estimate.maximum_propensity,
            estimate.maximum_weight,
        )
    })
    .map_err(|error| PyValueError::new_err(error.to_string()))
}

pub(super) fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(py_causal_bounded_probability, module)?)?;
    module.add_function(wrap_pyfunction!(py_causal_deterministic_draw, module)?)?;
    module.add_function(wrap_pyfunction!(py_causal_wcls_constant_effect, module)?)?;
    Ok(())
}
