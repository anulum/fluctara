// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Air passthrough and delayed bone-conduction routing

//! Air passthrough and delayed bone-conduction routing.

use super::{
    MAX_BONE_CONDUCTION_DELAY_MS, MIN_BONE_CONDUCTION_TRIM_DB, apply_tactile_ceiling_f32,
    clamp_unit, validate_sample_rate,
};
use serde::{Deserialize, Serialize};

/// Configuration for [`ShokzBoneConductionRouter`] air+bone phase alignment.
///
/// Because Shokz does not publish an internal crossover or air-versus-bone group
/// delay for the OpenRun Pro 2, `bone_delay_ms` defaults to `0.0` (uncalibrated)
/// and must be set explicitly from local measurement if delay alignment is desired.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct BoneConductionRouteConfig {
    /// Explicit caller-supplied bone-stem delay compensation in `[0.0, 20.0] ms`.
    pub bone_delay_ms: f64,
    /// Passive bone-stem trim in `[-24.0, 0.0] dB` (strictly attenuating, never boosting).
    pub bone_trim_db: f64,
    /// Whether to invert polarity (`180°`) on the bone-conduction stem relative to air.
    pub invert_bone_polarity: bool,
}

impl Default for BoneConductionRouteConfig {
    fn default() -> Self {
        Self {
            bone_delay_ms: 0.0,
            bone_trim_db: 0.0,
            invert_bone_polarity: false,
        }
    }
}

impl BoneConductionRouteConfig {
    /// Validate delay and passive trim bounds fail-closed.
    pub fn validate(&self) -> Result<(), String> {
        if !self.bone_delay_ms.is_finite()
            || self.bone_delay_ms < 0.0
            || self.bone_delay_ms > MAX_BONE_CONDUCTION_DELAY_MS
        {
            return Err(format!(
                "bone_delay_ms must be finite in [0.0, {MAX_BONE_CONDUCTION_DELAY_MS}]"
            ));
        }
        if !self.bone_trim_db.is_finite()
            || self.bone_trim_db > 0.0
            || self.bone_trim_db < MIN_BONE_CONDUCTION_TRIM_DB
        {
            return Err(format!(
                "bone_trim_db must be finite in [{MIN_BONE_CONDUCTION_TRIM_DB}, 0.0]"
            ));
        }
        Ok(())
    }
}

/// Planar 4-channel air+bone output buffers produced by [`ShokzBoneConductionRouter`].
#[derive(Debug, Clone, PartialEq)]
pub struct FourChannelAirBoneOutput {
    /// Left air-conduction headphone channel (`Ch 1`, bit-exact passthrough, zero bone bleed).
    pub air_left: Vec<f32>,
    /// Right air-conduction headphone channel (`Ch 2`, bit-exact passthrough, zero bone bleed).
    pub air_right: Vec<f32>,
    /// Left bone-conduction channel (`Ch 3`, delayed, passively trimmed, safety-scaled, `<= -12 dBFS`).
    pub bone_left: Vec<f32>,
    /// Right bone-conduction channel (`Ch 4`, delayed, passively trimmed, safety-scaled, `<= -12 dBFS`).
    pub bone_right: Vec<f32>,
}

/// Deterministic air+bone phase-alignment router for hybrid bone-conduction headsets
/// (such as Shokz OpenRun Pro 2) over disjoint air (`Ch 1–2`) and bone (`Ch 3–4`) pairs.
///
/// Air channels pass through bit-for-bit unmodified (zero bleed from the bone stem).
/// The bone stem passes through an explicit fractional delay line, passive trim,
/// optional polarity inversion, the single physiological-safety scale point, and
/// the hard `-12 dBFS` tactile ceiling.
#[derive(Debug, Clone)]
pub struct ShokzBoneConductionRouter {
    sample_rate_hz: u32,
    config: BoneConductionRouteConfig,
    bone_trim_linear: f64,
    delay_samples: f64,
    safety_scale: f64,
    ring_l: Vec<f64>,
    ring_r: Vec<f64>,
    write_pos: usize,
}

