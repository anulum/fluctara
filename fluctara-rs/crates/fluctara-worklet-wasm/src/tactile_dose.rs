// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Sample-accurate tactile vibration-dose limiter for the AudioWorklet thread

//! Sample-accurate tactile vibration-dose limiter for the `AudioWorklet` thread.
//!
//! The tactile stem's last node before the transducer runs each render quantum through
//! [`tactile_dose_process`](crate::tactile_dose::tactile_dose_process). Each sample arrives with the listener's level, the safety scale
//! and the `-12 dBFS` ceiling already applied; it is added to the ISO 2631-1 / ISO 5349-1
//! [`VibrationDoseTracker`](fluctara_audio::VibrationDoseTracker) and then scaled by the dose taper, which is recomputed after every
//! sample and never rises.
//!
//! The tracker therefore counts the dose the stem would deliver without its own taper, an upper
//! bound on the dose it does deliver. Measuring before the taper keeps the taper out of its own
//! feedback: it falls to exactly `0` when that bound reaches the daily exposure limit value, so
//! the stem falls silent in finite time without the delivered dose ever exceeding the limit, and
//! stays silent for the life of the handle. Nothing is counted once the stem is silent. A cap
//! from the controller can lower the gain further, never raise it above the dose taper.

use std::cell::RefCell;

use fluctara_audio::{VibrationDoseConfig, VibrationDoseTracker, VibrationWeighting};
use wasm_bindgen::prelude::*;

/// Largest number of frames [`tactile_dose_process`] accepts per call.
pub const MAX_TACTILE_DOSE_FRAMES: usize = 1024;

/// Value [`tactile_dose_process`] returns when it refuses a call.
pub const TACTILE_DOSE_REFUSED: f64 = -1.0;

const MAX_TACTILE_DOSE_HANDLES: usize = 8;

struct TactileDoseSlot {
    tracker: VibrationDoseTracker,
    staging: Vec<f32>,
    taper: f64,
    cap: f64,
}

thread_local! {
    static TACTILE_DOSE_SLOTS: RefCell<Vec<Option<TactileDoseSlot>>> =
        const { RefCell::new(Vec::new()) };
}

fn decode_weighting(code: u32) -> Option<VibrationWeighting> {
    match code {
        0 => Some(VibrationWeighting::Iso2631Wk),
        1 => Some(VibrationWeighting::Iso2631Wd),
        2 => Some(VibrationWeighting::Iso5349Wh),
        _ => None,
    }
}

fn clamp_unit(value: f64) -> f64 {
    if value.is_finite() {
        value.clamp(0.0, 1.0)
    } else {
        0.0
    }
}

/// Run `f` on the live limiter `handle` (1-based; `0` maps past the table), or return `refused`.
///
/// No export calls another while the table is borrowed, so the borrow cannot fail.
fn with_dose_slot<T>(handle: u32, refused: T, f: impl FnOnce(&mut TactileDoseSlot) -> T) -> T {
    TACTILE_DOSE_SLOTS.with(|cell| {
        match cell
            .borrow_mut()
            .get_mut((handle as usize).wrapping_sub(1))
            .and_then(Option::as_mut)
        {
            Some(slot) => f(slot),
            None => refused,
        }
    })
}

