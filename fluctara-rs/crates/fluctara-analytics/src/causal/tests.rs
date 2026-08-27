// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Causal numerical-kernel tests

use super::*;

#[test]
fn bounded_probability_clips_and_validates_inputs() {
    assert_eq!(
        bounded_probability(&[10.0], &[1.0], 0.5, 0.4, 0.2, 0.8),
        Ok(0.8)
    );
    assert_eq!(
        bounded_probability(&[], &[], 0.5, 0.2, 0.1, 0.9),
        Err(CausalKernelError::InvalidFeatureDimension)
    );
    assert_eq!(
        bounded_probability(&[1.0], &[f64::NAN], 0.5, 0.2, 0.1, 0.9),
        Err(CausalKernelError::NonFinite)
    );
    assert_eq!(
        bounded_probability(&[1.0], &[1.0], 0.5, 0.2, 0.9, 0.1),
        Err(CausalKernelError::InvalidBounds)
    );
    assert_eq!(
        bounded_probability(&[1.0], &[1.0], 0.05, 0.2, 0.1, 0.9),
        Err(CausalKernelError::InvalidPolicyParameter)
    );
}

#[test]
fn deterministic_draw_replays_and_changes_with_counter() {
    let first = deterministic_draw("seed", "protocol", "participant", 3, "history", "policy");
    assert_eq!(
        first,
        deterministic_draw("seed", "protocol", "participant", 3, "history", "policy")
    );
    assert_ne!(
        first,
        deterministic_draw("seed", "protocol", "participant", 4, "history", "policy")
    );
    assert!((first - 0.956_426_129_409_580_6).abs() < f64::EPSILON);
    assert!((0.0..1.0).contains(&first));
}

#[test]
fn wcls_recovers_constant_effect_and_reports_diagnostics() {
    let actions = [false, true, false, true, false, true, false, true];
    let propensities = [0.2, 0.8, 0.3, 0.7, 0.4, 0.6, 0.25, 0.75];
    let outcomes = [1.0, 3.0, 1.0, 3.0, 1.0, 3.0, 1.0, 3.0];
    let result = wcls_constant_effect(&actions, &propensities, &outcomes, 0.5, 1).unwrap();
    assert!((result.effect - 2.0).abs() < 1e-12);
    assert!(result.standard_error < 1e-8);
    assert_eq!(result.minimum_propensity, 0.2);
    assert_eq!(result.maximum_propensity, 0.8);
    assert!((0.8..1.0).contains(&result.maximum_weight));
}

#[test]
fn wcls_rejects_invalid_and_singular_designs() {
    assert_eq!(
        wcls_constant_effect(&[true], &[0.5, 0.5], &[1.0], 0.5, 0),
        Err(CausalKernelError::LengthMismatch)
    );
    assert_eq!(
        wcls_constant_effect(&[true, false], &[0.5, 0.5], &[1.0, 0.0], 0.5, 0),
        Err(CausalKernelError::InsufficientDecisions)
    );
    assert_eq!(
        wcls_constant_effect(
            &[true, false, true],
            &[0.5; 3],
            &[1.0, f64::NAN, 1.0],
            0.5,
            0
        ),
        Err(CausalKernelError::NonFinite)
    );
    assert_eq!(
        wcls_constant_effect(
            &[true, false, true],
            &[0.0, 0.5, 0.5],
            &[1.0, 0.0, 1.0],
            0.5,
            0
        ),
        Err(CausalKernelError::InvalidProbability)
    );
    assert_eq!(
        wcls_constant_effect(&[true; 3], &[0.5; 3], &[1.0; 3], 0.5, 0),
        Err(CausalKernelError::SingularDesign)
    );
}
