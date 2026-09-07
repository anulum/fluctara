// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Characterisation of the SMR scoring gap

//! Records what an SMR target currently scores, and why it cannot verify.
//!
//! A target between 13 and 15 Hz classifies as the SMR band. The band-power
//! table the scorer reads has no SMR entry and answers zero for it, so both the
//! target power and the baseline power come back as zero however strong the
//! signal at that frequency is. That removes the 40 points of relative increase
//! and the 20 of band dominance, leaving 40 attainable against a verification
//! threshold of 50.
//!
//! This is a characterisation test, not an endorsement. It exists so the
//! limitation is measured rather than argued, and so that closing the gap — by
//! giving the band-power table an SMR entry — fails here and forces the claim
//! in `EVSScorer`'s documentation to be revisited rather than left stale.

use fluctara_evs::{EVSConfig, EVSScorer};

/// Feed a strong pure tone at `hz` against `target_hz` and return the best
/// snapshot score the session reached.
fn best_score_for_tone(hz: f64, target_hz: f64) -> f64 {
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

    let mut best: f64 = 0.0;
    for i in 0..(window * 4) {
        let t = i as f64 / sample_rate;
        let sample = 20.0 * (2.0 * std::f64::consts::PI * hz * t).sin();
        if let Some(snapshot) = scorer.add_sample(sample) {
            best = best.max(snapshot.evs_score);
        }
    }
    best
}

#[test]
fn a_target_in_the_smr_band_cannot_reach_the_verification_threshold() {
    // 13.5 Hz classifies as SMR. The tone sits exactly on the target, so peak
    // alignment is as good as it can be and this is as high as SMR scores.
    let smr = best_score_for_tone(13.5, 13.5);
    assert!(
        smr <= 40.0,
        "SMR scoring gap has changed: scored {smr}, previously bounded at 40"
    );
}

#[test]
fn the_same_signal_one_hertz_lower_scores_higher() {
    // 12.5 Hz classifies as alpha, whose band power is measured. Nothing about
    // the signal changed but which band name it falls under.
    let alpha = best_score_for_tone(12.5, 12.5);
    let smr = best_score_for_tone(13.5, 13.5);
    assert!(
        alpha > smr,
        "alpha target scored {alpha}, SMR target scored {smr}"
    );
}
