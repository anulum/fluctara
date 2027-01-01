// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — WebAssembly AudioWorklet Closed-Loop Engine Bindings

//! Dual-surface WebAssembly bindings for
//! [`ClosedLoopAudioEngine`]:
//!
//! 1. **Zero-allocation numeric handle exports (`closedloop_worklet_*`)** designed for direct
//!    `WebAssembly.Instance` execution inside `AudioWorkletGlobalScope`, where `TextDecoder`,
//!    `TextEncoder`, `fetch`, and JS heap allocations on the real-time audio thread are avoided.
//!    All sample ingestion, stereo PCM generation, and 16-slot `f64` telemetry reads operate on
//!    preallocated linear-memory slices exposed via constant/mutable byte offsets.
//! 2. **Typed `wasm-bindgen` class [`WasmClosedLoopEngine`]** for main-thread, worker, and Node
//!    parity harnesses.

use std::cell::RefCell;

use fluctara_closedloop::{
    AudioRouteLatencyProfile, CLOSEDLOOP_TELEMETRY_LEN, ClosedLoopActuationMode,
    ClosedLoopAudioEngine, MAX_STAGED_SENSOR_SAMPLES, MAX_WORKLET_QUANTUM_FRAMES, SensorSlotConfig,
    SleepCueGate, SleepCueGateConfig, SleepCueGateSnapshot,
};
use fluctara_signal::{
    BurgArPredictor, PhaseEstimatorMode, RealtimeQualityFlag, SspeConfig, SspePhaseForecaster,
};
use wasm_bindgen::prelude::*;

/// Maximum UTF-8 byte length accepted for a custom `CompiledKuramotoProgramV1` JSON payload.
pub const MAX_PROGRAM_UTF8_BYTES: usize = 262_144;

/// Maximum concurrent worklet engine handles retained inside one WASM instance.
const MAX_WORKLET_HANDLES: usize = 32;

struct WorkletEngineSlot {
    engine: ClosedLoopAudioEngine,
    ingest_staging: Vec<f64>,
    program_scratch: Vec<u8>,
}

thread_local! {
    static WORKLET_SLOTS: RefCell<Vec<Option<WorkletEngineSlot>>> =
        const { RefCell::new(Vec::new()) };
}

fn decode_quality_flag(code: u32) -> RealtimeQualityFlag {
    match code {
        0 => RealtimeQualityFlag::Normal,
        1 => RealtimeQualityFlag::Warning,
        _ => RealtimeQualityFlag::Invalid,
    }
}

fn decode_estimator_mode(code: u32) -> PhaseEstimatorMode {
    match code {
        1 => PhaseEstimatorMode::CausalQuadraturePll,
        2 => PhaseEstimatorMode::IntervalBeatToPhase,
        _ => PhaseEstimatorMode::Auto,
    }
}

/// Allocate a preallocated [`ClosedLoopAudioEngine`] inside the WASM linear-memory arena.
///
/// Returns a 1-based non-zero handle on success, or `0` if `sample_rate`, `mode_code` (`0..=2`),
/// or handle capacity (`32`) is invalid.
#[wasm_bindgen]
pub fn closedloop_worklet_create(sample_rate: u32, mode_code: u32) -> u32 {
    let Some(mode) = ClosedLoopActuationMode::from_code(mode_code) else {
        return 0;
    };
    let Ok(engine) = ClosedLoopAudioEngine::new(sample_rate, mode) else {
        return 0;
    };
    let slot = WorkletEngineSlot {
        engine,
        ingest_staging: vec![0.0_f64; MAX_STAGED_SENSOR_SAMPLES],
        program_scratch: vec![0_u8; MAX_PROGRAM_UTF8_BYTES],
    };
    WORKLET_SLOTS.with(|cell| {
        let mut table = cell.borrow_mut();
        for (idx, entry) in table.iter_mut().enumerate() {
            if entry.is_none() {
                *entry = Some(slot);
                return (idx + 1) as u32;
            }
        }
        if table.len() >= MAX_WORKLET_HANDLES {
            return 0;
        }
        table.push(Some(slot));
        table.len() as u32
    })
}

/// Release a previously created worklet engine handle (`1..=32`). Returns `1` if freed, `0` otherwise.
#[wasm_bindgen]
pub fn closedloop_worklet_destroy(handle: u32) -> u32 {
    if handle == 0 {
        return 0;
    }
    WORKLET_SLOTS.with(|cell| {
        let mut table = cell.borrow_mut();
        let Some(entry) = table.get_mut((handle - 1) as usize) else {
            return 0;
        };
        u32::from(entry.take().is_some())
    })
}

/// Reset oscillator, filter, trust, and telemetry states on `handle`. Returns `1` on success.
#[wasm_bindgen]
pub fn closedloop_worklet_reset(handle: u32) -> u32 {
    with_slot_mut(handle, |slot| {
        slot.engine.reset();
        1
    })
}

/// Explicitly clear a latched `Off` trust state on `handle`. Returns `1` on success.
#[wasm_bindgen]
pub fn closedloop_worklet_reset_trust(handle: u32) -> u32 {
    with_slot_mut(handle, |slot| {
        slot.engine.reset_trust();
        1
    })
}

/// Report `dropped_slots` dropped by the lock-free sensor ring at `host_now_ms`.
///
/// Positive deltas immediately latch the trust gate `Off`; a zero delta delegates to silence
/// staleness checks at `host_now_ms` and never admits on its own. Executes with zero heap
/// allocations. Returns `1` on a valid handle, `0` otherwise.
#[wasm_bindgen]
pub fn closedloop_worklet_report_ring_overflow(
    handle: u32,
    dropped_slots: u32,
    host_now_ms: f64,
) -> u32 {
    with_slot_mut(handle, |slot| {
        let _ = slot.engine.report_ring_overflow(dropped_slots, host_now_ms);
        1
    })
}

