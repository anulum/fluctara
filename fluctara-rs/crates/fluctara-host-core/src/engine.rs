// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Safe Rust Host Core Wrappers Shared by C ABI and UniFFI

//! Safe Rust engine wrappers shared identically by the versioned C ABI and UniFFI surfaces.
//!
//! Every DSP, closed-loop, and signal-conditioning algorithm delegates directly to the canonical
//! workspace crates (`fluctara-dsp-core`, `fluctara-audio`, `fluctara-closedloop`, and
//! `fluctara-signal`) with the exact same parameter-smoothing and numeric conventions as
//! `fluctara-wasm`, guaranteeing bit-exact parity across native hosts and browser WebAssembly.

#![forbid(unsafe_code)]

use fluctara_audio::{LookaheadTruePeakLimiter, StatefulAudioSynthesizer, SymmetricDcBlocker};
use fluctara_closedloop::{
    AudioRouteLatencyProfile, CLOSEDLOOP_TELEMETRY_LEN, ClosedLoopActuationMode,
    ClosedLoopAudioEngine,
};
use fluctara_signal::{
    ArtifactBlockScratch, ArtifactCleaningMode, ArtifactPipeline, ArtifactPipelineConfig,
    ImuCancellerMode, MainsLineMode, RealtimeQualityFlag, SspeConfig, SspePhaseForecast,
    SspePhaseForecaster, SspeScaleMode,
};
use thiserror::Error;

/// Semantic major ABI version exported across C and UniFFI host contracts.
pub const HOST_ABI_VERSION: u32 = 1;

/// Caller-safe errors returned by native host engine operations.
#[derive(Debug, Error, Clone, PartialEq, Eq)]
pub enum HostCoreError {
    /// One or more caller arguments failed validation.
    #[error("{0}")]
    InvalidArgument(String),
    /// An underlying DSP, closed-loop, or signal engine refused the operation.
    #[error("{0}")]
    EngineRefusal(String),
}

/// Decode a numeric quality flag (`0 = Normal`, `1 = Warning`, other `= Invalid`).
pub fn decode_quality_flag(code: u32) -> RealtimeQualityFlag {
    match code {
        0 => RealtimeQualityFlag::Normal,
        1 => RealtimeQualityFlag::Warning,
        _ => RealtimeQualityFlag::Invalid,
    }
}

/// Stateful phase-continuous binaural and isochronic DSP synthesizer with 12 ms zipper-free glides.
///
/// Delegates all oscillator and parameter-ramp state directly to [`StatefulAudioSynthesizer`]
/// in `fluctara-audio`, sharing one canonical implementation with `fluctara-wasm`.
pub struct CoreAudioSynthesizer {
    inner: StatefulAudioSynthesizer,
}

impl CoreAudioSynthesizer {
    /// Construct a validated synthesizer bound to `sample_rate_hz` (`8_000..=384_000`).
    pub fn new(sample_rate_hz: u32) -> Result<Self, HostCoreError> {
        if !(8_000..=384_000).contains(&sample_rate_hz) {
            return Err(HostCoreError::InvalidArgument(
                "sample_rate_hz must be in 8000..=384000".to_string(),
            ));
        }
        Ok(Self {
            inner: StatefulAudioSynthesizer::new(sample_rate_hz),
        })
    }

    /// Return the configured sample rate in hertz.
    pub fn sample_rate(&self) -> u32 {
        self.inner.sample_rate()
    }

    /// Reset all oscillator phases and parameter smoothers to time zero.
    pub fn reset(&mut self) {
        self.inner.reset();
    }

    /// Generate `num_frames` of phase-continuous interleaved stereo binaural PCM (`L, R, …`).
    ///
    /// Zero frames is a strict state-preserving no-op matching `fluctara-wasm`.
    pub fn generate_binaural_into(
        &mut self,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f32,
        out_interleaved: &mut [f32],
    ) -> Result<(), HostCoreError> {
        self.inner
            .generate_binaural_into(carrier_hz, beat_hz, amplitude, out_interleaved)
            .map_err(|msg| HostCoreError::InvalidArgument(msg.to_string()))
    }

