// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Sensor projection and artifact cleaning

//! Sensor projection and artifact cleaning for WebAssembly hosts.

use fluctara_signal::{
    ArtifactBlockScratch, ArtifactCleaningMode, ArtifactPipeline, ArtifactPipelineConfig,
    ImuCancellerMode, MainsLineMode, SensorProjector,
};
use wasm_bindgen::prelude::*;

/// Browser-facing WebAssembly wrapper for [`SensorProjector`].
///
/// Executes the identical `libm` causal complex baseband quadrature demodulator,
/// 2nd-order Costas PLL, and cardiac inter-beat-interval phase interpolator over
/// `fluctara.frame.v1` JSON frames as native `fluctara-signal` and PyO3
/// `RustSensorProjector`. Projected observables are mathematical DSP states, not
/// clinical measurements.
#[wasm_bindgen]
pub struct WasmSensorProjector {
    inner: SensorProjector,
}

impl Default for WasmSensorProjector {
    fn default() -> Self {
        Self::new()
    }
}

#[wasm_bindgen]
impl WasmSensorProjector {
    /// Construct an empty [`WasmSensorProjector`] with no active streams.
    #[wasm_bindgen(constructor)]
    pub fn new() -> Self {
        console_error_panic_hook::set_once();
        Self {
            inner: SensorProjector::new(),
        }
    }

    /// Configure causal phase-extraction parameters from a JSON `ChannelProjectionConfig` object.
    pub fn configure_channel(
        &mut self,
        stream_id: &str,
        channel_index: u16,
        config_json: &str,
    ) -> Result<(), JsValue> {
        self.inner
            .configure_channel_json(stream_id, channel_index, config_json)
            .map_err(|e| JsValue::from_str(&e.to_string()))
    }

    /// Validate and project one `fluctara.frame.v1` `SignalFrame` JSON string.
    pub fn ingest_frame_json(&mut self, frame_json: &str) -> Result<JsValue, JsValue> {
        let res = self
            .inner
            .ingest_frame_json(frame_json)
            .map_err(|e| JsValue::from_str(&e.to_string()))?;
        serde_wasm_bindgen::to_value(&res)
            .map_err(|_| JsValue::from_str("projection result serialisation failed"))
    }

    /// Hot-unplug `stream_id` and return zero-quality Kuramoto slot updates.
    pub fn unplug_stream(&mut self, stream_id: &str) -> Result<JsValue, JsValue> {
        let updates = self.inner.unplug_stream(stream_id);
        serde_wasm_bindgen::to_value(&updates)
            .map_err(|_| JsValue::from_str("unplug update serialisation failed"))
    }

    /// Return the count of currently active sensor streams.
    pub fn active_stream_count(&self) -> usize {
        self.inner.active_stream_count()
    }

    /// Return Tier-3 empirical `PLV` and `wPLI` shrinkage pairs across active channels.
    pub fn empirical_shrinkage_pairs(&self) -> Result<JsValue, JsValue> {
        let pairs = self.inner.empirical_shrinkage_pairs();
        serde_wasm_bindgen::to_value(&pairs)
            .map_err(|_| JsValue::from_str("shrinkage summary serialisation failed"))
    }

    /// Clear all active stream states and empirical shrinkage accumulators.
    pub fn reset(&mut self) {
        self.inner.reset();
    }
}

/// Browser-facing WebAssembly wrapper for [`ArtifactPipeline`] (Online ASR `>= 8 ch` + 4-ch
/// micro-veto fallback, IMU-referenced RLS/NLMS motion canceller, and adaptive 50/60 Hz notch).
///
/// Uses a lean numeric/typed-array ABI (zero JSON/serde runtime overhead) backed by preallocated
/// [`ArtifactBlockScratch`] telemetry and the exact pure-`libm` mathematics of native
/// `fluctara-signal` and PyO3 `RustArtifactPipeline`. Outputs are signal-conditioning estimates
/// and artefact flags, not clinical EEG interpretation or diagnostic determinations.
#[wasm_bindgen]
pub struct WasmArtifactPipeline {
    inner: ArtifactPipeline,
    scratch: ArtifactBlockScratch,
}

