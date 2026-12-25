// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Compiled Kuramoto simulation and delayed state

//! Compiled Kuramoto simulation and delayed state for WebAssembly hosts.

use fluctara_physics::{
    CompiledKuramotoV1, CompiledKuramotoV2, DelayRingKind, RuntimeSensorObservation,
};
use wasm_bindgen::prelude::*;

/// Browser-facing WebAssembly wrapper for [`CompiledKuramotoV1`].
///
/// Executes the identical pure-Rust `libm` + `Pcg64Mcg` conduction-delayed
/// Kuramoto-Sakaguchi-PRC kernel as native `fluctara-physics` and PyO3
/// `RustCompiledKuramoto`, preserving IEEE-754 phase bit equality across targets.
/// Simulation outputs are mathematical model readouts, not physiological measurements.
#[wasm_bindgen]
pub struct WasmCompiledKuramoto {
    inner: CompiledKuramotoV1,
}

#[wasm_bindgen]
impl WasmCompiledKuramoto {
    /// Validate and compile a `fluctara.compiled-kuramoto-program.v1` JSON string.
    #[wasm_bindgen(constructor)]
    pub fn new(program_json: &str) -> Result<WasmCompiledKuramoto, JsValue> {
        console_error_panic_hook::set_once();
        let inner = CompiledKuramotoV1::from_json(program_json).map_err(JsValue::from_str)?;
        Ok(Self { inner })
    }

    /// Advance the network by `n_steps` and return a serialised `CompiledKuramotoSnapshot` object.
    pub fn step(&mut self, n_steps: usize) -> Result<JsValue, JsValue> {
        let snap = self.inner.step(n_steps).map_err(JsValue::from_str)?;
        serde_wasm_bindgen::to_value(&snap)
            .map_err(|_| JsValue::from_str("snapshot serialisation failed"))
    }

    /// Return the current `CompiledKuramotoSnapshot` object without advancing time.
    pub fn snapshot(&self) -> Result<JsValue, JsValue> {
        let snap = self.inner.snapshot();
        serde_wasm_bindgen::to_value(&snap)
            .map_err(|_| JsValue::from_str("snapshot serialisation failed"))
    }

    /// Return a copy of the current oscillator phases in radians as a `Float64Array`.
    pub fn phases(&self) -> js_sys::Float64Array {
        js_sys::Float64Array::from(self.inner.phases())
    }

    /// Return raw IEEE-754 `u64` bit patterns of the oscillator phases as a `BigUint64Array`.
    pub fn phase_bits(&self) -> js_sys::BigUint64Array {
        let bits: Vec<u64> = self.inner.phases().iter().map(|v| v.to_bits()).collect();
        js_sys::BigUint64Array::from(bits.as_slice())
    }

    /// Replace all oscillator phases atomically and re-seed the conduction-delay history ring.
    pub fn set_phases(&mut self, phases: &[f64]) -> Result<(), JsValue> {
        self.inner.set_phases(phases).map_err(JsValue::from_str)
    }

    /// Update normalised actuation drive envelopes `u_m` in `[0, 1]`.
    pub fn set_stimulus_drives(&mut self, drives: &[f64]) -> Result<(), JsValue> {
        self.inner
            .set_stimulus_drives(drives)
            .map_err(JsValue::from_str)
    }

    /// Attach or update one hot-plugged runtime sensor observation channel.
    pub fn set_observation(
        &mut self,
        obs_idx: usize,
        phase_rad: f64,
        omega_rad_s: f64,
        quality: f64,
        latency_s: f64,
    ) -> Result<(), JsValue> {
        self.inner
            .set_observations(&[RuntimeSensorObservation {
                obs_idx,
                phase_rad,
                omega_rad_s,
                quality,
                latency_s,
            }])
            .map_err(JsValue::from_str)
    }

    /// Clear all runtime sensor observations (`quality = 0.0`).
    pub fn clear_observations(&mut self) {
        self.inner.clear_observations();
    }

