// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Stable Versioned C ABI Surface

//! Stable versioned `extern "C"` binary contract for native desktop and mobile hosts.
//!
//! Every exported function validates pointers and lengths before dereferencing, catches Rust
//! panics at the FFI boundary via [`std::panic::catch_unwind`], and returns deterministic
//! [`FluctaraHostStatus`] status codes without leaking internal error details.

use core::mem::{align_of, size_of};
use core::ptr;
use core::slice;
use std::panic::{AssertUnwindSafe, catch_unwind};

use fluctara_closedloop::CLOSEDLOOP_TELEMETRY_LEN;
use fluctara_signal::SspePhaseForecast;

use crate::engine::{
    CoreArtifactPipeline, CoreArtifactSummary, CoreAudioSynthesizer, CoreClosedLoopEngine,
    CoreDcBlocker, CoreSspeForecaster, CoreTruePeakLimiter, HOST_ABI_VERSION, HostCoreError,
};

/// Caller-safe status codes returned across the Fluctara C ABI boundary.
#[repr(C)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FluctaraHostStatus {
    /// Operation completed successfully.
    Ok = 0,
    /// A required pointer argument was null.
    NullPointer = 1,
    /// One or more scalar or length arguments failed validation.
    InvalidArg = 2,
    /// An underlying DSP, closed-loop, or signal engine refused the request.
    Engine = 3,
    /// An unexpected panic was trapped at the FFI boundary.
    Panic = 4,
}

impl From<HostCoreError> for FluctaraHostStatus {
    fn from(value: HostCoreError) -> Self {
        match value {
            HostCoreError::InvalidArgument(_) => Self::InvalidArg,
            HostCoreError::EngineRefusal(_) => Self::Engine,
        }
    }
}

/// Version and POD struct size descriptor checked by C, Swift, and Kotlin hosts at startup.
#[repr(C)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct FluctaraHostAbiInfo {
    /// Compiled ABI major version (`1`).
    pub abi_version: u32,
    /// `sizeof(FluctaraHostAbiInfo)` in bytes.
    pub abi_info_size: u32,
    /// `sizeof(FluctaraHostClosedLoopTelemetry)` in bytes.
    pub telemetry_size: u32,
    /// `sizeof(FluctaraHostSspeForecast)` in bytes.
    pub sspe_forecast_size: u32,
    /// `sizeof(FluctaraHostArtifactReport)` in bytes.
    pub artifact_report_size: u32,
    /// Number of double-precision elements in closed-loop telemetry (`16`).
    pub closedloop_telemetry_len: u32,
}

/// Fixed 16-element double-precision closed-loop telemetry payload.
#[repr(C)]
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct FluctaraHostClosedLoopTelemetry {
    /// Telemetry vector matching `fluctara-wasm` slot layout verbatim.
    pub values: [f64; CLOSEDLOOP_TELEMETRY_LEN],
}

/// Causal State-Space Phase Estimator (SSPE) Kalman forecast snapshot across the C ABI.
#[repr(C)]
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct FluctaraHostSspeForecast {
    /// Forecast lookahead horizon in seconds.
    pub horizon_s: f64,
    /// Predicted analytic phase in radians.
    pub predicted_phase_rad: f64,
    /// Predicted envelope amplitude.
    pub predicted_amplitude: f64,
    /// Posterior circular resultant length in `[0, 1]`.
    pub resultant_length: f64,
    /// Posterior circular variance (`1 - R`).
    pub circular_variance: f64,
    /// Posterior circular phase standard deviation in radians.
    pub phase_std_rad: f64,
    /// Posterior circular phase variance in square radians.
    pub phase_variance_rad2: f64,
    /// Linearised tangential phase variance.
    pub tangential_variance: f64,
    /// Real component of oscillator state mean.
    pub state_mean_0: f64,
    /// Imaginary component of oscillator state mean.
    pub state_mean_1: f64,
    /// State covariance entry `(0, 0)`.
    pub state_cov_00: f64,
    /// State covariance entry `(0, 1)`.
    pub state_cov_01: f64,
    /// State covariance entry `(1, 1)`.
    pub state_cov_11: f64,
}

impl From<SspePhaseForecast> for FluctaraHostSspeForecast {
    fn from(f: SspePhaseForecast) -> Self {
        Self {
            horizon_s: f.horizon_s,
            predicted_phase_rad: f.predicted_phase_rad,
            predicted_amplitude: f.predicted_amplitude,
            resultant_length: f.resultant_length,
            circular_variance: f.circular_variance,
            phase_std_rad: f.phase_std_rad,
            phase_variance_rad2: f.phase_variance_rad2,
            tangential_variance: f.tangential_variance,
            state_mean_0: f.state_mean[0],
            state_mean_1: f.state_mean[1],
            state_cov_00: f.state_cov[0][0],
            state_cov_01: f.state_cov[0][1],
            state_cov_11: f.state_cov[1][1],
        }
    }
}

