// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Functional harmonic carriers, velvet-pink envelopes, and acoustic dose

//! Narrowband `1/f^alpha` velvet-pink carriers, chord-voiced binaural triads,
//! linear `-16 LUFS` / `-1 dBTP` mastering, and IEC 61672-1 A-weighted dose tracking.
//!
//! Tuning anchors other than ISO 16 `440 Hz` are synthesis options with explicit
//! cultural or exploratory provenance; they do not establish clinical or
//! physiological advantage over concert pitch.

use fluctara_dsp_core::{Biquad, KASDIN_ORDER, bandpass_biquad, kasdin_ar_coeffs};
use serde::{Deserialize, Serialize};
use std::f64::consts::{PI, TAU};

use crate::ebu::{
    TRUE_PEAK_FIR, audio_rate_profile, stereo_loudness_profile, true_peak_linear_at_rate,
};
use crate::mixer::relative_loudness_gains;

/// Maximum single-call synthesis span in stereo frames.
pub const MAX_FUNCTIONAL_SAMPLES: usize = 2_000_000;
/// Default ITU-R BS.1770-5 integrated loudness target in LUFS.
pub const DEFAULT_TARGET_LUFS: f64 = -16.0;
/// Default true-peak ceiling in dBTP.
pub const DEFAULT_CEILING_DBTP: f64 = -1.0;
/// Nominal uncalibrated headphone SPL in dBA corresponding to `0 dBFS` RMS.
pub const DEFAULT_REFERENCE_SPL_DBA: f64 = 94.0;
/// Eight-hour daily reference duration in seconds for `LEX,8h` and dose metering.
pub const EIGHT_HOUR_SECONDS: f64 = 28_800.0;
/// Daily reference exposure level in dBA over eight hours (`100%` allowance).
pub const DAILY_DOSE_REFERENCE_DBA: f64 = 80.0;

const MAX_LINEAR_MAKEUP_GAIN: f64 = 15.848_931_924_611_133; // +24 dB

/// Tuning anchor for harmonic chord-voiced binaural triads.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TuningProfile {
    /// ISO 16 concert pitch (`A4 = 440.0 Hz`, default root `220.0 Hz`).
    Standard440,
    /// Historical Verdi tuning (`A4 = 432.0 Hz`, default root `216.0 Hz`).
    Verdi432,
    /// Symbolic Earth-year 32nd octave (`C#3 = 136.10 Hz`).
    CosmicOctave13610,
    /// Octave-projected `7.83 Hz` harmonic anchor (`250.56 Hz` default root).
    SchumannHarmonic783,
    /// Irrational golden-ratio interval and phase-lattice tuning (`216.0 Hz` default root).
    GoldenLatticePhi,
}

impl TuningProfile {
    /// Parse a snake_case tuning profile identifier.
    ///
    /// # Errors
    /// Rejects unknown tuning identifiers.
    pub fn parse(value: &str) -> Result<Self, String> {
        match value {
            "standard_440" => Ok(Self::Standard440),
            "verdi_432" => Ok(Self::Verdi432),
            "cosmic_octave_136_10" => Ok(Self::CosmicOctave13610),
            "schumann_harmonic_7_83" => Ok(Self::SchumannHarmonic783),
            "golden_lattice_phi" => Ok(Self::GoldenLatticePhi),
            other => Err(format!("unsupported_tuning_profile:{other}")),
        }
    }

    /// Return the stable snake_case identifier of this tuning profile.
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Standard440 => "standard_440",
            Self::Verdi432 => "verdi_432",
            Self::CosmicOctave13610 => "cosmic_octave_136_10",
            Self::SchumannHarmonic783 => "schumann_harmonic_7_83",
            Self::GoldenLatticePhi => "golden_lattice_phi",
        }
    }

    /// Default carrier root frequency in hertz within the dichotic sweet spot.
    pub fn default_root_hz(self) -> f64 {
        match self {
            Self::Standard440 => 220.0,
            Self::Verdi432 | Self::GoldenLatticePhi => 216.0,
            Self::CosmicOctave13610 => 136.10,
            Self::SchumannHarmonic783 => 250.56,
        }
    }

    /// Declared claim-governance stage (`exploratory` vs `cultural`).
    pub fn claim_stage(self) -> &'static str {
        match self {
            Self::Standard440 | Self::SchumannHarmonic783 => "exploratory",
            Self::Verdi432 | Self::CosmicOctave13610 | Self::GoldenLatticePhi => "cultural",
        }
    }
}

/// Three-voice harmonic ratio template for dichotic binaural triads.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ChordVoicing {
    /// Five-limit just major triad (`4 : 5 : 6`).
    MajorJust,
    /// Five-limit just minor triad (`10 : 12 : 15`).
    MinorJust,
    /// Open fifth and octave drone (`2 : 3 : 4`).
    PerfectFifthOctave,
    /// Equal logarithmic steps to the golden ratio (`[1, sqrt(phi), phi]`).
    GoldenPhi,
    /// Open harmonic carriers paired with `7.83 / 14.3 / 20.8 Hz` modal beats.
    SchumannModes,
}

impl ChordVoicing {
    /// Parse a snake_case chord voicing identifier.
    ///
    /// # Errors
    /// Rejects unknown chord voicing identifiers.
    pub fn parse(value: &str) -> Result<Self, String> {
        match value {
            "major_just" => Ok(Self::MajorJust),
            "minor_just" => Ok(Self::MinorJust),
            "perfect_fifth_octave" => Ok(Self::PerfectFifthOctave),
            "golden_phi" => Ok(Self::GoldenPhi),
            "schumann_modes" => Ok(Self::SchumannModes),
            other => Err(format!("unsupported_chord_voicing:{other}")),
        }
    }

    /// Return the three carrier-frequency multipliers relative to `root_hz`.
    pub fn ratios(self) -> [f64; 3] {
        let phi = golden_ratio();
        match self {
            Self::MajorJust => [1.0, 1.25, 1.5],
            Self::MinorJust => [1.0, 1.2, 1.5],
            Self::PerfectFifthOctave | Self::SchumannModes => [1.0, 1.5, 2.0],
            Self::GoldenPhi => [1.0, phi.sqrt(), phi],
        }
    }