/// Switch closed-loop actuation mode (`0 = SwsPlas`, `1 = ThetaGammaPac`, `2 = RsaBaroreflex`).
///
/// Returns `1` on success, or `0` if `handle` or `mode_code` is invalid or if the loaded
/// oscillator network does not declare the rhythm role required by the requested mode.
#[wasm_bindgen]
pub fn closedloop_worklet_set_mode(handle: u32, mode_code: u32) -> u32 {
    let Some(mode) = ClosedLoopActuationMode::from_code(mode_code) else {
        return 0;
    };
    with_slot_mut(handle, |slot| u32::from(slot.engine.set_mode(mode).is_ok()))
}

/// Update observed audio output route latency (ms), Bluetooth `A2DP` flag, and latency-measured flag.
///
/// Passing `latency_measured == false` refuses Tier-1 sub-cycle modes with
/// `RouteRefusalCode::RouteLatencyUnmeasured` (`4`) while still admitting `0.1 Hz` RSA pacing.
#[wasm_bindgen]
pub fn closedloop_worklet_set_route_profile(
    handle: u32,
    output_latency_ms: f64,
    is_bluetooth_a2dp: bool,
    latency_measured: bool,
) -> u32 {
    with_slot_mut(handle, |slot| {
        u32::from(
            slot.engine
                .set_route_profile(AudioRouteLatencyProfile {
                    output_latency_ms,
                    is_bluetooth_a2dp,
                    latency_measured,
                })
                .is_ok(),
        )
    })
}

/// Configure Slow-Wave Sleep `PLAS` target phase (radians) and amplitude threshold (`uV`).
#[wasm_bindgen]
pub fn closedloop_worklet_set_plas_thresholds(
    handle: u32,
    target_phase_rad: f64,
    min_amplitude_uv: f64,
) -> u32 {
    with_slot_mut(handle, |slot| {
        u32::from(
            slot.engine
                .set_plas_thresholds(target_phase_rad, min_amplitude_uv)
                .is_ok(),
        )
    })
}

/// Configure Theta-Gamma `PAC` target theta phase (radians) and modulation depth (`[0, 1]`).
#[wasm_bindgen]
pub fn closedloop_worklet_set_pac_parameters(
    handle: u32,
    target_theta_phase_rad: f64,
    modulation_depth: f64,
) -> u32 {
    with_slot_mut(handle, |slot| {
        u32::from(
            slot.engine
                .set_pac_parameters(target_theta_phase_rad, modulation_depth)
                .is_ok(),
        )
    })
}

/// Configure one preallocated real-time sensor slot (`0..8`) without string allocations.
///
/// `mode_and_flags` encodes `estimator_mode_code` in bits `0..8` (`0 = Auto`,
/// `1 = CausalQuadraturePll`, `2 = IntervalBeatToPhase`) and `unit_is_seconds` in bit `8` (`0x100`).
/// Pass `kuramoto_obs_idx < 0` to leave the slot unbound from Kuramoto observation channels.
#[wasm_bindgen]
pub fn closedloop_worklet_configure_slot(
    handle: u32,
    slot_idx: usize,
    mode_and_flags: u32,
    center_hz: f64,
    transport_latency_s: f64,
    transport_jitter_s: f64,
    kuramoto_obs_idx: i32,
) -> u32 {
    let obs = if kuramoto_obs_idx >= 0 {
        Some(kuramoto_obs_idx as usize)
    } else {
        None
    };
    let estimator_mode_code = mode_and_flags & 0xff;
    let unit_is_seconds = (mode_and_flags & 0x100) != 0;
    with_slot_mut(handle, |slot| {
        u32::from(
            slot.engine
                .configure_sensor_slot(
                    slot_idx,
                    SensorSlotConfig {
                        mode: decode_estimator_mode(estimator_mode_code),
                        center_hz,
                        transport_latency_s,
                        transport_jitter_s,
                        kuramoto_obs_idx: obs,
                        unit_is_seconds,
                    },
                )
                .is_ok(),
        )
    })
}

/// Hot-unplug real-time sensor slot `slot_idx` (`0..8`). Returns `1` on valid handle.
#[wasm_bindgen]
pub fn closedloop_worklet_unplug_slot(handle: u32, slot_idx: usize) -> u32 {
    with_slot_mut(handle, |slot| {
        slot.engine.unplug_sensor_slot(slot_idx);
        1
    })
}

/// Parse a 6- or 7-element `f64` parameter slice into an [`SspeConfig`].
///
/// Layout: `[sample_rate_hz, center_hz, damping_a, process_noise_var, observation_noise_var,
/// initial_cov, adaptive_rms_flag?]`. When omitted or non-zero, `adaptive_rms_flag` enables
/// unit-independent [`fluctara_signal::SspeScaleMode::AdaptiveRms`].
fn parse_sspe_config_slice(params: &[f64]) -> Result<SspeConfig, &'static str> {
    if params.len() != 6 && params.len() != 7 {
        return Err("SSPE parameter slice must have length 6 or 7");
    }
    let adaptive_rms = params.len() == 6 || params[6] != 0.0;
    Ok(SspeConfig {
        sample_rate_hz: params[0],
        center_hz: params[1],
        damping_a: params[2],
        process_noise_var: params[3],
        observation_noise_var: params[4],
        initial_cov: params[5],
        scale_mode: if adaptive_rms {
            fluctara_signal::SspeScaleMode::AdaptiveRms
        } else {
            fluctara_signal::SspeScaleMode::FixedUnits
        },
    })
}

