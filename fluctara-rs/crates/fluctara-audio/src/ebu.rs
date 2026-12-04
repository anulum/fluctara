// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — EBU Mode Audio Measurements

//! File-based EBU Mode observations over decoded planar PCM.
//!
//! The implementation follows ITU-R BS.1770-5 and the file-based portions of
//! EBU Tech 3341/3342. Passing supported minimum-requirement vectors is bounded
//! engineering evidence, not certification, logo permission, hearing-safety
//! evidence, or proof of accuracy outside the tested surface.

use serde::Serialize;

/// BS.1770 channel role used to select the declared energy weight.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ChannelRole {
    /// Front-left channel with unity loudness energy weight.
    Left,
    /// Front-right channel with unity loudness energy weight.
    Right,
    /// Centre or mono channel with unity loudness energy weight.
    Centre,
    /// LFE channel excluded from loudness energy; still included in true peak.
    LowFrequencyEffects,
    /// Left surround with loudness energy weight 1.41.
    LeftSurround,
    /// Right surround with loudness energy weight 1.41.
    RightSurround,
}

impl ChannelRole {
    fn weight(self) -> f64 {
        match self {
            Self::Left | Self::Right | Self::Centre => 1.0,
            Self::LowFrequencyEffects => 0.0,
            Self::LeftSurround | Self::RightSurround => 1.41,
        }
    }
}

/// File-based EBU Mode measures for one complete PCM object.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct EbuModeMeasurement {
    /// Gated complete-programme loudness in LUFS; absent with no admitted blocks.
    pub integrated_lufs: Option<f64>,
    /// Loudest complete 400 ms window in LUFS; absent when unavailable or silent.
    pub maximum_momentary_lufs: Option<f64>,
    /// Loudest complete 3 s window in LUFS; absent when unavailable or silent.
    pub maximum_short_term_lufs: Option<f64>,
    /// Gated short-term 95th minus 10th percentile in LU; absent with no windows.
    pub loudness_range_lu: Option<f64>,
    /// Largest channel true-peak estimate in dBTP; absent when all samples are zero.
    pub maximum_true_peak_dbtp: Option<f64>,
    /// Decoded PCM clock in frames per second; admits all declared [`audio_rate_profile`] rates.
    pub sample_rate_hz: u32,
    /// One declared loudness role per planar channel, in input order.
    pub channel_roles: Vec<ChannelRole>,
    /// Bounded engineering-evidence statement carried with the measurement.
    pub authority: &'static str,
}

/// Native source-rate contract. An interpolation rate is a measurement detail,
/// not a claim that upsampling adds source information.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
pub struct AudioRateProfile {
    /// Human-readable profile name for the exact supported source clock.
    pub name: &'static str,
    /// Native source clock in frames per second.
    pub sample_rate_hz: u32,
    /// Description of the 44.1-kHz or 48-kHz integer-rate family.
    pub rate_family: &'static str,
    /// Declared measurement interpolation multiplier; not new source information.
    pub true_peak_oversampling_factor: u32,
    /// Source clock times the declared oversampling factor, in frames per second.
    pub interpolated_rate_hz: u32,
    /// Exact scope statement; official v5 vectors cover 48 kHz, not every profile.
    pub official_ebu_vector_scope: &'static str,
}

/// Resolve one declared native source-rate profile or fail closed.
pub fn audio_rate_profile(sample_rate_hz: u32) -> Result<AudioRateProfile, String> {
    let profile = match sample_rate_hz {
        44_100 => AudioRateProfile {
            name: "compact-disc-family",
            sample_rate_hz,
            rate_family: "44.1-kHz integer family",
            true_peak_oversampling_factor: 4,
            interpolated_rate_hz: 176_400,
            official_ebu_vector_scope: "rate profile only; v5 corpus supplies 48 kHz vectors",
        },
        48_000 => AudioRateProfile {
            name: "broadcast-family",
            sample_rate_hz,
            rate_family: "48-kHz integer family",
            true_peak_oversampling_factor: 4,
            interpolated_rate_hz: 192_000,
            official_ebu_vector_scope: "EBU Loudness Test Set v5.0 minimum-requirement vectors",
        },
        88_200 => AudioRateProfile {
            name: "double-compact-disc-family",
            sample_rate_hz,
            rate_family: "44.1-kHz integer family",
            true_peak_oversampling_factor: 2,
            interpolated_rate_hz: 176_400,
            official_ebu_vector_scope: "rate profile only; v5 corpus supplies 48 kHz vectors",
        },
        96_000 => AudioRateProfile {
            name: "double-broadcast-family",
            sample_rate_hz,
            rate_family: "48-kHz integer family",
            true_peak_oversampling_factor: 2,
            interpolated_rate_hz: 192_000,
            official_ebu_vector_scope: "rate profile only; v5 corpus supplies 48 kHz vectors",
        },
        192_000 => AudioRateProfile {
            name: "quad-broadcast-family",
            sample_rate_hz,
            rate_family: "48-kHz integer family",
            true_peak_oversampling_factor: 1,
            interpolated_rate_hz: 192_000,
            official_ebu_vector_scope: "rate profile only; v5 corpus supplies 48 kHz vectors",
        },
        _ => {
            return Err(
                "unsupported audio quality rate; expected 44100, 48000, 88200, 96000 or 192000 Hz"
                    .into(),
            );
        }
    };
    Ok(profile)
}