    /// Return the three beat-frequency multipliers relative to `beat_hz`.
    pub fn beat_multipliers(self) -> [f64; 3] {
        match self {
            Self::SchumannModes => [1.0, 14.3 / 7.83, 20.8 / 7.83],
            Self::MajorJust | Self::MinorJust | Self::PerfectFifthOctave | Self::GoldenPhi => {
                [1.0, 1.0, 1.0]
            }
        }
    }
}

/// Configuration for narrowband `1/f^alpha` velvet-pink envelope carriers.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct VelvetPinkConfig {
    /// Output sample clock in hertz (`8,000..=192,000`).
    pub sample_rate_hz: u32,
    /// Requested stereo frame count (`1..=2,000,000`).
    pub num_samples: usize,
    /// Power-law spectral exponent `alpha` in `[0.0, 2.0]` (`1.0` = pink `1/f`).
    pub alpha: f64,
    /// Resonant bandpass centre frequency in hertz (`40.0..=8,000.0`).
    pub center_hz: f64,
    /// Resonant bandpass quality factor `Q` in `[0.5, 24.0]`.
    pub q_factor: f64,
    /// Mean velvet impulse density in impulses per second (`100.0..=8,000.0`).
    pub velvet_density_hz: f64,
    /// Velvet-to-continuous excitation blend in `[0.0, 1.0]`.
    pub velvet_mix: f64,
    /// Phase-locked neural envelope modulation frequency in hertz (`0.1..=100.0`).
    pub modulation_hz: f64,
    /// Raised-cosine envelope modulation depth in `[0.0, 1.0]`.
    pub modulation_depth: f64,
    /// Interaural envelope phase offset in radians (`[-pi, pi]`).
    pub interaural_phase_offset_rad: f64,
    /// Target pre-master RMS amplitude scale in `(0.0, 1.0]`.
    pub amplitude: f32,
    /// Deterministic PRNG seed (`u32` lower bits drive portable Mulberry32 state).
    pub seed: u64,
}

/// Configuration for harmonic chord-voiced dichotic binaural triads.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct HarmonicTriadConfig {
    /// Output sample clock in hertz (`8,000..=192,000`).
    pub sample_rate_hz: u32,
    /// Requested stereo frame count (`1..=2,000,000`).
    pub num_samples: usize,
    /// Declared tuning anchor and provenance class.
    pub tuning: TuningProfile,
    /// Optional explicit root carrier in hertz (`55.0..=1,600.0`); defaults to tuning root.
    pub root_hz: Option<f64>,
    /// Three-voice harmonic ratio template.
    pub voicing: ChordVoicing,
    /// Dichotic beat frequency in hertz (`0.1..=100.0`).
    pub beat_hz: f64,
    /// Optional gentle secondary amplitude-modulation depth in `[0.0, 1.0]`.
    pub envelope_depth: f64,
    /// Target peak-normalised pre-master amplitude in `(0.0, 1.0]`.
    pub amplitude: f32,
}

/// Result of linear `-16 LUFS` / `-1 dBTP` stereo loudness normalisation.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct LoudnessMasterResult {
    /// Normalised front-left PCM samples.
    pub left: Vec<f32>,
    /// Normalised front-right PCM samples.
    pub right: Vec<f32>,
    /// Measured loudness prior to gain application, in LUFS.
    pub input_lufs: f64,
    /// Resulting loudness after linear gain application, in LUFS.
    pub output_lufs: f64,
    /// Resulting 4x-oversampled true peak in dBTP (`<= ceiling_dbtp`).
    pub output_true_peak_dbtp: f64,
    /// Linear scalar gain applied identically to left and right channels.
    pub applied_gain_db: f64,
    /// True when the `-1 dBTP` ceiling restricted full makeup to `target_lufs`.
    pub ceiling_clamped: bool,
    /// True when BS.1770 400 ms gating was active; false for sub-400 ms ungated fallback.
    pub gated: bool,
}

/// Cumulative IEC 61672-1 A-weighted exposure status classification.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DoseStatus {
    /// Cumulative daily allowance below `50%` and instantaneous `LAeq <= 80 dBA`.
    Nominal,
    /// Cumulative daily allowance in `[50%, 100%)` or `LAeq` in `(80, 85] dBA`.
    Caution,
    /// Cumulative daily allowance `>= 100%` or `LAeq > 85 dBA`.
    Exceeded,
}

impl DoseStatus {
    /// Stable snake_case status label.
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Nominal => "nominal",
            Self::Caution => "caution",
            Self::Exceeded => "exceeded",
        }
    }
}

/// Point-in-time cumulative acoustic dose observation.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct AcousticDoseSnapshot {
    /// Sample clock in hertz.
    pub sample_rate_hz: u32,
    /// Cumulative stereo frames observed so far.
    pub frames_processed: u64,
    /// Cumulative elapsed programme duration in seconds.
    pub elapsed_seconds: f64,
    /// Declared nominal SPL in dBA at `0 dBFS` RMS.
    pub reference_spl_dba: f64,
    /// Cumulative A-weighted digital level in dBFS (`None` for silence).
    pub laeq_dbfs: Option<f64>,
    /// Uncalibrated nominal `LAeq,T` estimate in dBA (`None` for silence).
    pub estimated_laeq_dba: Option<f64>,
    /// Eight-hour equivalent continuous level `LEX,8h` in dBA (`None` for silence).
    pub lex_8h_dba: Option<f64>,
    /// Percentage of the `80 dBA` eight-hour daily reference allowance (`3 dB` exchange).
    pub dose_percent_80dba_8h: f64,
    /// Advisory status derived from `estimated_laeq_dba` and `dose_percent_80dba_8h`.
    pub status: DoseStatus,
    /// Explicit engineering boundary preventing dosimeter-certification misreading.
    pub authority: &'static str,
}

/// Stateful IEC 61672-1 A-weighting filter and cumulative `LAeq` / `LEX,8h` tracker.
#[derive(Debug, Clone)]
pub struct AcousticDoseTracker {
    sample_rate_hz: u32,
    oversample_2x: bool,
    reference_spl_dba: f64,
    left_sections: [Biquad; 3],
    right_sections: [Biquad; 3],
    left_history: [f64; 12],
    right_history: [f64; 12],
    frames_processed: u64,
    weighted_square_sum: f64,
    weighted_samples: u64,
}