/// Attach a causal State-Space Phase Estimator (SSPE) Kalman forecaster to `slot_idx` (`0..8`)
/// using 6 or 7 `f64` parameters staged in `closedloop_worklet_ingest_staging_ptr(handle)`.
///
/// Staging layout: `[sample_rate_hz, center_hz, damping_a, process_noise_var,
/// observation_noise_var, initial_cov, adaptive_rms_flag?]`. Returns `1` on valid
/// configuration, `0` on invalid handle, slot, count, or parameters.
#[wasm_bindgen]
pub fn closedloop_worklet_configure_sspe_from_staging(
    handle: u32,
    slot_idx: usize,
    param_count: usize,
) -> u32 {
    with_slot_mut(handle, |slot| {
        if param_count > MAX_STAGED_SENSOR_SAMPLES {
            return 0;
        }
        let Ok(cfg) = parse_sspe_config_slice(&slot.ingest_staging[..param_count]) else {
            return 0;
        };
        u32::from(slot.engine.configure_sspe_slot(slot_idx, cfg).is_ok())
    })
}

/// Return the most recently evaluated SSPE posterior circular phase variance ($\text{rad}^2$)
/// for `slot_idx` (`0..8`), or `NaN` if the handle/slot is invalid or no SSPE forecaster is attached.
#[wasm_bindgen]
pub fn closedloop_worklet_sspe_last_variance_rad2(handle: u32, slot_idx: usize) -> f64 {
    if handle == 0 {
        return f64::NAN;
    }
    WORKLET_SLOTS.with(|cell| {
        let slots = cell.borrow();
        let idx = handle as usize;
        if idx > slots.len() {
            return f64::NAN;
        }
        match slots[idx - 1].as_ref() {
            Some(slot) => slot
                .engine
                .sspe_last_variance_rad2(slot_idx)
                .unwrap_or(f64::NAN),
            None => f64::NAN,
        }
    })
}

/// Detach any SSPE forecaster attached to `slot_idx` (`0..8`). Returns `1` on valid handle.
#[wasm_bindgen]
pub fn closedloop_worklet_disable_sspe_slot(handle: u32, slot_idx: usize) -> u32 {
    with_slot_mut(handle, |slot| {
        slot.engine.disable_sspe_slot(slot_idx);
        1
    })
}

/// Configure the posterior circular phase-variance ceiling ($\text{rad}^2$) on the trust gate.
///
/// Returns `1` on valid positive finite ceiling, `0` on refusal.
#[wasm_bindgen]
pub fn closedloop_worklet_set_max_phase_variance(handle: u32, limit_rad2: f64) -> u32 {
    with_slot_mut(handle, |slot| {
        u32::from(slot.engine.set_max_phase_variance_rad2(limit_rad2).is_ok())
    })
}

fn parse_sleep_gate_config_slice(params: &[f64]) -> Result<SleepCueGateConfig, &'static str> {
    if params.is_empty() || params.len() > 9 {
        return Err("sleep gate parameter slice must have length 1..=9");
    }
    let mut cfg = SleepCueGateConfig::default_for_rate(params[0]);
    if let Some(&v) = params.get(1) {
        cfg.min_sustained_n2_n3_seconds = v;
    }
    if let Some(&v) = params.get(2) {
        cfg.arousal_cooldown_seconds = v;
    }
    if let Some(&v) = params.get(3) {
        cfg.min_delta_total_ratio = v;
    }
    if let Some(&v) = params.get(4) {
        cfg.min_slow_wave_rms_uv = v;
    }
    if let Some(&v) = params.get(5) {
        cfg.alpha_arousal_ratio_threshold = v;
    }
    if let Some(&v) = params.get(6) {
        cfg.high_beta_arousal_ratio_threshold = v;
    }
    if let Some(&v) = params.get(7) {
        cfg.imu_movement_threshold_g = v;
    }
    if let Some(&v) = params.get(8) {
        cfg.min_arousal_rms_uv = v;
    }
    Ok(cfg)
}

/// Attach the unified causal N2/N3 sleep authenticity and micro-arousal veto gate to `SwsPlas`
/// using `1..=9` `f64` parameters staged in `closedloop_worklet_ingest_staging_ptr(handle)`.
///
/// Staging layout: `[sample_rate_hz, min_sustained_n2_n3_seconds?, arousal_cooldown_seconds?,
/// min_delta_total_ratio?, min_slow_wave_rms_uv?, alpha_arousal_ratio_threshold?,
/// high_beta_arousal_ratio_threshold?, imu_movement_threshold_g?, min_arousal_rms_uv?]`.
/// Returns `1` on valid configuration, `0` on refusal.
#[wasm_bindgen]
pub fn closedloop_worklet_configure_sleep_gate_from_staging(
    handle: u32,
    param_count: usize,
) -> u32 {
    with_slot_mut(handle, |slot| {
        if param_count == 0 || param_count > 9 || param_count > MAX_STAGED_SENSOR_SAMPLES {
            return 0;
        }
        let Ok(cfg) = parse_sleep_gate_config_slice(&slot.ingest_staging[..param_count]) else {
            return 0;
        };
        u32::from(slot.engine.configure_sleep_gate(cfg).is_ok())
    })
}

/// Detach the configured sleep cue gate from `handle`, so `SwsPlas` returns to the default
/// gate (`60 s` N2/N3 entry, `30 s` arousal veto). Returns `1` on valid handle.
#[wasm_bindgen]
pub fn closedloop_worklet_disable_sleep_gate(handle: u32) -> u32 {
    with_slot_mut(handle, |slot| {
        slot.engine.disable_sleep_gate();
        1
    })
}

/// Observe an asynchronous dynamic IMU acceleration magnitude (`g`) on the attached sleep gate.
///
/// Returns `1` if the sleep gate is attached and currently admits cues, `0` otherwise.
#[wasm_bindgen]
pub fn closedloop_worklet_observe_sleep_imu(handle: u32, imu_delta_g: f64) -> u32 {
    with_slot_mut(handle, |slot| {
        slot.engine
            .observe_sleep_imu_motion(imu_delta_g)
            .map_or(0, |snap| u32::from(snap.cues_admitted))
    })
}

/// Return linear-memory byte offset of the `MAX_STAGED_SENSOR_SAMPLES` (`1024`) `f64` staging buffer.
#[wasm_bindgen]
pub fn closedloop_worklet_ingest_staging_ptr(handle: u32) -> *mut f64 {
    with_slot_mut_ptr(handle, |slot| slot.ingest_staging.as_mut_ptr())
}