    /// Generate `num_frames` of phase-continuous mono isochronic PCM.
    ///
    /// Zero frames is a strict state-preserving no-op matching `fluctara-wasm`.
    pub fn generate_isochronic_into(
        &mut self,
        carrier_hz: f64,
        pulse_hz: f64,
        amplitude: f32,
        duty_cycle: f64,
        out_mono: &mut [f32],
    ) {
        self.inner
            .generate_isochronic_into(carrier_hz, pulse_hz, amplitude, duty_cycle, out_mono);
    }
}

/// Safe wrapper around [`LookaheadTruePeakLimiter`].
pub struct CoreTruePeakLimiter {
    inner: LookaheadTruePeakLimiter,
}

impl CoreTruePeakLimiter {
    /// Construct a validated brickwall true-peak stereo limiter.
    pub fn new(
        sample_rate_hz: u32,
        ceiling_dbtp: f64,
        lookahead_ms: f64,
        release_ms: f64,
    ) -> Result<Self, HostCoreError> {
        let inner =
            LookaheadTruePeakLimiter::new(sample_rate_hz, ceiling_dbtp, lookahead_ms, release_ms)
                .map_err(HostCoreError::InvalidArgument)?;
        Ok(Self { inner })
    }

    /// Return the exact causal lookahead latency in sample frames.
    pub fn latency_frames(&self) -> usize {
        self.inner.latency_frames()
    }

    /// Reset delay lines, FIR histories, and gain state to unity.
    pub fn reset(&mut self) {
        self.inner.reset();
    }

    /// Process interleaved stereo samples (`L, R, …`) in place.
    pub fn process_interleaved_in_place(
        &mut self,
        interleaved: &mut [f32],
    ) -> Result<(), HostCoreError> {
        if !interleaved.len().is_multiple_of(2) {
            return Err(HostCoreError::InvalidArgument(
                "interleaved stereo buffer must have even length".to_string(),
            ));
        }
        let frames = interleaved.len() / 2;
        let mut left = Vec::with_capacity(frames);
        let mut right = Vec::with_capacity(frames);
        for chunk in interleaved.as_chunks::<2>().0 {
            left.push(chunk[0]);
            right.push(chunk[1]);
        }
        self.inner
            .process_stereo_in_place(&mut left, &mut right)
            .map_err(HostCoreError::EngineRefusal)?;
        for (i, (l, r)) in left.into_iter().zip(right).enumerate() {
            interleaved[2 * i] = l;
            interleaved[2 * i + 1] = r;
        }
        Ok(())
    }
}

/// Safe wrapper around [`SymmetricDcBlocker`].
pub struct CoreDcBlocker {
    inner: SymmetricDcBlocker,
}

impl CoreDcBlocker {
    /// Construct a validated symmetric stereo 2nd-order DC blocker.
    pub fn new(sample_rate_hz: u32, cutoff_hz: f64) -> Result<Self, HostCoreError> {
        let inner = SymmetricDcBlocker::new(sample_rate_hz, cutoff_hz)
            .map_err(HostCoreError::InvalidArgument)?;
        Ok(Self { inner })
    }

    /// Reset left and right filter memory symmetrically to zero.
    pub fn reset(&mut self) {
        self.inner.reset();
    }

    /// Process interleaved stereo samples (`L, R, …`) in place.
    pub fn process_interleaved_in_place(
        &mut self,
        interleaved: &mut [f32],
    ) -> Result<(), HostCoreError> {
        if !interleaved.len().is_multiple_of(2) {
            return Err(HostCoreError::InvalidArgument(
                "interleaved stereo buffer must have even length".to_string(),
            ));
        }
        let frames = interleaved.len() / 2;
        let mut left = Vec::with_capacity(frames);
        let mut right = Vec::with_capacity(frames);
        for chunk in interleaved.as_chunks::<2>().0 {
            left.push(chunk[0]);
            right.push(chunk[1]);
        }
        self.inner
            .process_stereo_in_place(&mut left, &mut right)
            .map_err(HostCoreError::EngineRefusal)?;
        for (i, (l, r)) in left.into_iter().zip(right).enumerate() {
            interleaved[2 * i] = l;
            interleaved[2 * i + 1] = r;
        }
        Ok(())
    }
}

