// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Acoustic loopback qualification and numeric handles

//! Acoustic loopback qualification and numeric handles for WebAssembly hosts.

use fluctara_signal::{
    LoopbackProbeConfig, LoopbackProbeKind, LoopbackProbePlan, LoopbackReportMeta,
    analyze_loopback_bundle_from_meta_json, analyze_loopback_capture_f32,
    build_loopback_bundle_json, build_loopback_probe,
};
use wasm_bindgen::prelude::*;

/// Browser-facing WebAssembly wrapper for guided 3-second acoustic round-trip loopback qualification.
///
/// Generates a `<= -20 dBFS` complementary Golay (`L = 2048`) or 11-stage MLS (`L = 2047`)
/// stimulus and correlates the recorded microphone capture to estimate the conservative
/// round-trip (output + input) upper bound on audio output latency. Outputs are user-attested
/// client timing estimates, never hardware cryptographic attestation or clinical instrumentation.
#[wasm_bindgen]
pub struct WasmLoopbackQualifier {
    plan: LoopbackProbePlan,
}

#[wasm_bindgen]
impl WasmLoopbackQualifier {
    /// Construct a loopback qualifier for `sample_rate_hz`, `probe_kind` (`"golay_pair_2048"` or
    /// `"mls_2047"`), peak `amplitude` (`<= 0.1` / `-20 dBFS`), and `repeats` (`1..=5`).
    #[wasm_bindgen(constructor)]
    pub fn new(
        sample_rate_hz: u32,
        probe_kind: &str,
        amplitude: f64,
        repeats: usize,
    ) -> Result<WasmLoopbackQualifier, JsValue> {
        console_error_panic_hook::set_once();
        let kind = LoopbackProbeKind::from_wire(probe_kind)
            .map_err(|e| JsValue::from_str(&e.to_string()))?;
        let config = LoopbackProbeConfig {
            probe_kind: kind,
            sample_rate_hz,
            amplitude,
            repeats,
        };
        let plan = build_loopback_probe(config).map_err(|e| JsValue::from_str(&e.to_string()))?;
        Ok(Self { plan })
    }

    /// Return the bounded `<= -20 dBFS` mono playback stimulus as a `Float32Array`.
    pub fn probe_samples(&self) -> js_sys::Float32Array {
        js_sys::Float32Array::from(self.plan.samples.as_slice())
    }

    /// Return the required total microphone capture length in samples.
    pub fn total_capture_samples(&self) -> usize {
        self.plan.total_capture_samples
    }

    /// Return the total guided capture duration in seconds.
    pub fn duration_s(&self) -> f64 {
        self.plan.duration_s
    }

    /// Return the configured sample rate in hertz.
    pub fn sample_rate_hz(&self) -> u32 {
        self.plan.config.sample_rate_hz
    }

    /// Correlate a recorded mono `Float32Array` capture and return the qualification result object.
    pub fn analyze_capture(&self, recorded: &[f32]) -> Result<JsValue, JsValue> {
        let res = analyze_loopback_capture_f32(self.plan.config, recorded)
            .map_err(|e| JsValue::from_str(&e.to_string()))?;
        serde_wasm_bindgen::to_value(&res)
            .map_err(|_| JsValue::from_str("loopback qualification serialisation failed"))
    }

    /// Correlate a recorded mono `Float32Array` capture and return a JSON bundle containing
    /// both `result` and the canonical SHA-256-bound `timing_report` (`fluctara.timing-qualification.v1`).
    pub fn analyze_and_build_bundle_json(
        &self,
        recorded: &[f32],
        output_device_label: &str,
        observed_at_utc: &str,
        expires_at_utc: &str,
        environment_tag: &str,
    ) -> Result<String, JsValue> {
        let meta = LoopbackReportMeta {
            output_device_label: output_device_label.to_string(),
            observed_at_utc: observed_at_utc.to_string(),
            expires_at_utc: expires_at_utc.to_string(),
            environment_tag: environment_tag.to_string(),
        };
        build_loopback_bundle_json(self.plan.config, recorded, &meta)
            .map_err(|e| JsValue::from_str(&e.to_string()))
    }
}

/// Maximum concurrent numeric-handle loopback qualification slots in WASM linear memory.
const MAX_LOOPBACK_HANDLES: usize = 16;

/// Maximum UTF-8 metadata JSON payload bytes staged for one loopback qualification analysis.
const MAX_LOOPBACK_META_BYTES: usize = 4096;

struct LoopbackArenaSlot {
    plan: LoopbackProbePlan,
    capture_buf: Vec<f32>,
    meta_buf: Vec<u8>,
    bundle_buf: Vec<u8>,
}