/// Ingest `sample_count` (`1..=1024`) `f64` samples previously copied into [`closedloop_worklet_ingest_staging_ptr`].
///
/// Executes with zero heap allocations. Returns `1` on success, `0` on validation refusal.
#[wasm_bindgen]
pub fn closedloop_worklet_ingest_staged_samples(
    handle: u32,
    slot_idx: usize,
    sample_count: usize,
    sample_rate_hz: f64,
    clock_uncertainty_ns: f64,
    quality_flag_code: u32,
    host_enqueue_ms: f64,
) -> u32 {
    if sample_count == 0 || sample_count > MAX_STAGED_SENSOR_SAMPLES {
        return 0;
    }
    let unc_ns = if clock_uncertainty_ns.is_finite() && clock_uncertainty_ns >= 0.0 {
        clock_uncertainty_ns as u64
    } else {
        0
    };
    with_slot_mut(handle, |slot| {
        let slice = &slot.ingest_staging[..sample_count];
        u32::from(
            slot.engine
                .ingest_samples(
                    slot_idx,
                    slice,
                    sample_rate_hz,
                    unc_ns,
                    decode_quality_flag(quality_flag_code),
                    host_enqueue_ms,
                )
                .is_ok(),
        )
    })
}

/// Return linear-memory byte offset of the UTF-8 scratch buffer (`MAX_PROGRAM_UTF8_BYTES` = `262144`)
/// used to load a custom `CompiledKuramotoProgramV1` JSON inside `AudioWorkletGlobalScope` without `TextDecoder`.
#[wasm_bindgen]
pub fn closedloop_worklet_program_scratch_ptr(handle: u32) -> *mut u8 {
    with_slot_mut_ptr(handle, |slot| slot.program_scratch.as_mut_ptr())
}

/// Parse and install a UTF-8 `CompiledKuramotoProgramV1` JSON of `byte_len` bytes staged at
/// [`closedloop_worklet_program_scratch_ptr`]. Returns `1` on valid load, `0` on refusal.
#[wasm_bindgen]
pub fn closedloop_worklet_load_program_utf8(handle: u32, byte_len: usize) -> u32 {
    if byte_len == 0 || byte_len > MAX_PROGRAM_UTF8_BYTES {
        return 0;
    }
    with_slot_mut(handle, |slot| {
        let Ok(json_str) = core::str::from_utf8(&slot.program_scratch[..byte_len]) else {
            return 0;
        };
        u32::from(slot.engine.load_compiled_program_json(json_str).is_ok())
    })
}

/// Render `frames` (`1..=4096`) stereo PCM samples at `host_now_ms` with zero heap allocations.
///
/// Returns `1` on success, `0` if `handle` is invalid or `frames > 4096`.
#[wasm_bindgen]
pub fn closedloop_worklet_render_quantum(handle: u32, frames: usize, host_now_ms: f64) -> u32 {
    with_slot_mut(handle, |slot| {
        u32::from(slot.engine.render_quantum(frames, host_now_ms).is_ok())
    })
}

/// Return linear-memory byte offset of the rendered left-channel `f32` quantum buffer.
#[wasm_bindgen]
pub fn closedloop_worklet_left_out_ptr(handle: u32) -> *const f32 {
    with_slot_const_ptr(handle, |slot| slot.engine.left_output_ptr())
}

/// Return linear-memory byte offset of the rendered right-channel `f32` quantum buffer.
#[wasm_bindgen]
pub fn closedloop_worklet_right_out_ptr(handle: u32) -> *const f32 {
    with_slot_const_ptr(handle, |slot| slot.engine.right_output_ptr())
}

/// Return linear-memory byte offset of the 16-element `f64` telemetry vector.
#[wasm_bindgen]
pub fn closedloop_worklet_telemetry_ptr(handle: u32) -> *const f64 {
    with_slot_const_ptr(handle, |slot| slot.engine.telemetry_ptr())
}

/// Return the number of `f64` elements in the telemetry vector (`16`).
#[wasm_bindgen]
pub fn closedloop_worklet_telemetry_len() -> usize {
    CLOSEDLOOP_TELEMETRY_LEN
}

/// Return the maximum frames supported per render quantum (`4096`).
#[wasm_bindgen]
pub fn closedloop_worklet_max_quantum_frames() -> usize {
    MAX_WORKLET_QUANTUM_FRAMES
}

fn with_slot_mut<F>(handle: u32, f: F) -> u32
where
    F: FnOnce(&mut WorkletEngineSlot) -> u32,
{
    if handle == 0 {
        return 0;
    }
    WORKLET_SLOTS.with(|cell| {
        let mut table = cell.borrow_mut();
        let Some(Some(slot)) = table.get_mut((handle - 1) as usize) else {
            return 0;
        };
        f(slot)
    })
}

fn with_slot_mut_ptr<T, F>(handle: u32, f: F) -> *mut T
where
    F: FnOnce(&mut WorkletEngineSlot) -> *mut T,
{
    if handle == 0 {
        return core::ptr::null_mut();
    }
    WORKLET_SLOTS.with(|cell| {
        let mut table = cell.borrow_mut();
        let Some(Some(slot)) = table.get_mut((handle - 1) as usize) else {
            return core::ptr::null_mut();
        };
        f(slot)
    })
}

fn with_slot_const_ptr<T, F>(handle: u32, f: F) -> *const T
where
    F: FnOnce(&WorkletEngineSlot) -> *const T,
{
    if handle == 0 {
        return core::ptr::null();
    }
    WORKLET_SLOTS.with(|cell| {
        let table = cell.borrow();
        let Some(Some(slot)) = table.get((handle - 1) as usize) else {
            return core::ptr::null();
        };
        f(slot)
    })
}