/// Resolve only unambiguous mono, stereo, 5.0 and conventional 5.1 layouts.
pub fn default_channel_roles(channel_count: usize) -> Result<Vec<ChannelRole>, String> {
    match channel_count {
        1 => Ok(vec![ChannelRole::Centre]),
        2 => Ok(vec![ChannelRole::Left, ChannelRole::Right]),
        5 => Ok(vec![
            ChannelRole::Left,
            ChannelRole::Right,
            ChannelRole::Centre,
            ChannelRole::LeftSurround,
            ChannelRole::RightSurround,
        ]),
        6 => Ok(vec![
            ChannelRole::Left,
            ChannelRole::Right,
            ChannelRole::Centre,
            ChannelRole::LowFrequencyEffects,
            ChannelRole::LeftSurround,
            ChannelRole::RightSurround,
        ]),
        _ => Err("channel roles are required for this channel count".into()),
    }
}

#[cfg(test)]
fn filter_coefficients(sample_rate_hz: u32) -> Result<([f64; 5], [f64; 5]), String> {
    fluctara_dsp_core::k_weighting_coefficients(sample_rate_hz)
        .ok_or_else(|| "sample rate must be at least 8000 Hz".into())
}

fn validate_channels(channels: &[Vec<f32>], roles: &[ChannelRole]) -> Result<usize, String> {
    if channels.is_empty() || channels.iter().any(Vec::is_empty) {
        return Err("at least one non-empty channel is required".into());
    }
    let frames = channels[0].len();
    if channels.iter().any(|channel| channel.len() != frames) {
        return Err("all channels must have the same frame count".into());
    }
    if channels.iter().flatten().any(|sample| !sample.is_finite()) {
        return Err("all samples must be finite".into());
    }
    if roles.len() != channels.len() {
        return Err("one channel role is required for every channel".into());
    }
    Ok(frames)
}

fn weighted_power(
    channels: &[Vec<f32>],
    sample_rate_hz: u32,
    roles: &[ChannelRole],
) -> Result<Vec<f64>, String> {
    let frames = validate_channels(channels, roles)?;
    let template = fluctara_dsp_core::KWeightingFilter::new(sample_rate_hz)
        .ok_or_else(|| "sample rate must be at least 8000 Hz".to_string())?;
    let mut power = vec![0.0; frames];
    for (channel, role) in channels.iter().zip(roles) {
        let weight = role.weight();
        if weight == 0.0 {
            continue;
        }
        let mut filter = template;
        for (total, &raw) in power.iter_mut().zip(channel.iter()) {
            let sample = filter.step(f64::from(raw));
            *total += weight * sample * sample;
        }
    }
    Ok(power)
}

fn loudness(energy: f64) -> Option<f64> {
    (energy > 0.0).then(|| -0.691 + 10.0 * energy.log10())
}

#[inline]
fn kahan_sum(slice: &[f64]) -> f64 {
    let mut sum = 0.0_f64;
    let mut comp = 0.0_f64;
    for &x in slice {
        let y = x - comp;
        let t = sum + y;
        comp = (t - sum) - y;
        sum = t;
    }
    sum
}

/// Visit each rectangular window mean energy of length `frames` stepping by `hop`,
/// using a subtraction-free `O(frames)` chunked Kahan suffix+prefix sliding sum.
///
/// Because `power` entries are non-negative and no subtraction is ever performed,
/// every window energy is immune to cumulative prefix-sum cancellation (zero negative
/// energies even after extreme transients) in strict worst-case `O(N)` time and `O(frames)`
/// working memory.
fn visit_window_energies<F>(power: &[f64], frames: usize, hop: usize, mut emit: F)
where
    F: FnMut(f64),
{
    if frames == 0 || hop == 0 || power.len() < frames {
        return;
    }
    let inv_frames = 1.0 / (frames as f64);
    let max_start = power.len() - frames;
    if hop >= frames {
        let mut start = 0_usize;
        while start <= max_start {
            emit(kahan_sum(&power[start..start + frames]) * inv_frames);
            match start.checked_add(hop) {
                Some(next) => start = next,
                None => break,
            }
        }
        return;
    }

    let mut suffix = vec![0.0_f64; frames];
    let mut current_block = usize::MAX;
    let mut prefix_sum = 0.0_f64;
    let mut prefix_comp = 0.0_f64;
    let mut prefix_cursor = 0_usize;

    let mut start = 0_usize;
    while start <= max_start {
        let block = start / frames;
        let offset = start - block * frames;
        let block_start = block * frames;
        let block_end = block_start + frames;

        if block != current_block {
            // Re-anchor suffix sums right-to-left over [block_start, block_end) with Kahan summation.
            let mut s_sum = 0.0_f64;
            let mut s_comp = 0.0_f64;
            for i in (0..frames).rev() {
                let y = power[block_start + i] - s_comp;
                let t = s_sum + y;
                s_comp = (t - s_sum) - y;
                s_sum = t;
                suffix[i] = s_sum;
            }
            current_block = block;
            prefix_sum = 0.0;
            prefix_comp = 0.0;
            prefix_cursor = block_end;
        }

        let target_end = block_end + offset;
        while prefix_cursor < target_end {
            let y = power[prefix_cursor] - prefix_comp;
            let t = prefix_sum + y;
            prefix_comp = (t - prefix_sum) - y;
            prefix_sum = t;
            prefix_cursor += 1;
        }

        emit((suffix[offset] + prefix_sum) * inv_frames);
        match start.checked_add(hop) {
            Some(next) => start = next,
            None => break,
        }
    }
}

