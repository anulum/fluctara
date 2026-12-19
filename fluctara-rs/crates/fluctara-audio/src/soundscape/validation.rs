// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Structural checks before rendering or mixing environmental audio

//! Structural checks before rendering or mixing environmental audio.

use super::{
    ENVIRONMENTAL_MIX_SCHEMA, EnvironmentalMixConfig, EnvironmentalSource, GRANULAR_SOURCE_VERSION,
    IntegrityProbe, MAX_BED_TO_CARRIER_RATIO_DB, MIN_BED_TO_CARRIER_RATIO_DB, MIN_GAIN_DB,
    PROCEDURAL_SOURCE_VERSION, ProbeKind,
};
use crate::granular::GrainSchedule;
use std::collections::HashSet;

const MAX_CHANNELS: usize = 32;
const MAX_PROBES: usize = 64;
const MAX_ROUTES: usize = 256;
const MAX_IDENTIFIER_BYTES: usize = 128;
const MAX_TOTAL_SAMPLES: usize = 12_000_000;
const MIN_CARRIER_GAIN_DB: f64 = -60.0;

fn validate_source(field_prefix: &str, source: &EnvironmentalSource) -> Result<(), String> {
    validate_identifier(&format!("{field_prefix}source_id"), &source.source_id)?;
    match source.source_version.as_str() {
        PROCEDURAL_SOURCE_VERSION => {
            if source.granular.is_some() {
                return Err(format!(
                    "{field_prefix}procedural_source_must_not_declare_granular"
                ));
            }
            Ok(())
        }
        GRANULAR_SOURCE_VERSION => {
            let spec = source
                .granular
                .as_ref()
                .ok_or_else(|| format!("{field_prefix}granular_source_spec_required"))?;
            validate_identifier(&format!("{field_prefix}library_id"), &spec.library_id)?;
            validate_identifier(
                &format!("{field_prefix}library_version"),
                &spec.library_version,
            )?;
            if spec.library_samples_sha256.len() != 64
                || !spec
                    .library_samples_sha256
                    .bytes()
                    .all(|byte| matches!(byte, b'0'..=b'9' | b'a'..=b'f'))
            {
                return Err(format!("{field_prefix}invalid_library_samples_sha256"));
            }
            GrainSchedule::new(spec.grain_frames, spec.overlap)
                .map_err(|err| format!("{field_prefix}invalid_granular_schedule:{err}"))?;
            Ok(())
        }
        other => Err(format!("unsupported_{field_prefix}source_version:{other}")),
    }
}

/// Preserve first-error order so a malformed request has a stable refusal reason.
pub(super) fn validate_mix_request(
    carrier_channels: &[Vec<f32>],
    config: &EnvironmentalMixConfig,
) -> Result<(), String> {
    if config.schema_version != ENVIRONMENTAL_MIX_SCHEMA {
        return Err(format!(
            "unsupported_schema_version:{}",
            config.schema_version
        ));
    }
    validate_source("", &config.source)?;
    if !(8_000..=192_000).contains(&config.sample_rate_hz) {
        return Err("sample_rate_hz_out_of_range".into());
    }
    validate_carriers(carrier_channels, config)?;
    validate_levels(config)?;
    validate_routes(config, carrier_channels.len())?;
    validate_probes(carrier_channels, config)?;
    validate_interval(config)
}