/// Create a dose limiter at `sample_rate` Hz and return its 1-based handle, or `0` on refusal.
///
/// `weighting_code` selects ISO 2631-1 `W_k` (`0`), ISO 2631-1 `W_d` (`1`) or ISO 5349-1 `W_h`
/// (`2`). `calibration_m_s2_per_fs` is the measured transducer sensitivity in `m/s²` per full
/// scale, or exactly `0` for an uncalibrated transducer, whose dose is judged against the digital
/// proxy thresholds `proxy_eav_a8_fs < proxy_elv_a8_fs`. An unsupported sample rate, an unknown
/// weighting, a negative or non-finite sensitivity, invalid thresholds, or a full handle table
/// (`8` limiters) is refused.
#[wasm_bindgen]
pub fn tactile_dose_create(
    sample_rate: u32,
    weighting_code: u32,
    calibration_m_s2_per_fs: f64,
    proxy_eav_a8_fs: f64,
    proxy_elv_a8_fs: f64,
) -> u32 {
    let Some(weighting) = decode_weighting(weighting_code) else {
        return 0;
    };
    let config = VibrationDoseConfig {
        weighting,
        calibration_m_s2_per_fs: (calibration_m_s2_per_fs != 0.0)
            .then_some(calibration_m_s2_per_fs),
        proxy_eav_a8_fs,
        proxy_elv_a8_fs,
    };
    let Ok(tracker) = VibrationDoseTracker::try_new(sample_rate, config) else {
        return 0;
    };
    let slot = TactileDoseSlot {
        tracker,
        staging: vec![0.0_f32; MAX_TACTILE_DOSE_FRAMES],
        taper: 1.0,
        cap: 1.0,
    };
    TACTILE_DOSE_SLOTS.with(|cell| {
        let mut table = cell.borrow_mut();
        if let Some(index) = table.iter().position(Option::is_none) {
            table[index] = Some(slot);
            return (index + 1) as u32;
        }
        if table.len() >= MAX_TACTILE_DOSE_HANDLES {
            return 0;
        }
        table.push(Some(slot));
        table.len() as u32
    })
}

/// Release a dose limiter. Returns `1` if `handle` was live, `0` otherwise.
#[wasm_bindgen]
pub fn tactile_dose_destroy(handle: u32) -> u32 {
    TACTILE_DOSE_SLOTS.with(|cell| {
        cell.borrow_mut()
            .get_mut((handle as usize).wrapping_sub(1))
            .map_or(0, |entry| u32::from(entry.take().is_some()))
    })
}

/// Return the linear-memory address of the limiter's `1024`-frame `f32` staging buffer.
///
/// The worklet copies a render quantum in, calls [`tactile_dose_process`], and copies the
/// limited samples back out. Returns a null pointer for an unknown handle.
#[wasm_bindgen]
pub fn tactile_dose_staging_ptr(handle: u32) -> *mut f32 {
    with_dose_slot(handle, core::ptr::null_mut(), |slot| {
        slot.staging.as_mut_ptr()
    })
}

/// Cap the limiter's gain at `cap` in `[0, 1]`; a non-finite cap fails closed to `0`.
///
/// The applied gain is the lower of the cap and the dose taper. Returns `1` on success.
#[wasm_bindgen]
pub fn tactile_dose_set_cap(handle: u32, cap: f64) -> u32 {
    with_dose_slot(handle, 0, |slot| {
        slot.cap = clamp_unit(cap);
        1
    })
}

/// Limit `frames` staged samples in place and return the gain applied to the last of them.
///
/// Each sample is added to the dose, unless the taper is already `0`, and is then scaled by the
/// lower of the cap and the dose taper. The taper never rises. Returns [`TACTILE_DOSE_REFUSED`]
/// for an unknown handle or `frames` above [`MAX_TACTILE_DOSE_FRAMES`]; the caller then outputs
/// silence.
#[wasm_bindgen]
pub fn tactile_dose_process(handle: u32, frames: u32) -> f64 {
    let frames = frames as usize;
    if frames > MAX_TACTILE_DOSE_FRAMES {
        return TACTILE_DOSE_REFUSED;
    }
    with_dose_slot(handle, TACTILE_DOSE_REFUSED, |slot| {
        for sample in &mut slot.staging[..frames] {
            let input = if sample.is_finite() { *sample } else { 0.0 };
            if slot.taper > 0.0 {
                slot.tracker.ingest_sample(input);
                slot.taper = slot.taper.min(slot.tracker.current_taper_gain());
            }
            *sample = (f64::from(input) * slot.taper.min(slot.cap)) as f32;
        }
        slot.taper.min(slot.cap)
    })
}

/// Return the frames counted until the stem fell silent, or `-1` for an unknown handle.
#[wasm_bindgen]
pub fn tactile_dose_frames_processed(handle: u32) -> f64 {
    with_dose_slot(handle, -1.0, |slot| {
        slot.tracker.snapshot().frames_processed as f64
    })
}

/// Return the counted frequency-weighted 8-hour equivalent digital RMS, or `-1` for an unknown handle.
#[wasm_bindgen]
pub fn tactile_dose_weighted_a8_fs(handle: u32) -> f64 {
    with_dose_slot(handle, -1.0, |slot| slot.tracker.snapshot().weighted_a8_fs)
}