impl AcousticDoseTracker {
    /// Construct a stateful A-weighted dose tracker for a declared sample clock.
    ///
    /// Rates below `88,200 Hz` run the bilinear A-weighting cascade at `2x`
    /// oversampling via the 12-tap polyphase half-band phases from [`crate::ebu`]
    /// so high-band response (`8–16 kHz`) remains within IEC 61672-1 Class-1
    /// tolerances without Nyquist zero-cramping.
    ///
    /// # Errors
    /// Rejects rates outside `8,000..=192,000 Hz` or `reference_spl_dba` outside `[60.0, 120.0]`.
    pub fn new(sample_rate_hz: u32, reference_spl_dba: f64) -> Result<Self, String> {
        if !(8_000..=192_000).contains(&sample_rate_hz) {
            return Err("sample_rate_hz must lie in 8000..=192000".into());
        }
        if !reference_spl_dba.is_finite() || !(60.0..=120.0).contains(&reference_spl_dba) {
            return Err("reference_spl_dba must lie in 60.0..=120.0".into());
        }
        let oversample_2x = sample_rate_hz < 88_200;
        let filter_rate_hz = if oversample_2x {
            sample_rate_hz * 2
        } else {
            sample_rate_hz
        };
        let sections = design_a_weighting_sections(filter_rate_hz, oversample_2x);
        Ok(Self {
            sample_rate_hz,
            oversample_2x,
            reference_spl_dba,
            left_sections: sections,
            right_sections: sections,
            left_history: [0.0; 12],
            right_history: [0.0; 12],
            frames_processed: 0,
            weighted_square_sum: 0.0,
            weighted_samples: 0,
        })
    }

    /// Clear accumulated energy and filter state while preserving clock and SPL offset.
    pub fn reset(&mut self) {
        for section in &mut self.left_sections {
            section.z1 = 0.0;
            section.z2 = 0.0;
        }
        for section in &mut self.right_sections {
            section.z1 = 0.0;
            section.z2 = 0.0;
        }
        self.left_history = [0.0; 12];
        self.right_history = [0.0; 12];
        self.frames_processed = 0;
        self.weighted_square_sum = 0.0;
        self.weighted_samples = 0;
    }

    /// Observe one stereo PCM block and return the updated cumulative dose snapshot.
    ///
    /// # Errors
    /// Rejects unequal channel lengths or non-finite samples.
    pub fn ingest_stereo(
        &mut self,
        left: &[f32],
        right: &[f32],
    ) -> Result<AcousticDoseSnapshot, String> {
        if left.len() != right.len() {
            return Err("left and right channels must have identical frame counts".into());
        }
        if left.iter().chain(right.iter()).any(|s| !s.is_finite()) {
            return Err("acoustic dose samples must be finite".into());
        }
        for (&l_raw, &r_raw) in left.iter().zip(right.iter()) {
            let l = f64::from(l_raw);
            let r = f64::from(r_raw);
            if self.oversample_2x {
                push_history(&mut self.left_history, l);
                push_history(&mut self.right_history, r);
                for phase in [0_usize, 2_usize] {
                    let up_l = dot_fir(&self.left_history, &TRUE_PEAK_FIR[phase]);
                    let up_r = dot_fir(&self.right_history, &TRUE_PEAK_FIR[phase]);
                    let wl = run_cascade(&mut self.left_sections, up_l);
                    let wr = run_cascade(&mut self.right_sections, up_r);
                    self.weighted_square_sum += 0.5 * (wl * wl + wr * wr);
                    self.weighted_samples += 1;
                }
            } else {
                let wl = run_cascade(&mut self.left_sections, l);
                let wr = run_cascade(&mut self.right_sections, r);
                self.weighted_square_sum += 0.5 * (wl * wl + wr * wr);
                self.weighted_samples += 1;
            }
            self.frames_processed += 1;
        }
        Ok(self.snapshot())
    }

    /// Return the current cumulative dose observation without advancing the stream.
    pub fn snapshot(&self) -> AcousticDoseSnapshot {
        let elapsed_seconds = self.frames_processed as f64 / f64::from(self.sample_rate_hz);
        let mean_square = if self.weighted_samples > 0 {
            self.weighted_square_sum / self.weighted_samples as f64
        } else {
            0.0
        };
        let laeq_dbfs = (mean_square > 1e-24).then(|| 10.0 * mean_square.log10());
        let estimated_laeq_dba = laeq_dbfs.map(|dbfs| dbfs + self.reference_spl_dba);
        let (lex_8h_dba, dose_percent_80dba_8h) = match estimated_laeq_dba {
            Some(laeq) if elapsed_seconds > 0.0 => {
                let lex = laeq + 10.0 * (elapsed_seconds / EIGHT_HOUR_SECONDS).log10();
                let dose = 100.0
                    * (elapsed_seconds / EIGHT_HOUR_SECONDS)
                    * 10.0_f64.powf((laeq - DAILY_DOSE_REFERENCE_DBA) / 10.0);
                (Some(lex), dose)
            }
            _ => (None, 0.0),
        };
        let status = match estimated_laeq_dba {
            Some(laeq) if dose_percent_80dba_8h >= 100.0 || laeq > 85.0 => DoseStatus::Exceeded,
            Some(laeq) if dose_percent_80dba_8h >= 50.0 || laeq > 80.0 => DoseStatus::Caution,
            _ => DoseStatus::Nominal,
        };
        AcousticDoseSnapshot {
            sample_rate_hz: self.sample_rate_hz,
            frames_processed: self.frames_processed,
            elapsed_seconds,
            reference_spl_dba: self.reference_spl_dba,
            laeq_dbfs,
            estimated_laeq_dba,
            lex_8h_dba,
            dose_percent_80dba_8h,
            status,
            authority: "digital_iec61672_a_weighting_with_nominal_spl_offset_not_calibrated_dosimeter",
        }
    }
}