fn validate_carriers(
    carrier_channels: &[Vec<f32>],
    config: &EnvironmentalMixConfig,
) -> Result<(), String> {
    if carrier_channels.is_empty() || carrier_channels.len() > MAX_CHANNELS {
        return Err("channel_count_out_of_range".into());
    }
    if config.channel_map.len() != carrier_channels.len() {
        return Err("channel_map_length_mismatch".into());
    }
    let unique_channels: HashSet<&str> = config.channel_map.iter().map(String::as_str).collect();
    if unique_channels.len() != config.channel_map.len() {
        return Err("duplicate_channel_label".into());
    }
    for label in &config.channel_map {
        validate_identifier("channel_label", label)?;
    }
    if config.frame_count == 0
        || carrier_channels
            .len()
            .checked_mul(config.frame_count)
            .is_none_or(|samples| samples > MAX_TOTAL_SAMPLES)
    {
        return Err("frame_allocation_out_of_range".into());
    }
    if carrier_channels
        .iter()
        .any(|channel| channel.len() != config.frame_count)
    {
        return Err("carrier_frame_count_mismatch".into());
    }
    if carrier_channels
        .iter()
        .flatten()
        .any(|sample| !sample.is_finite())
    {
        return Err("carrier_contains_non_finite_sample".into());
    }
    Ok(())
}

fn validate_levels(config: &EnvironmentalMixConfig) -> Result<(), String> {
    if let Some(ratio_db) = config.bed_to_carrier_ratio_db {
        if !ratio_db.is_finite()
            || !(MIN_BED_TO_CARRIER_RATIO_DB..=MAX_BED_TO_CARRIER_RATIO_DB).contains(&ratio_db)
        {
            return Err("bed_to_carrier_ratio_db_out_of_range".into());
        }
        if !config.carrier_gain_db.is_finite()
            || !(MIN_CARRIER_GAIN_DB..=0.0).contains(&config.carrier_gain_db)
        {
            return Err("carrier_gain_db_out_of_range".into());
        }
        validate_gain("bed_gain_db", config.bed_gain_db, true)?;
    } else {
        validate_gain("carrier_gain_db", config.carrier_gain_db, true)?;
        if config.carrier_gain_db.abs() > f64::EPSILON {
            return Err("carrier_gain_db_must_be_zero_in_v1".into());
        }
        validate_gain("bed_gain_db", config.bed_gain_db, true)?;
    }
    if !config.true_peak_ceiling_dbtp.is_finite()
        || !(-60.0..=0.0).contains(&config.true_peak_ceiling_dbtp)
    {
        return Err("true_peak_ceiling_dbtp_out_of_range".into());
    }
    Ok(())
}

fn validate_routes(config: &EnvironmentalMixConfig, channel_count: usize) -> Result<(), String> {
    if config.bed_routes.is_empty() || config.bed_routes.len() > MAX_ROUTES {
        return Err("bed_route_count_out_of_range".into());
    }
    for route in &config.bed_routes {
        if route.source_channel != 0 || route.output_channel >= channel_count {
            return Err("bed_route_channel_out_of_range".into());
        }
        validate_gain("bed_route_gain_db", route.gain_db, true)?;
    }
    Ok(())
}

fn validate_probes(
    carrier_channels: &[Vec<f32>],
    config: &EnvironmentalMixConfig,
) -> Result<(), String> {
    if config.probes.is_empty() || config.probes.len() > MAX_PROBES {
        return Err("probe_count_out_of_range".into());
    }
    let nyquist = f64::from(config.sample_rate_hz) / 2.0;
    let mut probe_ids = HashSet::new();
    let mut protected_channels = HashSet::new();
    for probe in &config.probes {
        validate_identifier("probe_id", &probe.probe_id)?;
        if !probe_ids.insert(probe.probe_id.as_str()) {
            return Err("duplicate_probe_id".into());
        }
        if probe.channels.is_empty()
            || probe
                .channels
                .iter()
                .any(|&channel| channel >= carrier_channels.len())
        {
            return Err(format!("probe_channel_out_of_range:{}", probe.probe_id));
        }
        let unique_probe_channels: HashSet<usize> = probe.channels.iter().copied().collect();
        if unique_probe_channels.len() != probe.channels.len() {
            return Err(format!("duplicate_probe_channel:{}", probe.probe_id));
        }
        protected_channels.extend(unique_probe_channels);
        validate_probe_band(probe, nyquist)?;
        validate_probe_kind(probe)?;
    }
    if carrier_channels
        .iter()
        .enumerate()
        .any(|(channel, samples)| {
            samples.iter().any(|sample| sample.abs() > 1.0e-12)
                && !protected_channels.contains(&channel)
        })
    {
        return Err("non_silent_carrier_channel_without_probe".into());
    }
    Ok(())
}

