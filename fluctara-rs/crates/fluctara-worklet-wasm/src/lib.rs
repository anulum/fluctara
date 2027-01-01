// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Slim AudioWorklet Closed-Loop WebAssembly Engine

//! Minimal numeric-ABI WebAssembly bindings for
//! [`ClosedLoopAudioEngine`] inside
//! `AudioWorkletGlobalScope`.
//!
//! This crate intentionally omits all main-thread `wasm-bindgen` classes, `js-sys`,
//! `serde-wasm-bindgen`, and panic-formatting hooks so the compiled binary imports
//! zero JavaScript host functions, executes deterministically with `panic = "abort"`,
//! and stays strictly below the `120 KB` real-time AudioWorklet transfer budget.
//!
//! All sample ingestion, stereo PCM generation, and 16-slot `f64` telemetry reads
//! operate on preallocated linear-memory slices exposed via numeric byte offsets,
//! performing zero heap allocations on the audio thread.

#![deny(missing_docs)]

use std::cell::RefCell;

use fluctara_closedloop::{
    AudioRouteLatencyProfile, CLOSEDLOOP_TELEMETRY_LEN, ClosedLoopActuationMode,
    ClosedLoopAudioEngine, MAX_STAGED_SENSOR_SAMPLES, MAX_WORKLET_QUANTUM_FRAMES, SensorSlotConfig,
    SleepCueGateConfig,
};
use fluctara_signal::{PhaseEstimatorMode, RealtimeQualityFlag, SspeConfig, SspeScaleMode};
use wasm_bindgen::prelude::*;

/// Sample-accurate ISO vibration-dose limiter for the tactile stem's last node.
pub mod tactile_dose;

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
            SspeScaleMode::AdaptiveRms
        } else {
            SspeScaleMode::FixedUnits
        },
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