/// Typed `wasm-bindgen` wrapper around [`ClosedLoopAudioEngine`] for main-thread and Node parity callers.
#[wasm_bindgen]
pub struct WasmClosedLoopEngine {
    inner: ClosedLoopAudioEngine,
}

#[wasm_bindgen]
impl WasmClosedLoopEngine {
    /// Construct a typed WebAssembly closed-loop engine (`mode_code`: `0 = SwsPlas`, `1 = ThetaGammaPac`, `2 = RsaBaroreflex`).
    #[wasm_bindgen(constructor)]
    pub fn new(sample_rate: u32, mode_code: u32) -> Result<WasmClosedLoopEngine, JsValue> {
        console_error_panic_hook::set_once();
        let mode = ClosedLoopActuationMode::from_code(mode_code)
            .ok_or_else(|| JsValue::from_str("mode_code must be 0, 1, or 2"))?;
        let inner = ClosedLoopAudioEngine::new(sample_rate, mode)
            .map_err(|e| JsValue::from_str(&e.to_string()))?;
        Ok(Self { inner })
    }

    /// Update the active closed-loop mode (`0..=2`).
    ///
    /// Refuses with a caller-safe message when the loaded oscillator network does not declare
    /// the rhythm role required by the requested mode.
    pub fn set_mode(&mut self, mode_code: u32) -> Result<(), JsValue> {
        let mode = ClosedLoopActuationMode::from_code(mode_code)
            .ok_or_else(|| JsValue::from_str("mode_code must be 0, 1, or 2"))?;
        self.inner
            .set_mode(mode)
            .map_err(|e| JsValue::from_str(&e.to_string()))
    }

    /// Update observed output route latency (ms), Bluetooth `A2DP` flag, and latency-measured flag.
    pub fn set_route_profile(
        &mut self,
        output_latency_ms: f64,
        is_bluetooth_a2dp: bool,
        latency_measured: bool,
    ) -> Result<(), JsValue> {
        self.inner
            .set_route_profile(AudioRouteLatencyProfile {
                output_latency_ms,
                is_bluetooth_a2dp,
                latency_measured,
            })
            .map_err(|e| JsValue::from_str(&e.to_string()))
    }

    /// Report `dropped_slots` lost in the lock-free sensor ring at `host_now_ms` and return the trust admission code (`0 = Admit`, `1 = Hold`, `2 = Off`).
    pub fn report_ring_overflow(&mut self, dropped_slots: u32, host_now_ms: f64) -> u32 {
        self.inner.report_ring_overflow(dropped_slots, host_now_ms) as u32
    }

    /// Return the cumulative count of dropped sensor ring slots observed since the last reset.
    pub fn ring_overflow_slots(&self) -> u32 {
        u32::try_from(self.inner.ring_overflow_slots()).unwrap_or(u32::MAX)
    }

    /// Load a validated `CompiledKuramotoProgramV1` JSON string into the internal oscillator twin.
    pub fn load_compiled_program(&mut self, program_json: &str) -> Result<(), JsValue> {
        self.inner
            .load_compiled_program_json(program_json)
            .map_err(|e| JsValue::from_str(&e.to_string()))
    }

    /// Ingest contiguous sensor samples into preallocated slot `slot_idx` (`0..8`).
    pub fn ingest_samples(
        &mut self,
        slot_idx: usize,
        samples: &[f64],
        sample_rate_hz: f64,
        clock_uncertainty_ns: f64,
        quality_flag_code: u32,
        host_enqueue_ms: f64,
    ) -> Result<(), JsValue> {
        let unc = if clock_uncertainty_ns.is_finite() && clock_uncertainty_ns >= 0.0 {
            clock_uncertainty_ns as u64
        } else {
            0
        };
        self.inner
            .ingest_samples(
                slot_idx,
                samples,
                sample_rate_hz,
                unc,
                decode_quality_flag(quality_flag_code),
                host_enqueue_ms,
            )
            .map(|_| ())
            .map_err(|e| JsValue::from_str(&e.to_string()))
    }

    /// Render `frames` stereo samples at `host_now_ms` and return interleaved stereo `Float32Array`.
    pub fn render_interleaved(
        &mut self,
        frames: usize,
        host_now_ms: f64,
    ) -> Result<js_sys::Float32Array, JsValue> {
        if frames == 0 {
            return Ok(js_sys::Float32Array::new_with_length(0));
        }
        self.inner
            .render_quantum(frames, host_now_ms)
            .map_err(|e| JsValue::from_str(&e.to_string()))?;
        let left = self.inner.left_output(frames);
        let right = self.inner.right_output(frames);
        let mut out = vec![0.0_f32; frames * 2];
        for i in 0..frames {
            out[i * 2] = left[i];
            out[i * 2 + 1] = right[i];
        }
        Ok(js_sys::Float32Array::from(out.as_slice()))
    }

    /// Return a copy of the 16-element telemetry vector as a `Float64Array`.
    pub fn telemetry(&self) -> js_sys::Float64Array {
        js_sys::Float64Array::from(self.inner.telemetry().as_slice())
    }

    /// Attach a causal State-Space Phase Estimator (SSPE) Kalman forecaster to `slot_idx`.
    ///
    /// `params` holds 6 or 7 `f64` values: `[sample_rate_hz, center_hz, damping_a,
    /// process_noise_var, observation_noise_var, initial_cov, adaptive_rms_flag?]`.
    pub fn configure_sspe_slot(&mut self, slot_idx: usize, params: &[f64]) -> Result<(), JsValue> {
        let cfg = parse_sspe_config_slice(params).map_err(JsValue::from_str)?;
        self.inner
            .configure_sspe_slot(slot_idx, cfg)
            .map_err(|e| JsValue::from_str(&e.to_string()))
    }

    /// Return the most recently evaluated SSPE posterior circular phase variance ($\text{rad}^2$)
    /// for `slot_idx`, or `NaN` when no SSPE forecaster is attached.
    pub fn sspe_last_variance_rad2(&self, slot_idx: usize) -> f64 {
        self.inner
            .sspe_last_variance_rad2(slot_idx)
            .unwrap_or(f64::NAN)
    }