fn window_energies(power: &[f64], frames: usize, hop: usize) -> Vec<f64> {
    if frames == 0 || hop == 0 || power.len() < frames {
        return Vec::new();
    }
    let count = (power.len() - frames) / hop + 1;
    let mut out = Vec::with_capacity(count);
    visit_window_energies(power, frames, hop, |energy| out.push(energy));
    out
}

fn maximum_window_loudness(power: &[f64], frames: usize) -> Option<f64> {
    let mut max_energy: Option<f64> = None;
    visit_window_energies(power, frames, 1, |energy| {
        max_energy = Some(match max_energy {
            Some(cur) => cur.max(energy),
            None => energy,
        });
    });
    max_energy.and_then(loudness)
}

pub(crate) fn integrated_loudness(channels: &[Vec<f32>], sample_rate_hz: u32) -> Option<f64> {
    let roles = default_channel_roles(channels.len()).ok()?;
    let power = weighted_power(channels, sample_rate_hz, &roles).ok()?;
    integrated_loudness_from_power(&power, sample_rate_hz)
}

pub(crate) fn ungated_loudness(channels: &[Vec<f32>], sample_rate_hz: u32) -> Option<f64> {
    let roles = default_channel_roles(channels.len()).ok()?;
    let power = weighted_power(channels, sample_rate_hz, &roles).ok()?;
    if power.is_empty() {
        return None;
    }
    loudness(kahan_sum(&power) / power.len() as f64)
}

pub(crate) struct StereoLoudnessProfile {
    block_energies: Vec<f64>,
    ungated_mean: f64,
    pub(crate) input_lufs: f64,
    pub(crate) gated: bool,
}

impl StereoLoudnessProfile {
    /// Evaluate ITU-R BS.1770-4 output loudness after multiplying both stereo
    /// channels by a positive linear scalar `gain`, re-applying both the
    /// `-70 LUFS` absolute gate and `-10 LU` relative gate in `O(blocks)` time.
    pub(crate) fn scaled_output_lufs(&self, gain: f64) -> Option<f64> {
        let gain_sq = gain * gain;
        if self.gated {
            integrated_loudness_from_block_energies(&self.block_energies, gain_sq)
        } else {
            loudness(self.ungated_mean * gain_sq)
        }
    }
}

/// Measure stereo loudness in one streaming K-weighting pass directly over
/// borrowed slices without cloning channel buffers or allocating a full-length
/// `power` vector.
pub(crate) fn stereo_loudness_profile(
    left: &[f32],
    right: &[f32],
    sample_rate_hz: u32,
) -> Result<StereoLoudnessProfile, String> {
    let frames = left.len();
    if frames == 0 || right.len() != frames {
        return Err("left and right channels must be non-empty and equal length".into());
    }
    let mut filter_l = fluctara_dsp_core::KWeightingFilter::new(sample_rate_hz)
        .ok_or_else(|| "sample rate must be at least 8000 Hz".to_string())?;
    let mut filter_r = filter_l;

    let block = ((0.4 * f64::from(sample_rate_hz)).round() as usize).max(1);
    let hop = ((0.1 * f64::from(sample_rate_hz)).round() as usize).max(1);

    let (block_energies, ungated_mean) = if block == 4 * hop {
        let complete_hops = frames / hop;
        let mut hop_sums = Vec::with_capacity(complete_hops);
        let mut total_sum = 0.0_f64;
        let mut total_comp = 0.0_f64;
        let mut idx = 0_usize;

        for _ in 0..complete_hops {
            let mut h_sum = 0.0_f64;
            let mut h_comp = 0.0_f64;
            let end = idx + hop;
            for (&sl, &sr) in left[idx..end].iter().zip(&right[idx..end]) {
                let wl = filter_l.step(f64::from(sl));
                let wr = filter_r.step(f64::from(sr));
                let p = wl * wl + wr * wr;
                let yh = p - h_comp;
                let th = h_sum + yh;
                h_comp = (th - h_sum) - yh;
                h_sum = th;
            }
            hop_sums.push(h_sum);
            let yt = h_sum - total_comp;
            let tt = total_sum + yt;
            total_comp = (tt - total_sum) - yt;
            total_sum = tt;
            idx = end;
        }
        for (&sl, &sr) in left[idx..].iter().zip(&right[idx..]) {
            let wl = filter_l.step(f64::from(sl));
            let wr = filter_r.step(f64::from(sr));
            let p = wl * wl + wr * wr;
            let yt = p - total_comp;
            let tt = total_sum + yt;
            total_comp = (tt - total_sum) - yt;
            total_sum = tt;
        }

        let inv_block = 1.0 / (block as f64);
        let energies = if complete_hops >= 4 {
            (0..=complete_hops - 4)
                .map(|h| {
                    (hop_sums[h] + hop_sums[h + 1] + hop_sums[h + 2] + hop_sums[h + 3]) * inv_block
                })
                .collect()
        } else {
            Vec::new()
        };
        (energies, total_sum / frames as f64)
    } else {
        let mut power = Vec::with_capacity(frames);
        for (&sl, &sr) in left.iter().zip(right.iter()) {
            let wl = filter_l.step(f64::from(sl));
            let wr = filter_r.step(f64::from(sr));
            power.push(wl * wl + wr * wr);
        }
        let energies = window_energies(&power, block, hop);
        let mean = kahan_sum(&power) / frames as f64;
        (energies, mean)
    };

    let (input_lufs, gated) = match integrated_loudness_from_block_energies(&block_energies, 1.0) {
        Some(level) => (level, true),
        None => (
            loudness(ungated_mean).ok_or_else(|| "cannot normalise silent audio".to_string())?,
            false,
        ),
    };

    Ok(StereoLoudnessProfile {
        block_energies,
        ungated_mean,
        input_lufs,
        gated,
    })
}