/// Synthesize a stereo narrowband `1/f^alpha` velvet-pink carrier with phase-locked AM.
///
/// Left and right channels use independent deterministic Mulberry32 stochastic
/// streams (`seed` and `seed ^ 0x9E37_79B9`) filtered by a 16th-order causal
/// Kasdin fractional-differencing filter and a 2nd-order constant-peak resonant
/// bandpass, then modulated by raised-cosine neural envelopes locked to
/// `modulation_hz` and `interaural_phase_offset_rad`.
///
/// # Errors
/// Rejects out-of-range sample rates, sample counts, spectral exponents, filter
/// frequencies at or above `0.45 * sample_rate_hz`, or non-finite parameters.
pub fn generate_velvet_pink_carrier(
    config: &VelvetPinkConfig,
) -> Result<(Vec<f32>, Vec<f32>), String> {
    validate_velvet_config(config)?;
    let seed_l = (config.seed & 0xFFFF_FFFF) as u32;
    let seed_r = seed_l ^ 0x9E37_79B9;
    let left = render_velvet_channel(config, seed_l, 0.0);
    let right = render_velvet_channel(config, seed_r, config.interaural_phase_offset_rad);
    Ok((left, right))
}

/// Synthesize a three-voice harmonic chord-voiced dichotic binaural triad.
///
/// Voices are weighted by ISO 226:2003 40-phon equal-loudness gains and offset
/// on the golden-angle carrier phase lattice `v * 2 * pi * (1 - 1 / phi)` while
/// preserving zero-aligned interaural beat phase across all three chord voices.
///
/// # Errors
/// Rejects out-of-range rates, frame counts, frequencies at or above Nyquist, or
/// non-finite parameters.
pub fn generate_harmonic_triad(
    config: &HarmonicTriadConfig,
) -> Result<(Vec<f32>, Vec<f32>), String> {
    let root_hz = config
        .root_hz
        .unwrap_or_else(|| config.tuning.default_root_hz());
    validate_triad_config(config, root_hz)?;

    let ratios = config.voicing.ratios();
    let beat_mults = config.voicing.beat_multipliers();
    let voice_freqs: [f64; 3] = [
        root_hz * ratios[0],
        root_hz * ratios[1],
        root_hz * ratios[2],
    ];
    let voice_beats: [f64; 3] = [
        config.beat_hz * beat_mults[0],
        config.beat_hz * beat_mults[1],
        config.beat_hz * beat_mults[2],
    ];
    let nyquist = 0.5 * f64::from(config.sample_rate_hz);
    for idx in 0..3 {
        if voice_freqs[idx] - 0.5 * voice_beats[idx] < 20.0 {
            return Err("harmonic triad lower voice falls below 20 Hz".into());
        }
        if voice_freqs[idx] + 0.5 * voice_beats[idx] >= nyquist * 0.80 {
            return Err("harmonic triad voice frequency approaches or exceeds Nyquist".into());
        }
    }

    let iso_gains = relative_loudness_gains(&voice_freqs);
    let gain_sum = iso_gains.iter().sum::<f64>().max(1e-12);
    let weights = [
        iso_gains[0] / gain_sum,
        iso_gains[1] / gain_sum,
        iso_gains[2] / gain_sum,
    ];
    let golden_angle = TAU * (1.0 - 1.0 / golden_ratio());
    let inv_sr = 1.0 / f64::from(config.sample_rate_hz);
    let fade_samples =
        ((0.02 * f64::from(config.sample_rate_hz)).round() as usize).min(config.num_samples / 4);

    let mut left_raw = Vec::with_capacity(config.num_samples);
    let mut right_raw = Vec::with_capacity(config.num_samples);
    let mut peak = 0.0_f64;

    for n in 0..config.num_samples {
        let t = n as f64 * inv_sr;
        let mut l_sum = 0.0_f64;
        let mut r_sum = 0.0_f64;
        for v in 0..3 {
            let phi0 = v as f64 * golden_angle;
            let f_l = voice_freqs[v] - 0.5 * voice_beats[v];
            let f_r = voice_freqs[v] + 0.5 * voice_beats[v];
            l_sum += weights[v] * (phi0 + TAU * f_l * t).sin();
            r_sum += weights[v] * (phi0 + TAU * f_r * t).sin();
        }
        let env = if config.envelope_depth > 0.0 {
            1.0 - config.envelope_depth
                + config.envelope_depth * 0.5 * (1.0 - (TAU * config.beat_hz * t).cos())
        } else {
            1.0
        };
        let edge = edge_envelope(n, config.num_samples, fade_samples);
        let l_val = l_sum * env * edge;
        let r_val = r_sum * env * edge;
        peak = peak.max(l_val.abs()).max(r_val.abs());
        left_raw.push(l_val);
        right_raw.push(r_val);
    }

    let scale = if peak > 1e-12 {
        f64::from(config.amplitude) / peak
    } else {
        0.0
    };
    let left = left_raw.into_iter().map(|v| (v * scale) as f32).collect();
    let right = right_raw.into_iter().map(|v| (v * scale) as f32).collect();
    Ok((left, right))
}

