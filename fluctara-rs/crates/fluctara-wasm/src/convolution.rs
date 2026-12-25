// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Mono and stereo partitioned convolution

//! Mono and stereo partitioned convolution for WebAssembly hosts.

use fluctara_audio::{PartitionedConvolver, StereoPartitionedConvolver};
use wasm_bindgen::prelude::*;

/// Lean numeric-ABI WebAssembly binding for the `128`-frame non-uniform Gardner partitioned FFT convolver.
#[wasm_bindgen]
pub struct WasmPartitionedConvolver {
    inner: PartitionedConvolver,
}

#[wasm_bindgen]
impl WasmPartitionedConvolver {
    /// Construct a partitioned overlap-save convolver from `ir` at `sample_rate_hz`.
    #[wasm_bindgen(constructor)]
    pub fn new(ir: &[f32], sample_rate_hz: u32) -> Result<WasmPartitionedConvolver, JsValue> {
        console_error_panic_hook::set_once();
        let inner =
            PartitionedConvolver::new(ir, sample_rate_hz).map_err(|e| JsValue::from_str(&e))?;
        Ok(Self { inner })
    }

    /// Return the number of `128`-sample uniform-equivalent FFT partitions.
    pub fn num_partitions(&self) -> usize {
        self.inner.num_partitions()
    }

    /// Return the estimated heap memory footprint of this convolver in bytes.
    pub fn estimated_memory_bytes(&self) -> usize {
        self.inner.estimated_memory_bytes()
    }

    /// Reset input overlap memory and frequency-domain delay lines to zero.
    pub fn reset(&mut self) {
        self.inner.reset();
    }

    /// Convolve an input slice and return the linear convolution as a `Float32Array`.
    pub fn process(&mut self, input: &[f32]) -> js_sys::Float32Array {
        let out = self.inner.process_slice(input);
        js_sys::Float32Array::from(out.as_slice())
    }
}

/// Lean numeric-ABI WebAssembly binding for stereo loudness-normalised partitioned convolution.
#[wasm_bindgen]
pub struct WasmStereoPartitionedConvolver {
    inner: StereoPartitionedConvolver,
}

#[wasm_bindgen]
impl WasmStereoPartitionedConvolver {
    /// Construct a stereo partitioned convolver from `(ir_left, ir_right)` at `sample_rate_hz`.
    #[wasm_bindgen(constructor)]
    pub fn new(
        ir_left: &[f32],
        ir_right: &[f32],
        sample_rate_hz: u32,
        wet_mix: f64,
    ) -> Result<WasmStereoPartitionedConvolver, JsValue> {
        console_error_panic_hook::set_once();
        let inner = StereoPartitionedConvolver::new(ir_left, ir_right, sample_rate_hz, wet_mix)
            .map_err(|e| JsValue::from_str(&e))?;
        Ok(Self { inner })
    }

    /// Update wet mix in `[0.0, 1.0]`.
    pub fn set_wet_mix(&mut self, wet_mix: f64) -> Result<(), JsValue> {
        self.inner
            .set_wet_mix(wet_mix)
            .map_err(|e| JsValue::from_str(&e))
    }

    /// Return the estimated total heap memory footprint of this stereo convolver in bytes.
    pub fn estimated_memory_bytes(&self) -> usize {
        self.inner.estimated_memory_bytes()
    }

    /// Reset left and right convolver histories.
    pub fn reset(&mut self) {
        self.inner.reset();
    }

    /// Process one exact `128`-frame interleaved stereo block (`256` floats) and return output.
    pub fn process_interleaved_128(
        &mut self,
        interleaved: &[f32],
    ) -> Result<js_sys::Float32Array, JsValue> {
        if interleaved.len() != 256 {
            return Err(JsValue::from_str(
                "process_interleaved_128 requires exactly 256 stereo floats (128 frames)",
            ));
        }
        let mut left = [0.0_f32; 128];
        let mut right = [0.0_f32; 128];
        for (i, chunk) in interleaved.as_chunks::<2>().0.iter().enumerate() {
            left[i] = chunk[0];
            right[i] = chunk[1];
        }
        self.inner
            .process_stereo_block_128(&mut left, &mut right)
            .map_err(|e| JsValue::from_str(&e))?;
        let mut out = [0.0_f32; 256];
        for i in 0..128 {
            out[2 * i] = left[i];
            out[2 * i + 1] = right[i];
        }
        Ok(js_sys::Float32Array::from(out.as_slice()))
    }
}

#[cfg(test)]
mod tests;
