// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Interval crest measurement and carrier-to-bed gain allocation

//! Interval crest measurement and carrier-to-bed gain allocation.

use super::{
    BED_CARRIER_BALANCE_AUTHORITY, BedCarrierBalance, CarrierBalancePolicy,
    MAX_BED_TO_CARRIER_RATIO_DB, MIN_BED_TO_CARRIER_RATIO_DB, SOURCE_CREST_AUTHORITY,
    SourceCrestObservation, db_to_linear,
};

/// Observe the RMS, sample peak, and crest factor of one rendered mono source stem.
///
/// The observation describes the supplied interval only and must never be treated
/// as a worst-case peak bound for arbitrary future session spans.
pub fn observe_source_crest(samples: &[f32]) -> SourceCrestObservation {
    if samples.is_empty() {
        return SourceCrestObservation {
            rms_linear: 0.0,
            rms_dbfs: None,
            sample_peak_linear: 0.0,
            sample_peak_dbfs: None,
            crest_factor_linear: None,
            crest_factor_db: None,
            authority: SOURCE_CREST_AUTHORITY.into(),
        };
    }
    let mut sum_sq = 0.0_f64;
    let mut peak = 0.0_f64;
    for &sample in samples {
        let value = f64::from(sample);
        sum_sq += value * value;
        peak = peak.max(value.abs());
    }
    let rms = (sum_sq / samples.len() as f64).sqrt();
    let (rms_dbfs, peak_dbfs, crest_linear, crest_db) = if rms > 0.0 && peak > 0.0 {
        let ratio = peak / rms;
        (
            Some(20.0 * rms.log10()),
            Some(20.0 * peak.log10()),
            Some(ratio),
            Some(20.0 * ratio.log10()),
        )
    } else {
        (None, None, None, None)
    };
    SourceCrestObservation {
        rms_linear: rms,
        rms_dbfs,
        sample_peak_linear: peak,
        sample_peak_dbfs: peak_dbfs,
        crest_factor_linear: crest_linear,
        crest_factor_db: crest_db,
        authority: SOURCE_CREST_AUTHORITY.into(),
    }
}

/// Solve carrier scaling and bed gain for a requested bed-to-carrier RMS balance.
///
/// Uses the source's published reference RMS and crest factor to place the bed at
/// `requested_ratio_db` relative to the carrier without exceeding `peak_sum_ceiling_linear`.
/// Under [`CarrierBalancePolicy::DeriveCarrierScale`], the carrier scales down (never above
/// unity) to hold the requested ratio; under [`CarrierBalancePolicy::FixedCarrier`], the
/// carrier stays at unity and the bed ratio clamps to fit the remaining headroom.
///
/// # Errors
/// Rejects non-finite or out-of-range amplitudes, crests, ratios, ceilings, or a fixed
/// carrier that already reaches or exceeds `peak_sum_ceiling_linear`.
pub fn solve_bed_carrier_balance(
    carrier_peak_linear: f64,
    carrier_crest_linear: f64,
    bed_reference_rms_linear: f64,
    bed_crest_db: f64,
    requested_ratio_db: f64,
    peak_sum_ceiling_linear: f64,
    policy: CarrierBalancePolicy,
) -> Result<BedCarrierBalance, String> {
    if !carrier_peak_linear.is_finite()
        || !(0.0 < carrier_peak_linear && carrier_peak_linear <= 1.0)
    {
        return Err("carrier_peak_linear_out_of_range".into());
    }
    if !carrier_crest_linear.is_finite() || carrier_crest_linear < 1.0 {
        return Err("carrier_crest_linear_out_of_range".into());
    }
    if !bed_reference_rms_linear.is_finite() || bed_reference_rms_linear <= 0.0 {
        return Err("bed_reference_rms_linear_out_of_range".into());
    }
    if !bed_crest_db.is_finite() || !(0.0..=60.0).contains(&bed_crest_db) {
        return Err("bed_crest_db_out_of_range".into());
    }
    if !requested_ratio_db.is_finite()
        || !(MIN_BED_TO_CARRIER_RATIO_DB..=MAX_BED_TO_CARRIER_RATIO_DB)
            .contains(&requested_ratio_db)
    {
        return Err("bed_to_carrier_ratio_db_out_of_range".into());
    }
    if !peak_sum_ceiling_linear.is_finite()
        || !(0.0 < peak_sum_ceiling_linear && peak_sum_ceiling_linear <= 1.0)
    {
        return Err("peak_sum_ceiling_linear_out_of_range".into());
    }

    let carrier_rms_linear = carrier_peak_linear / carrier_crest_linear;
    let bed_crest_linear = db_to_linear(bed_crest_db);
    let requested_ratio_linear = db_to_linear(requested_ratio_db);

    let (carrier_scale_linear, achieved_ratio_linear, achieved_ratio_db, clamped) = match policy {
        CarrierBalancePolicy::DeriveCarrierScale => {
            let unscaled_peak_sum = carrier_peak_linear
                + carrier_rms_linear * requested_ratio_linear * bed_crest_linear;
            let scale = (peak_sum_ceiling_linear / unscaled_peak_sum).min(1.0);
            (scale, requested_ratio_linear, requested_ratio_db, false)
        }
        CarrierBalancePolicy::FixedCarrier => {
            let headroom = peak_sum_ceiling_linear - carrier_peak_linear;
            if headroom <= 0.0 {
                return Err("carrier_peak_exceeds_ceiling".into());
            }
            let max_bed_rms = headroom / bed_crest_linear;
            let max_ratio_linear = max_bed_rms / carrier_rms_linear;
            if requested_ratio_linear <= max_ratio_linear {
                (1.0, requested_ratio_linear, requested_ratio_db, false)
            } else {
                (1.0, max_ratio_linear, 20.0 * max_ratio_linear.log10(), true)
            }
        }
    };

    let scaled_carrier_peak_linear = carrier_scale_linear * carrier_peak_linear;
    let scaled_carrier_rms_linear = carrier_scale_linear * carrier_rms_linear;
    let bed_rms_target = scaled_carrier_rms_linear * achieved_ratio_linear;
    let bed_gain_linear = bed_rms_target / bed_reference_rms_linear;
    let bed_gain_db = 20.0 * bed_gain_linear.log10();
    let carrier_gain_db = if (carrier_scale_linear - 1.0).abs() <= f64::EPSILON {
        0.0
    } else {
        20.0 * carrier_scale_linear.log10()
    };
    let predicted_peak_sum_linear = scaled_carrier_peak_linear + bed_rms_target * bed_crest_linear;

    Ok(BedCarrierBalance {
        policy,
        requested_ratio_db,
        achieved_ratio_db,
        carrier_scale_linear,
        carrier_gain_db,
        scaled_carrier_peak_linear,
        scaled_carrier_rms_dbfs: 20.0 * scaled_carrier_rms_linear.log10(),
        bed_gain_linear,
        bed_gain_db,
        resulting_bed_rms_dbfs: 20.0 * bed_rms_target.log10(),
        predicted_peak_sum_linear,
        peak_sum_ceiling_linear,
        clamped,
        authority: BED_CARRIER_BALANCE_AUTHORITY.into(),
    })
}