    /// Detach any SSPE forecaster attached to `slot_idx`.
    pub fn disable_sspe_slot(&mut self, slot_idx: usize) {
        self.inner.disable_sspe_slot(slot_idx);
    }

    /// Configure the posterior circular phase-variance ceiling ($\text{rad}^2$) on the trust gate.
    pub fn set_max_phase_variance_rad2(&mut self, limit_rad2: f64) -> Result<(), JsValue> {
        self.inner
            .set_max_phase_variance_rad2(limit_rad2)
            .map_err(|e| JsValue::from_str(&e.to_string()))
    }

    /// Return the configured posterior circular phase-variance ceiling ($\text{rad}^2$).
    pub fn max_phase_variance_rad2(&self) -> f64 {
        self.inner.max_phase_variance_rad2()
    }

    /// Clear a latched `Off` trust state.
    pub fn reset_trust(&mut self) {
        self.inner.reset_trust();
    }

    /// Reset all internal engine states to `t = 0`.
    pub fn reset(&mut self) {
        self.inner.reset();
    }
}

/// Typed `wasm-bindgen` wrapper around [`SspePhaseForecaster`] for exact `wasm32 == x86_64 == PyO3` parity.
#[wasm_bindgen]
pub struct WasmSspeForecaster {
    inner: SspePhaseForecaster,
}

fn sspe_forecast_to_array(f: fluctara_signal::SspePhaseForecast) -> js_sys::Float64Array {
    let vals = [
        f.horizon_s,
        f.predicted_phase_rad,
        f.predicted_amplitude,
        f.resultant_length,
        f.circular_variance,
        f.phase_std_rad,
        f.phase_variance_rad2,
        f.tangential_variance,
        f.state_mean[0],
        f.state_mean[1],
        f.state_cov[0][0],
        f.state_cov[0][1],
        f.state_cov[1][1],
    ];
    js_sys::Float64Array::from(vals.as_slice())
}

#[wasm_bindgen]
impl WasmSspeForecaster {
    /// Construct a validated State-Space Phase Estimator (SSPE) forecaster.
    ///
    /// When `adaptive_rms` is `true`, incoming samples are causally normalised by a 2-second
    /// running RMS estimate so `process_noise_var` and `observation_noise_var` act as
    /// dimensionless ratios to input variance.
    #[wasm_bindgen(constructor)]
    pub fn new(
        sample_rate_hz: f64,
        center_hz: f64,
        damping_a: f64,
        process_noise_var: f64,
        observation_noise_var: f64,
        initial_cov: f64,
        adaptive_rms: bool,
    ) -> Result<Self, JsValue> {
        let cfg = SspeConfig {
            sample_rate_hz,
            center_hz,
            damping_a,
            process_noise_var,
            observation_noise_var,
            initial_cov,
            scale_mode: if adaptive_rms {
                fluctara_signal::SspeScaleMode::AdaptiveRms
            } else {
                fluctara_signal::SspeScaleMode::FixedUnits
            },
        };
        let inner = SspePhaseForecaster::new(cfg).map_err(|e| JsValue::from_str(&e.to_string()))?;
        Ok(Self { inner })
    }

    /// Ingest one causal sample and return the 13-element forecast vector as `Float64Array`.
    pub fn update(&mut self, sample: f64) -> Result<js_sys::Float64Array, JsValue> {
        let f = self
            .inner
            .update(sample)
            .map_err(|e| JsValue::from_str(&e.to_string()))?;
        Ok(sspe_forecast_to_array(f))
    }

    /// Ingest a contiguous slice of causal samples and return the final 13-element forecast vector.
    pub fn update_batch(&mut self, samples: &[f64]) -> Result<js_sys::Float64Array, JsValue> {
        let f = self
            .inner
            .update_batch(samples)
            .map_err(|e| JsValue::from_str(&e.to_string()))?;
        Ok(sspe_forecast_to_array(f))
    }

    /// Predict forward by `horizon_s` seconds and return the 13-element forecast vector.
    pub fn predict_horizon(&self, horizon_s: f64) -> Result<js_sys::Float64Array, JsValue> {
        let f = self
            .inner
            .predict_horizon(horizon_s)
            .map_err(|e| JsValue::from_str(&e.to_string()))?;
        Ok(sspe_forecast_to_array(f))
    }

    /// Reset Kalman state mean and covariance to initial values.
    pub fn reset(&mut self) {
        self.inner.reset();
    }
}

/// Typed `wasm-bindgen` wrapper around [`BurgArPredictor`] (`1 <= order <= 24`).
#[wasm_bindgen]
pub struct WasmBurgArPredictor {
    inner: BurgArPredictor,
}

#[wasm_bindgen]
impl WasmBurgArPredictor {
    /// Construct a causal Burg AR(p) predictor.
    #[wasm_bindgen(constructor)]
    pub fn new(order: usize, window: usize) -> Result<Self, JsValue> {
        let inner =
            BurgArPredictor::new(order, window).map_err(|e| JsValue::from_str(&e.to_string()))?;
        Ok(Self { inner })
    }

    /// Push one causal sample into the sliding ring buffer.
    pub fn push_sample(&mut self, sample: f64) -> Result<(), JsValue> {
        self.inner
            .push_sample(sample)
            .map_err(|e| JsValue::from_str(&e.to_string()))
    }

    /// Push a contiguous batch of causal samples into the sliding ring buffer.
    pub fn push_batch(&mut self, samples: &[f64]) -> Result<(), JsValue> {
        self.inner
            .push_batch(samples)
            .map_err(|e| JsValue::from_str(&e.to_string()))
    }

    /// Fit Burg AR(p) parameters and return the one-step prediction error variance.
    pub fn fit(&mut self) -> Result<f64, JsValue> {
        self.inner
            .fit()
            .map_err(|e| JsValue::from_str(&e.to_string()))
    }