#[wasm_bindgen]
impl WasmArtifactPipeline {
    /// Construct a validated default [`WasmArtifactPipeline`] for `n_channels` EEG and
    /// `imu_axes` synchronised IMU channels at `sample_rate_hz` Hz (`imu_mode`: `0=rls`, `1=nlms`;
    /// `mains_mode`: `0=auto`, `1=off`, `2=50hz`, `3=60hz`).
    #[wasm_bindgen(constructor)]
    pub fn new(
        sample_rate_hz: f64,
        n_channels: usize,
        imu_axes: usize,
        imu_mode: u8,
        mains_mode: u8,
    ) -> Result<Self, JsValue> {
        console_error_panic_hook::set_once();
        let mut cfg = ArtifactPipelineConfig::default_for(sample_rate_hz, n_channels, imu_axes)
            .map_err(|e| JsValue::from_str(&e.to_string()))?;
        cfg.imu_mode = match imu_mode {
            0 => ImuCancellerMode::Rls,
            1 => ImuCancellerMode::Nlms,
            _ => return Err(JsValue::from_str("imu_mode must be 0 (rls) or 1 (nlms)")),
        };
        cfg.mains_mode = match mains_mode {
            0 => MainsLineMode::Auto50Or60Hz,
            1 => MainsLineMode::Off,
            2 => MainsLineMode::Fixed50Hz,
            3 => MainsLineMode::Fixed60Hz,
            _ => {
                return Err(JsValue::from_str(
                    "mains_mode must be 0 (auto), 1 (off), 2 (50hz), or 3 (60hz)",
                ));
            }
        };
        let inner = ArtifactPipeline::new(cfg).map_err(|e| JsValue::from_str(&e.to_string()))?;
        Ok(Self {
            inner,
            scratch: ArtifactBlockScratch::new(n_channels),
        })
    }

    /// Construct a validated default [`WasmArtifactPipeline`] (`rls` + `auto` 50/60 Hz notch).
    pub fn default_for(
        sample_rate_hz: f64,
        n_channels: usize,
        imu_axes: usize,
    ) -> Result<Self, JsValue> {
        Self::new(sample_rate_hz, n_channels, imu_axes, 0, 0)
    }

    /// Return the currently active spatial cleaning mode (`"online_asr"` or `"channel_micro_veto_fallback"`).
    pub fn active_mode(&self) -> String {
        match self.inner.active_mode() {
            ArtifactCleaningMode::OnlineAsr => "online_asr".to_string(),
            ArtifactCleaningMode::ChannelMicroVetoFallback => {
                "channel_micro_veto_fallback".to_string()
            }
        }
    }

    /// Return whether Online ASR calibration is loaded (`n_channels >= 8`).
    pub fn is_asr_calibrated(&self) -> bool {
        self.inner.is_asr_calibrated()
    }

    /// Return the locked mains notch frequency (`50.0`, `60.0`, or `NaN` when unlocked/off).
    pub fn active_mains_hz(&self) -> f64 {
        self.inner.active_mains_hz().unwrap_or(f64::NAN)
    }

    /// Calibrate Online ASR from a channel-major flat baseline buffer (`n_channels * n_samples`).
    pub fn calibrate_asr_flat(
        &mut self,
        baseline_flat: &[f64],
        n_samples: usize,
    ) -> Result<(), JsValue> {
        let n_ch = self.inner.config().n_channels;
        if n_samples == 0 || baseline_flat.len() != n_ch.saturating_mul(n_samples) {
            return Err(JsValue::from_str("baseline_flat shape mismatch"));
        }
        let slices: Vec<&[f64]> = baseline_flat.chunks_exact(n_samples).collect();
        self.inner
            .calibrate_asr(&slices)
            .map_err(|e| JsValue::from_str(&e.to_string()))
    }