/// Artifact cleaning block summary returned across the C ABI.
#[repr(C)]
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct FluctaraHostArtifactReport {
    /// Cleaning mode (`0 = online_asr`, `1 = channel_micro_veto_fallback`).
    pub mode_code: u32,
    /// Number of ASR spatial components reconstructed.
    pub asr_rejected_components: u32,
    /// Locked mains frequency (`50.0`, `60.0`, or `NaN` when unlocked/off).
    pub active_mains_hz: f64,
    /// Mean IMU-cancelled RMS across channels.
    pub imu_cancelled_rms: f64,
    /// `1` if the block was vetoed, `0` otherwise.
    pub block_vetoed: u32,
    /// Per-channel micro-veto bitmask (up to 32 channels).
    pub micro_veto_mask: u32,
}

impl From<CoreArtifactSummary> for FluctaraHostArtifactReport {
    fn from(s: CoreArtifactSummary) -> Self {
        Self {
            mode_code: s.mode_code,
            asr_rejected_components: s.asr_rejected_components,
            active_mains_hz: s.active_mains_hz,
            imu_cancelled_rms: s.imu_cancelled_rms,
            block_vetoed: u32::from(s.block_vetoed),
            micro_veto_mask: s.micro_veto_mask,
        }
    }
}

/// Opaque C handle owning a [`CoreAudioSynthesizer`].
pub struct FluctaraHostSynthesizer(CoreAudioSynthesizer);
/// Opaque C handle owning a [`CoreTruePeakLimiter`].
pub struct FluctaraHostLimiter(CoreTruePeakLimiter);
/// Opaque C handle owning a [`CoreDcBlocker`].
pub struct FluctaraHostDcBlocker(CoreDcBlocker);
/// Opaque C handle owning a [`CoreClosedLoopEngine`].
pub struct FluctaraHostClosedLoop(CoreClosedLoopEngine);
/// Opaque C handle owning a [`CoreSspeForecaster`].
pub struct FluctaraHostSspe(CoreSspeForecaster);
/// Opaque C handle owning a [`CoreArtifactPipeline`].
pub struct FluctaraHostArtifactPipeline(CoreArtifactPipeline);

fn guard_status(f: impl FnOnce() -> FluctaraHostStatus) -> FluctaraHostStatus {
    catch_unwind(AssertUnwindSafe(f)).unwrap_or(FluctaraHostStatus::Panic)
}

fn guard_ptr<T>(f: impl FnOnce() -> Option<Box<T>>) -> *mut T {
    match catch_unwind(AssertUnwindSafe(f)) {
        Ok(Some(boxed)) => Box::into_raw(boxed),
        _ => ptr::null_mut(),
    }
}

#[inline]
fn is_aligned<T>(p: *const T) -> bool {
    (p as usize).is_multiple_of(align_of::<T>())
}

/// Move `value` into caller storage without reading what was there.
///
/// Null and misaligned pointers are refused with a status; they are no breach of the contract.
///
/// # Safety
/// A non-null, aligned `dst` must point to storage for one `T` that is valid for writes and that
/// no other thread reads or writes during the call. The storage may be uninitialised.
#[inline]
unsafe fn write_out_pod<T>(dst: *mut T, value: T) -> FluctaraHostStatus {
    if dst.is_null() {
        return FluctaraHostStatus::NullPointer;
    }
    if !is_aligned(dst) {
        return FluctaraHostStatus::InvalidArg;
    }
    // SAFETY: `dst` is checked non-null and aligned for `T`; `ptr::write` initializes uninitialized
    // storage directly without reading or dropping any prior bytes.
    unsafe { ptr::write(dst, value) };
    FluctaraHostStatus::Ok
}

/// Copy `src` into caller storage without reading what was there.
///
/// An empty `src` writes nothing and accepts any `dst`. Null and misaligned pointers are refused
/// with a status; they are no breach of the contract.
///
/// # Safety
/// For a non-empty `src`, a non-null, aligned `dst` must point to storage for `src.len()` values
/// of `T` that is valid for writes, does not overlap `src`, and that no other thread reads or
/// writes during the call. The storage may be uninitialised.
#[inline]
unsafe fn write_out_slice<T: Copy>(dst: *mut T, src: &[T]) -> FluctaraHostStatus {
    if src.is_empty() {
        return FluctaraHostStatus::Ok;
    }
    if dst.is_null() {
        return FluctaraHostStatus::NullPointer;
    }
    if !is_aligned(dst) {
        return FluctaraHostStatus::InvalidArg;
    }
    // SAFETY: `dst` is non-null and properly aligned for `T`; `src` is an internal initialized
    // buffer
    // that cannot overlap caller storage; `copy_nonoverlapping` never forms `&mut [T]` over
    // uninitialized caller memory.
    unsafe { ptr::copy_nonoverlapping(src.as_ptr(), dst, src.len()) };
    FluctaraHostStatus::Ok
}

/// Return the compiled C ABI major version (`1`).
#[unsafe(no_mangle)]
pub extern "C" fn fluctara_host_abi_version() -> u32 {
    HOST_ABI_VERSION
}