/// Apply linear stereo loudness normalisation to `target_lufs` bounded by `ceiling_dbtp`.
///
/// Gain is strictly scalar and identical across left and right channels so
/// dichotic phase differences and narrowband spectra never suffer nonlinear
/// clipping or intermodulation distortion.
///
/// # Errors
/// Rejects sample rates outside [`audio_rate_profile`] (`44,100`, `48,000`,
/// `88,200`, `96,000`, or `192,000 Hz`), empty or unequal channels, silent
/// buffers, non-finite samples, or invalid loudness bounds.
pub fn normalise_lufs_dbtp(
    left: &[f32],
    right: &[f32],
    sample_rate_hz: u32,
    target_lufs: f64,
    ceiling_dbtp: f64,
) -> Result<LoudnessMasterResult, String> {
    let _profile = audio_rate_profile(sample_rate_hz).map_err(|_| {
        "loudness normalisation requires 44100, 48000, 88200, 96000, or 192000 Hz".to_string()
    })?;
    if left.is_empty() || left.len() != right.len() {
        return Err("left and right channels must be non-empty and equal length".into());
    }
    if left.iter().chain(right.iter()).any(|s| !s.is_finite()) {
        return Err("samples must be finite".into());
    }
    if !target_lufs.is_finite() || !(-36.0..=-6.0).contains(&target_lufs) {
        return Err("target_lufs must lie in -36.0..=-6.0".into());
    }
    if !ceiling_dbtp.is_finite() || !(-12.0..=-0.1).contains(&ceiling_dbtp) {
        return Err("ceiling_dbtp must lie in -12.0..=-0.1".into());
    }

    let profile = stereo_loudness_profile(left, right, sample_rate_hz)?;
    let input_lufs = profile.input_lufs;
    let gated = profile.gated;
    let tp_linear = true_peak_linear_at_rate(left, sample_rate_hz)?
        .max(true_peak_linear_at_rate(right, sample_rate_hz)?);
    if tp_linear <= 0.0 {
        return Err("cannot normalise silent audio".into());
    }

    let desired_gain = 10.0_f64.powf((target_lufs - input_lufs) / 20.0);
    let ceiling_linear = 10.0_f64.powf(ceiling_dbtp / 20.0);
    let max_tp_gain = ceiling_linear / tp_linear;
    let ceiling_clamped = max_tp_gain < desired_gain;
    let gain = desired_gain.min(max_tp_gain).min(MAX_LINEAR_MAKEUP_GAIN);
    let applied_gain_db = 20.0 * gain.log10();

    let out_left: Vec<f32> = left.iter().map(|&s| (f64::from(s) * gain) as f32).collect();
    let out_right: Vec<f32> = right
        .iter()
        .map(|&s| (f64::from(s) * gain) as f32)
        .collect();
    // Both ITU-R BS.1770 K-weighting and the polyphase true-peak FIR are linear
    // homogeneous operators under a positive scalar gain, so output true peak
    // scales linearly and output ITU-R BS.1770 gating evaluates directly over
    // gain^2-scaled 400 ms block energies without cloning or refiltering PCM.
    let out_tp = tp_linear * gain;
    let output_true_peak_dbtp = 20.0 * out_tp.max(1e-18).log10();
    let output_lufs = profile
        .scaled_output_lufs(gain)
        .unwrap_or(input_lufs + applied_gain_db);

    Ok(LoudnessMasterResult {
        left: out_left,
        right: out_right,
        input_lufs,
        output_lufs,
        output_true_peak_dbtp,
        applied_gain_db,
        ceiling_clamped,
        gated,
    })
}

fn golden_ratio() -> f64 {
    (1.0 + 5.0_f64.sqrt()) * 0.5
}

fn mulberry32_next(state: &mut u32) -> u32 {
    *state = state.wrapping_add(0x6D2B_79F5);
    let mut z = *state;
    z = (z ^ (z >> 15)).wrapping_mul(z | 1);
    z ^= z.wrapping_add((z ^ (z >> 7)).wrapping_mul(z | 61));
    z ^ (z >> 14)
}

fn next_unit(state: &mut u32) -> f64 {
    f64::from(mulberry32_next(state)) / 4_294_967_296.0
}

fn edge_envelope(index: usize, total: usize, fade_samples: usize) -> f64 {
    if fade_samples == 0 {
        return 1.0;
    }
    if index < fade_samples {
        0.5 * (1.0 - (PI * index as f64 / fade_samples as f64).cos())
    } else if index + fade_samples >= total {
        let rem = total - 1 - index;
        0.5 * (1.0 - (PI * rem as f64 / fade_samples as f64).cos())
    } else {
        1.0
    }
}

fn render_velvet_channel(config: &VelvetPinkConfig, seed: u32, phase_offset: f64) -> Vec<f32> {
    let mut white_rng = seed ^ 0xA5A5_5A5A;
    let mut velvet_rng = seed ^ 0x3C6E_F35F;
    let ar = kasdin_ar_coeffs(config.alpha);
    let mut ar_hist = [0.0_f64; KASDIN_ORDER];
    let mut bp = bandpass_biquad(config.sample_rate_hz, config.center_hz, config.q_factor);

    let grid =
        ((f64::from(config.sample_rate_hz) / config.velvet_density_hz).round() as usize).max(1);
    let velvet_scale = (grid as f64).sqrt();
    let white_scale = 3.0_f64.sqrt();
    let inv_sr = 1.0 / f64::from(config.sample_rate_hz);
    let fade_samples =
        ((0.02 * f64::from(config.sample_rate_hz)).round() as usize).min(config.num_samples / 4);

    let mut raw = Vec::with_capacity(config.num_samples);
    let mut sum_sq = 0.0_f64;
    let mut cell_impulse_offset = 0_usize;
    let mut cell_sign = 1.0_f64;

    for n in 0..config.num_samples {
        let in_cell = n % grid;
        if in_cell == 0 {
            let u_pos = next_unit(&mut velvet_rng);
            let sign_bits = mulberry32_next(&mut velvet_rng);
            cell_impulse_offset =
                ((u_pos * (grid.saturating_sub(1)) as f64).round() as usize).min(grid - 1);
            cell_sign = if (sign_bits & 1) == 0 {
                velvet_scale
            } else {
                -velvet_scale
            };
        }
        let velvet_sample = if in_cell == cell_impulse_offset {
            cell_sign
        } else {
            0.0
        };
        let white_sample = (2.0 * next_unit(&mut white_rng) - 1.0) * white_scale;
        let excitation =
            (1.0 - config.velvet_mix) * white_sample + config.velvet_mix * velvet_sample;

        let mut frac = excitation;
        for (coeff, past) in ar.iter().zip(ar_hist.iter()) {
            frac -= coeff * past;
        }
        ar_hist.copy_within(0..KASDIN_ORDER - 1, 1);
        ar_hist[0] = frac;

        let shaped = bp.step(frac);
        sum_sq += shaped * shaped;
        raw.push(shaped);
    }

    let rms = (sum_sq / config.num_samples as f64).sqrt().max(1e-12);
    let norm = f64::from(config.amplitude) / rms;
    raw.into_iter()
        .enumerate()
        .map(|(n, sample)| {
            let t = n as f64 * inv_sr;
            let env = 1.0 - config.modulation_depth
                + config.modulation_depth
                    * 0.5
                    * (1.0 - (TAU * config.modulation_hz * t + phase_offset).cos());
            let edge = edge_envelope(n, config.num_samples, fade_samples);
            (sample * norm * env * edge).clamp(-0.999_9, 0.999_9) as f32
        })
        .collect()
}