    /// Forecast `steps` future samples as a `Float64Array`.
    pub fn forecast(&mut self, steps: usize) -> Result<js_sys::Float64Array, JsValue> {
        let out = self
            .inner
            .forecast(steps)
            .map_err(|e| JsValue::from_str(&e.to_string()))?;
        Ok(js_sys::Float64Array::from(out.as_slice()))
    }

    /// Cross-validate phase at `horizon_s` seconds via causal Burg extrapolation.
    pub fn forecast_phase_rad(
        &mut self,
        sample_rate_hz: f64,
        center_hz: f64,
        horizon_s: f64,
    ) -> Result<f64, JsValue> {
        self.inner
            .forecast_phase_rad(sample_rate_hz, center_hz, horizon_s)
            .map_err(|e| JsValue::from_str(&e.to_string()))
    }

    /// Return the fitted AR coefficients as a `Float64Array`.
    pub fn coefficients(&self) -> js_sys::Float64Array {
        js_sys::Float64Array::from(self.inner.coefficients())
    }

    /// Return the fitted reflection coefficients ($|k_m| < 1$) as a `Float64Array`.
    pub fn reflection_coefficients(&self) -> js_sys::Float64Array {
        js_sys::Float64Array::from(self.inner.reflection_coefficients())
    }

    /// Reset all buffered history and fitted parameters.
    pub fn reset(&mut self) {
        self.inner.reset();
    }
}

fn sleep_gate_snapshot_to_array(snap: SleepCueGateSnapshot) -> js_sys::Float64Array {
    let values = [
        f64::from(snap.stage as u8),
        f64::from(snap.veto_reason as u8),
        if snap.cues_admitted { 1.0 } else { 0.0 },
        snap.cooldown_remaining_s,
        snap.sustained_n2_n3_s,
        snap.delta_total_ratio,
        snap.slow_wave_rms_uv,
        snap.alpha_fast_ratio,
        snap.high_beta_fast_ratio,
        snap.arousal_veto_count as f64,
    ];
    js_sys::Float64Array::from(values.as_slice())
}

/// Lean numeric-ABI `wasm-bindgen` wrapper around [`SleepCueGate`].
///
/// Telemetry snapshots are returned as a 10-element `Float64Array`:
/// `[stage_code, veto_reason_code, cues_admitted, cooldown_remaining_s, sustained_n2_n3_s,
/// delta_total_ratio, slow_wave_rms_uv, alpha_fast_ratio, high_beta_fast_ratio, arousal_veto_count]`.
#[wasm_bindgen]
pub struct WasmSleepCueGate {
    inner: SleepCueGate,
}

#[wasm_bindgen]
impl WasmSleepCueGate {
    /// Construct a [`SleepCueGate`] from `1..=9` numeric configuration parameters.
    #[wasm_bindgen(constructor)]
    pub fn new(params: &[f64]) -> Result<Self, JsValue> {
        let cfg = parse_sleep_gate_config_slice(params).map_err(JsValue::from_str)?;
        let inner = SleepCueGate::new(cfg).map_err(|e| JsValue::from_str(&e))?;
        Ok(Self { inner })
    }

    /// Ingest one causal EEG sample (`µV`) and dynamic IMU magnitude (`g`), returning the 10-element snapshot.
    pub fn update_sample(&mut self, eeg_uv: f64, imu_delta_g: f64) -> js_sys::Float64Array {
        sleep_gate_snapshot_to_array(self.inner.update_sample(eeg_uv, imu_delta_g))
    }

    /// Ingest a contiguous block of EEG samples (`µV`), returning the final 10-element snapshot.
    pub fn update_block(&mut self, eeg_uv: &[f64]) -> Result<js_sys::Float64Array, JsValue> {
        let snap = self
            .inner
            .update_block(eeg_uv, None)
            .map_err(|e| JsValue::from_str(&e))?;
        Ok(sleep_gate_snapshot_to_array(snap))
    }

    /// Observe asynchronous dynamic IMU acceleration (`g`) without stepping EEG filters.
    pub fn observe_imu_motion(&mut self, imu_delta_g: f64) -> js_sys::Float64Array {
        sleep_gate_snapshot_to_array(self.inner.observe_imu_motion(imu_delta_g))
    }

    /// Return the current 10-element telemetry snapshot without advancing state.
    pub fn snapshot(&self) -> js_sys::Float64Array {
        sleep_gate_snapshot_to_array(self.inner.snapshot())
    }

    /// Return whether cues are currently admitted.
    pub fn cues_admitted(&self) -> bool {
        self.inner.cues_admitted()
    }