static LOOPBACK_SLOTS: std::sync::LazyLock<std::sync::Mutex<Vec<Option<LoopbackArenaSlot>>>> =
    std::sync::LazyLock::new(|| std::sync::Mutex::new(Vec::new()));

fn with_loopback_slot<R>(handle: u32, f: impl FnOnce(&LoopbackArenaSlot) -> R) -> Option<R> {
    if handle == 0 {
        return None;
    }
    let table = LOOPBACK_SLOTS.lock().ok()?;
    let slot = table.get((handle - 1) as usize)?.as_ref()?;
    Some(f(slot))
}

fn with_loopback_slot_mut<R>(
    handle: u32,
    f: impl FnOnce(&mut LoopbackArenaSlot) -> R,
) -> Option<R> {
    if handle == 0 {
        return None;
    }
    let mut table = LOOPBACK_SLOTS.lock().ok()?;
    let slot = table.get_mut((handle - 1) as usize)?.as_mut()?;
    Some(f(slot))
}

/// Allocate a guided acoustic loopback qualifier slot in WASM linear memory for direct
/// `WebAssembly.Instance` execution without JS glue.
///
/// `probe_kind_code`: `0` for `golay_pair_2048`, `1` for `mls_2047`. Returns a 1-based handle
/// (`1..=16`) on success, or `0` when parameters or handle capacity are invalid.
#[wasm_bindgen]
pub fn loopback_qual_create(
    sample_rate_hz: u32,
    probe_kind_code: u32,
    amplitude: f64,
    repeats: u32,
) -> u32 {
    let probe_kind = match probe_kind_code {
        0 => LoopbackProbeKind::GolayPair2048,
        1 => LoopbackProbeKind::Mls2047,
        _ => return 0,
    };
    let config = LoopbackProbeConfig {
        probe_kind,
        sample_rate_hz,
        amplitude,
        repeats: repeats as usize,
    };
    let Ok(plan) = build_loopback_probe(config) else {
        return 0;
    };
    let capture_buf = vec![0.0_f32; plan.total_capture_samples];
    let slot = LoopbackArenaSlot {
        plan,
        capture_buf,
        meta_buf: vec![0_u8; MAX_LOOPBACK_META_BYTES],
        bundle_buf: Vec::new(),
    };
    let Ok(mut table) = LOOPBACK_SLOTS.lock() else {
        return 0;
    };
    for (idx, entry) in table.iter_mut().enumerate() {
        if entry.is_none() {
            *entry = Some(slot);
            return (idx + 1) as u32;
        }
    }
    if table.len() >= MAX_LOOPBACK_HANDLES {
        return 0;
    }
    table.push(Some(slot));
    table.len() as u32
}

/// Release a previously created loopback qualification handle. Returns `1` if freed, `0` otherwise.
#[wasm_bindgen]
pub fn loopback_qual_destroy(handle: u32) -> u32 {
    if handle == 0 {
        return 0;
    }
    let Ok(mut table) = LOOPBACK_SLOTS.lock() else {
        return 0;
    };
    let Some(entry) = table.get_mut((handle - 1) as usize) else {
        return 0;
    };
    u32::from(entry.take().is_some())
}

/// Byte pointer in WASM linear memory to the generated `f32` loopback probe stimulus.
#[wasm_bindgen]
pub fn loopback_qual_probe_ptr(handle: u32) -> u32 {
    with_loopback_slot(handle, |s| s.plan.samples.as_ptr() as usize as u32).unwrap_or(0)
}

/// Sample count of the generated `f32` loopback probe stimulus.
#[wasm_bindgen]
pub fn loopback_qual_probe_len(handle: u32) -> u32 {
    with_loopback_slot(handle, |s| s.plan.samples.len() as u32).unwrap_or(0)
}

/// Byte pointer in WASM linear memory to the preallocated `f32` capture staging buffer.
#[wasm_bindgen]
pub fn loopback_qual_capture_ptr(handle: u32) -> u32 {
    with_loopback_slot_mut(handle, |s| s.capture_buf.as_mut_ptr() as usize as u32).unwrap_or(0)
}

/// Required capture staging buffer length in `f32` samples.
#[wasm_bindgen]
pub fn loopback_qual_capture_len(handle: u32) -> u32 {
    with_loopback_slot(handle, |s| s.capture_buf.len() as u32).unwrap_or(0)
}

/// Byte pointer in WASM linear memory to the UTF-8 metadata JSON staging buffer.
#[wasm_bindgen]
pub fn loopback_qual_meta_ptr(handle: u32) -> u32 {
    with_loopback_slot_mut(handle, |s| s.meta_buf.as_mut_ptr() as usize as u32).unwrap_or(0)
}

