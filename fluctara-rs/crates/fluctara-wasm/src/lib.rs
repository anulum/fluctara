// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — WebAssembly Audio Synthesizer

//! Browser-facing WebAssembly bindings for deterministic audio generation.
//!
//! The crate builds `fluctara-audio` without its native ONNX/parallel feature.
//! [`WasmAudioSynthesizer::generate_binaural`] returns interleaved stereo
//! `Float32Array` data (`L, R, L, R, …`); isochronic generation returns mono
//! samples. Frequencies are hertz, amplitude is a floating-point sample scale,
//! and `num_samples` counts frames for binaural output.
//!
//! These calls allocate returned arrays and do not schedule Web Audio, calibrate
//! output level, negotiate a device, or prove that a browser delivered the
//! requested timing. The host must validate parameters, enforce exposure and
//! channel constraints, and handle browser permission/suspension behavior.

// This crate measures zero undocumented public items, so the ratchet becomes a
// denial here: a scope that reaches zero closes permanently rather than staying
// a figure someone has to re-check. Every item below is reached from JavaScript,
// where the compiler checks nothing about how it is called, so what the
// documentation says is the only contract a caller has.
#![deny(missing_docs)]

use fluctara_audio::{BinauralGenerator, IsochronicGenerator};
use wasm_bindgen::prelude::*;

/// Deterministic audio generators bound to one sample rate, exposed to JavaScript.
///
/// The instance owns a binaural and an isochronic generator built for the rate
/// given at construction, and nothing rebinds them afterwards. A host whose
/// audio context runs at another rate must construct a new synthesizer rather
/// than expect this one to follow.
#[wasm_bindgen]
pub struct WasmAudioSynthesizer {
    sample_rate: u32,
    binaural: BinauralGenerator,
    isochronic: IsochronicGenerator,
}

#[wasm_bindgen]
impl WasmAudioSynthesizer {
    /// Construct a synthesizer generating at `sample_rate` hertz.
    ///
    /// Installs the hook that forwards a Rust panic to the browser console;
    /// without it a panic in WebAssembly surfaces only as an `unreachable` trap
    /// with nothing naming its cause. Installing it more than once is harmless.
    ///
    /// The rate is taken as given. It is not checked against the rate the host's
    /// audio context actually runs at, so a mismatch is the host's to notice.
    #[wasm_bindgen(constructor)]
    pub fn new(sample_rate: u32) -> Self {
        console_error_panic_hook::set_once();
        Self {
            sample_rate,
            binaural: BinauralGenerator::new(sample_rate),
            isochronic: IsochronicGenerator::new(sample_rate),
        }
    }

    /// Return the sample rate this synthesizer generates for, in hertz.
    pub fn sample_rate(&self) -> u32 {
        self.sample_rate
    }

    /// Generate a block of binaural audio. Returns interleaved stereo Float32Array.
    pub fn generate_binaural(
        &self,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f32,
        num_samples: usize,
    ) -> js_sys::Float32Array {
        let (left, right) =
            self.binaural
                .generate(carrier_hz, beat_hz, amplitude, 0.0, num_samples);
        let mut interleaved = vec![0.0f32; num_samples * 2];
        for i in 0..num_samples {
            interleaved[i * 2] = left[i];
            interleaved[i * 2 + 1] = right[i];
        }
        js_sys::Float32Array::from(interleaved.as_slice())
    }

    /// Generate a block of isochronic audio. Returns mono Float32Array.
    pub fn generate_isochronic(
        &self,
        carrier_hz: f64,
        pulse_hz: f64,
        amplitude: f32,
        duty_cycle: f64,
        num_samples: usize,
    ) -> js_sys::Float32Array {
        let mono = self.isochronic.generate(
            carrier_hz,
            pulse_hz,
            amplitude,
            duty_cycle,
            220,
            num_samples,
        );
        js_sys::Float32Array::from(mono.as_slice())
    }
}