/// Safe wrapper around [`ClosedLoopAudioEngine`].
pub struct CoreClosedLoopEngine {
    inner: ClosedLoopAudioEngine,
}

impl CoreClosedLoopEngine {
    /// Construct a closed-loop acoustic engine (`mode_code`: `0=SwsPlas`, `1=ThetaGammaPac`, `2=RsaBaroreflex`).
    pub fn new(sample_rate_hz: u32, mode_code: u32) -> Result<Self, HostCoreError> {
        let mode = ClosedLoopActuationMode::from_code(mode_code).ok_or_else(|| {
            HostCoreError::InvalidArgument("mode_code must be 0, 1, or 2".to_string())
        })?;
        let inner = ClosedLoopAudioEngine::new(sample_rate_hz, mode)
            .map_err(|e| HostCoreError::EngineRefusal(e.to_string()))?;
        Ok(Self { inner })
    }

    /// Reset oscillator, filter, trust, and telemetry states to time zero.
    pub fn reset(&mut self) {
        self.inner.reset();
    }

    /// Update observed route latency, Bluetooth A2DP flag, and empirical latency-measured flag.
    pub fn set_route_profile(
        &mut self,
        output_latency_ms: f64,
        is_bluetooth_a2dp: bool,
        latency_measured: bool,
    ) -> Result<(), HostCoreError> {
        self.inner
            .set_route_profile(AudioRouteLatencyProfile {
                output_latency_ms,
                is_bluetooth_a2dp,
                latency_measured,
            })
            .map_err(|e| HostCoreError::EngineRefusal(e.to_string()))
    }

    /// Report dropped sensor ring slots at `host_now_ms` and return the trust admission code (`0..=2`).
    pub fn report_ring_overflow(&mut self, dropped_slots: u32, host_now_ms: f64) -> u32 {
        self.inner.report_ring_overflow(dropped_slots, host_now_ms) as u32
    }

    /// Ingest contiguous sensor samples into slot `slot_idx` (`0..8`).
    pub fn ingest_samples(
        &mut self,
        slot_idx: usize,
        samples: &[f64],
        sample_rate_hz: f64,
        clock_uncertainty_ns: u64,
        quality_flag_code: u32,
        host_enqueue_ms: f64,
    ) -> Result<(), HostCoreError> {
        self.inner
            .ingest_samples(
                slot_idx,
                samples,
                sample_rate_hz,
                clock_uncertainty_ns,
                decode_quality_flag(quality_flag_code),
                host_enqueue_ms,
            )
            .map(|_| ())
            .map_err(|e| HostCoreError::EngineRefusal(e.to_string()))
    }

    /// Render `num_frames` stereo PCM samples into `out_interleaved` (`2 * num_frames`).
    ///
    /// An empty buffer (`num_frames == 0`) is a strict state-preserving no-op matching `fluctara-wasm`.
    pub fn render_interleaved_into(
        &mut self,
        host_now_ms: f64,
        out_interleaved: &mut [f32],
    ) -> Result<(), HostCoreError> {
        if !out_interleaved.len().is_multiple_of(2) {
            return Err(HostCoreError::InvalidArgument(
                "interleaved stereo buffer must have even length".to_string(),
            ));
        }
        if out_interleaved.is_empty() {
            return Ok(());
        }
        let frames = out_interleaved.len() / 2;
        self.inner
            .render_quantum(frames, host_now_ms)
            .map_err(|e| HostCoreError::EngineRefusal(e.to_string()))?;
        let left = self.inner.left_output(frames);
        let right = self.inner.right_output(frames);
        for i in 0..frames {
            out_interleaved[i * 2] = left[i];
            out_interleaved[i * 2 + 1] = right[i];
        }
        Ok(())
    }

    /// Copy the 16-element double-precision closed-loop telemetry vector.
    pub fn telemetry(&self) -> [f64; CLOSEDLOOP_TELEMETRY_LEN] {
        *self.inner.telemetry()
    }
}