fn with_slot_mut<F>(handle: u32, f: F) -> u32
where
    F: FnOnce(&mut WorkletEngineSlot) -> u32,
{
    if handle == 0 {
        return 0;
    }
    WORKLET_SLOTS.with(|cell| {
        let Ok(mut table) = cell.try_borrow_mut() else {
            return 0;
        };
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
        let Ok(mut table) = cell.try_borrow_mut() else {
            return core::ptr::null_mut();
        };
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
        let Ok(table) = cell.try_borrow() else {
            return core::ptr::null();
        };
        let Some(Some(slot)) = table.get((handle - 1) as usize) else {
            return core::ptr::null();
        };
        f(slot)
    })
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
        let Ok(mut table) = cell.try_borrow_mut() else {
            return 0;
        };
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
        let Ok(mut table) = cell.try_borrow_mut() else {
            return 0;
        };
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

/// Attach a causal State-Space Phase Estimator (SSPE) Kalman forecaster to `slot_idx` (`0..8`)
/// using 6 or 7 `f64` parameters staged in [`closedloop_worklet_ingest_staging_ptr`].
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
        let Ok(slots) = cell.try_borrow() else {
            return f64::NAN;
        };
        let Some(Some(slot)) = slots.get((handle - 1) as usize) else {
            return f64::NAN;
        };
        slot.engine
            .sspe_last_variance_rad2(slot_idx)
            .unwrap_or(f64::NAN)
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

/// Attach the unified causal N2/N3 sleep authenticity and micro-arousal veto gate to `SwsPlas`
/// using `1..=9` `f64` parameters staged in [`closedloop_worklet_ingest_staging_ptr`].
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

fn present_sample(present: u32, value: f64) -> Option<f64> {
    if present == 0 { None } else { Some(value) }
}

/// Evaluate comfort and signal-rail bounds on `handle` from `7` `f64` values staged at
/// [`closedloop_worklet_ingest_staging_ptr`].
///
/// Staging layout: `[hr_bpm, rmssd_ms, eeg_peak_uv, signal_quality, hr_min_bpm, hr_max_bpm,
/// rmssd_baseline_ms]`. Bit flags in `present_mask` mark which optional observations are present:
/// bit 0 = `hr_bpm`, bit 1 = `rmssd_ms`, bit 2 = `eeg_peak_uv`, bit 3 = `signal_quality`,
/// bit 4 = `rmssd_baseline_ms`. A `0` bit is a missing sample; a `1` bit with NaN or infinite
/// value trips `non_finite_input` on this call. `now_ms` is the monotonic clock in milliseconds.
/// Returns `1` when the handle and clock are accepted.
#[wasm_bindgen]
pub fn closedloop_worklet_evaluate_safety(handle: u32, now_ms: f64, present_mask: u32) -> u32 {
    use fluctara_closedloop::SafetyObservation;
    with_slot_mut(handle, |slot| {
        let hr_bpm = slot.ingest_staging[0];
        let rmssd_ms = slot.ingest_staging[1];
        let eeg_peak_uv = slot.ingest_staging[2];
        let signal_quality = slot.ingest_staging[3];
        let hr_min_bpm = slot.ingest_staging[4];
        let hr_max_bpm = slot.ingest_staging[5];
        let rmssd_baseline_ms = slot.ingest_staging[6];
        if hr_min_bpm.is_finite() && hr_max_bpm.is_finite() {
            let _ = slot.engine.set_safety_hr_bounds(hr_min_bpm, hr_max_bpm);
        }
        let observation = SafetyObservation {
            hr_bpm: present_sample(present_mask & 1, hr_bpm),
            rmssd_ms: present_sample(present_mask & 2, rmssd_ms),
            rmssd_baseline_ms: present_sample(present_mask & 16, rmssd_baseline_ms),
            eeg_peak_uv: present_sample(present_mask & 4, eeg_peak_uv),
            signal_quality: present_sample(present_mask & 8, signal_quality),
        };
        u32::from(slot.engine.evaluate_safety(now_ms, observation).is_ok())
    })
}

/// Immediate optical cutoff. Audio and haptic start the 3 second grounding ramp.
///
/// Returns `1` when the handle and clock are accepted.
#[wasm_bindgen]
pub fn closedloop_worklet_manual_safety_stop(handle: u32, now_ms: f64) -> u32 {
    with_slot_mut(handle, |slot| {
        u32::from(slot.engine.manual_safety_stop(now_ms).is_ok())
    })
}

/// Accept confirmation only after the grounding ramp has finished.
///
/// Returns `1` when playback may resume. An accepted confirmation that does not
/// resume returns `0` and leaves the ramp in place. A refused clock, a refused
/// handle, or a borrow failure returns `2` and leaves the supervisor unchanged.
#[wasm_bindgen]
pub fn closedloop_worklet_confirm_safety_resume(handle: u32, confirmed: u32, now_ms: f64) -> u32 {
    if handle == 0 {
        return 2;
    }
    WORKLET_SLOTS.with(|cell| {
        let Ok(mut table) = cell.try_borrow_mut() else {
            return 2;
        };
        let Some(Some(slot)) = table.get_mut((handle - 1) as usize) else {
            return 2;
        };
        match slot.engine.confirm_safety_resume(confirmed != 0, now_ms) {
            Ok(decision) if decision.resumed => 1,
            Ok(_) => 0,
            Err(_) => 2,
        }
    })
}

/// `which == 0` is the optical scale. `which == 1` is the audio scale.
/// `which == 2` is the flight-record code: state in the low byte and reason in the next.
#[wasm_bindgen]
pub fn closedloop_worklet_safety_scale(handle: u32, which: u32) -> f64 {
    with_slot_f64(handle, |slot| {
        if which == 2 {
            return slot.engine.safety_record_code() as f64;
        }
        let scales = slot.engine.safety_scales();
        if which == 0 {
            scales.optical
        } else {
            scales.audio
        }
    })
}

fn with_slot_f64<F>(handle: u32, f: F) -> f64
where
    F: FnOnce(&WorkletEngineSlot) -> f64,
{
    if handle == 0 {
        return f64::NAN;
    }
    WORKLET_SLOTS.with(|cell| {
        let Ok(table) = cell.try_borrow() else {
            return f64::NAN;
        };
        let Some(Some(slot)) = table.get((handle - 1) as usize) else {
            return f64::NAN;
        };
        f(slot)
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn refused_confirm_is_distinct_from_an_early_confirm() {
        assert_eq!(closedloop_worklet_confirm_safety_resume(0, 1, 0.0), 2);
        let handle = closedloop_worklet_create(48_000, 0);
        assert!(handle > 0);
        assert_eq!(closedloop_worklet_manual_safety_stop(handle, 1_000.0), 1);
        assert_eq!(
            closedloop_worklet_confirm_safety_resume(handle, 1, 1_000.0),
            0
        );
        assert_eq!(
            closedloop_worklet_confirm_safety_resume(handle, 1, 1_100.0),
            0
        );
        assert_eq!(
            closedloop_worklet_confirm_safety_resume(handle, 1, 500.0),
            2
        );
        assert_eq!(closedloop_worklet_manual_safety_stop(handle, 500.0), 0);
        assert_eq!(closedloop_worklet_destroy(handle), 1);
    }

    #[test]
    fn staged_evaluate_safety_monitors_and_trips_on_nonfinite() {
        assert_eq!(closedloop_worklet_evaluate_safety(0, 0.0, 0), 0);
        let handle = closedloop_worklet_create(48_000, 0);
        assert!(handle > 0);
        assert!(!closedloop_worklet_ingest_staging_ptr(handle).is_null());
        assert_eq!(
            with_slot_mut(handle, |slot| {
                slot.ingest_staging[..7]
                    .copy_from_slice(&[72.0, 45.0, 10.0, 0.95, 42.0, 115.0, 50.0]);
                1
            }),
            1
        );
        assert_eq!(
            closedloop_worklet_evaluate_safety(handle, 100.0, 0b11111),
            1
        );
        assert_eq!(closedloop_worklet_safety_scale(handle, 0), 1.0);
        assert_eq!(closedloop_worklet_safety_scale(handle, 1), 1.0);

        assert_eq!(
            with_slot_mut(handle, |slot| {
                slot.ingest_staging[0] = f64::NAN;
                1
            }),
            1
        );
        assert_eq!(
            closedloop_worklet_evaluate_safety(handle, 200.0, 0b00001),
            1
        );
        assert_eq!(closedloop_worklet_safety_scale(handle, 0), 0.0);
        assert_eq!(closedloop_worklet_destroy(handle), 1);
    }

    #[test]
    fn worklet_handle_lifecycle_and_controls() {
        assert_eq!(closedloop_worklet_telemetry_len(), CLOSEDLOOP_TELEMETRY_LEN);
        assert_eq!(
            closedloop_worklet_max_quantum_frames(),
            MAX_WORKLET_QUANTUM_FRAMES
        );
        assert_eq!(closedloop_worklet_create(100, 0), 0);
        assert_eq!(closedloop_worklet_create(48_000, 9), 0);
        assert_eq!(closedloop_worklet_destroy(0), 0);
        assert_eq!(closedloop_worklet_destroy(99), 0);
        assert!(closedloop_worklet_left_out_ptr(0).is_null());
        assert!(closedloop_worklet_right_out_ptr(0).is_null());
        assert!(closedloop_worklet_telemetry_ptr(0).is_null());
        assert!(closedloop_worklet_ingest_staging_ptr(0).is_null());
        assert!(closedloop_worklet_program_scratch_ptr(0).is_null());
        assert!(closedloop_worklet_sspe_last_variance_rad2(0, 0).is_nan());
        assert_eq!(closedloop_worklet_render_quantum(0, 128, 0.0), 0);

        let h = closedloop_worklet_create(48_000, 0);
        assert!(h > 0);
        assert!(!closedloop_worklet_left_out_ptr(h).is_null());
        assert!(!closedloop_worklet_right_out_ptr(h).is_null());
        assert!(!closedloop_worklet_telemetry_ptr(h).is_null());
        assert!(!closedloop_worklet_ingest_staging_ptr(h).is_null());
        assert!(!closedloop_worklet_program_scratch_ptr(h).is_null());

        assert_eq!(closedloop_worklet_set_mode(h, 1), 1);
        assert_eq!(closedloop_worklet_set_mode(h, 99), 0);
        assert_eq!(
            closedloop_worklet_set_route_profile(h, 10.0, false, true),
            1
        );
        assert_eq!(closedloop_worklet_set_plas_thresholds(h, 0.0, 20.0), 1);
        assert_eq!(closedloop_worklet_set_pac_parameters(h, 0.0, 0.75), 1);
        assert_eq!(
            closedloop_worklet_configure_slot(h, 1, 1, 6.0, 0.004, 0.001, 1),
            1
        );
        assert_eq!(
            closedloop_worklet_configure_slot(h, 2, 0x102, 0.1, 0.01, 0.002, -1),
            1
        );
        assert_eq!(closedloop_worklet_unplug_slot(h, 2), 1);
        assert_eq!(closedloop_worklet_set_max_phase_variance(h, 0.5), 1);
        assert_eq!(closedloop_worklet_set_max_phase_variance(h, -1.0), 0);
        assert_eq!(closedloop_worklet_disable_sspe_slot(h, 1), 1);
        assert_eq!(closedloop_worklet_disable_sleep_gate(h), 1);
        assert_eq!(closedloop_worklet_observe_sleep_imu(h, 0.05), 0);
        assert_eq!(closedloop_worklet_report_ring_overflow(h, 1, 100.0), 1);
        assert_eq!(closedloop_worklet_reset_trust(h), 1);
        assert_eq!(closedloop_worklet_render_quantum(h, 128, 105.0), 1);
        assert_eq!(closedloop_worklet_render_quantum(h, 5000, 105.0), 0);
        assert_eq!(
            closedloop_worklet_ingest_staged_samples(h, 1, 0, 250.0, 0.0, 0, 110.0),
            0
        );
        assert_eq!(
            closedloop_worklet_ingest_staged_samples(h, 1, 16, 250.0, 1e6, 0, 110.0),
            1
        );
        assert_eq!(
            closedloop_worklet_ingest_staged_samples(h, 1, 16, 250.0, -5.0, 1, 120.0),
            1
        );
        assert_eq!(
            closedloop_worklet_ingest_staged_samples(h, 1, 16, 250.0, 0.0, 2, 130.0),
            1
        );
        assert_eq!(closedloop_worklet_load_program_utf8(h, 0), 0);
        assert_eq!(closedloop_worklet_load_program_utf8(h, 12), 0);
        assert_eq!(closedloop_worklet_configure_sspe_from_staging(h, 1, 3), 0);
        assert_eq!(
            closedloop_worklet_configure_sleep_gate_from_staging(h, 0),
            0
        );
        assert_eq!(
            closedloop_worklet_configure_sleep_gate_from_staging(h, 10),
            0
        );
        assert!(closedloop_worklet_sspe_last_variance_rad2(h, 1).is_nan());
        assert_eq!(closedloop_worklet_reset(h), 1);
        assert_eq!(closedloop_worklet_destroy(h), 1);
        assert_eq!(closedloop_worklet_destroy(h), 0);
        assert!(closedloop_worklet_sspe_last_variance_rad2(h, 1).is_nan());
    }

    #[test]
    fn parse_sspe_and_sleep_gate_slices_cover_all_fields() {
        assert!(parse_sspe_config_slice(&[250.0; 5]).is_err());
        let cfg6 = parse_sspe_config_slice(&[250.0, 6.0, 0.99, 1e-3, 2.0, 1.0]).expect("6");
        assert_eq!(cfg6.scale_mode, SspeScaleMode::AdaptiveRms);
        let cfg7 = parse_sspe_config_slice(&[250.0, 6.0, 0.99, 1e-3, 2.0, 1.0, 0.0]).expect("7");
        assert_eq!(cfg7.scale_mode, SspeScaleMode::FixedUnits);

        assert!(parse_sleep_gate_config_slice(&[]).is_err());
        let sg =
            parse_sleep_gate_config_slice(&[250.0, 30.0, 15.0, 0.5, 20.0, 0.3, 0.2, 0.25, 10.0])
                .expect("9");
        assert!((sg.min_sustained_n2_n3_seconds - 30.0).abs() < 1e-12);
        assert!((sg.min_arousal_rms_uv - 10.0).abs() < 1e-12);
        assert_eq!(decode_estimator_mode(0), PhaseEstimatorMode::Auto);
    }
}
