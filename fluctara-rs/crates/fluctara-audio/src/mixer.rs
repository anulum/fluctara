// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Mixer

//! Multi-carrier mixer with golden-ratio phase offsets.
//!
//! Combines multiple binaural/isochronic carriers into a stereo mix.
//! Applies per-carrier amplitude weighting and session envelope (ramp in/out).

use std::f64::consts::TAU;

use serde::{Deserialize, Serialize};

use crate::DEFAULT_SAMPLE_RATE;
use crate::binaural::BinauralGenerator;
use crate::isochronic::IsochronicGenerator;

/// Golden ratio for phase offset calculation.
#[allow(
    clippy::approx_constant,
    reason = "f64::consts::GOLDEN_RATIO is not available at the minimum supported Rust 1.85"
)]
const PHI: f64 = 1.618_033_988_749_895;
/// Metatron Cube node for body mapping.
#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum MetatronNode {
    /// Declarative central torso region.
    CoreTorso,
    /// Declarative head/crown region.
    HeadCrown,
    /// Declarative upper-limb region nearer the torso.
    UpperLimbProximal,
    /// Declarative upper-limb region farther from the torso.
    UpperLimbDistal,
    /// Declarative pelvis/root region.
    PelvisRoot,
    /// Declarative lower-limb region nearer the torso.
    LowerLimbProximal,
    /// Declarative lower-limb region farther from the torso.
    LowerLimbDistal,
}

/// TCM Five Elements.
#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum TcmElement {
    /// Traditional Wood label, retained as metadata without physiological inference.
    Wood,
    /// Traditional Fire label, retained as metadata without physiological inference.
    Fire,
    /// Traditional Earth label, retained as metadata without physiological inference.
    Earth,
    /// Traditional Metal label, retained as metadata without physiological inference.
    Metal,
    /// Traditional Water label, retained as metadata without physiological inference.
    Water,
}

/// Carrier modulation type.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum CarrierType {
    /// Left carrier and right carrier-plus-beat oscillators.
    Binaural,
    /// One pulse-gated carrier, copied equally to both stereo channels.
    Isochronic,
}

/// Carrier gain normalisation mode applied across stereo mixes.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum MixNormalisationMode {
    /// Legacy incoherent-power scaling (`master_amplitude / sqrt(N)`).
    ///
    /// Default for byte-identical backwards compatibility. Because coherent
    /// multi-carrier waveforms can align in phase, outputs can exceed full
    /// scale (`±1.0`) for `N > 1`.
    #[default]
    Rms,
    /// Peak-safe worst-case L1 scaling
    /// (`master_amplitude / max(sum(|amplitude_i| * loudness_gain_i), 1.0)`).
    ///
    /// Guarantees `|sample| <= master_amplitude` for arbitrary carrier counts,
    /// frequencies, and coherent phases while preserving block-streaming
    /// invariance and avoiding boost on quiet single carriers.
    PeakSafe,
}

/// Single carrier configuration.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CarrierConfig {
    /// Left/mono carrier frequency in hertz; no Nyquist validation is performed.
    pub carrier_hz: f64,
    /// Right-minus-left beat or mono pulse frequency in hertz, according to type.
    pub beat_hz: f64,
    /// Unchecked linear level before mixer weighting and the master multiplier.
    pub amplitude: f32,
    /// Oscillator/envelope construction to use for this carrier.
    pub carrier_type: CarrierType,
    /// Isochronic on-fraction, clamped to [0, 1] by rendering; unused for binaural.
    pub duty_cycle: f64,
    /// Requested isochronic edge duration in sample frames; unused for binaural.
    pub edge_samples: usize,
    /// Optional body label included in multichannel keys; does not route hardware.
    pub node: Option<MetatronNode>,
    /// Optional traditional label retained in configuration; unused by synthesis.
    pub element: Option<TcmElement>,
}

impl CarrierConfig {
    /// Store unchecked hertz/linear inputs for binaural rendering, with no body labels.
    pub fn binaural(carrier_hz: f64, beat_hz: f64, amplitude: f32) -> Self {
        Self {
            carrier_hz,
            beat_hz,
            amplitude,
            carrier_type: CarrierType::Binaural,
            duty_cycle: 0.5,
            edge_samples: 220,
            node: None,
            element: None,
        }
    }

    /// Store unchecked hertz/linear inputs with 50% duty and 220-frame smoothing.
    pub fn isochronic(carrier_hz: f64, pulse_hz: f64, amplitude: f32) -> Self {
        Self {
            carrier_hz,
            beat_hz: pulse_hz,
            amplitude,
            carrier_type: CarrierType::Isochronic,
            duty_cycle: 0.5,
            edge_samples: 220,
            node: None,
            element: None,
        }
    }

    /// Set `edge_samples` from a sample-rate-scaled raised-cosine duration in milliseconds.
    ///
    /// # Errors
    /// Returns an error string when `sample_rate == 0` or `edge_ms` is non-finite
    /// or outside `[0.0, 100.0]`.
    pub fn with_edge_ms(mut self, sample_rate: u32, edge_ms: f64) -> Result<Self, &'static str> {
        self.edge_samples = IsochronicGenerator::edge_samples_from_ms(sample_rate, edge_ms)?;
        Ok(self)
    }
}