/// Populate `out_info` with the ABI version and exact `sizeof(...)` layout metrics.
///
/// # Safety
/// `out_info` must be null or point to writable memory aligned for [`FluctaraHostAbiInfo`].
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_abi_info(
    out_info: *mut FluctaraHostAbiInfo,
) -> FluctaraHostStatus {
    guard_status(|| {
        let info = FluctaraHostAbiInfo {
            abi_version: HOST_ABI_VERSION,
            abi_info_size: size_of::<FluctaraHostAbiInfo>() as u32,
            telemetry_size: size_of::<FluctaraHostClosedLoopTelemetry>() as u32,
            sspe_forecast_size: size_of::<FluctaraHostSspeForecast>() as u32,
            artifact_report_size: size_of::<FluctaraHostArtifactReport>() as u32,
            closedloop_telemetry_len: CLOSEDLOOP_TELEMETRY_LEN as u32,
        };
        // SAFETY: `write_out_pod` checks non-null & alignment and supports uninitialized storage.
        unsafe { write_out_pod(out_info, info) }
    })
}

/// Allocate a phase-continuous DSP synthesizer bound to `sample_rate_hz`, or null on invalid rate.
#[unsafe(no_mangle)]
pub extern "C" fn fluctara_host_synth_create(sample_rate_hz: u32) -> *mut FluctaraHostSynthesizer {
    guard_ptr(|| {
        CoreAudioSynthesizer::new(sample_rate_hz)
            .ok()
            .map(|inner| Box::new(FluctaraHostSynthesizer(inner)))
    })
}

/// Release a handle returned by [`fluctara_host_synth_create`]. Passing null is a safe no-op.
///
/// # Safety
/// `handle` must be null or a unique pointer previously returned by [`fluctara_host_synth_create`].
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_synth_destroy(handle: *mut FluctaraHostSynthesizer) {
    let _ = catch_unwind(AssertUnwindSafe(|| {
        if !handle.is_null() {
            // SAFETY: caller transfers unique ownership of a handle allocated via Box::into_raw.
            drop(unsafe { Box::from_raw(handle) });
        }
    }));
}

/// Reset synthesizer oscillator phases and parameter smoothers to time zero.
///
/// # Safety
/// `handle` must be null or a valid live pointer from [`fluctara_host_synth_create`].
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_synth_reset(
    handle: *mut FluctaraHostSynthesizer,
) -> FluctaraHostStatus {
    guard_status(|| {
        // SAFETY: non-null check precedes unique mutable reference conversion.
        let Some(synth) = (unsafe { handle.as_mut() }) else {
            return FluctaraHostStatus::NullPointer;
        };
        synth.0.reset();
        FluctaraHostStatus::Ok
    })
}

/// Generate `num_frames` of phase-continuous interleaved stereo binaural PCM (`2 * num_frames` floats).
///
/// # Safety
/// `handle` must be valid and `out_interleaved_stereo` must reference at least `2 * num_frames` writable `f32` elements.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_synth_generate_binaural(
    handle: *mut FluctaraHostSynthesizer,
    carrier_hz: f64,
    beat_hz: f64,
    amplitude: f32,
    num_frames: usize,
    out_interleaved_stereo: *mut f32,
) -> FluctaraHostStatus {
    guard_status(|| {
        // SAFETY: checked non-null before mutable dereference.
        let Some(synth) = (unsafe { handle.as_mut() }) else {
            return FluctaraHostStatus::NullPointer;
        };
        if num_frames == 0 {
            return FluctaraHostStatus::Ok;
        }
        if out_interleaved_stereo.is_null() {
            return FluctaraHostStatus::NullPointer;
        }
        if !is_aligned(out_interleaved_stereo) {
            return FluctaraHostStatus::InvalidArg;
        }
        let Some(total) = num_frames.checked_mul(2) else {
            return FluctaraHostStatus::InvalidArg;
        };
        let mut scratch = vec![0.0_f32; total];
        match synth
            .0
            .generate_binaural_into(carrier_hz, beat_hz, amplitude, &mut scratch)
        {
            // SAFETY: caller guarantees `out_interleaved_stereo` holds `2 * num_frames` writable
            // floats.
            Ok(()) => unsafe { write_out_slice(out_interleaved_stereo, &scratch) },
            Err(e) => e.into(),
        }
    })
}

/// Generate `num_frames` of phase-continuous mono isochronic PCM.
///
/// # Safety
/// `handle` must be valid and `out_mono` must reference at least `num_frames` writable `f32` elements.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_synth_generate_isochronic(
    handle: *mut FluctaraHostSynthesizer,
    carrier_hz: f64,
    pulse_hz: f64,
    amplitude: f32,
    duty_cycle: f64,
    num_frames: usize,
    out_mono: *mut f32,
) -> FluctaraHostStatus {
    guard_status(|| {
        // SAFETY: checked non-null before mutable dereference.
        let Some(synth) = (unsafe { handle.as_mut() }) else {
            return FluctaraHostStatus::NullPointer;
        };
        if num_frames == 0 {
            return FluctaraHostStatus::Ok;
        }
        if out_mono.is_null() {
            return FluctaraHostStatus::NullPointer;
        }
        if !is_aligned(out_mono) {
            return FluctaraHostStatus::InvalidArg;
        }
        let mut scratch = vec![0.0_f32; num_frames];
        synth
            .0
            .generate_isochronic_into(carrier_hz, pulse_hz, amplitude, duty_cycle, &mut scratch);
        // SAFETY: caller guarantees `out_mono` holds `num_frames` writable floats.
        unsafe { write_out_slice(out_mono, &scratch) }
    })
}