    /// Reset solver state, delay history, metastability ring, and RNG to `t = 0`.
    pub fn reset(&mut self) {
        self.inner.reset();
    }
}

/// Browser-facing WebAssembly wrapper for [`CompiledKuramotoV2`].
///
/// Runs the identical pure-Rust `libm` + `Pcg64Mcg` complex Stuart-Landau
/// multi-organ oscillator integrator (with dual fast/slow delay rings, $n:m$
/// harmonic phase, RSA phase-to-frequency, and PAC phase-to-amplitude coupling)
/// as native `fluctara-physics` and PyO3 `RustCompiledKuramotoV2`, yielding
/// bit-identical IEEE-754 state trajectories across `x86_64` and `wasm32`.
///
/// Outputs are computational oscillator hypotheses, not biological or clinical
/// measurements.
#[wasm_bindgen]
pub struct WasmCompiledKuramotoV2 {
    inner: CompiledKuramotoV2,
}

#[wasm_bindgen]
impl WasmCompiledKuramotoV2 {
    /// Construct and validate a v2 Stuart-Landau solver from a JSON program string.
    #[wasm_bindgen(constructor)]
    pub fn new(program_json: &str) -> Result<Self, JsValue> {
        console_error_panic_hook::set_once();
        let inner =
            CompiledKuramotoV2::from_json(program_json).map_err(|e| JsValue::from_str(&e))?;
        Ok(Self { inner })
    }

    /// Advance the solver by `n_steps` and return a snapshot object.
    pub fn step(&mut self, n_steps: usize) -> Result<JsValue, JsValue> {
        let snap = self.inner.step_n(n_steps);
        serde_wasm_bindgen::to_value(&snap)
            .map_err(|_| JsValue::from_str("v2 snapshot serialisation failed"))
    }

    /// Return the current snapshot object without advancing simulation time.
    pub fn snapshot(&self) -> Result<JsValue, JsValue> {
        let snap = self.inner.snapshot();
        serde_wasm_bindgen::to_value(&snap)
            .map_err(|_| JsValue::from_str("v2 snapshot serialisation failed"))
    }

    /// Return current real coordinates $x_i$ as exact 16-digit lowercase IEEE-754 hex strings.
    pub fn re_hex(&self) -> Vec<String> {
        self.inner
            .snapshot()
            .re
            .iter()
            .map(|v| format!("{:016x}", v.to_bits()))
            .collect()
    }

    /// Return current imaginary coordinates $y_i$ as exact 16-digit lowercase IEEE-754 hex strings.
    pub fn im_hex(&self) -> Vec<String> {
        self.inner
            .snapshot()
            .im
            .iter()
            .map(|v| format!("{:016x}", v.to_bits()))
            .collect()
    }

    /// Query linearly interpolated delayed state `[re, im]` from `"fast"` or `"slow"` ring.
    pub fn delayed_state(
        &self,
        node: usize,
        delay_s: f64,
        ring: &str,
    ) -> Result<Vec<f64>, JsValue> {
        let kind = match ring {
            "fast" => DelayRingKind::Fast,
            "slow" => DelayRingKind::Slow,
            _ => return Err(JsValue::from_str("ring must be 'fast' or 'slow'")),
        };
        let (re, im) = self
            .inner
            .delayed_state(node, delay_s, kind)
            .map_err(|e| JsValue::from_str(&e))?;
        Ok(vec![re, im])
    }

    /// Return oscillator count $N$.
    pub fn node_count(&self) -> usize {
        self.inner.node_count()
    }

    /// Return fast delay ring sample capacity per node.
    pub fn fast_ring_capacity(&self) -> usize {
        self.inner.fast_ring_capacity()
    }

    /// Return slow decimated delay ring sample capacity per node.
    pub fn slow_ring_capacity(&self) -> usize {
        self.inner.slow_ring_capacity()
    }

    /// Reset solver state, dual delay rings, and PRNG to `step_index = 0`.
    pub fn reset(&mut self) {
        self.inner.reset();
    }
}

#[cfg(test)]
mod tests;
