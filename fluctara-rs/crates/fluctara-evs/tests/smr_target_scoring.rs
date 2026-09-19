// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — SMR target scoring

//! A target between 13 and 15 Hz scores against the measured SMR sub-band.
//!
//! Until 2026-09-15 the band-power table had no SMR entry and answered zero for
//! it, so an SMR target lost the 40 points of relative increase and the 20 of
//! band dominance and could never reach the verification threshold of 50; beta
//! power also started at 15 Hz, so 13–15 Hz was counted in no band. These tests
//! hold the corrected behaviour: SMR power is measured, an SMR target scores on
//! the same terms as its neighbours, and the power at 13.5 Hz is beta power too.

use fluctara_evs::{EVSConfig, EVSScorer, EVSSnapshot};

/// Feed a strong pure tone at `hz` against `target_hz` after a 7 Hz baseline and
/// return the best-scoring snapshot.
fn best_snapshot_for_tone(hz: f64, target_hz: f64) -> EVSSnapshot {
    let config = EVSConfig::default();
    let sample_rate = config.sample_rate;
    let window = config.window_size();
    let mut scorer = EVSScorer::new(config);

    // A baseline of at least one full window, so it is not zero-padded.
    scorer.start_baseline();
    for i in 0..window {
        let t = i as f64 / sample_rate;
        scorer.add_sample(2.0 * (2.0 * std::f64::consts::PI * 7.0 * t).sin());
    }
    scorer.finalize_baseline();
    assert!(scorer.has_baseline(), "baseline must be established");

    scorer.set_target(target_hz);

    let mut best: Option<EVSSnapshot> = None;
    for i in 0..(window * 4) {
        let t = i as f64 / sample_rate;
        let sample = 20.0 * (2.0 * std::f64::consts::PI * hz * t).sin();
        let Some(snapshot) = scorer.add_sample(sample) else {
            continue;
        };
        let better = match &best {
            Some(current) => snapshot.evs_score > current.evs_score,
            None => true,
        };
        if better {
            best = Some(snapshot);
        }
    }
    best.expect("a strong tone over four windows produces snapshots")
}

#[test]
fn a_target_in_the_smr_band_reaches_verification() {
    let snapshot = best_snapshot_for_tone(13.5, 13.5);
    assert_eq!(snapshot.target_band, "smr");
    assert!(
        snapshot.target_band_power > 0.0,
        "SMR power must be measured"
    );
    assert!(
        snapshot.band_dominance > 0.9,
        "dominance {}",
        snapshot.band_dominance
    );
    assert!(snapshot.relative_increase > 0.0);
    assert!(snapshot.is_verified, "score {}", snapshot.evs_score);
}

#[test]
fn an_smr_target_scores_like_its_alpha_neighbour() {
    let alpha = best_snapshot_for_tone(12.5, 12.5).evs_score;
    let smr = best_snapshot_for_tone(13.5, 13.5).evs_score;
    assert!(
        (alpha - smr).abs() < 1.0,
        "alpha target scored {alpha}, SMR target scored {smr}"
    );
}

#[test]
fn power_at_13_5_hz_is_counted_as_beta() {
    let snapshot = best_snapshot_for_tone(13.5, 13.5);
    let bands = &snapshot.band_powers_relative;
    assert!(bands.beta > 0.99, "beta share {}", bands.beta);
    assert!(bands.smr > 0.99, "smr share {}", bands.smr);
    let five = bands.delta + bands.theta + bands.alpha + bands.beta + bands.gamma;
    assert!((five - 1.0).abs() < 1e-9, "five-band shares sum to {five}");
}