/// Mixer configuration.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MixerConfig {
    /// Ordered carrier list; empty stereo mixes are silent.
    pub carriers: Vec<CarrierConfig>,
    /// Common synthesis clock in frames per second; construction requires nonzero.
    pub sample_rate: u32,
    /// Linear master multiplier, default 0.85; peak-bounded only under [`MixNormalisationMode::PeakSafe`].
    pub master_amplitude: f32,
    /// Ramp duration at session start/end (seconds). Default 2.0.
    pub ramp_seconds: f64,
    /// Apply relative fixed-table loudness gains in stereo mixing, default true.
    /// This is not measured loudness normalisation and multichannel output ignores it.
    pub loudness_normalise: bool,
    /// Carrier gain normalisation mode (`Rms` default for byte-identical legacy
    /// `1/sqrt(N)` scaling; opt-in `PeakSafe` for guaranteed `|sample| <= master_amplitude`).
    #[serde(default)]
    pub normalisation_mode: MixNormalisationMode,
}

impl Default for MixerConfig {
    fn default() -> Self {
        Self {
            carriers: Vec::new(),
            sample_rate: DEFAULT_SAMPLE_RATE,
            master_amplitude: 0.85,
            ramp_seconds: 2.0,
            loudness_normalise: true,
            normalisation_mode: MixNormalisationMode::Rms,
        }
    }
}

/// ISO 226:2003 equal-loudness contour at 40 phon (reference listening level).
/// Returns the stored contour's level minus 40 dB for a frequency in hertz.
/// Positive values request a boost relative to the reference. This fixed
/// fifteen-point table is not listener-specific or device-calibrated loudness.
///
/// Interpolates linearly between tabulated points. Frequencies outside
/// 20–12500 Hz clamp to nearest endpoint.
pub fn iso226_compensation_db(freq_hz: f64) -> f64 {
    // (frequency_hz, SPL at 40 phon) — ISO 226:2003 Table 1 subset
    const TABLE: [(f64, f64); 15] = [
        (20.0, 99.9),
        (50.0, 73.4),
        (100.0, 56.4),
        (200.0, 46.5),
        (400.0, 40.8),
        (500.0, 40.0), // reference: 40 phon = 40 dB at 1 kHz
        (800.0, 38.2),
        (1000.0, 40.0),
        (1500.0, 38.7),
        (2000.0, 35.5),
        (3000.0, 31.0),
        (4000.0, 27.0),
        (5000.0, 30.0),
        (8000.0, 41.5),
        (12500.0, 59.0),
    ];

    let f = freq_hz.clamp(TABLE[0].0, TABLE[TABLE.len() - 1].0);

    // Find bracketing pair
    let mut idx = 0;
    for i in 0..TABLE.len() - 1 {
        if f >= TABLE[i].0 && f <= TABLE[i + 1].0 {
            idx = i;
            break;
        }
    }

    let (f0, spl0) = TABLE[idx];
    let (f1, spl1) = TABLE[idx + 1];
    let t = if (f1 - f0).abs() > 1e-10 {
        (f - f0) / (f1 - f0)
    } else {
        0.0
    };
    let spl = spl0 + t * (spl1 - spl0);

    // Compensation: reference is 40 dB at 1 kHz.
    // A carrier at `freq_hz` needs (spl - 40) dB more to sound equally loud, so that is the
    // gain adjustment in dB: positive boosts carriers the ear hears less well (low and very
    // high frequencies), negative attenuates carriers it hears better (around 3-4 kHz).
    spl - 40.0
}

/// Linear equal-loudness gains for carriers at `frequencies_hz`, relative to the carrier that
/// needs the most boost.
///
/// Each gain is `10^(iso226_compensation_db / 20)` clamped to 0.1..=3, then divided by the
/// largest gain in the mix. The carriers are balanced against each other while no carrier is
/// individually scaled above unity. The sum of phase-offset carriers is not
/// peak-limited, and reducing one component can change cancellation and mix peak.
/// A single carrier keeps unity gain; empty input returns an empty vector.
pub fn relative_loudness_gains(frequencies_hz: &[f64]) -> Vec<f64> {
    let gains: Vec<f64> = frequencies_hz
        .iter()
        .map(|&freq| db_to_linear(iso226_compensation_db(freq)).clamp(0.1, 3.0))
        .collect();
    let loudest = gains.iter().copied().fold(0.0_f64, f64::max);
    if loudest <= 0.0 {
        return gains;
    }
    gains.iter().map(|gain| gain / loudest).collect()
}

/// Convert dB gain to linear amplitude multiplier.
fn db_to_linear(db: f64) -> f64 {
    10.0_f64.powf(db / 20.0)
}

/// Multi-carrier stereo mixer.
pub struct MultiCarrierMixer {
    config: MixerConfig,
    binaural: BinauralGenerator,
    isochronic: IsochronicGenerator,
    phase_offsets: Vec<f64>,
}

impl MultiCarrierMixer {
    /// Construct a stateless session renderer with fixed golden-angle carrier phases.
    ///
    /// # Panics
    /// Panics when the configured sample rate is zero. Other input values and
    /// total output headroom are the caller's responsibility.
    pub fn new(config: MixerConfig) -> Self {
        let sr = config.sample_rate;
        let n = config.carriers.len();
        let phase_offsets = Self::golden_phase_offsets(n);
        Self {
            config,
            binaural: BinauralGenerator::new(sr),
            isochronic: IsochronicGenerator::new(sr),
            phase_offsets,
        }
    }