/// Capacity in bytes of the UTF-8 metadata JSON staging buffer.
#[wasm_bindgen]
pub fn loopback_qual_meta_cap(handle: u32) -> u32 {
    with_loopback_slot(handle, |s| s.meta_buf.len() as u32).unwrap_or(0)
}

/// Run Golay/MLS correlation and canonical timing-report generation on staged buffers.
///
/// Returns `1` on success (bundle JSON readable via [`loopback_qual_bundle_ptr`] and
/// [`loopback_qual_bundle_len`]), or `0` on failure (error message written to bundle buffer).
#[wasm_bindgen]
pub fn loopback_qual_analyze(handle: u32, capture_len: u32, meta_len: u32) -> u32 {
    with_loopback_slot_mut(handle, |s| {
        let cap_n = (capture_len as usize).min(s.capture_buf.len());
        let meta_n = (meta_len as usize).min(s.meta_buf.len());
        match analyze_loopback_bundle_from_meta_json(
            s.plan.config,
            &s.capture_buf[..cap_n],
            &s.meta_buf[..meta_n],
        ) {
            Ok(json) => {
                s.bundle_buf = json.into_bytes();
                1
            }
            Err(err) => {
                s.bundle_buf = err.to_string().into_bytes();
                0
            }
        }
    })
    .unwrap_or(0)
}

/// Byte pointer in WASM linear memory to the last UTF-8 bundle JSON or error message.
#[wasm_bindgen]
pub fn loopback_qual_bundle_ptr(handle: u32) -> u32 {
    with_loopback_slot(handle, |s| s.bundle_buf.as_ptr() as usize as u32).unwrap_or(0)
}

/// Byte length of the last UTF-8 bundle JSON or error message.
#[wasm_bindgen]
pub fn loopback_qual_bundle_len(handle: u32) -> u32 {
    with_loopback_slot(handle, |s| s.bundle_buf.len() as u32).unwrap_or(0)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn wasm_loopback_numeric_handle_lifecycle_works() {
        assert_eq!(loopback_qual_create(8_000, 0, 0.1, 3), 0);
        assert_eq!(loopback_qual_create(48_000, 9, 0.1, 3), 0);
        assert_eq!(loopback_qual_create(48_000, 0, 0.5, 3), 0);
        let h = loopback_qual_create(48_000, 0, 0.1, 3);
        assert!(h > 0);
        assert!(loopback_qual_probe_len(h) > 0);
        assert!(loopback_qual_capture_len(h) >= loopback_qual_probe_len(h));
        assert_eq!(loopback_qual_meta_cap(h), MAX_LOOPBACK_META_BYTES as u32);
        // Empty capture + empty metadata fails cleanly with 0 and writes diagnostic bytes.
        assert_eq!(loopback_qual_analyze(h, 10, 0), 0);
        assert!(loopback_qual_bundle_len(h) > 0);
        assert_eq!(loopback_qual_destroy(h), 1);
        assert_eq!(loopback_qual_destroy(h), 0);
    }

    #[test]
    fn the_qualifier_measures_the_delay_of_a_recorded_probe() {
        for (kind, name) in [
            (LoopbackProbeKind::GolayPair2048, "golay_pair_2048"),
            (LoopbackProbeKind::Mls2047, "mls_2047"),
        ] {
            let qualifier = WasmLoopbackQualifier::new(48_000, name, 0.1, 3).expect("valid probe");
            let plan = build_loopback_probe(LoopbackProbeConfig {
                probe_kind: kind,
                sample_rate_hz: 48_000,
                amplitude: 0.1,
                repeats: 3,
            })
            .expect("valid probe");
            let total = qualifier.total_capture_samples();
            assert_eq!(total, plan.total_capture_samples);
            assert_eq!(qualifier.sample_rate_hz(), 48_000);
            assert_eq!(qualifier.duration_s(), plan.duration_s);

            // The microphone hears the probe 696 samples (14.5 ms) later and quieter.
            let mut recorded = vec![0.0_f32; total];
            for (heard, played) in recorded[696..].iter_mut().zip(&plan.samples) {
                *heard = 0.8 * played;
            }
            let bundle = qualifier
                .analyze_and_build_bundle_json(
                    &recorded,
                    "Wired headphones",
                    "2026-12-25T08:00:00Z",
                    "2027-01-25T08:00:00Z",
                    "browser-audio-loopback",
                )
                .expect("a clean capture is analysed");
            let measured = bundle
                .split_once(r#""round_trip_latency_ms":"#)
                .and_then(|(_, rest)| rest.split([',', '}']).next())
                .and_then(|number| number.parse::<f64>().ok())
                .expect("the bundle names the latency");
            assert!((measured - 14.5).abs() < 0.1, "{name}: {measured} ms");
        }
    }
}