/// Allocate a lookahead true-peak stereo limiter, or null if parameters are invalid.
#[unsafe(no_mangle)]
pub extern "C" fn fluctara_host_limiter_create(
    sample_rate_hz: u32,
    ceiling_dbtp: f64,
    lookahead_ms: f64,
    release_ms: f64,
) -> *mut FluctaraHostLimiter {
    guard_ptr(|| {
        CoreTruePeakLimiter::new(sample_rate_hz, ceiling_dbtp, lookahead_ms, release_ms)
            .ok()
            .map(|inner| Box::new(FluctaraHostLimiter(inner)))
    })
}

/// Destroy a handle returned by [`fluctara_host_limiter_create`]. Null is a safe no-op.
///
/// # Safety
/// `handle` must be null or a unique pointer previously returned by [`fluctara_host_limiter_create`].
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_limiter_destroy(handle: *mut FluctaraHostLimiter) {
    let _ = catch_unwind(AssertUnwindSafe(|| {
        if !handle.is_null() {
            // SAFETY: caller transfers unique ownership of a handle allocated via Box::into_raw.
            drop(unsafe { Box::from_raw(handle) });
        }
    }));
}

/// Write the limiter's exact causal lookahead latency in frames to `out_frames`.
///
/// # Safety
/// `handle` and `out_frames` must be null or valid pointers.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_limiter_latency_frames(
    handle: *const FluctaraHostLimiter,
    out_frames: *mut usize,
) -> FluctaraHostStatus {
    guard_status(|| {
        // SAFETY: non-null check precedes shared reference conversion.
        let Some(lim) = (unsafe { handle.as_ref() }) else {
            return FluctaraHostStatus::NullPointer;
        };
        // SAFETY: `write_out_pod` checks non-null & alignment and supports uninitialized storage.
        unsafe { write_out_pod(out_frames, lim.0.latency_frames()) }
    })
}

/// Reset limiter delay lines and gain history to unity.
///
/// # Safety
/// `handle` must be null or a valid live limiter pointer.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_limiter_reset(
    handle: *mut FluctaraHostLimiter,
) -> FluctaraHostStatus {
    guard_status(|| {
        // SAFETY: non-null check precedes unique mutable reference conversion.
        let Some(lim) = (unsafe { handle.as_mut() }) else {
            return FluctaraHostStatus::NullPointer;
        };
        lim.0.reset();
        FluctaraHostStatus::Ok
    })
}

/// Process `num_frames` of interleaved stereo PCM in place through the true-peak limiter.
///
/// # Safety
/// `interleaved_stereo` must point to at least `2 * num_frames` writable `f32` elements.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_limiter_process_interleaved(
    handle: *mut FluctaraHostLimiter,
    interleaved_stereo: *mut f32,
    num_frames: usize,
) -> FluctaraHostStatus {
    guard_status(|| {
        // SAFETY: non-null check precedes unique mutable reference conversion.
        let Some(lim) = (unsafe { handle.as_mut() }) else {
            return FluctaraHostStatus::NullPointer;
        };
        if num_frames == 0 {
            return FluctaraHostStatus::Ok;
        }
        if interleaved_stereo.is_null() {
            return FluctaraHostStatus::NullPointer;
        }
        if !is_aligned(interleaved_stereo) {
            return FluctaraHostStatus::InvalidArg;
        }
        let Some(total) = num_frames.checked_mul(2) else {
            return FluctaraHostStatus::InvalidArg;
        };
        // SAFETY: caller guarantees `2 * num_frames` initialized, aligned in-place floats.
        let buf = unsafe { slice::from_raw_parts_mut(interleaved_stereo, total) };
        match lim.0.process_interleaved_in_place(buf) {
            Ok(()) => FluctaraHostStatus::Ok,
            Err(e) => e.into(),
        }
    })
}

/// Allocate a symmetric stereo 2nd-order DC blocker, or null if parameters are invalid.
#[unsafe(no_mangle)]
pub extern "C" fn fluctara_host_dc_blocker_create(
    sample_rate_hz: u32,
    cutoff_hz: f64,
) -> *mut FluctaraHostDcBlocker {
    guard_ptr(|| {
        CoreDcBlocker::new(sample_rate_hz, cutoff_hz)
            .ok()
            .map(|inner| Box::new(FluctaraHostDcBlocker(inner)))
    })
}