impl ShokzBoneConductionRouter {
    /// Construct a validated air+bone phase router at `sample_rate_hz`.
    pub fn try_new(sample_rate_hz: u32, config: BoneConductionRouteConfig) -> Result<Self, String> {
        validate_sample_rate(sample_rate_hz)?;
        config.validate()?;
        let max_delay_samples =
            libm::ceil(MAX_BONE_CONDUCTION_DELAY_MS * 0.001 * f64::from(sample_rate_hz)) as usize
                + 4;
        let delay_samples = config.bone_delay_ms * 0.001 * f64::from(sample_rate_hz);
        let bone_trim_linear = libm::pow(10.0, config.bone_trim_db / 20.0);
        Ok(Self {
            sample_rate_hz,
            config,
            bone_trim_linear,
            delay_samples,
            safety_scale: 1.0,
            ring_l: vec![0.0; max_delay_samples],
            ring_r: vec![0.0; max_delay_samples],
            write_pos: 0,
        })
    }

    /// Return the configured sample rate in hertz.
    pub const fn sample_rate_hz(&self) -> u32 {
        self.sample_rate_hz
    }

    /// Return the active air+bone configuration.
    pub const fn config(&self) -> BoneConductionRouteConfig {
        self.config
    }

    /// Set the single physiological-safety scale factor in `[0.0, 1.0]` for the bone stem.
    pub fn set_safety_scale(&mut self, scale: f64) {
        self.safety_scale = clamp_unit(scale);
    }

    /// Return the active physiological-safety scale factor in `[0.0, 1.0]`.
    pub const fn safety_scale(&self) -> f64 {
        self.safety_scale
    }

    /// Reset delay-line histories to zero.
    pub fn reset(&mut self) {
        self.ring_l.fill(0.0);
        self.ring_r.fill(0.0);
        self.write_pos = 0;
    }

    /// Route stereo air (`air_l`, `air_r`) and stereo bone (`bone_l`, `bone_r`) inputs
    /// into disjoint 4-channel outputs `(out_air_l, out_air_r, out_bone_l, out_bone_r)`.
    ///
    /// Air channels are copied bit-for-bit without bleed from the bone stem.
    /// Bone channels are delayed, passively trimmed, optionally polarity-inverted,
    /// scaled by `safety_scale`, and bounded by the hard `-12 dBFS` ceiling.
    pub fn process_four_channel(
        &mut self,
        air_l: &[f32],
        air_r: &[f32],
        bone_l: &[f32],
        bone_r: &[f32],
    ) -> Result<FourChannelAirBoneOutput, String> {
        let n = air_l.len();
        if air_r.len() != n || bone_l.len() != n || bone_r.len() != n {
            return Err("all four air+bone channel buffers must have identical length".to_string());
        }
        let ring_len = self.ring_l.len();
        let delay_int = libm::floor(self.delay_samples) as usize;
        let frac = self.delay_samples - (delay_int as f64);
        let polarity = if self.config.invert_bone_polarity {
            -1.0
        } else {
            1.0
        };
        let gain = polarity * self.bone_trim_linear * self.safety_scale;

        let out_air_l = air_l.to_vec();
        let out_air_r = air_r.to_vec();
        let mut out_bone_l = Vec::with_capacity(n);
        let mut out_bone_r = Vec::with_capacity(n);

        for i in 0..n {
            let bl = if bone_l[i].is_finite() {
                f64::from(bone_l[i])
            } else {
                0.0
            };
            let br = if bone_r[i].is_finite() {
                f64::from(bone_r[i])
            } else {
                0.0
            };
            self.ring_l[self.write_pos] = bl;
            self.ring_r[self.write_pos] = br;

            let idx0 = (self.write_pos + ring_len - delay_int) % ring_len;
            let idx1 = (idx0 + ring_len - 1) % ring_len;
            let delayed_l = self.ring_l[idx0] * (1.0 - frac) + self.ring_l[idx1] * frac;
            let delayed_r = self.ring_r[idx0] * (1.0 - frac) + self.ring_r[idx1] * frac;

            out_bone_l.push(apply_tactile_ceiling_f32(delayed_l * gain));
            out_bone_r.push(apply_tactile_ceiling_f32(delayed_r * gain));

            self.write_pos = (self.write_pos + 1) % ring_len;
        }
        Ok(FourChannelAirBoneOutput {
            air_left: out_air_l,
            air_right: out_air_r,
            bone_left: out_bone_l,
            bone_right: out_bone_r,
        })
    }
}