    /// Borrow the exact configuration stored at construction.
    pub fn config(&self) -> &MixerConfig {
        &self.config
    }

    /// Compute golden-ratio phase offsets for N carriers.
    fn golden_phase_offsets(n: usize) -> Vec<f64> {
        let golden_angle = TAU * (1.0 - 1.0 / PHI);
        (0..n).map(|i| (golden_angle * i as f64) % TAU).collect()
    }

    /// Allocate individually labelled carrier buffers of `num_samples` frames.
    ///
    /// Binaural keys end in `_L`/`_R`; isochronic produces one key. An optional
    /// body node appears in the key's Debug spelling. Each carrier uses its level
    /// times master amplitude, phase zero, and its own pulse envelope. This path
    /// omits stereo mix weighting, golden phases, loudness compensation and
    /// session fades. Hash-map iteration order is unspecified; nothing routes a
    /// physical device, and an empty carrier list returns an empty map.
    pub fn generate_multichannel(
        &self,
        num_samples: usize,
    ) -> std::collections::HashMap<String, Vec<f32>> {
        let mut outputs = std::collections::HashMap::new();

        for (i, cfg) in self.config.carriers.iter().enumerate() {
            let mut buf = vec![0.0f32; num_samples];
            let channel_id = if let Some(node) = cfg.node {
                format!("ch_{}_{:?}", i, node)
            } else {
                format!("ch_{}", i)
            };

            let amp = cfg.amplitude * self.config.master_amplitude;

            match cfg.carrier_type {
                CarrierType::Binaural => {
                    let mut r_buf = vec![0.0f32; num_samples];
                    self.binaural.generate_into(
                        cfg.carrier_hz,
                        cfg.beat_hz,
                        amp,
                        0.0,
                        &mut buf,
                        &mut r_buf,
                    );
                    outputs.insert(format!("{}_L", channel_id), buf);
                    outputs.insert(format!("{}_R", channel_id), r_buf);
                }
                CarrierType::Isochronic => {
                    self.isochronic.generate_into(
                        cfg.carrier_hz,
                        cfg.beat_hz,
                        amp,
                        cfg.duty_cycle,
                        cfg.edge_samples,
                        &mut buf,
                    );
                    outputs.insert(channel_id, buf);
                }
            }
        }
        outputs
    }

    /// Generate the mixed stereo output of `num_samples` samples as (left, right).
    /// The entire session begins at frame zero. This delegates to
    /// [`Self::generate_range`] with session length equal to the requested length.
    pub fn generate(&self, num_samples: usize) -> (Vec<f32>, Vec<f32>) {
        self.generate_range(num_samples, 0, num_samples)
    }