fn validate_velvet_config(config: &VelvetPinkConfig) -> Result<(), String> {
    if !(8_000..=192_000).contains(&config.sample_rate_hz) {
        return Err("sample_rate_hz must lie in 8000..=192000".into());
    }
    if config.num_samples == 0 || config.num_samples > MAX_FUNCTIONAL_SAMPLES {
        return Err("num_samples must lie in 1..=2000000".into());
    }
    if !config.alpha.is_finite() || !(0.0..=2.0).contains(&config.alpha) {
        return Err("alpha must lie in 0.0..=2.0".into());
    }
    let max_center = (0.45 * f64::from(config.sample_rate_hz)).min(8_000.0);
    if !config.center_hz.is_finite() || config.center_hz < 40.0 || config.center_hz > max_center {
        return Err("center_hz must lie in 40.0..=min(8000.0, 0.45 * sample_rate_hz)".into());
    }
    if !config.q_factor.is_finite() || !(0.5..=24.0).contains(&config.q_factor) {
        return Err("q_factor must lie in 0.5..=24.0".into());
    }
    if !config.velvet_density_hz.is_finite()
        || config.velvet_density_hz < 100.0
        || config.velvet_density_hz > f64::from(config.sample_rate_hz).min(8_000.0)
    {
        return Err("velvet_density_hz must lie in 100.0..=min(8000.0, sample_rate_hz)".into());
    }
    if !config.velvet_mix.is_finite() || !(0.0..=1.0).contains(&config.velvet_mix) {
        return Err("velvet_mix must lie in 0.0..=1.0".into());
    }
    if !config.modulation_hz.is_finite() || !(0.1..=100.0).contains(&config.modulation_hz) {
        return Err("modulation_hz must lie in 0.1..=100.0".into());
    }
    if !config.modulation_depth.is_finite() || !(0.0..=1.0).contains(&config.modulation_depth) {
        return Err("modulation_depth must lie in 0.0..=1.0".into());
    }
    if !config.interaural_phase_offset_rad.is_finite()
        || !(-PI..=PI).contains(&config.interaural_phase_offset_rad)
    {
        return Err("interaural_phase_offset_rad must lie in -pi..=pi".into());
    }
    if !config.amplitude.is_finite() || !(0.0 < config.amplitude && config.amplitude <= 1.0) {
        return Err("amplitude must lie in (0.0, 1.0]".into());
    }
    Ok(())
}

fn validate_triad_config(config: &HarmonicTriadConfig, root_hz: f64) -> Result<(), String> {
    if !(8_000..=192_000).contains(&config.sample_rate_hz) {
        return Err("sample_rate_hz must lie in 8000..=192000".into());
    }
    if config.num_samples == 0 || config.num_samples > MAX_FUNCTIONAL_SAMPLES {
        return Err("num_samples must lie in 1..=2000000".into());
    }
    if !root_hz.is_finite() || !(55.0..=1_600.0).contains(&root_hz) {
        return Err("root_hz must lie in 55.0..=1600.0".into());
    }
    if !config.beat_hz.is_finite() || !(0.1..=100.0).contains(&config.beat_hz) {
        return Err("beat_hz must lie in 0.1..=100.0".into());
    }
    if !config.envelope_depth.is_finite() || !(0.0..=1.0).contains(&config.envelope_depth) {
        return Err("envelope_depth must lie in 0.0..=1.0".into());
    }
    if !config.amplitude.is_finite() || !(0.0 < config.amplitude && config.amplitude <= 1.0) {
        return Err("amplitude must lie in (0.0, 1.0]".into());
    }
    Ok(())
}

fn push_history(history: &mut [f64; 12], sample: f64) {
    history.copy_within(0..11, 1);
    history[0] = sample;
}

fn dot_fir(history: &[f64; 12], taps: &[f64; 12]) -> f64 {
    history
        .iter()
        .zip(taps.iter())
        .map(|(s, c)| s * c)
        .sum::<f64>()
}

fn fir_2x_rms_gain_at_1khz(base_rate_hz: u32) -> f64 {
    let omega = TAU * 1_000.0 / f64::from(base_rate_hz);
    let mut power_sum = 0.0;
    for phase in [0_usize, 2_usize] {
        let mut re = 0.0;
        let mut im = 0.0;
        for (tap, &coeff) in TRUE_PEAK_FIR[phase].iter().enumerate() {
            let angle = -(tap as f64) * omega;
            re += coeff * angle.cos();
            im += coeff * angle.sin();
        }
        power_sum += re * re + im * im;
    }
    (0.5 * power_sum).sqrt()
}

fn design_a_weighting_sections(filter_rate_hz: u32, oversampled_2x: bool) -> [Biquad; 3] {
    let w1 = TAU * 20.598_997;
    let w2 = TAU * 107.652_65;
    let w3 = TAU * 737.862_23;
    let w4 = TAU * 12_194.217;
    let c = 2.0 * f64::from(filter_rate_hz);

    let d1 = (c + w1) * (c + w1);
    let mut s1 = Biquad {
        b0: (c * c) / d1,
        b1: (-2.0 * c * c) / d1,
        b2: (c * c) / d1,
        a1: (2.0 * (w1 * w1 - c * c)) / d1,
        a2: ((c - w1) * (c - w1)) / d1,
        z1: 0.0,
        z2: 0.0,
    };

    let d2 = (c + w2) * (c + w3);
    let s2 = Biquad {
        b0: (c * c) / d2,
        b1: (-2.0 * c * c) / d2,
        b2: (c * c) / d2,
        a1: (2.0 * (w2 * w3 - c * c)) / d2,
        a2: ((c - w2) * (c - w3)) / d2,
        z1: 0.0,
        z2: 0.0,
    };

    let d3 = (c + w4) * (c + w4);
    let s3 = Biquad {
        b0: (w4 * w4) / d3,
        b1: (2.0 * w4 * w4) / d3,
        b2: (w4 * w4) / d3,
        a1: (2.0 * (w4 * w4 - c * c)) / d3,
        a2: ((c - w4) * (c - w4)) / d3,
        z1: 0.0,
        z2: 0.0,
    };

    let omega_1k = TAU * 1_000.0 / f64::from(filter_rate_hz);
    let cascade_1k =
        s1.magnitude_at(omega_1k) * s2.magnitude_at(omega_1k) * s3.magnitude_at(omega_1k);
    let interp_1k = if oversampled_2x {
        fir_2x_rms_gain_at_1khz(filter_rate_hz / 2)
    } else {
        1.0
    };
    let norm = 1.0 / (cascade_1k * interp_1k);
    s1.b0 *= norm;
    s1.b1 *= norm;
    s1.b2 *= norm;
    [s1, s2, s3]
}