/// Safe wrapper around [`SspePhaseForecaster`].
pub struct CoreSspeForecaster {
    inner: SspePhaseForecaster,
}

impl CoreSspeForecaster {
    /// Construct a validated causal State-Space Phase Estimator (SSPE) Kalman forecaster.
    pub fn new(
        sample_rate_hz: f64,
        center_hz: f64,
        damping_a: f64,
        process_noise_var: f64,
        observation_noise_var: f64,
        initial_cov: f64,
        adaptive_rms: bool,
    ) -> Result<Self, HostCoreError> {
        let cfg = SspeConfig {
            sample_rate_hz,
            center_hz,
            damping_a,
            process_noise_var,
            observation_noise_var,
            initial_cov,
            scale_mode: if adaptive_rms {
                SspeScaleMode::AdaptiveRms
            } else {
                SspeScaleMode::FixedUnits
            },
        };
        let inner = SspePhaseForecaster::new(cfg)
            .map_err(|e| HostCoreError::InvalidArgument(e.to_string()))?;
        Ok(Self { inner })
    }

    /// Reset Kalman state mean and covariance to initial conditions.
    pub fn reset(&mut self) {
        self.inner.reset();
    }

    /// Ingest a contiguous slice of causal samples and return the final forecast.
    pub fn update_batch(&mut self, samples: &[f64]) -> Result<SspePhaseForecast, HostCoreError> {
        self.inner
            .update_batch(samples)
            .map_err(|e| HostCoreError::EngineRefusal(e.to_string()))
    }

    /// Predict forward by `horizon_s` seconds without mutating filter state.
    pub fn predict_horizon(&self, horizon_s: f64) -> Result<SspePhaseForecast, HostCoreError> {
        self.inner
            .predict_horizon(horizon_s)
            .map_err(|e| HostCoreError::EngineRefusal(e.to_string()))
    }
}

/// Summary report emitted by [`CoreArtifactPipeline::process_block_flat_in_place`].
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct CoreArtifactSummary {
    /// Spatial cleaning mode (`0 = online_asr`, `1 = channel_micro_veto_fallback`).
    pub mode_code: u32,
    /// Number of ASR spatial components reconstructed in this block.
    pub asr_rejected_components: u32,
    /// Locked mains notch frequency (`50.0`, `60.0`, or `NaN` when unlocked/off).
    pub active_mains_hz: f64,
    /// Mean IMU-cancelled RMS across channels.
    pub imu_cancelled_rms: f64,
    /// Whether the block triggered micro-veto or full-rank ASR rejection.
    pub block_vetoed: bool,
    /// Bitmask of channels (`bit ch == 1`) that triggered micro-veto (up to 32 channels).
    pub micro_veto_mask: u32,
}

/// Safe wrapper around [`ArtifactPipeline`] (Online ASR, IMU-RLS/NLMS, and adaptive 50/60 Hz notch).
pub struct CoreArtifactPipeline {
    inner: ArtifactPipeline,
    scratch: ArtifactBlockScratch,
}

impl CoreArtifactPipeline {
    /// Construct a validated artifact cleaning pipeline matching `WasmArtifactPipeline::new`.
    pub fn new(
        sample_rate_hz: f64,
        n_channels: usize,
        imu_axes: usize,
        imu_mode: u8,
        mains_mode: u8,
    ) -> Result<Self, HostCoreError> {
        let mut cfg = ArtifactPipelineConfig::default_for(sample_rate_hz, n_channels, imu_axes)
            .map_err(|e| HostCoreError::InvalidArgument(e.to_string()))?;
        cfg.imu_mode = match imu_mode {
            0 => ImuCancellerMode::Rls,
            1 => ImuCancellerMode::Nlms,
            _ => {
                return Err(HostCoreError::InvalidArgument(
                    "imu_mode must be 0 (rls) or 1 (nlms)".to_string(),
                ));
            }
        };
        cfg.mains_mode = match mains_mode {
            0 => MainsLineMode::Auto50Or60Hz,
            1 => MainsLineMode::Off,
            2 => MainsLineMode::Fixed50Hz,
            3 => MainsLineMode::Fixed60Hz,
            _ => {
                return Err(HostCoreError::InvalidArgument(
                    "mains_mode must be 0 (auto), 1 (off), 2 (50hz), or 3 (60hz)".to_string(),
                ));
            }
        };
        let inner = ArtifactPipeline::new(cfg)
            .map_err(|e| HostCoreError::InvalidArgument(e.to_string()))?;
        Ok(Self {
            inner,
            scratch: ArtifactBlockScratch::new(n_channels),
        })
    }

