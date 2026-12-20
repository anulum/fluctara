// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Real-Time no_std DSP Core

//! Allocation-free, `#![no_std]`, `#![forbid(unsafe_code)]` real-time DSP kernels.
//!
//! `fluctara-dsp-core` separates pure sample-processing arithmetic from file I/O,
//! codecs, and ONNX runtimes so the identical verified DSP kernels execute inside
//! DAW audio callbacks, WebAssembly `AudioWorklet`s, native mobile audio threads,
//! and embedded targets with zero heap allocations and zero locks on the audio thread.
//!
//! All transcendentals route through pure-Rust [`libm`] so floating-point output
//! remains reproducible across `x86_64`, `aarch64`, and `wasm32`. Frequencies are in
//! hertz ($\text{Hz}$), durations in seconds ($\text{s}$) or sample frames, phases in
//! radians ($\text{rad}$), and full-scale PCM samples conventionally lie in `[-1.0, 1.0]`.
//!
//! ### Scope Boundary
//!
//! These primitives implement deterministic digital signal processing and perceptual
//! weighting filters (ITU-R BS.1770-5, Kellet 3-tap $1/f$, Kasdin 1995 fractional
//! differencing, Välimäki et al. 2013 velvet noise). Running them does not establish
//! acoustic calibration, hearing safety, entrainment, or therapeutic efficacy.
//!
//! ### Example
//!
//! ```
//! use fluctara_dsp_core::{LinearParameterRamp, StereoBlockProcessor, StudioTonalConfig, StudioTonalCore};
//!
//! let cfg = StudioTonalConfig {
//!     sample_rate: 48_000,
//!     left_hz: 220.0,
//!     right_hz: 226.0,
//!     pulse_hz: 6.0,
//!     amplitude: 0.2,
//!     isochronic: false,
//!     duty_cycle: 0.5,
//!     edge_samples: 240,
//!     initial_phase: [0.0, 0.0, 0.0],
//! };
//! let mut core = StudioTonalCore::new(cfg).expect("valid tonal config");
//! let mut left = [0.0_f32; 128];
//! let mut right = [0.0_f32; 128];
//! core.process_block(&mut left, &mut right);
//! assert!(left.iter().all(|s| s.is_finite()));
//! let mut ramp = LinearParameterRamp::new(0.0);
//! ramp.set_target(1.0, 4);
//! assert!((ramp.next_sample() - 0.25).abs() < 1.0e-12);
//! ```

#![no_std]
#![forbid(unsafe_code)]
#![deny(missing_docs)]

#[cfg(feature = "alloc")]
extern crate alloc;

/// Second-order Direct Form II Transposed biquads and ITU-R BS.1770-5 K-weighting cascades.
pub mod biquad;
/// Deterministic precomputed radix-2 complex and packed real FFT kernels.
pub mod fft;
/// Deterministic coloured noise (Kellet 3-tap pink, brown, blue, violet) and Kasdin velvet-pink filters.
pub mod noise;
/// Allocation-free phase accumulators, binaural, isochronic, and Studio tonal block kernels.
pub mod oscillator;
/// Reproducible uniform and normal draws for oscillator and harmony engines.
pub mod pcg;
/// Real-time stereo block processing trait shared across DAW, WASM, and native audio callbacks.
pub mod processor;
/// Per-sample linear parameter smoothers and de-click gain slews.
pub mod ramp;

pub use biquad::{
    Biquad, KWeightingFilter, KWeightingStereo, MIN_K_WEIGHTING_SAMPLE_RATE_HZ, StereoBiquad,
    bandpass_biquad, k_weighting_biquads, k_weighting_coefficients, try_bandpass_biquad,
};
#[cfg(feature = "alloc")]
pub use fft::{Radix2FftPlan64, RealFftPlan64};
pub use fft::{
    fft_interleaved_f64_with_tables, fft_split_f64_with_tables, fill_bit_reversal,
    fill_radix2_twiddles_f64, radix2_twiddle_len,
};
pub use noise::{
    BROWN_HPF_CUTOFF_HZ, KASDIN_ORDER, KASDIN_POLE_RADIUS, Mulberry32, NoiseColor, NoiseCore,
    StudioNoiseCore, VelvetPinkCore, VelvetPinkCoreConfig, Xorshift64, brown_coefficients_for_rate,
    kasdin_ar_coeffs, kellet_coefficients_for_rate, kellet_coefficients_for_rate_f64,
};
pub use oscillator::{
    BinauralCore, IsochronicCore, MAX_STUDIO_BLOCK_FRAMES, PhaseAccumulator32, PhaseAccumulator64,
    StudioStreamError, StudioTonalConfig, StudioTonalCore,
};
pub use processor::StereoBlockProcessor;
pub use ramp::{
    DEFAULT_STUDIO_NOISE_RAMP_FRAMES, DeclickSlew, LinearParameterRamp,
    STUDIO_PARAMETER_RAMP_SECONDS, studio_parameter_ramp_frames,
};

/// Default audio sample clock in frames per second ($\text{Hz}$).
pub const DEFAULT_SAMPLE_RATE: u32 = 44_100;