fn integrated_loudness_from_block_energies(energies: &[f64], scale: f64) -> Option<f64> {
    let absolute: Vec<f64> = energies
        .iter()
        .map(|&e| e * scale)
        .filter(|energy| loudness(*energy).is_some_and(|level| level >= -70.0))
        .collect();
    if absolute.is_empty() {
        return None;
    }
    let mean = kahan_sum(&absolute) / absolute.len() as f64;
    let relative_gate = loudness(mean).unwrap_or(f64::NEG_INFINITY) - 10.0;
    let gated: Vec<f64> = absolute
        .into_iter()
        .filter(|energy| loudness(*energy).is_some_and(|level| level >= relative_gate))
        .collect();
    (!gated.is_empty())
        .then(|| loudness(kahan_sum(&gated) / gated.len() as f64).unwrap_or(f64::NEG_INFINITY))
}

fn integrated_loudness_from_power(power: &[f64], sample_rate_hz: u32) -> Option<f64> {
    let block = ((0.4 * f64::from(sample_rate_hz)).round() as usize).max(1);
    let hop = ((0.1 * f64::from(sample_rate_hz)).round() as usize).max(1);
    let energies = window_energies(power, block, hop);
    integrated_loudness_from_block_energies(&energies, 1.0)
}

fn loudness_range(power: &[f64], sample_rate_hz: u32) -> Option<f64> {
    let frames = (3.0 * f64::from(sample_rate_hz)).round() as usize;
    let hop = (0.1 * f64::from(sample_rate_hz)).round() as usize;
    let mut absolute: Vec<f64> = window_energies(power, frames, hop)
        .into_iter()
        .filter_map(loudness)
        .filter(|level| *level >= -70.0)
        .collect();
    if absolute.is_empty() {
        return None;
    }
    let integrated = 10.0
        * (absolute
            .iter()
            .map(|level| 10.0_f64.powf(level / 10.0))
            .sum::<f64>()
            / absolute.len() as f64)
            .log10();
    absolute.retain(|level| *level >= integrated - 20.0);
    absolute.sort_by(f64::total_cmp);
    if absolute.is_empty() {
        return None;
    }
    let index =
        |percent: f64| ((absolute.len() - 1) as f64 * percent / 100.0 + 0.5).floor() as usize;
    Some(absolute[index(95.0)] - absolute[index(10.0)])
}

pub(crate) const TRUE_PEAK_FIR: [[f64; 12]; 4] = [
    [
        0.001708984375,
        0.010986328125,
        -0.0196533203125,
        0.033203125,
        -0.0594482421875,
        0.1373291015625,
        0.97216796875,
        -0.102294921875,
        0.047607421875,
        -0.026611328125,
        0.014892578125,
        -0.00830078125,
    ],
    [
        -0.0291748046875,
        0.029296875,
        -0.0517578125,
        0.089111328125,
        -0.16650390625,
        0.465087890625,
        0.77978515625,
        -0.2003173828125,
        0.1015625,
        -0.0582275390625,
        0.0330810546875,
        -0.0189208984375,
    ],
    [
        -0.0189208984375,
        0.0330810546875,
        -0.0582275390625,
        0.1015625,
        -0.2003173828125,
        0.77978515625,
        0.465087890625,
        -0.16650390625,
        0.089111328125,
        -0.0517578125,
        0.029296875,
        -0.0291748046875,
    ],
    [
        -0.00830078125,
        0.014892578125,
        -0.026611328125,
        0.047607421875,
        -0.102294921875,
        0.97216796875,
        0.1373291015625,
        -0.0594482421875,
        0.033203125,
        -0.0196533203125,
        0.010986328125,
        0.001708984375,
    ],
];

/// Symmetric 12-tap Kaiser-windowed sinc half-sample FIR for 2x true-peak interpolation
/// at 88.2 kHz and 96 kHz (interpolated rate 176.4 / 192 kHz, exact unity DC gain).
pub(crate) const TRUE_PEAK_FIR_2X: [f64; 12] = [
    -0.004_843_869_890_06,
    0.016_329_486_995_672,
    -0.039_836_273_402_2,
    0.085_150_469_560_678,
    -0.184_445_325_535_391,
    0.627_645_512_271_302,
    0.627_645_512_271_302,
    -0.184_445_325_535_391,
    0.085_150_469_560_678,
    -0.039_836_273_402_2,
    0.016_329_486_995_672,
    -0.004_843_869_890_06,
];

