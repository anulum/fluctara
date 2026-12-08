// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — WebAssembly bindings for vocal toning and Bhramari biofeedback

//! WebAssembly bindings for `VocalToningTracker` and `analyze_vocal_toning_frame`,
//! providing both typed main-thread exports (`WasmVocalToningTracker`) and a
//! zero-glue numeric AudioWorklet ABI (`vocal_worklet_*`) operating directly on
//! preallocated linear-memory slices.

use std::cell::RefCell;

use fluctara_signal::{
    MAX_VOCAL_STAGING_SAMPLES, VOCAL_TONING_TELEMETRY_LEN, VocalToningConfig, VocalToningTracker,
    analyze_vocal_toning_frame,
};
use wasm_bindgen::prelude::*;

/// Maximum concurrent vocal biofeedback handles retained inside one WASM instance.
const MAX_VOCAL_HANDLES: usize = 16;

struct VocalWorkletSlot {
    tracker: VocalToningTracker,
    input_staging: Vec<f64>,
}

thread_local! {
    static VOCAL_SLOTS: RefCell<Vec<Option<VocalWorkletSlot>>> =
        const { RefCell::new(Vec::new()) };
}

fn with_vocal_slot<T>(handle: u32, f: impl FnOnce(&mut VocalWorkletSlot) -> T) -> Option<T> {
    if handle == 0 {
        return None;
    }
    let idx = (handle - 1) as usize;
    VOCAL_SLOTS.with(|cell| {
        let mut slots = cell.borrow_mut();
        slots.get_mut(idx).and_then(Option::as_mut).map(f)
    })
}

/// Create a new vocal toning & Bhramari biofeedback worklet handle.
///
/// Returns a positive 1-based handle on success, or `0` on invalid configuration
/// or handle-table exhaustion.
#[wasm_bindgen]
pub fn vocal_worklet_create(sample_rate_hz: f64, target_hz: f64, lock_tolerance_cents: f64) -> u32 {
    let cfg = VocalToningConfig {
        target_hz,
        lock_tolerance_cents,
        ..VocalToningConfig::default_for_rate(sample_rate_hz)
    };
    let Ok(tracker) = VocalToningTracker::try_new(cfg) else {
        return 0;
    };
    let slot = VocalWorkletSlot {
        tracker,
        input_staging: vec![0.0; MAX_VOCAL_STAGING_SAMPLES],
    };
    VOCAL_SLOTS.with(|cell| {
        let mut slots = cell.borrow_mut();
        if let Some(pos) = slots.iter().position(Option::is_none) {
            slots[pos] = Some(slot);
            return (pos + 1) as u32;
        }
        if slots.len() >= MAX_VOCAL_HANDLES {
            return 0;
        }
        slots.push(Some(slot));
        slots.len() as u32
    })
}

/// Destroy a vocal biofeedback worklet handle. Returns `1` on success, `0` otherwise.
#[wasm_bindgen]
pub fn vocal_worklet_destroy(handle: u32) -> u32 {
    if handle == 0 {
        return 0;
    }
    let idx = (handle - 1) as usize;
    VOCAL_SLOTS.with(|cell| {
        let mut slots = cell.borrow_mut();
        if idx < slots.len() && slots[idx].is_some() {
            slots[idx] = None;
            1
        } else {
            0
        }
    })
}

/// Reset a vocal biofeedback tracker strictly in place. Returns `1` on success, `0` otherwise.
#[wasm_bindgen]
pub fn vocal_worklet_reset(handle: u32) -> u32 {
    u32::from(with_vocal_slot(handle, |s| s.tracker.reset()).is_some())
}

/// Update the target resonance pitch in hertz (`55..=600 Hz`). Returns `1` on success, `0` otherwise.
#[wasm_bindgen]
pub fn vocal_worklet_set_target_hz(handle: u32, target_hz: f64) -> u32 {
    with_vocal_slot(handle, |s| {
        u32::from(s.tracker.set_target_hz(target_hz).is_ok())
    })
    .unwrap_or(0)
}

/// Return a pointer to the preallocated `f64` input staging buffer (`4096` samples).
#[wasm_bindgen]
pub fn vocal_worklet_input_ptr(handle: u32) -> *mut f64 {
    with_vocal_slot(handle, |s| s.input_staging.as_mut_ptr()).unwrap_or(std::ptr::null_mut())
}

/// Return the maximum number of `f64` samples accepted per [`vocal_worklet_process`] call.
#[wasm_bindgen]
pub fn vocal_worklet_max_staging_samples() -> usize {
    MAX_VOCAL_STAGING_SAMPLES
}

/// Process `sample_count` mono microphone samples written into the staging buffer.
///
/// Returns `1` when at least one `20 ms` analysis hop updated telemetry, `0` when
/// accumulating without a new hop, or `u32::MAX` on invalid handle or count.
#[wasm_bindgen]
pub fn vocal_worklet_process(handle: u32, sample_count: usize) -> u32 {
    if sample_count > MAX_VOCAL_STAGING_SAMPLES {
        return u32::MAX;
    }
    with_vocal_slot(handle, |s| {
        let updated = s.tracker.push_samples(&s.input_staging[..sample_count]);
        u32::from(updated)
    })
    .unwrap_or(u32::MAX)
}