    /// Return the configured EEG channel count.
    pub fn n_channels(&self) -> usize {
        self.inner.config().n_channels
    }

    /// Return the configured IMU reference axis count.
    pub fn imu_axes(&self) -> usize {
        self.inner.config().imu_axes
    }

    /// Reset notch, IMU adaptive weights, and ASR crossfade state while retaining calibration.
    pub fn reset(&mut self) {
        self.inner.reset_runtime();
    }

    /// Calibrate Online ASR from a channel-major flat baseline buffer (`n_channels * n_samples`).
    pub fn calibrate_asr_flat(
        &mut self,
        baseline_flat: &[f64],
        n_samples: usize,
    ) -> Result<(), HostCoreError> {
        let n_ch = self.n_channels();
        if n_samples == 0 || baseline_flat.len() != n_ch.saturating_mul(n_samples) {
            return Err(HostCoreError::InvalidArgument(
                "baseline_flat shape mismatch".to_string(),
            ));
        }
        let slices: Vec<&[f64]> = baseline_flat.chunks_exact(n_samples).collect();
        self.inner
            .calibrate_asr(&slices)
            .map_err(|e| HostCoreError::EngineRefusal(e.to_string()))
    }

    /// Clean a channel-major EEG block (`n_channels * n_samples`) in place with optional IMU data.
    pub fn process_block_flat_in_place(
        &mut self,
        eeg_flat: &mut [f64],
        n_samples: usize,
        imu_flat: Option<&[f64]>,
    ) -> Result<CoreArtifactSummary, HostCoreError> {
        let n_ch = self.n_channels();
        let imu_axes = self.imu_axes();
        if n_samples == 0 || eeg_flat.len() != n_ch.saturating_mul(n_samples) {
            return Err(HostCoreError::InvalidArgument(
                "eeg_flat shape mismatch".to_string(),
            ));
        }
        if let Some(imu_buf) = imu_flat
            && imu_axes > 0
            && imu_buf.len() != imu_axes.saturating_mul(n_samples)
        {
            return Err(HostCoreError::InvalidArgument(
                "imu_flat shape mismatch".to_string(),
            ));
        }
        let mut eeg_slices: Vec<&mut [f64]> = eeg_flat.chunks_exact_mut(n_samples).collect();
        let imu_slices: Option<Vec<&[f64]>> = imu_flat.and_then(|buf| {
            if imu_axes > 0 {
                Some(buf.chunks_exact(n_samples).collect())
            } else {
                None
            }
        });
        self.inner
            .process_block_into(&mut eeg_slices, imu_slices.as_deref(), &mut self.scratch)
            .map_err(|e| HostCoreError::EngineRefusal(e.to_string()))?;
        let mut mask = 0_u32;
        for (idx, &vetoed) in self.scratch.micro_veto_channels.iter().enumerate() {
            if vetoed && idx < 32 {
                mask |= 1_u32 << idx;
            }
        }
        Ok(CoreArtifactSummary {
            mode_code: match self.scratch.mode {
                ArtifactCleaningMode::OnlineAsr => 0,
                ArtifactCleaningMode::ChannelMicroVetoFallback => 1,
            },
            asr_rejected_components: u32::try_from(self.scratch.asr_rejected_components)
                .unwrap_or(u32::MAX),
            active_mains_hz: self.scratch.active_mains_hz.unwrap_or(f64::NAN),
            imu_cancelled_rms: self.scratch.imu_cancelled_rms,
            block_vetoed: self.scratch.block_vetoed,
            micro_veto_mask: mask,
        })
    }
}