    /// Samples `start..start + num_samples` of the mix of `frames` samples.
    ///
    /// The samples equal those of `generate(frames)`: every carrier's phase and pulse
    /// clock start advanced by `start` steps, and the fades are placed within `frames`,
    /// so consecutive ranges join into the whole mix.
    /// Carrier level is weighted by `master_amplitude / sqrt(carrier_count)`,
    /// optionally balanced by relative loudness gains, then summed without a
    /// peak limiter. Raised-cosine session fades cover at most half the session
    /// each. Output lengths are `num_samples`; zero-length ranges are permitted.
    /// The method has no persistent phase state between calls.
    ///
    /// # Example
    /// ```
    /// use fluctara_audio::{CarrierConfig, MixerConfig, MultiCarrierMixer};
    /// let mixer = MultiCarrierMixer::new(MixerConfig {
    ///     carriers: vec![CarrierConfig::binaural(220.0, 6.0, 0.1)],
    ///     sample_rate: 48_000,
    ///     ramp_seconds: 0.001,
    ///     ..MixerConfig::default()
    /// });
    /// let (whole, _) = mixer.generate(480);
    /// let (mut first, _) = mixer.generate_range(480, 0, 173);
    /// first.extend(mixer.generate_range(480, 173, 307).0);
    /// assert_eq!(whole, first);
    /// ```
    ///
    /// # Panics
    ///
    /// When `start + num_samples` exceeds `frames`.
    pub fn generate_range(
        &self,
        frames: usize,
        start: usize,
        num_samples: usize,
    ) -> (Vec<f32>, Vec<f32>) {
        assert!(
            start
                .checked_add(num_samples)
                .is_some_and(|end| end <= frames),
            "sample range must lie within frames"
        );
        if self.config.carriers.is_empty() {
            return (vec![0.0f32; num_samples], vec![0.0f32; num_samples]);
        }

        let n = self.config.carriers.len();
        let phase_offsets = &self.phase_offsets;
        let loudness_gains = if self.config.loudness_normalise {
            let frequencies: Vec<f64> = self
                .config
                .carriers
                .iter()
                .map(|cfg| cfg.carrier_hz)
                .collect();
            relative_loudness_gains(&frequencies)
        } else {
            vec![1.0; n]
        };
        let weight = match self.config.normalisation_mode {
            MixNormalisationMode::Rms => self.config.master_amplitude / (n as f32).sqrt(),
            MixNormalisationMode::PeakSafe => {
                let l1_sum: f64 = self
                    .config
                    .carriers
                    .iter()
                    .enumerate()
                    .map(|(i, cfg)| (cfg.amplitude as f64).abs() * loudness_gains[i])
                    .sum();
                let denom = l1_sum.max(1.0) as f32;
                self.config.master_amplitude / denom
            }
        };
        let sr = self.config.sample_rate as f64;
        let scale = 4294967296.0;
        // A 32-bit phase after `start` steps of `d`, wrapping as the running sum does.
        let advanced = |d: u32| (start as u64).wrapping_mul(d as u64) as u32;

        enum InternalCarrier {
            Binaural {
                d_l: u32,
                d_r: u32,
                p_l: u32,
                p_r: u32,
                amp: f32,
            },
            Isochronic {
                d: u32,
                p: u32,
                amp: f32,
                pulse_d: u32,
                pulse_p: u32,
                on_phase: u32,
                edge_phase: u32,
            },
        }

        let mut carriers: Vec<InternalCarrier> = self
            .config
            .carriers
            .iter()
            .enumerate()
            .map(|(i, cfg)| {
                let amp = cfg.amplitude * weight * loudness_gains[i] as f32;
                let offset = phase_offsets[i];

                match cfg.carrier_type {
                    CarrierType::Binaural => {
                        let d_l = (cfg.carrier_hz / sr * scale) as u32;
                        let d_r = ((cfg.carrier_hz + cfg.beat_hz) / sr * scale) as u32;
                        let p = (offset.rem_euclid(std::f64::consts::TAU) / std::f64::consts::TAU
                            * scale) as u32;
                        InternalCarrier::Binaural {
                            d_l,
                            d_r,
                            p_l: p.wrapping_add(advanced(d_l)),
                            p_r: p.wrapping_add(advanced(d_r)),
                            amp,
                        }
                    }
                    CarrierType::Isochronic => {
                        let d = (cfg.carrier_hz / sr * scale) as u32;
                        let p = (offset.rem_euclid(std::f64::consts::TAU) / std::f64::consts::TAU
                            * scale) as u32;
                        let pulse_d = (cfg.beat_hz / sr * scale) as u32;
                        let duty = cfg.duty_cycle.clamp(0.0, 1.0);
                        let on_phase = (duty * scale) as u32;
                        let edge_phase =
                            if duty > 0.0 && cfg.beat_hz > 0.0 && cfg.beat_hz.is_finite() {
                                (((cfg.edge_samples as f64 * cfg.beat_hz) / sr).min(duty * 0.5)
                                    * scale) as u32
                            } else {
                                0
                            }
                            .min(on_phase / 2);
                        InternalCarrier::Isochronic {
                            d,
                            p: p.wrapping_add(advanced(d)),
                            amp,
                            pulse_d,
                            pulse_p: advanced(pulse_d),
                            on_phase,
                            edge_phase,
                        }
                    }
                }
            })
            .collect();

        let mut left = vec![0.0f32; num_samples];
        let mut right = vec![0.0f32; num_samples];

        let n_block = num_samples - (num_samples % 8);
        for j in (0..n_block).step_by(8) {
            let mut l_acc = [0.0f32; 8];
            let mut r_acc = [0.0f32; 8];

            for c in carriers.iter_mut() {
                match c {
                    InternalCarrier::Binaural {
                        d_l,
                        d_r,
                        p_l,
                        p_r,
                        amp,
                    } => {
                        for k in 0..8 {
                            let idx_l = (*p_l >> 19) as usize;
                            let frac_l = (*p_l & 0x7FFFF) as f32;
                            l_acc[k] += *amp
                                * (crate::SIN_LUT[idx_l * 2]
                                    + crate::SIN_LUT[idx_l * 2 + 1] * frac_l);

                            let idx_r = (*p_r >> 19) as usize;
                            let frac_r = (*p_r & 0x7FFFF) as f32;
                            r_acc[k] += *amp
                                * (crate::SIN_LUT[idx_r * 2]
                                    + crate::SIN_LUT[idx_r * 2 + 1] * frac_r);

                            *p_l = p_l.wrapping_add(*d_l);
                            *p_r = p_r.wrapping_add(*d_r);
                        }
                    }
                    InternalCarrier::Isochronic {
                        d,
                        p,
                        amp,
                        pulse_d,
                        pulse_p,
                        on_phase,
                        edge_phase,
                    } => {
                        let fall_start = on_phase.saturating_sub(*edge_phase);
                        for k in 0..8 {
                            let envelope = if *pulse_p >= *on_phase {
                                0.0
                            } else if *edge_phase > 0 && *pulse_p < *edge_phase {
                                0.5 * (1.0
                                    - (std::f64::consts::PI * *pulse_p as f64 / *edge_phase as f64)
                                        .cos())
                            } else if *edge_phase > 0 && *pulse_p > fall_start {
                                0.5 * (1.0
                                    - (std::f64::consts::PI * (*on_phase - *pulse_p) as f64
                                        / *edge_phase as f64)
                                        .cos())
                            } else {
                                1.0
                            };

                            let idx = (*p >> 19) as usize;
                            let frac = (*p & 0x7FFFF) as f32;
                            let carrier =
                                crate::SIN_LUT[idx * 2] + crate::SIN_LUT[idx * 2 + 1] * frac;
                            let sample = (*amp as f64 * envelope * carrier as f64) as f32;
                            l_acc[k] += sample;
                            r_acc[k] += sample;
                            *p = p.wrapping_add(*d);
                            *pulse_p = pulse_p.wrapping_add(*pulse_d);
                        }
                    }
                }
            }
            left[j..j + 8].copy_from_slice(&l_acc);
            right[j..j + 8].copy_from_slice(&r_acc);
        }

        // Remainder
        for j in n_block..num_samples {
            let mut l_acc = 0.0f32;
            let mut r_acc = 0.0f32;
            for c in carriers.iter_mut() {
                match c {
                    InternalCarrier::Binaural {
                        d_l,
                        d_r,
                        p_l,
                        p_r,
                        amp,
                    } => {
                        let idx_l = (*p_l >> 19) as usize;
                        let frac_l = (*p_l & 0x7FFFF) as f32;
                        l_acc += *amp
                            * (crate::SIN_LUT[idx_l * 2] + crate::SIN_LUT[idx_l * 2 + 1] * frac_l);

                        let idx_r = (*p_r >> 19) as usize;
                        let frac_r = (*p_r & 0x7FFFF) as f32;
                        r_acc += *amp
                            * (crate::SIN_LUT[idx_r * 2] + crate::SIN_LUT[idx_r * 2 + 1] * frac_r);

                        *p_l = p_l.wrapping_add(*d_l);
                        *p_r = p_r.wrapping_add(*d_r);
                    }
                    InternalCarrier::Isochronic {
                        d,
                        p,
                        amp,
                        pulse_d,
                        pulse_p,
                        on_phase,
                        edge_phase,
                    } => {
                        let fall_start = on_phase.saturating_sub(*edge_phase);
                        let envelope = if *pulse_p >= *on_phase {
                            0.0
                        } else if *edge_phase > 0 && *pulse_p < *edge_phase {
                            0.5 * (1.0
                                - (std::f64::consts::PI * *pulse_p as f64 / *edge_phase as f64)
                                    .cos())
                        } else if *edge_phase > 0 && *pulse_p > fall_start {
                            0.5 * (1.0
                                - (std::f64::consts::PI * (*on_phase - *pulse_p) as f64
                                    / *edge_phase as f64)
                                    .cos())
                        } else {
                            1.0
                        };

                        let idx = (*p >> 19) as usize;
                        let frac = (*p & 0x7FFFF) as f32;
                        let carrier = crate::SIN_LUT[idx * 2] + crate::SIN_LUT[idx * 2 + 1] * frac;
                        let sample = (*amp as f64 * envelope * carrier as f64) as f32;
                        l_acc += sample;
                        r_acc += sample;
                        *p = p.wrapping_add(*d);
                        *pulse_p = pulse_p.wrapping_add(*pulse_d);
                    }
                }
            }
            left[j] = l_acc;
            right[j] = r_acc;
        }
        self.apply_ramp(frames, start, &mut left, &mut right);
        (left, right)
    }