/// Destroy a handle returned by [`fluctara_host_dc_blocker_create`]. Null is a safe no-op.
///
/// # Safety
/// `handle` must be null or a unique pointer previously returned by [`fluctara_host_dc_blocker_create`].
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_dc_blocker_destroy(handle: *mut FluctaraHostDcBlocker) {
    let _ = catch_unwind(AssertUnwindSafe(|| {
        if !handle.is_null() {
            // SAFETY: caller transfers unique ownership of a handle allocated via Box::into_raw.
            drop(unsafe { Box::from_raw(handle) });
        }
    }));
}

/// Reset left and right DC blocker memory to zero.
///
/// # Safety
/// `handle` must be null or a valid live DC blocker pointer.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_dc_blocker_reset(
    handle: *mut FluctaraHostDcBlocker,
) -> FluctaraHostStatus {
    guard_status(|| {
        // SAFETY: non-null check precedes unique mutable reference conversion.
        let Some(dc) = (unsafe { handle.as_mut() }) else {
            return FluctaraHostStatus::NullPointer;
        };
        dc.0.reset();
        FluctaraHostStatus::Ok
    })
}

/// Process `num_frames` of interleaved stereo PCM in place through the symmetric DC blocker.
///
/// # Safety
/// `interleaved_stereo` must point to at least `2 * num_frames` writable `f32` elements.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_dc_blocker_process_interleaved(
    handle: *mut FluctaraHostDcBlocker,
    interleaved_stereo: *mut f32,
    num_frames: usize,
) -> FluctaraHostStatus {
    guard_status(|| {
        // SAFETY: non-null check precedes unique mutable reference conversion.
        let Some(dc) = (unsafe { handle.as_mut() }) else {
            return FluctaraHostStatus::NullPointer;
        };
        if num_frames == 0 {
            return FluctaraHostStatus::Ok;
        }
        if interleaved_stereo.is_null() {
            return FluctaraHostStatus::NullPointer;
        }
        if !is_aligned(interleaved_stereo) {
            return FluctaraHostStatus::InvalidArg;
        }
        let Some(total) = num_frames.checked_mul(2) else {
            return FluctaraHostStatus::InvalidArg;
        };
        // SAFETY: caller guarantees `2 * num_frames` initialized, aligned in-place floats.
        let buf = unsafe { slice::from_raw_parts_mut(interleaved_stereo, total) };
        match dc.0.process_interleaved_in_place(buf) {
            Ok(()) => FluctaraHostStatus::Ok,
            Err(e) => e.into(),
        }
    })
}

/// Allocate a real-time closed-loop engine (`mode_code`: `0=SwsPlas`, `1=ThetaGammaPac`, `2=RsaBaroreflex`).
///
/// `SwsPlas` stays silent until the engine's default sleep gate opens: 60 s of sustained N2/N3
/// activity in the slot `0` EEG.
#[unsafe(no_mangle)]
pub extern "C" fn fluctara_host_closedloop_create(
    sample_rate_hz: u32,
    mode_code: u32,
) -> *mut FluctaraHostClosedLoop {
    guard_ptr(|| {
        CoreClosedLoopEngine::new(sample_rate_hz, mode_code)
            .ok()
            .map(|inner| Box::new(FluctaraHostClosedLoop(inner)))
    })
}

/// Destroy a handle returned by [`fluctara_host_closedloop_create`]. Null is a safe no-op.
///
/// # Safety
/// `handle` must be null or a unique pointer previously returned by [`fluctara_host_closedloop_create`].
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_closedloop_destroy(handle: *mut FluctaraHostClosedLoop) {
    let _ = catch_unwind(AssertUnwindSafe(|| {
        if !handle.is_null() {
            // SAFETY: caller transfers unique ownership of a handle allocated via Box::into_raw.
            drop(unsafe { Box::from_raw(handle) });
        }
    }));
}

/// Reset closed-loop oscillator, filter, trust, and telemetry state to time zero.
///
/// # Safety
/// `handle` must be null or a valid live closed-loop pointer.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_closedloop_reset(
    handle: *mut FluctaraHostClosedLoop,
) -> FluctaraHostStatus {
    guard_status(|| {
        // SAFETY: non-null check precedes unique mutable reference conversion.
        let Some(cl) = (unsafe { handle.as_mut() }) else {
            return FluctaraHostStatus::NullPointer;
        };
        cl.0.reset();
        FluctaraHostStatus::Ok
    })
}

/// Update observed route latency, Bluetooth A2DP flag, and empirical latency-measured flag.
///
/// # Safety
/// `handle` must be null or a valid live closed-loop pointer.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_closedloop_set_route_profile(
    handle: *mut FluctaraHostClosedLoop,
    output_latency_ms: f64,
    is_bluetooth_a2dp: bool,
    latency_measured: bool,
) -> FluctaraHostStatus {
    guard_status(|| {
        // SAFETY: non-null check precedes unique mutable reference conversion.
        let Some(cl) = (unsafe { handle.as_mut() }) else {
            return FluctaraHostStatus::NullPointer;
        };
        match cl
            .0
            .set_route_profile(output_latency_ms, is_bluetooth_a2dp, latency_measured)
        {
            Ok(()) => FluctaraHostStatus::Ok,
            Err(e) => e.into(),
        }
    })
}