/// Return a pointer to the 12-element `f64` telemetry vector in linear memory.
#[wasm_bindgen]
pub fn vocal_worklet_telemetry_ptr(handle: u32) -> *const f64 {
    with_vocal_slot(handle, |s| s.tracker.telemetry().as_ptr()).unwrap_or(std::ptr::null())
}

/// Return the number of `f64` elements in the vocal telemetry vector (`12`).
#[wasm_bindgen]
pub fn vocal_worklet_telemetry_len() -> usize {
    VOCAL_TONING_TELEMETRY_LEN
}

/// Stateful streaming vocal toning and Bhramari humming biofeedback tracker for JS/TS.
#[wasm_bindgen]
pub struct WasmVocalToningTracker {
    inner: VocalToningTracker,
}

#[wasm_bindgen]
impl WasmVocalToningTracker {
    /// Construct a validated vocal toning tracker for `sample_rate_hz`, `target_hz`,
    /// and `lock_tolerance_cents`.
    #[wasm_bindgen(constructor)]
    pub fn new(
        sample_rate_hz: f64,
        target_hz: f64,
        lock_tolerance_cents: f64,
    ) -> Result<Self, JsValue> {
        let cfg = VocalToningConfig {
            target_hz,
            lock_tolerance_cents,
            ..VocalToningConfig::default_for_rate(sample_rate_hz)
        };
        let inner = VocalToningTracker::try_new(cfg).map_err(JsValue::from_str)?;
        Ok(Self { inner })
    }

    /// Update the user-selected target resonance frequency in hertz (`55..=600 Hz`).
    pub fn set_target_hz(&mut self, target_hz: f64) -> Result<(), JsValue> {
        self.inner
            .set_target_hz(target_hz)
            .map_err(JsValue::from_str)
    }

    /// Reset ring buffers and exhalation continuity strictly in place.
    pub fn reset(&mut self) {
        self.inner.reset();
    }

    /// Push a chunk of mono samples; returns `true` when at least one `20 ms` hop updated telemetry.
    pub fn push_samples(&mut self, samples: &[f64]) -> bool {
        self.inner.push_samples(samples)
    }

    /// Return the 12-element scalar telemetry vector matching the AudioWorklet ABI.
    pub fn telemetry(&self) -> Vec<f64> {
        self.inner.telemetry().to_vec()
    }
}

/// Analyse a complete mono PCM slice as a single vocal toning frame, returning the
/// 12-element scalar telemetry vector matching native Rust and PyO3.
#[wasm_bindgen]
pub fn wasm_analyze_vocal_toning_frame(
    samples: &[f64],
    sample_rate_hz: f64,
    target_hz: f64,
    lock_tolerance_cents: f64,
) -> Result<Vec<f64>, JsValue> {
    let cfg = VocalToningConfig {
        target_hz,
        lock_tolerance_cents,
        ..VocalToningConfig::default_for_rate(sample_rate_hz)
    };
    let snap = analyze_vocal_toning_frame(samples, &cfg).map_err(JsValue::from_str)?;
    Ok(snap.to_telemetry_array().to_vec())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn vocal_worklet_handle_lifecycle_and_pitch_lock() {
        assert_eq!(vocal_worklet_create(0.0, 136.1, 35.0), 0);
        assert_eq!(vocal_worklet_create(48_000.0, 30.0, 35.0), 0);
        assert_eq!(vocal_worklet_telemetry_len(), 12);
        assert_eq!(vocal_worklet_max_staging_samples(), 4_096);
        assert_eq!(vocal_worklet_destroy(0), 0);
        assert_eq!(vocal_worklet_process(99, 128), u32::MAX);

        let h = vocal_worklet_create(48_000.0, 130.0, 35.0);
        assert!(h > 0);
        assert_eq!(vocal_worklet_process(h, 5_000), u32::MAX);
        assert_eq!(vocal_worklet_set_target_hz(h, 40.0), 0);
        assert_eq!(vocal_worklet_set_target_hz(h, 65.0), 1);

        let sr = 48_000.0;
        let total = 19_200_usize;
        let mut saw_update = false;
        let mut offset = 0_usize;
        while offset < total {
            let chunk = (total - offset).min(128);
            with_vocal_slot(h, |s| {
                for (i, sample) in s.input_staging[..chunk].iter_mut().enumerate() {
                    let t = (offset + i) as f64 / sr;
                    let w = std::f64::consts::TAU * 65.0 * t;
                    *sample = 0.35 * w.sin() + 0.15 * (2.0 * w).sin();
                }
            })
            .expect("valid slot");
            if vocal_worklet_process(h, chunk) == 1 {
                saw_update = true;
            }
            offset += chunk;
        }
        assert!(saw_update);
        let telem = with_vocal_slot(h, |s| *s.tracker.telemetry()).expect("slot");
        assert!(
            (telem[0] - 65.0).abs() < 1.0,
            "65 Hz lock got {:.3}",
            telem[0]
        );
        assert_eq!(telem[1], 1.0);
        assert_eq!(telem[5], 1.0);
        assert!(telem[11] > 0.7);

        assert_eq!(vocal_worklet_reset(h), 1);
        assert_eq!(vocal_worklet_destroy(h), 1);
        assert_eq!(vocal_worklet_destroy(h), 0);
    }
}