    /// Apply the raised-cosine fades at both ends of a `frames`-sample mix to the samples
    /// from `start` held in `left` and `right`.
    fn apply_ramp(&self, frames: usize, start: usize, left: &mut [f32], right: &mut [f32]) {
        let ramp_samples = (self.config.ramp_seconds * self.config.sample_rate as f64) as usize;
        let ramp_samples = ramp_samples.min(frames / 2);
        if ramp_samples == 0 {
            return;
        }
        let pi = std::f64::consts::PI;
        let inv_ramp = 1.0 / ramp_samples as f64;
        for (offset, (l, r)) in left.iter_mut().zip(right.iter_mut()).enumerate() {
            let i = start + offset;
            // The fades cover at most half the mix each, so they never overlap.
            let from_edge = if i < ramp_samples {
                i
            } else if i >= frames - ramp_samples {
                frames - 1 - i
            } else {
                continue;
            };
            let theta = pi * from_edge as f64 * inv_ramp;
            // fast_sin expects raw radians
            let env = 0.5 * (1.0 - crate::fast_sin(theta + std::f64::consts::FRAC_PI_2) as f64);
            let env_f32 = env as f32;
            *l *= env_f32;
            *r *= env_f32;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn test_config() -> MixerConfig {
        MixerConfig {
            carriers: vec![
                CarrierConfig::binaural(400.0, 10.0, 0.8),
                CarrierConfig::binaural(200.0, 4.0, 0.6),
            ],
            sample_rate: 44100,
            master_amplitude: 0.85,
            ramp_seconds: 0.1,
            loudness_normalise: false, // disable for deterministic tests
            normalisation_mode: MixNormalisationMode::Rms,
        }
    }

    #[test]
    fn output_length() {
        let mixer = MultiCarrierMixer::new(test_config());
        let (l, r) = mixer.generate(44100);
        assert_eq!(l.len(), 44100);
        assert_eq!(r.len(), 44100);
    }

    #[test]
    fn empty_carriers_is_silent() {
        let mixer = MultiCarrierMixer::new(MixerConfig::default());
        let (l, r) = mixer.generate(1000);
        assert!(l.iter().all(|&s| s == 0.0));
        assert!(r.iter().all(|&s| s == 0.0));
    }

    #[test]
    fn ramp_applied_at_edges() {
        let mixer = MultiCarrierMixer::new(MixerConfig {
            carriers: vec![CarrierConfig::binaural(400.0, 10.0, 1.0)],
            ramp_seconds: 0.5,
            ..MixerConfig::default()
        });
        let (l, _) = mixer.generate(44100);
        // First sample should be near zero (ramp start)
        assert!(l[0].abs() < 0.01, "first sample={}, expected ~0", l[0]);
        // Last sample should be near zero (ramp end)
        assert!(
            l[44099].abs() < 0.01,
            "last sample={}, expected ~0",
            l[44099]
        );
    }

    #[test]
    fn master_amplitude_limits_output() {
        let mixer = MultiCarrierMixer::new(MixerConfig {
            carriers: vec![CarrierConfig::binaural(400.0, 10.0, 1.0)],
            master_amplitude: 0.5,
            ramp_seconds: 0.0,
            ..MixerConfig::default()
        });
        let (l, r) = mixer.generate(44100);
        let max_l = l.iter().map(|s| s.abs()).fold(0.0f32, f32::max);
        let max_r = r.iter().map(|s| s.abs()).fold(0.0f32, f32::max);
        assert!(max_l <= 0.6, "max_l={max_l:.3}");
        assert!(max_r <= 0.6, "max_r={max_r:.3}");
    }

    #[test]
    fn golden_phase_offsets_unique() {
        let offsets = MultiCarrierMixer::golden_phase_offsets(5);
        assert_eq!(offsets.len(), 5);
        assert!((offsets[0]).abs() < 1e-10); // first offset is 0
        // All distinct
        for i in 0..offsets.len() {
            for j in (i + 1)..offsets.len() {
                assert!(
                    (offsets[i] - offsets[j]).abs() > 0.1,
                    "offsets[{i}]={:.3} too close to offsets[{j}]={:.3}",
                    offsets[i],
                    offsets[j]
                );
            }
        }
    }

    #[test]
    fn mixed_carrier_types() {
        let mixer = MultiCarrierMixer::new(MixerConfig {
            carriers: vec![
                CarrierConfig::binaural(400.0, 10.0, 0.7),
                CarrierConfig::isochronic(200.0, 40.0, 0.5),
            ],
            ramp_seconds: 0.0,
            ..MixerConfig::default()
        });
        let (l, r) = mixer.generate(44100);
        let rms_l = (l.iter().map(|&s| (s as f64).powi(2)).sum::<f64>() / l.len() as f64).sqrt();
        let rms_r = (r.iter().map(|&s| (s as f64).powi(2)).sum::<f64>() / r.len() as f64).sqrt();
        assert!(
            rms_l > 0.05,
            "mixed output should have energy, rms_l={rms_l:.4}"
        );
        assert!(
            rms_r > 0.05,
            "mixed output should have energy, rms_r={rms_r:.4}"
        );
    }

    #[test]
    fn single_carrier_no_overflow() {
        let mixer = MultiCarrierMixer::new(MixerConfig {
            carriers: vec![CarrierConfig::binaural(400.0, 10.0, 1.0)],
            master_amplitude: 1.0,
            ramp_seconds: 0.0,
            ..MixerConfig::default()
        });
        let (l, r) = mixer.generate(44100);
        assert!(l.iter().all(|&s| s.abs() <= 1.01));
        assert!(r.iter().all(|&s| s.abs() <= 1.01));
    }

    #[test]
    fn iso226_compensation_boosts_low_freq() {
        // 100 Hz needs 16.4 dB more than 1 kHz to sound equally loud at 40 phon.
        let comp_100 = iso226_compensation_db(100.0);
        let comp_1k = iso226_compensation_db(1000.0);
        assert!(
            comp_100 > comp_1k,
            "100 Hz should need more boost than 1 kHz"
        );
        assert!(
            (comp_100 - 16.4).abs() < 1e-9,
            "100 Hz compensation should be +16.4 dB, got {comp_100}"
        );
        assert!(comp_1k.abs() < 1e-9, "1 kHz should be 0 dB, got {comp_1k}");
    }

    #[test]
    fn iso226_compensation_attenuates_the_most_sensitive_band() {
        // 4 kHz sounds as loud as 1 kHz at 13 dB less.
        let comp_4k = iso226_compensation_db(4000.0);
        assert!(
            (comp_4k + 13.0).abs() < 1e-9,
            "4 kHz should be -13 dB, got {comp_4k}"
        );
    }

    #[test]
    fn relative_loudness_gains_never_exceed_unity() {
        let gains = relative_loudness_gains(&[100.0, 1000.0, 4000.0]);
        assert_eq!(
            gains[0], 1.0,
            "the carrier needing most boost keeps unity gain"
        );
        assert!(gains.iter().all(|&gain| gain > 0.0 && gain <= 1.0));
        assert!(gains[1] > gains[2], "4 kHz is attenuated more than 1 kHz");
        assert_eq!(relative_loudness_gains(&[250.0]), vec![1.0]);
        assert!(relative_loudness_gains(&[]).is_empty());
    }

    #[test]
    fn loudness_compensation_cannot_push_a_mix_past_its_uncompensated_peak() {
        let carriers = vec![
            CarrierConfig::binaural(200.0, 10.0, 0.8),
            CarrierConfig::binaural(4000.0, 10.0, 0.8),
        ];
        let compensated = MultiCarrierMixer::new(MixerConfig {
            carriers: carriers.clone(),
            ramp_seconds: 0.0,
            loudness_normalise: true,
            ..MixerConfig::default()
        });
        let plain = MultiCarrierMixer::new(MixerConfig {
            carriers,
            ramp_seconds: 0.0,
            loudness_normalise: false,
            ..MixerConfig::default()
        });
        let peak = |(l, r): (Vec<f32>, Vec<f32>)| {
            l.iter().chain(r.iter()).fold(0.0f32, |m, s| m.max(s.abs()))
        };
        assert!(peak(compensated.generate(44_100)) <= peak(plain.generate(44_100)) + 1e-3);
    }

    #[test]
    fn generate_multichannel_keys() {
        let mixer = MultiCarrierMixer::new(MixerConfig {
            carriers: vec![
                CarrierConfig::binaural(400.0, 10.0, 0.7),
                CarrierConfig::isochronic(200.0, 40.0, 0.5),
            ],
            ramp_seconds: 0.0,
            loudness_normalise: false,
            ..MixerConfig::default()
        });
        let channels = mixer.generate_multichannel(4410);
        assert!(
            channels.len() >= 3,
            "expected >=3 channels, got {}",
            channels.len()
        );
        for buf in channels.values() {
            assert_eq!(buf.len(), 4410);
        }
    }

    #[test]
    fn generate_block_remainder_consistency() {
        let mixer = MultiCarrierMixer::new(MixerConfig {
            carriers: vec![CarrierConfig::binaural(400.0, 10.0, 0.8)],
            ramp_seconds: 0.0,
            loudness_normalise: false,
            ..MixerConfig::default()
        });
        let (l, r) = mixer.generate(1003); // not divisible by 8
        assert_eq!(l.len(), 1003);
        assert_eq!(r.len(), 1003);
        assert!(l.iter().all(|s| s.is_finite()));
        assert!(r.iter().all(|s| s.is_finite()));
    }

    #[test]
    fn ranges_join_into_the_whole_mix() {
        let mut isochronic = CarrierConfig::isochronic(330.0, 11.0, 0.35);
        isochronic.edge_samples = 90;
        isochronic.duty_cycle = 0.4;
        let mixer = MultiCarrierMixer::new(MixerConfig {
            carriers: vec![CarrierConfig::binaural(210.0, 7.5, 0.45), isochronic],
            ramp_seconds: 0.2,
            ..MixerConfig::default()
        });
        let frames = 20_011;
        let (left, right) = mixer.generate(frames);
        let mut joined = (Vec::new(), Vec::new());
        for (start, stop) in [(0, 7), (7, 9_000), (9_000, frames)] {
            let (l, r) = mixer.generate_range(frames, start, stop - start);
            joined.0.extend(l);
            joined.1.extend(r);
        }
        assert_eq!(joined.0, left);
        assert_eq!(joined.1, right);
        assert!(mixer.generate_range(frames, frames, 0).0.is_empty());
    }

    #[test]
    #[should_panic(expected = "sample range must lie within frames")]
    fn range_beyond_the_mix_is_refused() {
        let mixer = MultiCarrierMixer::new(test_config());
        let _ = mixer.generate_range(100, 90, 11);
    }

    #[test]
    fn loudness_normalise_changes_output() {
        let carriers = vec![
            CarrierConfig::binaural(100.0, 10.0, 0.8),
            CarrierConfig::binaural(1000.0, 10.0, 0.8),
        ];
        let mixer_off = MultiCarrierMixer::new(MixerConfig {
            carriers: carriers.clone(),
            ramp_seconds: 0.0,
            loudness_normalise: false,
            ..MixerConfig::default()
        });
        let mixer_on = MultiCarrierMixer::new(MixerConfig {
            carriers,
            ramp_seconds: 0.0,
            loudness_normalise: true,
            ..MixerConfig::default()
        });
        let (l_off, _) = mixer_off.generate(4410);
        let (l_on, _) = mixer_on.generate(4410);
        let rms_off: f64 =
            l_off.iter().map(|&s| (s as f64).powi(2)).sum::<f64>() / l_off.len() as f64;
        let rms_on: f64 = l_on.iter().map(|&s| (s as f64).powi(2)).sum::<f64>() / l_on.len() as f64;
        // The 1 kHz carrier is balanced down against the 100 Hz carrier, which keeps unity.
        assert!(
            rms_on < rms_off,
            "loudness normalisation should lower the better-heard carrier"
        );
    }

    #[test]
    fn isochronic_edge_phase_scales_with_pulse_rate_and_clamps_short_pulses() {
        let mut iso = CarrierConfig::isochronic(1000.0, 40.0, 1.0);
        iso.duty_cycle = 0.5;
        iso.edge_samples = 220; // ~5 ms at 44.1 kHz
        let mixer = MultiCarrierMixer::new(MixerConfig {
            carriers: vec![iso],
            sample_rate: 44_100,
            master_amplitude: 1.0,
            ramp_seconds: 0.0,
            loudness_normalise: false,
            normalisation_mode: MixNormalisationMode::Rms,
        });
        let (left, _) = mixer.generate(2_000);
        // At sample 50 (~1.1 ms into a 5 ms raised-cosine rise), envelope must still be well below unity.
        let early_peak = left[20..70].iter().map(|s| s.abs()).fold(0.0f32, f32::max);
        let mid_peak = left[250..300]
            .iter()
            .map(|s| s.abs())
            .fold(0.0f32, f32::max);
        assert!(early_peak < 0.45, "early_peak={early_peak}");
        assert!(mid_peak > 0.95, "mid_peak={mid_peak}");

        // Overlapping edges (edge_samples exceeding half on-time) clamp cleanly without wrapping.
        let mut tiny = CarrierConfig::isochronic(1000.0, 40.0, 1.0);
        tiny.duty_cycle = 0.01;
        tiny.edge_samples = 500;
        let tiny_mixer = MultiCarrierMixer::new(MixerConfig {
            carriers: vec![tiny],
            sample_rate: 48_000,
            master_amplitude: 1.0,
            ramp_seconds: 0.0,
            loudness_normalise: false,
            normalisation_mode: MixNormalisationMode::Rms,
        });
        let (tiny_l, _) = tiny_mixer.generate(2_000);
        assert!(tiny_l.iter().all(|s| s.is_finite() && s.abs() <= 1.01));
    }

    #[test]
    fn peak_safe_mode_prevents_coherent_clipping_while_preserving_streaming_and_single_carrier() {
        // 16 detuned carriers come into constructive alignment over 1.0 s: legacy Rms (1/sqrt(16))
        // exceeds full scale (> 1.0), whereas PeakSafe bounds every sample <= master_amplitude.
        let carriers: Vec<CarrierConfig> = (0..16)
            .map(|i| CarrierConfig::binaural(200.0 + i as f64 * 3.0, 4.0, 1.0))
            .collect();
        let rms_mixer = MultiCarrierMixer::new(MixerConfig {
            carriers: carriers.clone(),
            sample_rate: 48_000,
            master_amplitude: 0.85,
            ramp_seconds: 0.0,
            loudness_normalise: false,
            normalisation_mode: MixNormalisationMode::Rms,
        });
        let peak_mixer = MultiCarrierMixer::new(MixerConfig {
            carriers,
            sample_rate: 48_000,
            master_amplitude: 0.85,
            ramp_seconds: 0.0,
            loudness_normalise: false,
            normalisation_mode: MixNormalisationMode::PeakSafe,
        });
        let (rms_l, rms_r) = rms_mixer.generate(48_000);
        let rms_peak = rms_l
            .iter()
            .chain(rms_r.iter())
            .map(|s| s.abs())
            .fold(0.0f32, f32::max);
        assert!(
            rms_peak > 1.2,
            "expected legacy 1/sqrt(16) coherent mix to exceed 1.0, got {rms_peak}"
        );

        let (safe_l, safe_r) = peak_mixer.generate(48_000);
        let safe_peak = safe_l
            .iter()
            .chain(safe_r.iter())
            .map(|s| s.abs())
            .fold(0.0f32, f32::max);
        assert!(
            safe_peak <= 0.85 + 1e-6,
            "PeakSafe mix must never exceed master_amplitude=0.85, got {safe_peak}"
        );
        assert!(safe_peak > 0.1, "PeakSafe mix must remain non-silent");

        // Block streaming invariance holds bit-identically under PeakSafe.
        let (mut chunk_l, mut chunk_r) = peak_mixer.generate_range(48_000, 0, 13_337);
        let (tail_l, tail_r) = peak_mixer.generate_range(48_000, 13_337, 48_000 - 13_337);
        chunk_l.extend(tail_l);
        chunk_r.extend(tail_r);
        assert_eq!(chunk_l, safe_l);
        assert_eq!(chunk_r, safe_r);

        // A single quiet carrier (amplitude 0.3 <= 1.0) matches Rms bit-identically under PeakSafe.
        let single = vec![CarrierConfig::binaural(220.0, 6.0, 0.3)];
        let single_rms = MultiCarrierMixer::new(MixerConfig {
            carriers: single.clone(),
            sample_rate: 48_000,
            master_amplitude: 0.85,
            ramp_seconds: 0.0,
            loudness_normalise: true,
            normalisation_mode: MixNormalisationMode::Rms,
        });
        let single_safe = MultiCarrierMixer::new(MixerConfig {
            carriers: single,
            sample_rate: 48_000,
            master_amplitude: 0.85,
            ramp_seconds: 0.0,
            loudness_normalise: true,
            normalisation_mode: MixNormalisationMode::PeakSafe,
        });
        assert_eq!(single_rms.generate(1024), single_safe.generate(1024));

        // CarrierConfig::with_edge_ms resolves rate-scaled sample counts cleanly.
        let c48 = CarrierConfig::isochronic(340.0, 10.0, 0.6)
            .with_edge_ms(48_000, 5.0)
            .expect("valid 5 ms at 48 kHz");
        let c192 = CarrierConfig::isochronic(340.0, 10.0, 0.6)
            .with_edge_ms(192_000, 5.0)
            .expect("valid 5 ms at 192 kHz");
        assert_eq!(c48.edge_samples, 240);
        assert_eq!(c192.edge_samples, 960);
    }
}