/// Report sensor ring overflow slots and optionally write the resulting trust code (`0..=2`).
///
/// # Safety
/// `handle` must be valid; `out_trust_code` may be null or point to writable `u32`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_closedloop_report_ring_overflow(
    handle: *mut FluctaraHostClosedLoop,
    dropped_slots: u32,
    host_now_ms: f64,
    out_trust_code: *mut u32,
) -> FluctaraHostStatus {
    guard_status(|| {
        // SAFETY: non-null check precedes unique mutable reference conversion.
        let Some(cl) = (unsafe { handle.as_mut() }) else {
            return FluctaraHostStatus::NullPointer;
        };
        let code = cl.0.report_ring_overflow(dropped_slots, host_now_ms);
        if !out_trust_code.is_null() {
            // SAFETY: checked non-null and writable.
            unsafe { *out_trust_code = code };
        }
        FluctaraHostStatus::Ok
    })
}

/// Ingest `sample_count` contiguous `f64` sensor samples into closed-loop slot `slot_idx`.
///
/// # Safety
/// `samples` must point to at least `sample_count` readable `f64` values when `sample_count > 0`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_closedloop_ingest_samples(
    handle: *mut FluctaraHostClosedLoop,
    slot_idx: usize,
    samples: *const f64,
    sample_count: usize,
    sample_rate_hz: f64,
    clock_uncertainty_ns: u64,
    quality_flag_code: u32,
    host_enqueue_ms: f64,
) -> FluctaraHostStatus {
    guard_status(|| {
        // SAFETY: non-null check precedes unique mutable reference conversion.
        let Some(cl) = (unsafe { handle.as_mut() }) else {
            return FluctaraHostStatus::NullPointer;
        };
        if sample_count == 0 || samples.is_null() {
            return if samples.is_null() {
                FluctaraHostStatus::NullPointer
            } else {
                FluctaraHostStatus::InvalidArg
            };
        }
        if !is_aligned(samples) {
            return FluctaraHostStatus::InvalidArg;
        }
        // SAFETY: caller guarantees `sample_count` readable, aligned `f64` values at `samples`.
        let slice = unsafe { slice::from_raw_parts(samples, sample_count) };
        match cl.0.ingest_samples(
            slot_idx,
            slice,
            sample_rate_hz,
            clock_uncertainty_ns,
            quality_flag_code,
            host_enqueue_ms,
        ) {
            Ok(()) => FluctaraHostStatus::Ok,
            Err(e) => e.into(),
        }
    })
}

/// Render `num_frames` interleaved stereo PCM samples (`2 * num_frames` floats) at `host_now_ms`.
///
/// # Safety
/// `out_interleaved_stereo` must point to at least `2 * num_frames` writable `f32` values.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_closedloop_render_interleaved(
    handle: *mut FluctaraHostClosedLoop,
    num_frames: usize,
    host_now_ms: f64,
    out_interleaved_stereo: *mut f32,
) -> FluctaraHostStatus {
    guard_status(|| {
        // SAFETY: non-null check precedes unique mutable reference conversion.
        let Some(cl) = (unsafe { handle.as_mut() }) else {
            return FluctaraHostStatus::NullPointer;
        };
        if num_frames == 0 {
            return FluctaraHostStatus::Ok;
        }
        if out_interleaved_stereo.is_null() {
            return FluctaraHostStatus::NullPointer;
        }
        if !is_aligned(out_interleaved_stereo) {
            return FluctaraHostStatus::InvalidArg;
        }
        let Some(total) = num_frames.checked_mul(2) else {
            return FluctaraHostStatus::InvalidArg;
        };
        let mut scratch = vec![0.0_f32; total];
        match cl.0.render_interleaved_into(host_now_ms, &mut scratch) {
            // SAFETY: caller guarantees `2 * num_frames` writable floats.
            Ok(()) => unsafe { write_out_slice(out_interleaved_stereo, &scratch) },
            Err(e) => e.into(),
        }
    })
}

/// Copy the latest 16-element double-precision closed-loop telemetry snapshot into `out_telemetry`.
///
/// # Safety
/// `handle` and `out_telemetry` must be null or valid pointers.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_closedloop_telemetry(
    handle: *const FluctaraHostClosedLoop,
    out_telemetry: *mut FluctaraHostClosedLoopTelemetry,
) -> FluctaraHostStatus {
    guard_status(|| {
        // SAFETY: non-null check precedes shared reference conversion.
        let Some(cl) = (unsafe { handle.as_ref() }) else {
            return FluctaraHostStatus::NullPointer;
        };
        let snapshot = FluctaraHostClosedLoopTelemetry {
            values: cl.0.telemetry(),
        };
        // SAFETY: `write_out_pod` checks non-null & alignment and supports uninitialized storage.
        unsafe { write_out_pod(out_telemetry, snapshot) }
    })
}