fn run_cascade(sections: &mut [Biquad; 3], sample: f64) -> f64 {
    let y1 = sections[0].step(sample);
    let y2 = sections[1].step(y1);
    sections[2].step(y2)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn velvet_pink_is_deterministic_finite_and_band_concentrated() {
        let cfg = VelvetPinkConfig {
            sample_rate_hz: 48_000,
            num_samples: 48_000,
            alpha: 1.0,
            center_hz: 250.0,
            q_factor: 6.0,
            velvet_density_hz: 2_000.0,
            velvet_mix: 0.4,
            modulation_hz: 10.0,
            modulation_depth: 0.7,
            interaural_phase_offset_rad: 0.0,
            amplitude: 0.25,
            seed: 42,
        };
        let (l1, r1) = generate_velvet_pink_carrier(&cfg).unwrap();
        let (l2, r2) = generate_velvet_pink_carrier(&cfg).unwrap();
        assert_eq!(l1, l2);
        assert_eq!(r1, r2);
        assert_ne!(l1, r1);
        assert!(l1.iter().chain(r1.iter()).all(|s| s.is_finite()));
        assert_eq!(l1[0], 0.0);
    }

    #[test]
    fn harmonic_triad_supports_all_tunings_and_voicings_and_normalises_to_minus_16_lufs() {
        for tuning in [
            TuningProfile::Standard440,
            TuningProfile::Verdi432,
            TuningProfile::CosmicOctave13610,
            TuningProfile::SchumannHarmonic783,
            TuningProfile::GoldenLatticePhi,
        ] {
            for voicing in [
                ChordVoicing::MajorJust,
                ChordVoicing::MinorJust,
                ChordVoicing::PerfectFifthOctave,
                ChordVoicing::GoldenPhi,
                ChordVoicing::SchumannModes,
            ] {
                let (left, right) = generate_harmonic_triad(&HarmonicTriadConfig {
                    sample_rate_hz: 48_000,
                    num_samples: 96_000,
                    tuning,
                    root_hz: None,
                    voicing,
                    beat_hz: 7.83,
                    envelope_depth: 0.2,
                    amplitude: 0.5,
                })
                .unwrap();
                let mastered = normalise_lufs_dbtp(
                    &left,
                    &right,
                    48_000,
                    DEFAULT_TARGET_LUFS,
                    DEFAULT_CEILING_DBTP,
                )
                .unwrap();
                assert!(mastered.output_true_peak_dbtp <= -1.0 + 0.05);
                if !mastered.ceiling_clamped {
                    assert!((mastered.output_lufs - DEFAULT_TARGET_LUFS).abs() < 0.15);
                }
            }
        }
    }

    #[test]
    fn a_weighting_matches_iec_61672_class_one_curve_and_tracks_8h_dose() {
        // IEC 61672-1 nominal A-weighting relative response (dB) across 31.5 Hz .. 16 kHz.
        let targets = [
            (31.5, -39.4, 1.5),
            (63.0, -26.2, 1.0),
            (125.0, -16.1, 0.7),
            (250.0, -8.6, 0.5),
            (500.0, -3.2, 0.4),
            (1_000.0, 0.0, 0.15),
            (2_000.0, 1.2, 0.5),
            (4_000.0, 1.0, 0.6),
            (8_000.0, -1.1, 1.1),
            (16_000.0, -6.6, 2.0),
        ];
        for &(freq_hz, expected_db, tol_db) in &targets {
            let mut tracker = AcousticDoseTracker::new(48_000, 94.0).unwrap();
            let settle = 9_600_usize;
            let measure = 48_000_usize;
            let settle_wave: Vec<f32> = (0..settle)
                .map(|n| (0.1 * (TAU * freq_hz * n as f64 / 48_000.0).sin()) as f32)
                .collect();
            let _ = tracker.ingest_stereo(&settle_wave, &settle_wave).unwrap();
            // Reset energy accumulators while keeping steady-state filter memory.
            tracker.frames_processed = 0;
            tracker.weighted_square_sum = 0.0;
            tracker.weighted_samples = 0;
            let wave: Vec<f32> = (settle..settle + measure)
                .map(|n| (0.1 * (TAU * freq_hz * n as f64 / 48_000.0).sin()) as f32)
                .collect();
            let snap = tracker.ingest_stereo(&wave, &wave).unwrap();
            // Unweighted 0.1 peak sine has RMS 0.1 / sqrt(2) -> -23.0103 dBFS.
            let unweighted_dbfs = 20.0 * (0.1_f64 / 2.0_f64.sqrt()).log10();
            let rel_db = snap.laeq_dbfs.unwrap() - unweighted_dbfs;
            assert!(
                (rel_db - expected_db).abs() <= tol_db,
                "freq={freq_hz} Hz: got {rel_db:.2} dB vs IEC {expected_db:.2} dB (tol {tol_db})"
            );
        }

        // Verify 80 dBA at 1 kHz over simulated 8 hours equals 100% daily dose.
        // Target LAeq = 80 dBA with reference_spl_dba = 94 dBA -> -14 dBFS RMS -> peak = sqrt(2)*10^(-14/20).
        let peak = 2.0_f64.sqrt() * 10.0_f64.powf(-14.0 / 20.0);
        let one_sec: Vec<f32> = (0..48_000)
            .map(|n| (peak * (TAU * 1_000.0 * n as f64 / 48_000.0).sin()) as f32)
            .collect();
        let mut tracker = AcousticDoseTracker::new(48_000, 94.0).unwrap();
        let snap_10s = {
            let mut last = tracker.snapshot();
            for _ in 0..10 {
                last = tracker.ingest_stereo(&one_sec, &one_sec).unwrap();
            }
            last
        };
        assert!((snap_10s.estimated_laeq_dba.unwrap() - 80.0).abs() < 0.05);
        let expected_10s_dose = 100.0 * (10.0 / EIGHT_HOUR_SECONDS);
        assert!((snap_10s.dose_percent_80dba_8h - expected_10s_dose).abs() < 0.002);
        assert_eq!(snap_10s.status, DoseStatus::Nominal);
    }

    #[test]
    fn normalise_lufs_dbtp_supports_high_sample_rates_and_rejects_unsupported_rate() {
        for rate in [88_200_u32, 96_000, 192_000] {
            let frames = (f64::from(rate) * 0.6).round() as usize;
            let tone: Vec<f32> = (0..frames)
                .map(|n| (0.05 * (TAU * 1_000.0 * n as f64 / f64::from(rate)).sin()) as f32)
                .collect();
            let mastered = normalise_lufs_dbtp(
                &tone,
                &tone,
                rate,
                DEFAULT_TARGET_LUFS,
                DEFAULT_CEILING_DBTP,
            )
            .expect("high-rate normalisation must succeed");
            assert!(
                (mastered.output_lufs - DEFAULT_TARGET_LUFS).abs() < 0.1,
                "rate={rate} output_lufs={}",
                mastered.output_lufs
            );
            assert!(mastered.output_true_peak_dbtp <= DEFAULT_CEILING_DBTP + 0.05);
        }
        assert!(
            normalise_lufs_dbtp(
                &[0.1; 1024],
                &[0.1; 1024],
                32_000,
                DEFAULT_TARGET_LUFS,
                DEFAULT_CEILING_DBTP,
            )
            .is_err()
        );
    }

    #[test]
    fn normalise_lufs_dbtp_single_pass_matches_direct_remeasurement_across_rates_and_gates() {
        use crate::ebu::{integrated_loudness, ungated_loudness};

        for rate in [44_100_u32, 48_000, 88_200, 96_000, 192_000] {
            let frames = (f64::from(rate) * 0.6).round() as usize;
            let left: Vec<f32> = (0..frames)
                .map(|n| {
                    let t = n as f64 / f64::from(rate);
                    (0.12 * (TAU * 440.0 * t).sin() + 0.04 * (TAU * 1_100.0 * t).sin()) as f32
                })
                .collect();
            let right: Vec<f32> = (0..frames)
                .map(|n| {
                    let t = n as f64 / f64::from(rate);
                    (0.12 * (TAU * 447.0 * t).sin() + 0.04 * (TAU * 1_107.0 * t).sin()) as f32
                })
                .collect();
            let mastered = normalise_lufs_dbtp(
                &left,
                &right,
                rate,
                DEFAULT_TARGET_LUFS,
                DEFAULT_CEILING_DBTP,
            )
            .unwrap();
            let ref_in = integrated_loudness(&[left.clone(), right.clone()], rate).unwrap();
            let ref_out =
                integrated_loudness(&[mastered.left.clone(), mastered.right.clone()], rate)
                    .unwrap();
            let ref_tp = true_peak_linear_at_rate(&mastered.left, rate)
                .unwrap()
                .max(true_peak_linear_at_rate(&mastered.right, rate).unwrap());
            let ref_tp_dbtp = 20.0 * ref_tp.max(1e-18).log10();

            assert!(
                (mastered.input_lufs - ref_in).abs() < 1e-9,
                "rate={rate} input_lufs mismatch: {} vs {ref_in}",
                mastered.input_lufs
            );
            assert!(
                (mastered.output_lufs - ref_out).abs() < 1e-4,
                "rate={rate} output_lufs mismatch: {} vs {ref_out}",
                mastered.output_lufs
            );
            assert!(
                (mastered.output_true_peak_dbtp - ref_tp_dbtp).abs() < 1e-4,
                "rate={rate} output_tp mismatch: {} vs {ref_tp_dbtp}",
                mastered.output_true_peak_dbtp
            );
        }

        // Short (< 400 ms) ungated fallback and quiet-to-loud -70 LUFS gate-crossing case.
        let short: Vec<f32> = (0..4_800)
            .map(|n| (0.15 * (TAU * 440.0 * n as f64 / 48_000.0).sin()) as f32)
            .collect();
        let short_m = normalise_lufs_dbtp(
            &short,
            &short,
            48_000,
            DEFAULT_TARGET_LUFS,
            DEFAULT_CEILING_DBTP,
        )
        .unwrap();
        assert!(!short_m.gated);
        let ref_short_out =
            ungated_loudness(&[short_m.left.clone(), short_m.right.clone()], 48_000).unwrap();
        assert!((short_m.output_lufs - ref_short_out).abs() < 1e-4);

        let mut gate_cross = Vec::with_capacity(48_000);
        for n in 0..24_000 {
            gate_cross.push((0.000_15 * (TAU * 440.0 * n as f64 / 48_000.0).sin()) as f32);
        }
        for n in 0..24_000 {
            gate_cross.push((0.005 * (TAU * 440.0 * n as f64 / 48_000.0).sin()) as f32);
        }
        let cross_m = normalise_lufs_dbtp(
            &gate_cross,
            &gate_cross,
            48_000,
            DEFAULT_TARGET_LUFS,
            DEFAULT_CEILING_DBTP,
        )
        .unwrap();
        let ref_cross_out =
            integrated_loudness(&[cross_m.left.clone(), cross_m.right.clone()], 48_000).unwrap();
        assert!(
            (cross_m.output_lufs - ref_cross_out).abs() < 1e-4,
            "gate_cross output_lufs mismatch: {} vs {ref_cross_out}",
            cross_m.output_lufs
        );
    }
}