fn validate_probe_band(probe: &IntegrityProbe, nyquist: f64) -> Result<(), String> {
    if !probe.carrier_hz.is_finite()
        || !(1.0..nyquist).contains(&probe.carrier_hz)
        || !probe.spectral_half_width_hz.is_finite()
        || !(0.0..=100.0).contains(&probe.spectral_half_width_hz)
        || !probe.min_spectral_margin_db.is_finite()
        || !(-60.0..=120.0).contains(&probe.min_spectral_margin_db)
    {
        return Err(format!(
            "invalid_probe_frequency_or_margin:{}",
            probe.probe_id
        ));
    }
    if probe.carrier_hz + probe.spectral_half_width_hz >= nyquist {
        return Err(format!("probe_band_exceeds_nyquist:{}", probe.probe_id));
    }
    for frequency in [probe.secondary_carrier_hz, probe.modulation_hz]
        .into_iter()
        .flatten()
    {
        if !frequency.is_finite() || !(0.0..nyquist).contains(&frequency) {
            return Err(format!(
                "invalid_optional_probe_frequency:{}",
                probe.probe_id
            ));
        }
    }
    if probe
        .secondary_carrier_hz
        .is_some_and(|frequency| frequency + probe.spectral_half_width_hz >= nyquist)
    {
        return Err(format!(
            "secondary_probe_band_exceeds_nyquist:{}",
            probe.probe_id
        ));
    }
    if probe
        .min_temporal_margin_db
        .is_some_and(|margin| !margin.is_finite() || !(-60.0..=120.0).contains(&margin))
    {
        return Err(format!("invalid_temporal_margin:{}", probe.probe_id));
    }
    Ok(())
}

fn validate_probe_kind(probe: &IntegrityProbe) -> Result<(), String> {
    match probe.kind {
        ProbeKind::Binaural
            if probe.channels.len() != 2 || probe.secondary_carrier_hz.is_none() =>
        {
            return Err(format!("invalid_binaural_probe:{}", probe.probe_id));
        }
        ProbeKind::Isochronic
            if probe.modulation_hz.is_none() || probe.min_temporal_margin_db.is_none() =>
        {
            return Err(format!("invalid_isochronic_probe:{}", probe.probe_id));
        }
        _ => {}
    }
    Ok(())
}

fn validate_interval(config: &EnvironmentalMixConfig) -> Result<(), String> {
    if let Some(crossfade) = &config.crossfade {
        validate_source("previous_", &crossfade.previous_source)?;
        if crossfade.frame_count == 0 {
            return Err("crossfade_frame_count_must_be_positive".into());
        }
        crossfade
            .start_frame
            .checked_add(crossfade.frame_count)
            .ok_or_else(|| "crossfade_frame_interval_overflow".to_string())?;
    }
    config
        .start_frame
        .checked_add(config.frame_count as u64)
        .ok_or_else(|| "render_frame_interval_overflow".to_string())?;
    Ok(())
}

fn validate_identifier(field: &str, value: &str) -> Result<(), String> {
    if value.is_empty()
        || value.len() > MAX_IDENTIFIER_BYTES
        || !value
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_' | b'.' | b':'))
    {
        return Err(format!("invalid_{field}"));
    }
    Ok(())
}

fn validate_gain(field: &str, value: f64, non_positive: bool) -> Result<(), String> {
    if !value.is_finite() || value < MIN_GAIN_DB || (non_positive && value > 0.0) {
        return Err(format!("{field}_out_of_range"));
    }
    Ok(())
}