pub(crate) fn true_peak_linear(samples: &[f32]) -> f64 {
    let n = samples.len();
    let mut peak = samples
        .iter()
        .map(|sample| f64::from(sample.abs()))
        .fold(0.0, f64::max);
    let total = n.saturating_add(11);
    let lead_end = n.min(11);

    for frame in 0..lead_end {
        for phase in &TRUE_PEAK_FIR {
            let mut acc = 0.0_f64;
            for (tap, &coeff) in phase.iter().enumerate() {
                if let Some(index) = frame.checked_sub(tap) {
                    acc += coeff * f64::from(samples[index]);
                }
            }
            peak = peak.max(acc.abs());
        }
    }

    if n >= 12 {
        for window in samples.windows(12) {
            let s0 = f64::from(window[11]);
            let s1 = f64::from(window[10]);
            let s2 = f64::from(window[9]);
            let s3 = f64::from(window[8]);
            let s4 = f64::from(window[7]);
            let s5 = f64::from(window[6]);
            let s6 = f64::from(window[5]);
            let s7 = f64::from(window[4]);
            let s8 = f64::from(window[3]);
            let s9 = f64::from(window[2]);
            let s10 = f64::from(window[1]);
            let s11 = f64::from(window[0]);
            for phase in &TRUE_PEAK_FIR {
                let mut acc = phase[0] * s0;
                acc += phase[1] * s1;
                acc += phase[2] * s2;
                acc += phase[3] * s3;
                acc += phase[4] * s4;
                acc += phase[5] * s5;
                acc += phase[6] * s6;
                acc += phase[7] * s7;
                acc += phase[8] * s8;
                acc += phase[9] * s9;
                acc += phase[10] * s10;
                acc += phase[11] * s11;
                peak = peak.max(acc.abs());
            }
        }
    }

    for frame in n..total {
        for phase in &TRUE_PEAK_FIR {
            let mut acc = 0.0_f64;
            for (tap, &coeff) in phase.iter().enumerate() {
                if let Some(index) = frame.checked_sub(tap)
                    && let Some(&sample) = samples.get(index)
                {
                    acc += coeff * f64::from(sample);
                }
            }
            peak = peak.max(acc.abs());
        }
    }
    peak
}

pub(crate) fn true_peak_linear_2x(samples: &[f32]) -> f64 {
    let n = samples.len();
    let mut peak = samples
        .iter()
        .map(|sample| f64::from(sample.abs()))
        .fold(0.0, f64::max);
    let total = n.saturating_add(11);
    let lead_end = n.min(11);

    for frame in 0..lead_end {
        let mut acc = 0.0_f64;
        for (tap, &coeff) in TRUE_PEAK_FIR_2X.iter().enumerate() {
            if let Some(index) = frame.checked_sub(tap) {
                acc += coeff * f64::from(samples[index]);
            }
        }
        peak = peak.max(acc.abs());
    }

    if n >= 12 {
        for window in samples.windows(12) {
            let mut acc = TRUE_PEAK_FIR_2X[0] * f64::from(window[11]);
            acc += TRUE_PEAK_FIR_2X[1] * f64::from(window[10]);
            acc += TRUE_PEAK_FIR_2X[2] * f64::from(window[9]);
            acc += TRUE_PEAK_FIR_2X[3] * f64::from(window[8]);
            acc += TRUE_PEAK_FIR_2X[4] * f64::from(window[7]);
            acc += TRUE_PEAK_FIR_2X[5] * f64::from(window[6]);
            acc += TRUE_PEAK_FIR_2X[6] * f64::from(window[5]);
            acc += TRUE_PEAK_FIR_2X[7] * f64::from(window[4]);
            acc += TRUE_PEAK_FIR_2X[8] * f64::from(window[3]);
            acc += TRUE_PEAK_FIR_2X[9] * f64::from(window[2]);
            acc += TRUE_PEAK_FIR_2X[10] * f64::from(window[1]);
            acc += TRUE_PEAK_FIR_2X[11] * f64::from(window[0]);
            peak = peak.max(acc.abs());
        }
    }

    for frame in n..total {
        let mut acc = 0.0_f64;
        for (tap, &coeff) in TRUE_PEAK_FIR_2X.iter().enumerate() {
            if let Some(index) = frame.checked_sub(tap)
                && let Some(&sample) = samples.get(index)
            {
                acc += coeff * f64::from(sample);
            }
        }
        peak = peak.max(acc.abs());
    }
    peak
}

pub(crate) fn true_peak_linear_at_rate(
    samples: &[f32],
    sample_rate_hz: u32,
) -> Result<f64, String> {
    let profile = audio_rate_profile(sample_rate_hz)?;
    match profile.true_peak_oversampling_factor {
        4 => Ok(true_peak_linear(samples)),
        2 => Ok(true_peak_linear_2x(samples)),
        1 => Ok(samples
            .iter()
            .map(|sample| f64::from(sample.abs()))
            .fold(0.0, f64::max)),
        _ => Err("unsupported true-peak oversampling factor".into()),
    }
}

