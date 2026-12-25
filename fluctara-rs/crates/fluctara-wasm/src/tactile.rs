// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Tactile profiles and bone conduction routing

//! Tactile profiles and bone conduction routing for WebAssembly hosts.

use fluctara_audio::{
    BoneConductionRouteConfig, DEFAULT_UNCALIBRATED_PROXY_EAV_A8_FS,
    DEFAULT_UNCALIBRATED_PROXY_ELV_A8_FS, ShokzBoneConductionRouter, SomaticScreenConfirmation,
    TactileProfileShaper, TactileTransducerId, VibrationDoseConfig,
    all_tactile_transducer_profiles_json,
};
use wasm_bindgen::prelude::*;

/// Return the canonical JSON list of all primary-source tactile transducer calibration profiles.
#[wasm_bindgen]
pub fn wasm_tactile_profiles_json() -> Result<String, JsValue> {
    all_tactile_transducer_profiles_json().map_err(|e| JsValue::from_str(&e))
}

/// Browser-facing WebAssembly wrapper for [`TactileProfileShaper`].
///
/// Runs the identical pure-Rust `libm` `[25, 80] Hz` crossover, optional passive
/// in-band resonance damping notch, single physiological-safety scale point,
/// ISO 2631-1 / ISO 5349-1 vibration-dose tracker, and hard `-12 dBFS` ceiling
/// as native `fluctara-audio`, preserving bit-exact IEEE-754 parity across targets.
#[wasm_bindgen]
pub struct WasmTactileProfileShaper {
    inner: TactileProfileShaper,
}

#[wasm_bindgen]
impl WasmTactileProfileShaper {
    /// Construct a somatic-screen-gated tactile shaper for `profile_id` at `sample_rate_hz`.
    ///
    /// Fails closed if any of the four somatic screening checks is `false` or `profile_id`
    /// is unknown.
    #[wasm_bindgen(constructor)]
    pub fn new(
        profile_id: &str,
        sample_rate_hz: u32,
        no_pacemaker_or_implant: bool,
        no_acute_thrombosis: bool,
        not_pregnant: bool,
        intact_contact_skin: bool,
    ) -> Result<WasmTactileProfileShaper, JsValue> {
        console_error_panic_hook::set_once();
        let id = TactileTransducerId::parse(profile_id).map_err(|e| JsValue::from_str(&e))?;
        let screen = SomaticScreenConfirmation {
            no_pacemaker_or_implant,
            no_acute_thrombosis,
            not_pregnant,
            intact_contact_skin,
        };
        let inner = TactileProfileShaper::try_new(id, sample_rate_hz, screen, None)
            .map_err(|e| JsValue::from_str(&e))?;
        Ok(Self { inner })
    }

    /// Configure optional accelerometer sensitivity and uncalibrated digital proxy taper bounds.
    pub fn configure_dose(
        &mut self,
        calibration_m_s2_per_fs: Option<f64>,
        proxy_eav_a8_fs: Option<f64>,
        proxy_elv_a8_fs: Option<f64>,
    ) -> Result<(), JsValue> {
        let cfg = VibrationDoseConfig {
            weighting: self.inner.profile().default_weighting,
            calibration_m_s2_per_fs,
            proxy_eav_a8_fs: proxy_eav_a8_fs.unwrap_or(DEFAULT_UNCALIBRATED_PROXY_EAV_A8_FS),
            proxy_elv_a8_fs: proxy_elv_a8_fs.unwrap_or(DEFAULT_UNCALIBRATED_PROXY_ELV_A8_FS),
        };
        self.inner
            .set_dose_config(cfg)
            .map_err(|e| JsValue::from_str(&e))
    }

    /// Set the listener's relative tactile level in `[0.0, 1.0]`.
    pub fn set_user_level(&mut self, level: f64) {
        self.inner.set_user_level(level);
    }

    /// Set the single physiological-safety supervisor scale factor in `[0.0, 1.0]`.
    pub fn set_safety_scale(&mut self, scale: f64) {
        self.inner.set_safety_scale(scale);
    }

    /// Return the current effective pre-ceiling linear scale (`<= TACTILE_CEILING_GAIN`).
    pub fn effective_gain_linear(&self) -> f64 {
        self.inner.effective_gain_linear()
    }

    /// Process a mono input block and return the bounded tactile samples as a `Float32Array`.
    pub fn process_block(&mut self, input: &[f32]) -> js_sys::Float32Array {
        let out = self.inner.process_block(input);
        js_sys::Float32Array::from(out.as_slice())
    }

    /// Return the current cumulative ISO vibration-dose snapshot as a canonical JSON string.
    pub fn dose_snapshot_json(&self) -> Result<String, JsValue> {
        self.inner
            .dose_snapshot_json()
            .map_err(|e| JsValue::from_str(&e))
    }

    /// Reset crossover filters, resonance notch, and vibration-dose accumulators.
    pub fn reset(&mut self) {
        self.inner.reset();
    }
}

/// Browser-facing WebAssembly wrapper for [`ShokzBoneConductionRouter`].
#[wasm_bindgen]
pub struct WasmShokzBoneConductionRouter {
    inner: ShokzBoneConductionRouter,
}

#[wasm_bindgen]
impl WasmShokzBoneConductionRouter {
    /// Construct a validated air+bone phase router at `sample_rate_hz`.
    #[wasm_bindgen(constructor)]
    pub fn new(
        sample_rate_hz: u32,
        bone_delay_ms: f64,
        bone_trim_db: f64,
        invert_bone_polarity: bool,
    ) -> Result<WasmShokzBoneConductionRouter, JsValue> {
        console_error_panic_hook::set_once();
        let cfg = BoneConductionRouteConfig {
            bone_delay_ms,
            bone_trim_db,
            invert_bone_polarity,
        };
        let inner = ShokzBoneConductionRouter::try_new(sample_rate_hz, cfg)
            .map_err(|e| JsValue::from_str(&e))?;
        Ok(Self { inner })
    }

    /// Set the single physiological-safety scale factor in `[0.0, 1.0]` for the bone stem.
    pub fn set_safety_scale(&mut self, scale: f64) {
        self.inner.set_safety_scale(scale);
    }

    /// Route stereo air and stereo bone buffers into 4-channel interleaved `Float32Array` (`[aL, aR, bL, bR, ...]`).
    pub fn process_four_channel_interleaved(
        &mut self,
        air_l: &[f32],
        air_r: &[f32],
        bone_l: &[f32],
        bone_r: &[f32],
    ) -> Result<js_sys::Float32Array, JsValue> {
        let out = self
            .inner
            .process_four_channel(air_l, air_r, bone_l, bone_r)
            .map_err(|e| JsValue::from_str(&e))?;
        let n = out.air_left.len();
        let mut interleaved = Vec::with_capacity(n * 4);
        for i in 0..n {
            interleaved.push(out.air_left[i]);
            interleaved.push(out.air_right[i]);
            interleaved.push(out.bone_left[i]);
            interleaved.push(out.bone_right[i]);
        }
        Ok(js_sys::Float32Array::from(interleaved.as_slice()))
    }

    /// Reset fractional delay-line histories to zero.
    pub fn reset(&mut self) {
        self.inner.reset();
    }
}

#[cfg(test)]
mod tests;