/// Allocate a causal State-Space Phase Estimator (SSPE) Kalman forecaster, or null on invalid config.
#[unsafe(no_mangle)]
pub extern "C" fn fluctara_host_sspe_create(
    sample_rate_hz: f64,
    center_hz: f64,
    damping_a: f64,
    process_noise_var: f64,
    observation_noise_var: f64,
    initial_cov: f64,
    adaptive_rms: bool,
) -> *mut FluctaraHostSspe {
    guard_ptr(|| {
        CoreSspeForecaster::new(
            sample_rate_hz,
            center_hz,
            damping_a,
            process_noise_var,
            observation_noise_var,
            initial_cov,
            adaptive_rms,
        )
        .ok()
        .map(|inner| Box::new(FluctaraHostSspe(inner)))
    })
}

/// Destroy a handle returned by [`fluctara_host_sspe_create`]. Null is a safe no-op.
///
/// # Safety
/// `handle` must be null or a unique pointer previously returned by [`fluctara_host_sspe_create`].
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_sspe_destroy(handle: *mut FluctaraHostSspe) {
    let _ = catch_unwind(AssertUnwindSafe(|| {
        if !handle.is_null() {
            // SAFETY: caller transfers unique ownership of a handle allocated via Box::into_raw.
            drop(unsafe { Box::from_raw(handle) });
        }
    }));
}

/// Reset SSPE Kalman filter state to initial mean and covariance.
///
/// # Safety
/// `handle` must be null or a valid live SSPE handle.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_sspe_reset(
    handle: *mut FluctaraHostSspe,
) -> FluctaraHostStatus {
    guard_status(|| {
        // SAFETY: non-null check precedes unique mutable reference conversion.
        let Some(sspe) = (unsafe { handle.as_mut() }) else {
            return FluctaraHostStatus::NullPointer;
        };
        sspe.0.reset();
        FluctaraHostStatus::Ok
    })
}

/// Ingest a contiguous batch of `sample_count` causal samples and write the final forecast.
///
/// # Safety
/// `samples` must reference `sample_count` readable `f64` values and `out_forecast` must be writable.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_sspe_update_batch(
    handle: *mut FluctaraHostSspe,
    samples: *const f64,
    sample_count: usize,
    out_forecast: *mut FluctaraHostSspeForecast,
) -> FluctaraHostStatus {
    guard_status(|| {
        // SAFETY: non-null check precedes unique mutable reference conversion.
        let Some(sspe) = (unsafe { handle.as_mut() }) else {
            return FluctaraHostStatus::NullPointer;
        };
        if samples.is_null() || out_forecast.is_null() {
            return FluctaraHostStatus::NullPointer;
        }
        if sample_count == 0 || !is_aligned(samples) || !is_aligned(out_forecast) {
            return FluctaraHostStatus::InvalidArg;
        }
        // SAFETY: caller guarantees `sample_count` readable, aligned `f64` values.
        let slice = unsafe { slice::from_raw_parts(samples, sample_count) };
        match sspe.0.update_batch(slice) {
            // SAFETY: `out_forecast` was checked non-null and aligned above; the helper writes
            // without reading.
            Ok(forecast) => unsafe { write_out_pod(out_forecast, forecast.into()) },
            Err(e) => e.into(),
        }
    })
}

/// Predict forward by `horizon_s` seconds without mutating SSPE filter state.
///
/// # Safety
/// `handle` and `out_forecast` must be null or valid pointers.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_sspe_predict_horizon(
    handle: *const FluctaraHostSspe,
    horizon_s: f64,
    out_forecast: *mut FluctaraHostSspeForecast,
) -> FluctaraHostStatus {
    guard_status(|| {
        // SAFETY: non-null check precedes shared reference conversion.
        let Some(sspe) = (unsafe { handle.as_ref() }) else {
            return FluctaraHostStatus::NullPointer;
        };
        if out_forecast.is_null() {
            return FluctaraHostStatus::NullPointer;
        }
        if !is_aligned(out_forecast) {
            return FluctaraHostStatus::InvalidArg;
        }
        match sspe.0.predict_horizon(horizon_s) {
            // SAFETY: `out_forecast` was checked non-null and aligned above; the helper writes
            // without reading.
            Ok(forecast) => unsafe { write_out_pod(out_forecast, forecast.into()) },
            Err(e) => e.into(),
        }
    })
}

/// Allocate a real-time artifact cleaning pipeline (Online ASR, IMU-RLS/NLMS, and adaptive mains notch).
#[unsafe(no_mangle)]
pub extern "C" fn fluctara_host_artifact_create(
    sample_rate_hz: f64,
    n_channels: usize,
    imu_axes: usize,
    imu_mode: u8,
    mains_mode: u8,
) -> *mut FluctaraHostArtifactPipeline {
    guard_ptr(|| {
        CoreArtifactPipeline::new(sample_rate_hz, n_channels, imu_axes, imu_mode, mains_mode)
            .ok()
            .map(|inner| Box::new(FluctaraHostArtifactPipeline(inner)))
    })
}