    /// Clean a channel-major EEG block (`n_channels * n_samples`) with optional channel-major
    /// IMU reference (`imu_axes * n_samples`), returning the cleaned channel-major `Float64Array`
    /// and updating the zero-allocation telemetry accessors (`last_*`).
    ///
    /// On error (shape mismatch or non-finite samples), resets telemetry fail-closed with
    /// `last_block_vetoed() == true` so callers that catch the error never inspect stale data
    /// from an earlier clean block.
    pub fn process_block_flat(
        &mut self,
        eeg_flat: &[f64],
        n_samples: usize,
        imu_flat: Option<Vec<f64>>,
    ) -> Result<Vec<f64>, JsValue> {
        let n_ch = self.inner.config().n_channels;
        let imu_axes = self.inner.config().imu_axes;
        let fail_closed =
            |scratch: &mut ArtifactBlockScratch, mode: ArtifactCleaningMode, mains: Option<f64>| {
                scratch.mode = mode;
                scratch.asr_rejected_components = 0;
                scratch.active_mains_hz = mains;
                scratch.imu_cancelled_rms = 0.0;
                scratch.channel_peak_to_peak.fill(0.0);
                scratch.channel_excess_kurtosis.fill(0.0);
                scratch.channel_emg_ratio.fill(0.0);
                scratch.micro_veto_channels.fill(true);
                scratch.block_vetoed = true;
            };
        if n_samples == 0 || eeg_flat.len() != n_ch.saturating_mul(n_samples) {
            fail_closed(
                &mut self.scratch,
                self.inner.active_mode(),
                self.inner.active_mains_hz(),
            );
            return Err(JsValue::from_str("eeg_flat shape mismatch"));
        }
        if let Some(ref imu_buf) = imu_flat
            && imu_axes > 0
            && imu_buf.len() != imu_axes.saturating_mul(n_samples)
        {
            fail_closed(
                &mut self.scratch,
                self.inner.active_mode(),
                self.inner.active_mains_hz(),
            );
            return Err(JsValue::from_str("imu_flat shape mismatch"));
        }
        let mut cleaned_flat = eeg_flat.to_vec();
        let mut eeg_slices: Vec<&mut [f64]> = cleaned_flat.chunks_exact_mut(n_samples).collect();
        let imu_slices: Option<Vec<&[f64]>> = imu_flat.as_deref().and_then(|buf| {
            if imu_axes > 0 {
                Some(buf.chunks_exact(n_samples).collect())
            } else {
                None
            }
        });
        if let Err(err) =
            self.inner
                .process_block_into(&mut eeg_slices, imu_slices.as_deref(), &mut self.scratch)
        {
            fail_closed(
                &mut self.scratch,
                self.inner.active_mode(),
                self.inner.active_mains_hz(),
            );
            return Err(JsValue::from_str(&err.to_string()));
        }
        Ok(cleaned_flat)
    }

    /// Return the spatial cleaning mode of the latest processed block (`"online_asr"` or `"channel_micro_veto_fallback"`).
    pub fn last_mode(&self) -> String {
        match self.scratch.mode {
            ArtifactCleaningMode::OnlineAsr => "online_asr".to_string(),
            ArtifactCleaningMode::ChannelMicroVetoFallback => {
                "channel_micro_veto_fallback".to_string()
            }
        }
    }

    /// Return the number of ASR components reconstructed in the latest block.
    pub fn last_asr_rejected_components(&self) -> usize {
        self.scratch.asr_rejected_components
    }

    /// Return the locked mains frequency from the latest block (`50.0`, `60.0`, or `NaN`).
    pub fn last_active_mains_hz(&self) -> f64 {
        self.scratch.active_mains_hz.unwrap_or(f64::NAN)
    }

    /// Return the mean IMU-cancelled RMS ($\mu\text{V}$) from the latest block.
    pub fn last_imu_cancelled_rms(&self) -> f64 {
        self.scratch.imu_cancelled_rms
    }

    /// Return whether the latest block triggered micro-veto or full-rank ASR rejection.
    pub fn last_block_vetoed(&self) -> bool {
        self.scratch.block_vetoed
    }

    /// Return a bitmask (`bit ch == 1` iff channel `ch` triggered micro-veto) for up to 32 channels.
    pub fn last_micro_veto_mask(&self) -> u32 {
        let mut mask = 0_u32;
        for (idx, &vetoed) in self.scratch.micro_veto_channels.iter().enumerate() {
            if vetoed && idx < 32 {
                mask |= 1_u32 << idx;
            }
        }
        mask
    }

    /// Reset notch, IMU adaptive weights, and ASR crossfade state while retaining calibration.
    pub fn reset(&mut self) {
        self.inner.reset_runtime();
    }
}

#[cfg(test)]
mod tests;