/// Return the calibrated `A(8)` in `m/s²`, `NaN` when uncalibrated, or `-1` for an unknown handle.
#[wasm_bindgen]
pub fn tactile_dose_estimated_a8_m_s2(handle: u32) -> f64 {
    with_dose_slot(handle, -1.0, |slot| {
        slot.tracker
            .snapshot()
            .estimated_a8_m_s2
            .unwrap_or(f64::NAN)
    })
}

/// Return the limiter's current dose taper in `[0, 1]`, or `-1` for an unknown handle.
#[wasm_bindgen]
pub fn tactile_dose_taper(handle: u32) -> f64 {
    with_dose_slot(handle, -1.0, |slot| slot.taper)
}

/// Return the exposure tier: `0` nominal, `1` tapering, `2` silenced at the limit, `3` unknown handle.
#[wasm_bindgen]
pub fn tactile_dose_status_code(handle: u32) -> u32 {
    with_dose_slot(handle, 3, |slot| {
        if slot.taper >= 1.0 {
            0
        } else if slot.taper > 0.0 {
            1
        } else {
            2
        }
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    const RATE: u32 = 48_000;

    /// Copy `samples` into the staging buffer, as the worklet does; `false` for an unknown handle.
    fn try_stage(handle: u32, samples: &[f32]) -> bool {
        with_dose_slot(handle, false, |slot| {
            slot.staging[..samples.len()].copy_from_slice(samples);
            true
        })
    }

    fn stage(handle: u32, samples: &[f32]) {
        assert!(!tactile_dose_staging_ptr(handle).is_null());
        assert!(try_stage(handle, samples));
    }

    /// Read back the staging buffer; empty for an unknown handle.
    fn staged(handle: u32, frames: usize) -> Vec<f32> {
        with_dose_slot(handle, Vec::new(), |slot| slot.staging[..frames].to_vec())
    }

    fn tone(frames: usize, start: usize, amplitude: f32) -> Vec<f32> {
        (0..frames)
            .map(|i| {
                let t = (start + i) as f32 / RATE as f32;
                amplitude * (core::f32::consts::TAU * 40.0 * t).sin()
            })
            .collect()
    }

    #[test]
    fn invalid_configurations_are_refused() {
        assert_eq!(tactile_dose_create(RATE, 3, 0.0, 0.05, 0.115), 0);
        assert_eq!(tactile_dose_create(1_000, 0, 0.0, 0.05, 0.115), 0);
        assert_eq!(tactile_dose_create(RATE, 0, -1.0, 0.05, 0.115), 0);
        assert_eq!(tactile_dose_create(RATE, 0, f64::NAN, 0.05, 0.115), 0);
        assert_eq!(tactile_dose_create(RATE, 0, 0.0, 0.2, 0.1), 0);
    }

    #[test]
    fn unknown_handles_are_refused_everywhere() {
        for handle in [0, 9_999] {
            assert!(tactile_dose_staging_ptr(handle).is_null());
            assert_eq!(tactile_dose_set_cap(handle, 0.5), 0);
            assert_eq!(tactile_dose_process(handle, 128), TACTILE_DOSE_REFUSED);
            assert_eq!(tactile_dose_frames_processed(handle), -1.0);
            assert_eq!(tactile_dose_weighted_a8_fs(handle), -1.0);
            assert_eq!(tactile_dose_estimated_a8_m_s2(handle), -1.0);
            assert_eq!(tactile_dose_taper(handle), -1.0);
            assert_eq!(tactile_dose_status_code(handle), 3);
            assert_eq!(tactile_dose_destroy(handle), 0);
            assert!(!try_stage(handle, &[0.5]));
            assert!(staged(handle, 1).is_empty());
        }
    }

    #[test]
    fn handles_are_reused_and_the_table_is_bounded() {
        let handles: Vec<u32> = (0..MAX_TACTILE_DOSE_HANDLES)
            .map(|_| tactile_dose_create(RATE, 0, 0.0, 0.05, 0.115))
            .collect();
        assert!(handles.iter().all(|&h| h != 0));
        assert_eq!(tactile_dose_create(RATE, 0, 0.0, 0.05, 0.115), 0);
        assert_eq!(tactile_dose_destroy(handles[2]), 1);
        assert_eq!(tactile_dose_destroy(handles[2]), 0);
        assert_eq!(tactile_dose_create(RATE, 1, 0.0, 0.05, 0.115), handles[2]);
        for handle in handles {
            tactile_dose_destroy(handle);
        }
    }

    #[test]
    fn too_many_frames_are_refused_and_leave_the_dose_alone() {
        let handle = tactile_dose_create(RATE, 2, 0.0, 0.05, 0.115);
        let frames = u32::try_from(MAX_TACTILE_DOSE_FRAMES + 1).unwrap();
        assert_eq!(tactile_dose_process(handle, frames), TACTILE_DOSE_REFUSED);
        assert_eq!(tactile_dose_frames_processed(handle), 0.0);
        assert_eq!(tactile_dose_status_code(handle), 0);
        assert!(tactile_dose_estimated_a8_m_s2(handle).is_nan());
        tactile_dose_destroy(handle);
    }

    #[test]
    fn output_tapers_monotonically_to_silence_at_the_limit() {
        // Thresholds low enough for a loud 40 Hz tone to cross both within seconds.
        let handle = tactile_dose_create(RATE, 0, 0.0, 0.001, 0.002);
        let mut previous = 1.0;
        let mut statuses = Vec::new();
        let mut start = 0;
        while tactile_dose_status_code(handle) != 2 {
            let input = tone(128, start, 0.25);
            stage(handle, &input);
            let gain = tactile_dose_process(handle, 128);
            assert!(gain <= previous && (0.0..=1.0).contains(&gain));
            let output = staged(handle, 128);
            for (out, inp) in output.iter().zip(&input) {
                assert!(out.abs() <= inp.abs() + f32::EPSILON);
            }
            previous = gain;
            statuses.push(tactile_dose_status_code(handle));
            start += 128;
            assert!(start < RATE as usize * 120, "the limit was never reached");
        }
        assert!(statuses.contains(&1));
        assert_eq!(tactile_dose_taper(handle), 0.0);
        stage(handle, &tone(128, start, 0.25));
        assert_eq!(tactile_dose_process(handle, 128), 0.0);
        assert!(staged(handle, 128).iter().all(|&s| s == 0.0));
        let counted = tactile_dose_frames_processed(handle);
        assert!(counted > 0.0 && counted <= start as f64);
        let dose = tactile_dose_weighted_a8_fs(handle);
        assert!(
            (0.002..0.002_001).contains(&dose),
            "the count stops at the limit: {dose}"
        );
        tactile_dose_destroy(handle);
    }

    #[test]
    fn the_cap_lowers_the_gain_but_never_raises_it_past_the_taper() {
        let handle = tactile_dose_create(RATE, 0, 2.0, 0.05, 0.115);
        assert_eq!(tactile_dose_set_cap(handle, 0.5), 1);
        let input = tone(64, 0, 0.1);
        stage(handle, &input);
        assert_eq!(tactile_dose_process(handle, 64), 0.5);
        for (out, inp) in staged(handle, 64).iter().zip(&input) {
            assert_eq!(*out, (f64::from(*inp) * 0.5) as f32);
        }
        assert_eq!(tactile_dose_set_cap(handle, f64::INFINITY), 1);
        stage(handle, &input);
        assert_eq!(tactile_dose_process(handle, 64), 0.0);
        assert!(staged(handle, 64).iter().all(|&s| s == 0.0));
        assert_eq!(tactile_dose_set_cap(handle, 3.0), 1);
        stage(handle, &input);
        assert_eq!(tactile_dose_process(handle, 64), 1.0);
        assert!(tactile_dose_estimated_a8_m_s2(handle) > 0.0);
        tactile_dose_destroy(handle);
    }

    #[test]
    fn non_finite_input_is_delivered_as_silence() {
        let handle = tactile_dose_create(RATE, 1, 0.0, 0.05, 0.115);
        stage(handle, &[f32::NAN, f32::INFINITY, 0.1]);
        assert_eq!(tactile_dose_process(handle, 3), 1.0);
        assert_eq!(staged(handle, 3), vec![0.0, 0.0, 0.1]);
        tactile_dose_destroy(handle);
    }
}