/// Destroy a handle returned by [`fluctara_host_artifact_create`]. Null is a safe no-op.
///
/// # Safety
/// `handle` must be null or a unique pointer previously returned by [`fluctara_host_artifact_create`].
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_artifact_destroy(handle: *mut FluctaraHostArtifactPipeline) {
    let _ = catch_unwind(AssertUnwindSafe(|| {
        if !handle.is_null() {
            // SAFETY: caller transfers unique ownership of a handle allocated via Box::into_raw.
            drop(unsafe { Box::from_raw(handle) });
        }
    }));
}

/// Reset runtime filter and adaptive IMU weights while keeping Online ASR calibration intact.
///
/// # Safety
/// `handle` must be null or a valid live artifact pipeline handle.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_artifact_reset(
    handle: *mut FluctaraHostArtifactPipeline,
) -> FluctaraHostStatus {
    guard_status(|| {
        // SAFETY: non-null check precedes unique mutable reference conversion.
        let Some(pipe) = (unsafe { handle.as_mut() }) else {
            return FluctaraHostStatus::NullPointer;
        };
        pipe.0.reset();
        FluctaraHostStatus::Ok
    })
}

/// Calibrate Online ASR from a channel-major flat baseline buffer (`n_channels * n_samples`).
///
/// # Safety
/// `baseline_flat` must point to at least `n_channels * n_samples` readable `f64` values.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_artifact_calibrate_asr_flat(
    handle: *mut FluctaraHostArtifactPipeline,
    baseline_flat: *const f64,
    n_samples: usize,
) -> FluctaraHostStatus {
    guard_status(|| {
        // SAFETY: non-null check precedes unique mutable reference conversion.
        let Some(pipe) = (unsafe { handle.as_mut() }) else {
            return FluctaraHostStatus::NullPointer;
        };
        if baseline_flat.is_null() {
            return FluctaraHostStatus::NullPointer;
        }
        let Some(total) = pipe.0.n_channels().checked_mul(n_samples) else {
            return FluctaraHostStatus::InvalidArg;
        };
        if total == 0 {
            return FluctaraHostStatus::InvalidArg;
        }
        if !is_aligned(baseline_flat) {
            return FluctaraHostStatus::InvalidArg;
        }
        // SAFETY: caller guarantees `n_channels * n_samples` readable, aligned `f64` values.
        let slice = unsafe { slice::from_raw_parts(baseline_flat, total) };
        match pipe.0.calibrate_asr_flat(slice, n_samples) {
            Ok(()) => FluctaraHostStatus::Ok,
            Err(e) => e.into(),
        }
    })
}

/// Clean a channel-major EEG block (`n_channels * n_samples`) in place and emit telemetry into `out_report`.
///
/// # Safety
/// `eeg_flat_in_out` must hold `n_channels * n_samples` writable `f64` values; `imu_flat_optional`
/// may be null or hold `imu_axes * n_samples` readable `f64` values; `out_report` must be writable.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fluctara_host_artifact_process_block_flat(
    handle: *mut FluctaraHostArtifactPipeline,
    eeg_flat_in_out: *mut f64,
    n_samples: usize,
    imu_flat_optional: *const f64,
    out_report: *mut FluctaraHostArtifactReport,
) -> FluctaraHostStatus {
    guard_status(|| {
        // SAFETY: non-null check precedes unique mutable reference conversion.
        let Some(pipe) = (unsafe { handle.as_mut() }) else {
            return FluctaraHostStatus::NullPointer;
        };
        if eeg_flat_in_out.is_null() || out_report.is_null() {
            return FluctaraHostStatus::NullPointer;
        }
        let Some(total_eeg) = pipe.0.n_channels().checked_mul(n_samples) else {
            return FluctaraHostStatus::InvalidArg;
        };
        if total_eeg == 0 || !is_aligned(eeg_flat_in_out) || !is_aligned(out_report) {
            return FluctaraHostStatus::InvalidArg;
        }
        let imu_slice = if !imu_flat_optional.is_null() && pipe.0.imu_axes() > 0 {
            if !is_aligned(imu_flat_optional) {
                return FluctaraHostStatus::InvalidArg;
            }
            let Some(total_imu) = pipe.0.imu_axes().checked_mul(n_samples) else {
                return FluctaraHostStatus::InvalidArg;
            };
            // SAFETY: caller guarantees `imu_axes * n_samples` readable, aligned `f64` values.
            Some(unsafe { slice::from_raw_parts(imu_flat_optional, total_imu) })
        } else {
            None
        };
        // SAFETY: caller guarantees `n_channels * n_samples` initialized, aligned in-place `f64`
        // values.
        let eeg_slice = unsafe { slice::from_raw_parts_mut(eeg_flat_in_out, total_eeg) };
        match pipe
            .0
            .process_block_flat_in_place(eeg_slice, n_samples, imu_slice)
        {
            // SAFETY: `out_report` was checked non-null and aligned above; the helper writes
            // without reading.
            Ok(summary) => unsafe { write_out_pod(out_report, summary.into()) },
            Err(e) => e.into(),
        }
    })
}