    /// Reset all filter state, hysteresis, and arousal cooldown counters.
    pub fn reset(&mut self) {
        self.inner.reset();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn numeric_handle_lifecycle_and_zero_glue_quantum_execution() {
        assert_eq!(closedloop_worklet_create(48_000, 99), 0);
        assert_eq!(closedloop_worklet_create(1_000, 0), 0);
        assert_eq!(closedloop_worklet_destroy(0), 0);
        assert!(closedloop_worklet_left_out_ptr(0).is_null());
        assert!(closedloop_worklet_ingest_staging_ptr(0).is_null());

        let h = closedloop_worklet_create(48_000, 1);
        assert!(h >= 1);
        assert_eq!(closedloop_worklet_telemetry_len(), 16);
        assert_eq!(closedloop_worklet_max_quantum_frames(), 4_096);
        assert_eq!(
            closedloop_worklet_set_route_profile(h, 0.0, false, false),
            1
        );
        assert_eq!(closedloop_worklet_render_quantum(h, 128, 1.0), 1);
        WORKLET_SLOTS.with(|cell| {
            let guard = cell.borrow();
            let slot = guard[(h - 1) as usize].as_ref().expect("slot");
            assert_eq!(slot.engine.telemetry()[3] as u32, 4); // RouteLatencyUnmeasured
        });
        assert_eq!(closedloop_worklet_set_route_profile(h, 8.0, false, true), 1);
        assert_eq!(closedloop_worklet_set_pac_parameters(h, 0.0, 0.8), 1);
        assert_eq!(closedloop_worklet_set_plas_thresholds(h, 0.0, 15.0), 1);
        assert_eq!(
            closedloop_worklet_configure_slot(h, 1, 1, 6.0, 0.004, 0.001, 1),
            1
        );

        // Stage 125 samples of 6 Hz theta into slot 1 via the arena staging slice.
        WORKLET_SLOTS.with(|cell| {
            let mut guard = cell.borrow_mut();
            let slot = guard[(h - 1) as usize].as_mut().expect("slot");
            for (n, dst) in slot.ingest_staging.iter_mut().enumerate().take(125) {
                *dst = 35.0 * (core::f64::consts::TAU * 6.0 * (n as f64) / 250.0).cos();
            }
        });
        assert_eq!(
            closedloop_worklet_ingest_staged_samples(h, 1, 125, 250.0, 500_000.0, 0, 10.0),
            1
        );
        assert_eq!(closedloop_worklet_render_quantum(h, 128, 12.0), 1);
        assert!(!closedloop_worklet_left_out_ptr(h).is_null());
        assert!(!closedloop_worklet_right_out_ptr(h).is_null());
        assert!(!closedloop_worklet_telemetry_ptr(h).is_null());

        // Ring overflow latches trust gate Off (telemetry[1] == 2) until explicit reset_trust.
        assert_eq!(closedloop_worklet_report_ring_overflow(0, 1, 13.0), 0);
        assert_eq!(closedloop_worklet_report_ring_overflow(h, 2, 13.0), 1);
        assert_eq!(closedloop_worklet_render_quantum(h, 128, 14.0), 1);
        WORKLET_SLOTS.with(|cell| {
            let guard = cell.borrow();
            let slot = guard[(h - 1) as usize].as_ref().expect("slot");
            assert_eq!(slot.engine.telemetry()[1] as u32, 2); // Off
            assert_eq!(slot.engine.ring_overflow_slots(), 2);
        });

        assert_eq!(closedloop_worklet_unplug_slot(h, 1), 1);
        assert_eq!(closedloop_worklet_reset_trust(h), 1);
        assert_eq!(closedloop_worklet_set_mode(h, 2), 1);
        // Load a 2-node network without a respiratory role: switching to RSA must return 0.
        let no_resp_json = br#"{"schema":"fluctara.compiled-kuramoto-program.v1","model_name":"fluctara.compiled-kuramoto-sakaguchi-prc","model_version":"1.0.0","program_sha256":"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef","calibrated":false,"illustrative":true,"frequency_recipe":"wasm_role_test","seed":1,"dt_s":0.001,"objective":"phase_synchronisation","node_names":["theta_n","gamma_n"],"node_roles":["theta","gamma"],"omega_rad_s":[37.7,251.3],"sigma":[0.0,0.0],"prc_kinds":["type_ii","type_ii"],"initial_phases_rad":[0.0,0.0],"edges":[],"target_indices":[0,1],"metastability_window":8}"#;
        WORKLET_SLOTS.with(|cell| {
            let mut guard = cell.borrow_mut();
            let slot = guard[(h - 1) as usize].as_mut().expect("slot");
            slot.program_scratch[..no_resp_json.len()].copy_from_slice(no_resp_json);
        });
        assert_eq!(closedloop_worklet_set_mode(h, 0), 1);
        assert_eq!(
            closedloop_worklet_load_program_utf8(h, no_resp_json.len()),
            1
        );
        assert_eq!(closedloop_worklet_set_mode(h, 1), 1); // theta role declared
        assert_eq!(closedloop_worklet_set_mode(h, 2), 0); // respiratory role absent -> refused
        assert!(closedloop_worklet_sspe_last_variance_rad2(h, 1).is_nan());
        WORKLET_SLOTS.with(|cell| {
            let mut guard = cell.borrow_mut();
            let slot = guard[(h - 1) as usize].as_mut().expect("slot");
            slot.ingest_staging[..7].copy_from_slice(&[256.0, 6.0, 0.996, 1.0e-3, 2.0, 1.0, 1.0]);
        });
        assert_eq!(closedloop_worklet_configure_sspe_from_staging(h, 1, 7), 1);
        assert_eq!(closedloop_worklet_configure_sspe_from_staging(h, 1, 3), 0);
        assert_eq!(closedloop_worklet_configure_sspe_from_staging(h, 99, 7), 0);
        assert_eq!(closedloop_worklet_sspe_last_variance_rad2(h, 1), 0.0);
        assert_eq!(closedloop_worklet_set_max_phase_variance(h, 0.25), 1);
        assert_eq!(closedloop_worklet_set_max_phase_variance(h, 0.0), 0);
        assert_eq!(closedloop_worklet_disable_sspe_slot(h, 1), 1);
        assert!(closedloop_worklet_sspe_last_variance_rad2(h, 1).is_nan());
        WORKLET_SLOTS.with(|cell| {
            let mut guard = cell.borrow_mut();
            let slot = guard[(h - 1) as usize].as_mut().expect("slot");
            slot.ingest_staging[..3].copy_from_slice(&[256.0, 60.0, 30.0]);
        });
        assert_eq!(
            closedloop_worklet_configure_sleep_gate_from_staging(h, 3),
            1
        );
        assert_eq!(
            closedloop_worklet_configure_sleep_gate_from_staging(h, 0),
            0
        );
        assert_eq!(closedloop_worklet_observe_sleep_imu(h, 0.25), 0);
        assert_eq!(closedloop_worklet_disable_sleep_gate(h), 1);
        assert_eq!(closedloop_worklet_reset(h), 1);
        assert_eq!(closedloop_worklet_destroy(h), 1);
        assert_eq!(closedloop_worklet_destroy(h), 0);
    }
}