/// Measure the supported file-based EBU Mode surface in one pass.
///
/// Input is equal-length, non-empty planar PCM with finite linear samples.
/// Explicit roles must match channel count; absent roles use
/// [`default_channel_roles`]. Loudness requires complete 400 ms/3 s windows;
/// short or silent material can produce absent optional observations.
///
/// Supports every rate declared by [`audio_rate_profile`] (`44,100`, `48,000`,
/// `88,200`, `96,000`, and `192,000 Hz`) using exact bilinear ITU-R BS.1770
/// K-weighting and rate-matched true-peak oversampling (`4x`, `2x`, or `1x` to
/// reach `>= 176.4 kHz`).
///
/// # Errors
/// Rejects unsupported sample rates, unsupported implicit channel layouts,
/// unequal or empty channels, non-finite samples, or role-count mismatch.
pub fn measure_ebu_mode(
    channels: &[Vec<f32>],
    sample_rate_hz: u32,
    channel_roles: Option<&[ChannelRole]>,
) -> Result<EbuModeMeasurement, String> {
    let _profile = audio_rate_profile(sample_rate_hz)?;
    let roles = match channel_roles {
        Some(roles) => roles.to_vec(),
        None => default_channel_roles(channels.len())?,
    };
    let power = weighted_power(channels, sample_rate_hz, &roles)?;
    let mut true_peak = 0.0_f64;
    for channel in channels {
        true_peak = true_peak.max(true_peak_linear_at_rate(channel, sample_rate_hz)?);
    }
    Ok(EbuModeMeasurement {
        integrated_lufs: integrated_loudness_from_power(&power, sample_rate_hz),
        maximum_momentary_lufs: maximum_window_loudness(
            &power,
            (0.4 * f64::from(sample_rate_hz)).round() as usize,
        ),
        maximum_short_term_lufs: maximum_window_loudness(
            &power,
            (3.0 * f64::from(sample_rate_hz)).round() as usize,
        ),
        loudness_range_lu: loudness_range(&power, sample_rate_hz),
        maximum_true_peak_dbtp: (true_peak > 0.0).then(|| 20.0 * true_peak.log10()),
        sample_rate_hz,
        channel_roles: roles,
        authority: "supported EBU minimum-requirement measurement; not certification, hearing safety, efficacy, or accuracy outside the tested surface",
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::f64::consts::PI;
    use std::f64::consts::TAU;

    fn stereo_tone(level_dbfs: f64, seconds: f64) -> Vec<Vec<f32>> {
        let frames = (48_000.0 * seconds).round() as usize;
        let amplitude = 10.0_f64.powf(level_dbfs / 20.0);
        let tone: Vec<f32> = (0..frames)
            .map(|frame| (amplitude * (TAU * 1_000.0 * frame as f64 / 48_000.0).sin()) as f32)
            .collect();
        vec![tone.clone(), tone]
    }

    #[test]
    fn profiles_cover_declared_rate_families() {
        for rate in [44_100, 48_000, 88_200, 96_000, 192_000] {
            let profile = audio_rate_profile(rate).unwrap();
            assert_eq!(profile.sample_rate_hz, rate);
            assert_eq!(
                profile.interpolated_rate_hz,
                rate * profile.true_peak_oversampling_factor
            );
        }
        assert!(
            audio_rate_profile(32_000)
                .unwrap_err()
                .contains("unsupported")
        );
    }

    #[test]
    fn meter_exposes_file_based_measures_and_bounds() {
        let mut channels = stereo_tone(-20.0, 4.0);
        let quieter = stereo_tone(-30.0, 4.0);
        for (channel, suffix) in channels.iter_mut().zip(quieter) {
            channel.extend(suffix);
        }
        let result = measure_ebu_mode(&channels, 48_000, None).unwrap();
        assert!((result.maximum_momentary_lufs.unwrap() + 20.0).abs() < 0.1);
        assert!((result.maximum_short_term_lufs.unwrap() + 20.0).abs() < 0.1);
        assert!((result.loudness_range_lu.unwrap() - 10.0).abs() <= 1.0);
        assert!(result.integrated_lufs.is_some());
        assert!(result.maximum_true_peak_dbtp.is_some());
        assert!(result.authority.contains("not certification"));
        assert!(measure_ebu_mode(&channels, 32_000, None).is_err());

        let frames_44k1 = (44_100.0 * 4.0f64).round() as usize;
        let amp = 10.0_f64.powf(-20.0 / 20.0);
        let tone_44k1: Vec<f32> = (0..frames_44k1)
            .map(|frame| (amp * (TAU * 1_000.0 * frame as f64 / 44_100.0).sin()) as f32)
            .collect();
        let res_44k1 = measure_ebu_mode(&[tone_44k1.clone(), tone_44k1], 44_100, None).unwrap();
        assert!((res_44k1.integrated_lufs.unwrap() + 20.0).abs() < 0.15);
        assert!(res_44k1.maximum_true_peak_dbtp.is_some());
    }

    #[test]
    fn high_sample_rate_k_weighting_matches_analytic_prototype_within_0_05_db() {
        let f_shelf = 1_681.974_450_955_533_f64;
        let g_db = 3.999_843_853_973_347_f64;
        let q_shelf = 0.707_175_236_955_419_6_f64;
        let f_hp = 38.135_470_876_024_44_f64;
        let q_hp = 0.500_327_037_323_877_3_f64;
        let vh = 10.0_f64.powf(g_db / 20.0);
        let vb = vh.powf(0.499_666_774_154_541_6);
        let w_s = TAU * f_shelf;
        let w_h = TAU * f_hp;

        let analog_mag_db = |freq_hz: f64| -> f64 {
            let w = TAU * freq_hz;
            // Shelf: (w_s^2 - vh*w^2) + j*(vb*(w_s/q_shelf)*w) over (w_s^2 - w^2) + j*((w_s/q_shelf)*w)
            let s_num_re = w_s * w_s - vh * w * w;
            let s_num_im = vb * (w_s / q_shelf) * w;
            let s_den_re = w_s * w_s - w * w;
            let s_den_im = (w_s / q_shelf) * w;
            let shelf_mag = (s_num_re.hypot(s_num_im)) / (s_den_re.hypot(s_den_im));
            // HPF: -w^2 over (w_h^2 - w^2) + j*((w_h/q_hp)*w)
            let hp_den_re = w_h * w_h - w * w;
            let hp_den_im = (w_h / q_hp) * w;
            let hp_mag = (w * w) / hp_den_re.hypot(hp_den_im);
            20.0 * (shelf_mag * hp_mag).log10()
        };

        for sample_rate_hz in [88_200_u32, 96_000, 192_000] {
            let (b, a) = filter_coefficients(sample_rate_hz).unwrap();
            for freq_hz in [
                100.0, 250.0, 500.0, 1_000.0, 2_000.0, 4_000.0, 8_000.0, 10_000.0,
            ] {
                let omega = TAU * freq_hz / f64::from(sample_rate_hz);
                let mut num_re = 0.0;
                let mut num_im = 0.0;
                let mut den_re = 0.0;
                let mut den_im = 0.0;
                for (k, (&bk, &ak)) in b.iter().zip(&a).enumerate() {
                    let angle = -(k as f64) * omega;
                    let c = angle.cos();
                    let s = angle.sin();
                    num_re += bk * c;
                    num_im += bk * s;
                    den_re += ak * c;
                    den_im += ak * s;
                }
                let digital_db = 20.0 * (num_re.hypot(num_im) / den_re.hypot(den_im)).log10();
                let err_db = (digital_db - analog_mag_db(freq_hz)).abs();
                assert!(
                    err_db < 0.05,
                    "rate={sample_rate_hz} freq={freq_hz}: digital={digital_db:.4} dB err={err_db:.4} dB"
                );
            }
        }
    }

    #[test]
    fn high_sample_rate_ebu_mode_and_true_peak_parity() {
        let amp = 10.0_f64.powf(-20.0 / 20.0);
        for rate in [88_200_u32, 96_000, 192_000] {
            let frames = (f64::from(rate) * 1.0).round() as usize;
            let tone: Vec<f32> = (0..frames)
                .map(|i| (amp * (TAU * 1_000.0 * i as f64 / f64::from(rate)).sin()) as f32)
                .collect();
            let res = measure_ebu_mode(&[tone.clone(), tone], rate, None).unwrap();
            assert_eq!(res.sample_rate_hz, rate);
            assert!(
                (res.integrated_lufs.unwrap() + 20.0).abs() < 0.15,
                "rate={rate} lufs={:?}",
                res.integrated_lufs
            );
            assert!(
                (res.maximum_true_peak_dbtp.unwrap() + 20.0).abs() < 0.1,
                "rate={rate} tp={:?}",
                res.maximum_true_peak_dbtp
            );
        }

        // Bandlimited half-sample inter-sample peak at 24 kHz in 96 kHz PCM: raw samples drop
        // by -3.01 dB, while 2x true-peak interpolation recovers the true peak within 0.05 dB.
        let n_frames = 4_096_usize;
        let fade = 64_usize;
        let half_sample_96k: Vec<f32> = (0..n_frames)
            .map(|i| {
                let env = if i < fade {
                    0.5 - 0.5 * (PI * i as f64 / fade as f64).cos()
                } else if i >= n_frames - fade {
                    0.5 - 0.5 * (PI * (n_frames - 1 - i) as f64 / fade as f64).cos()
                } else {
                    1.0
                };
                (env * (TAU * 24_000.0 * i as f64 / 96_000.0 + std::f64::consts::FRAC_PI_4).sin())
                    as f32
            })
            .collect();
        let raw_peak_db = 20.0
            * half_sample_96k
                .iter()
                .map(|s| f64::from(s.abs()))
                .fold(0.0_f64, f64::max)
                .log10();
        assert!(
            raw_peak_db < -2.9,
            "expected ~-3.01 dBFS raw peak, got {raw_peak_db:.4}"
        );
        let tp_2x = true_peak_linear_at_rate(&half_sample_96k, 96_000).unwrap();
        let tp_2x_db = 20.0 * tp_2x.log10();
        assert!(
            tp_2x_db.abs() < 0.05,
            "expected ~0 dBTP, got {tp_2x_db:.4} dBTP"
        );
    }

    #[test]
    fn layouts_and_invalid_inputs_fail_closed() {
        assert_eq!(default_channel_roles(1).unwrap(), vec![ChannelRole::Centre]);
        assert_eq!(default_channel_roles(5).unwrap().len(), 5);
        assert_eq!(
            default_channel_roles(6).unwrap()[3],
            ChannelRole::LowFrequencyEffects
        );
        assert!(default_channel_roles(4).is_err());
        assert!(measure_ebu_mode(&[], 48_000, None).is_err());
        assert!(filter_coefficients(0).is_err());
        assert!(filter_coefficients(7_999).is_err());
        assert_eq!(integrated_loudness(&[vec![0.0; 10]], 48_000), None);
    }

    #[test]
    fn cross_rate_1khz_minus20_dbfs_matches_48khz_bs1770_anchor() {
        // ITU-R BS.1770-5 Table 2 defines K-weighting at 48 kHz (Stage-2 numerator [1, -2, 1]).
        // Anchoring other sample rates to hp_denominator(48000)/hp_denominator(fs) eliminates
        // rate-dependent passband bias across 8 / 44.1 / 48 / 88.2 / 96 / 192 kHz.
        let amp = 10.0_f64.powf(-20.0 / 20.0);
        let stereo_1k = |sr: u32, seconds: f64| -> Vec<Vec<f32>> {
            let frames = (f64::from(sr) * seconds).round() as usize;
            let tone: Vec<f32> = (0..frames)
                .map(|i| (amp * (TAU * 1_000.0 * (i as f64) / f64::from(sr)).sin()) as f32)
                .collect();
            vec![tone.clone(), tone]
        };

        let ref_48k = integrated_loudness(&stereo_1k(48_000, 1.0), 48_000).expect("48 kHz");
        assert!((ref_48k + 19.9933).abs() < 0.01, "48 kHz anchor={ref_48k}");

        // 44.1 / 48 / 88.2 / 96 / 192 kHz stay within 0.01 LU of the 48 kHz Table 2 reference.
        for sr in [44_100_u32, 48_000, 88_200, 96_000, 192_000] {
            let lufs = integrated_loudness(&stereo_1k(sr, 1.0), sr).expect("rate lufs");
            assert!(
                (lufs - ref_48k).abs() < 0.01,
                "sr={sr}: 1 kHz -20 dBFS reading {lufs:.5} LUFS drifted > 0.01 LU from 48 kHz anchor {ref_48k:.5}"
            );
        }

        // At 8 kHz (1 kHz is at 12.5% of fs so bilinear shelf warping shifts 1 kHz by ~-0.20 dB
        // while Stage-2 high-pass matches the 48 kHz anchor exactly), the reading remains within
        // 0.25 LU of -20.0 LUFS rather than carrying the unnormalised +0.258 dB passband offset.
        let lufs_8k = integrated_loudness(&stereo_1k(8_000, 2.0), 8_000).expect("8 kHz");
        assert!(
            (lufs_8k + 20.0).abs() < 0.25,
            "8 kHz 1 kHz -20 dBFS reading {lufs_8k:.5} LUFS outside expected tolerance"
        );
    }

    #[test]
    fn sliding_window_energies_are_immune_to_prefix_sum_cancellation() {
        // Extreme 1e16 impulse in sample 0 followed by unit-energy samples:
        // naive prefix-sum subtraction cumulative[i+W] - cumulative[i] loses all precision
        // (returning 0.0 or negative energy) once the spike leaves the window, whereas
        // subtraction-free chunked Kahan suffix+prefix sums recover exact 1.0 energy.
        let w = 16_usize;
        let mut power = vec![1.0_f64; 64];
        power[0] = 1.0e16;

        let energies_hop1 = window_energies(&power, w, 1);
        assert_eq!(energies_hop1.len(), 64 - w + 1);
        for (idx, &e) in energies_hop1.iter().enumerate().skip(1) {
            assert!(
                (e - 1.0).abs() < 1.0e-12,
                "hop=1 window {idx}: expected exact 1.0 energy after spike leaves, got {e}"
            );
        }

        let energies_hop4 = window_energies(&power, w, 4);
        for (idx, &e) in energies_hop4.iter().enumerate().skip(1) {
            assert!(
                (e - 1.0).abs() < 1.0e-12,
                "hop=4 window {idx}: expected exact 1.0 energy after spike leaves, got {e}"
            );
        }

        // Verify hop >= window disjoint path too.
        let energies_hop20 = window_energies(&power, w, 20);
        assert_eq!(energies_hop20.len(), 3);
        assert!((energies_hop20[1] - 1.0).abs() < 1.0e-12);
        assert!((energies_hop20[2] - 1.0).abs() < 1.0e-12);
    }

    #[test]
    fn true_peak_linear_recovers_intersample_peak_and_matches_reference() {
        // Zero-padded fs/4 cosine burst strictly inside the interior windows(12)
        // region: sample peak is 1/sqrt(2) (~0.7071), while the true inter-sample
        // crest is 1.0 (+3.01 dB above sample peak).
        let q = std::f32::consts::FRAC_1_SQRT_2;
        let mut signal = vec![0.0_f32; 16];
        for i in 0..96 {
            signal.push(match i % 4 {
                0 | 1 => q,
                _ => -q,
            });
        }
        signal.extend(std::iter::repeat_n(0.0_f32, 16));
        let tp4 = true_peak_linear(&signal);
        let tp2 = true_peak_linear_2x(&signal);
        assert!(
            (tp4 - 1.0).abs() < 0.02,
            "expected ~1.0 inter-sample 4x true peak, got {tp4}"
        );
        assert!(
            (tp2 - 1.0).abs() < 0.02,
            "expected ~1.0 inter-sample 2x true peak, got {tp2}"
        );
        // Verify exact bit-for-bit equality against reference boundary-checked loop.
        let mut ref_tp4 = signal
            .iter()
            .map(|s| f64::from(s.abs()))
            .fold(0.0_f64, f64::max);
        for frame in 0..signal.len() + 11 {
            for phase in &TRUE_PEAK_FIR {
                let mut acc = 0.0_f64;
                for (tap, &c) in phase.iter().enumerate() {
                    if let Some(idx) = frame.checked_sub(tap)
                        && let Some(&s) = signal.get(idx)
                    {
                        acc += c * f64::from(s);
                    }
                }
                ref_tp4 = ref_tp4.max(acc.abs());
            }
        }
        assert_eq!(tp4.to_bits(), ref_tp4.to_bits());
    }
}
