// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — UniFFI Multi-Language Bindings for Desktop and Mobile Hosts

//! UniFFI-exported multi-language surface (Swift, Kotlin, and Python) over the Fluctara host core.
//!
//! All state transitions run through [`std::sync::Mutex`]-protected safe Rust wrappers in [`crate::engine`],
//! ensuring thread-safe foreign access and exact parity with the C ABI and `fluctara-wasm`.

use std::sync::Mutex;

#[cfg(all(test, fluctara_loom))]
use loom::sync::Mutex as ClosedLoopMutex;
#[cfg(not(all(test, fluctara_loom)))]
use std::sync::Mutex as ClosedLoopMutex;

use fluctara_closedloop::CLOSEDLOOP_TELEMETRY_LEN;
use fluctara_signal::SspePhaseForecast;
use thiserror::Error;

use crate::engine::{
    CoreArtifactPipeline, CoreArtifactSummary, CoreAudioSynthesizer, CoreClosedLoopEngine,
    CoreDcBlocker, CoreSspeForecaster, CoreTruePeakLimiter, HOST_ABI_VERSION, HostCoreError,
};

/// UniFFI-exported error type for native host callers.
#[derive(Debug, Error, uniffi::Error)]
pub enum HostBindingError {
    /// One or more arguments failed validation.
    #[error("invalid argument: {detail}")]
    InvalidArgument {
        /// Caller-safe explanation of the invalid argument.
        detail: String,
    },
    /// The underlying engine refused the requested operation.
    #[error("engine refusal: {detail}")]
    EngineRefusal {
        /// Caller-safe refusal detail.
        detail: String,
    },
    /// Internal synchronisation lock was poisoned.
    #[error("host engine lock poisoned")]
    LockPoisoned,
}

impl From<HostCoreError> for HostBindingError {
    fn from(value: HostCoreError) -> Self {
        match value {
            HostCoreError::InvalidArgument(detail) => Self::InvalidArgument { detail },
            HostCoreError::EngineRefusal(detail) => Self::EngineRefusal { detail },
        }
    }
}

/// UniFFI-exported ABI metadata record.
#[derive(Debug, Clone, PartialEq, Eq, uniffi::Record)]
pub struct HostAbiMetadata {
    /// Compiled ABI major version (`1`).
    pub abi_version: u32,
    /// Fixed number of double-precision elements in closed-loop telemetry (`16`).
    pub closedloop_telemetry_len: u32,
}

/// UniFFI-exported causal SSPE Kalman phase forecast record.
#[derive(Debug, Clone, PartialEq, uniffi::Record)]
pub struct HostSspeForecast {
    /// Forecast lookahead horizon in seconds.
    pub horizon_s: f64,
    /// Predicted analytic phase in radians.
    pub predicted_phase_rad: f64,
    /// Predicted analytic envelope amplitude.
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
    /// Real oscillator state mean component.
    pub state_mean_0: f64,
    /// Imaginary oscillator state mean component.
    pub state_mean_1: f64,
    /// State covariance entry `(0, 0)`.
    pub state_cov_00: f64,
    /// State covariance entry `(0, 1)`.
    pub state_cov_01: f64,
    /// State covariance entry `(1, 1)`.
    pub state_cov_11: f64,
}

impl From<SspePhaseForecast> for HostSspeForecast {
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

/// UniFFI-exported artifact cleaning output and block telemetry record.
#[derive(Debug, Clone, PartialEq, uniffi::Record)]
pub struct HostArtifactBlockOutput {
    /// Cleaned channel-major EEG samples (`n_channels * n_samples`).
    pub cleaned_eeg_flat: Vec<f64>,
    /// Cleaning mode (`0 = online_asr`, `1 = channel_micro_veto_fallback`).
    pub mode_code: u32,
    /// Number of ASR spatial components reconstructed.
    pub asr_rejected_components: u32,
    /// Locked mains notch frequency (`50.0`, `60.0`, or `NaN`).
    pub active_mains_hz: f64,
    /// Mean IMU-cancelled RMS across channels.
    pub imu_cancelled_rms: f64,
    /// Whether the block triggered micro-veto or full-rank ASR rejection.
    pub block_vetoed: bool,
    /// Per-channel micro-veto bitmask.
    pub micro_veto_mask: u32,
}

impl HostArtifactBlockOutput {
    fn from_parts(cleaned_eeg_flat: Vec<f64>, summary: CoreArtifactSummary) -> Self {
        Self {
            cleaned_eeg_flat,
            mode_code: summary.mode_code,
            asr_rejected_components: summary.asr_rejected_components,
            active_mains_hz: summary.active_mains_hz,
            imu_cancelled_rms: summary.imu_cancelled_rms,
            block_vetoed: summary.block_vetoed,
            micro_veto_mask: summary.micro_veto_mask,
        }
    }
}

/// Return static host ABI version and telemetry contract constants for foreign runtimes.
#[uniffi::export]
pub fn host_abi_metadata() -> HostAbiMetadata {
    HostAbiMetadata {
        abi_version: HOST_ABI_VERSION,
        closedloop_telemetry_len: CLOSEDLOOP_TELEMETRY_LEN as u32,
    }
}

/// UniFFI object exposing phase-continuous binaural and isochronic DSP synthesis.
#[derive(uniffi::Object)]
pub struct HostAudioSynthesizer {
    inner: Mutex<CoreAudioSynthesizer>,
}

#[uniffi::export]
impl HostAudioSynthesizer {
    /// Construct a validated synthesizer bound to `sample_rate_hz`.
    #[uniffi::constructor]
    pub fn new(sample_rate_hz: u32) -> Result<Self, HostBindingError> {
        Ok(Self {
            inner: Mutex::new(CoreAudioSynthesizer::new(sample_rate_hz)?),
        })
    }

    /// Return the configured sample rate in hertz.
    pub fn sample_rate(&self) -> Result<u32, HostBindingError> {
        let guard = self
            .inner
            .lock()
            .map_err(|_| HostBindingError::LockPoisoned)?;
        Ok(guard.sample_rate())
    }

    /// Reset oscillator phases and parameter smoothers to time zero.
    pub fn reset(&self) -> Result<(), HostBindingError> {
        let mut guard = self
            .inner
            .lock()
            .map_err(|_| HostBindingError::LockPoisoned)?;
        guard.reset();
        Ok(())
    }

    /// Generate `num_frames` of interleaved stereo binaural PCM (`L, R, …`).
    pub fn generate_binaural(
        &self,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f32,
        num_frames: u32,
    ) -> Result<Vec<f32>, HostBindingError> {
        let mut guard = self
            .inner
            .lock()
            .map_err(|_| HostBindingError::LockPoisoned)?;
        let mut out = vec![0.0_f32; (num_frames as usize).saturating_mul(2)];
        guard.generate_binaural_into(carrier_hz, beat_hz, amplitude, &mut out)?;
        Ok(out)
    }

    /// Generate `num_frames` of mono isochronic PCM.
    pub fn generate_isochronic(
        &self,
        carrier_hz: f64,
        pulse_hz: f64,
        amplitude: f32,
        duty_cycle: f64,
        num_frames: u32,
    ) -> Result<Vec<f32>, HostBindingError> {
        let mut guard = self
            .inner
            .lock()
            .map_err(|_| HostBindingError::LockPoisoned)?;
        let mut out = vec![0.0_f32; num_frames as usize];
        guard.generate_isochronic_into(carrier_hz, pulse_hz, amplitude, duty_cycle, &mut out);
        Ok(out)
    }
}

/// UniFFI object exposing the lookahead true-peak stereo brickwall limiter.
#[derive(uniffi::Object)]
pub struct HostTruePeakLimiter {
    inner: Mutex<CoreTruePeakLimiter>,
}

#[uniffi::export]
impl HostTruePeakLimiter {
    /// Construct a validated lookahead true-peak stereo limiter.
    #[uniffi::constructor]
    pub fn new(
        sample_rate_hz: u32,
        ceiling_dbtp: f64,
        lookahead_ms: f64,
        release_ms: f64,
    ) -> Result<Self, HostBindingError> {
        Ok(Self {
            inner: Mutex::new(CoreTruePeakLimiter::new(
                sample_rate_hz,
                ceiling_dbtp,
                lookahead_ms,
                release_ms,
            )?),
        })
    }

    /// Return the exact causal lookahead latency in sample frames.
    pub fn latency_frames(&self) -> Result<u32, HostBindingError> {
        let guard = self
            .inner
            .lock()
            .map_err(|_| HostBindingError::LockPoisoned)?;
        Ok(u32::try_from(guard.latency_frames()).unwrap_or(u32::MAX))
    }

    /// Reset delay lines and gain history to unity.
    pub fn reset(&self) -> Result<(), HostBindingError> {
        let mut guard = self
            .inner
            .lock()
            .map_err(|_| HostBindingError::LockPoisoned)?;
        guard.reset();
        Ok(())
    }

    /// Process interleaved stereo PCM samples (`L, R, …`) through the limiter.
    pub fn process_interleaved(&self, interleaved: Vec<f32>) -> Result<Vec<f32>, HostBindingError> {
        let mut guard = self
            .inner
            .lock()
            .map_err(|_| HostBindingError::LockPoisoned)?;
        let mut buf = interleaved;
        guard.process_interleaved_in_place(&mut buf)?;
        Ok(buf)
    }
}

/// UniFFI object exposing the symmetric stereo DC blocker.
#[derive(uniffi::Object)]
pub struct HostDcBlocker {
    inner: Mutex<CoreDcBlocker>,
}

#[uniffi::export]
impl HostDcBlocker {
    /// Construct a validated symmetric stereo 2nd-order DC blocker.
    #[uniffi::constructor]
    pub fn new(sample_rate_hz: u32, cutoff_hz: f64) -> Result<Self, HostBindingError> {
        Ok(Self {
            inner: Mutex::new(CoreDcBlocker::new(sample_rate_hz, cutoff_hz)?),
        })
    }

    /// Reset left and right filter memory symmetrically to zero.
    pub fn reset(&self) -> Result<(), HostBindingError> {
        let mut guard = self
            .inner
            .lock()
            .map_err(|_| HostBindingError::LockPoisoned)?;
        guard.reset();
        Ok(())
    }

    /// Process interleaved stereo PCM samples (`L, R, …`) through the DC blocker.
    pub fn process_interleaved(&self, interleaved: Vec<f32>) -> Result<Vec<f32>, HostBindingError> {
        let mut guard = self
            .inner
            .lock()
            .map_err(|_| HostBindingError::LockPoisoned)?;
        let mut buf = interleaved;
        guard.process_interleaved_in_place(&mut buf)?;
        Ok(buf)
    }
}

/// UniFFI object exposing the real-time closed-loop acoustic engine.
#[derive(uniffi::Object)]
pub struct HostClosedLoopEngine {
    inner: ClosedLoopMutex<CoreClosedLoopEngine>,
}

#[uniffi::export]
impl HostClosedLoopEngine {
    /// Construct a closed-loop engine (`mode_code`: `0=SwsPlas`, `1=ThetaGammaPac`, `2=RsaBaroreflex`).
    ///
    /// `SwsPlas` stays silent until the engine's default sleep gate opens: 60 s of sustained
    /// N2/N3 activity in the slot `0` EEG.
    #[uniffi::constructor]
    pub fn new(sample_rate_hz: u32, mode_code: u32) -> Result<Self, HostBindingError> {
        Ok(Self {
            inner: ClosedLoopMutex::new(CoreClosedLoopEngine::new(sample_rate_hz, mode_code)?),
        })
    }

    /// Reset oscillator, filter, trust, and telemetry states to time zero.
    pub fn reset(&self) -> Result<(), HostBindingError> {
        let mut guard = self
            .inner
            .lock()
            .map_err(|_| HostBindingError::LockPoisoned)?;
        guard.reset();
        Ok(())
    }

    /// Update observed route latency, Bluetooth A2DP flag, and empirical latency-measured flag.
    pub fn set_route_profile(
        &self,
        output_latency_ms: f64,
        is_bluetooth_a2dp: bool,
        latency_measured: bool,
    ) -> Result<(), HostBindingError> {
        let mut guard = self
            .inner
            .lock()
            .map_err(|_| HostBindingError::LockPoisoned)?;
        guard.set_route_profile(output_latency_ms, is_bluetooth_a2dp, latency_measured)?;
        Ok(())
    }

    /// Report dropped sensor ring slots at `host_now_ms` and return the trust admission code (`0..=2`).
    pub fn report_ring_overflow(
        &self,
        dropped_slots: u32,
        host_now_ms: f64,
    ) -> Result<u32, HostBindingError> {
        let mut guard = self
            .inner
            .lock()
            .map_err(|_| HostBindingError::LockPoisoned)?;
        Ok(guard.report_ring_overflow(dropped_slots, host_now_ms))
    }

    /// Ingest contiguous sensor samples into slot `slot_idx`.
    pub fn ingest_samples(
        &self,
        slot_idx: u32,
        samples: Vec<f64>,
        sample_rate_hz: f64,
        clock_uncertainty_ns: u64,
        quality_flag_code: u32,
        host_enqueue_ms: f64,
    ) -> Result<(), HostBindingError> {
        let mut guard = self
            .inner
            .lock()
            .map_err(|_| HostBindingError::LockPoisoned)?;
        guard.ingest_samples(
            slot_idx as usize,
            &samples,
            sample_rate_hz,
            clock_uncertainty_ns,
            quality_flag_code,
            host_enqueue_ms,
        )?;
        Ok(())
    }

    /// Render `num_frames` interleaved stereo PCM samples (`L, R, …`) at `host_now_ms`.
    pub fn render_interleaved(
        &self,
        num_frames: u32,
        host_now_ms: f64,
    ) -> Result<Vec<f32>, HostBindingError> {
        let mut guard = self
            .inner
            .lock()
            .map_err(|_| HostBindingError::LockPoisoned)?;
        if num_frames == 0 {
            return Ok(Vec::new());
        }
        let mut out = vec![0.0_f32; (num_frames as usize).saturating_mul(2)];
        guard.render_interleaved_into(host_now_ms, &mut out)?;
        Ok(out)
    }

    /// Return the 16-element double-precision closed-loop telemetry vector.
    pub fn telemetry(&self) -> Result<Vec<f64>, HostBindingError> {
        let guard = self
            .inner
            .lock()
            .map_err(|_| HostBindingError::LockPoisoned)?;
        Ok(guard.telemetry().to_vec())
    }
}

/// UniFFI object exposing the causal SSPE Kalman phase forecaster.
#[derive(uniffi::Object)]
pub struct HostSspeForecaster {
    inner: Mutex<CoreSspeForecaster>,
}

#[uniffi::export]
impl HostSspeForecaster {
    /// Construct a validated causal SSPE Kalman forecaster.
    #[uniffi::constructor]
    pub fn new(
        sample_rate_hz: f64,
        center_hz: f64,
        damping_a: f64,
        process_noise_var: f64,
        observation_noise_var: f64,
        initial_cov: f64,
        adaptive_rms: bool,
    ) -> Result<Self, HostBindingError> {
        Ok(Self {
            inner: Mutex::new(CoreSspeForecaster::new(
                sample_rate_hz,
                center_hz,
                damping_a,
                process_noise_var,
                observation_noise_var,
                initial_cov,
                adaptive_rms,
            )?),
        })
    }

    /// Reset filter state mean and covariance to initial values.
    pub fn reset(&self) -> Result<(), HostBindingError> {
        let mut guard = self
            .inner
            .lock()
            .map_err(|_| HostBindingError::LockPoisoned)?;
        guard.reset();
        Ok(())
    }

    /// Ingest a contiguous slice of causal samples and return the final forecast.
    pub fn update_batch(&self, samples: Vec<f64>) -> Result<HostSspeForecast, HostBindingError> {
        let mut guard = self
            .inner
            .lock()
            .map_err(|_| HostBindingError::LockPoisoned)?;
        Ok(guard.update_batch(&samples)?.into())
    }

    /// Predict forward by `horizon_s` seconds without mutating state.
    pub fn predict_horizon(&self, horizon_s: f64) -> Result<HostSspeForecast, HostBindingError> {
        let guard = self
            .inner
            .lock()
            .map_err(|_| HostBindingError::LockPoisoned)?;
        Ok(guard.predict_horizon(horizon_s)?.into())
    }
}

/// UniFFI object exposing the Online ASR / IMU-RLS / adaptive mains-notch artifact pipeline.
#[derive(uniffi::Object)]
pub struct HostArtifactPipeline {
    inner: Mutex<CoreArtifactPipeline>,
}

#[uniffi::export]
impl HostArtifactPipeline {
    /// Construct a validated artifact cleaning pipeline.
    #[uniffi::constructor]
    pub fn new(
        sample_rate_hz: f64,
        n_channels: u32,
        imu_axes: u32,
        imu_mode: u8,
        mains_mode: u8,
    ) -> Result<Self, HostBindingError> {
        Ok(Self {
            inner: Mutex::new(CoreArtifactPipeline::new(
                sample_rate_hz,
                n_channels as usize,
                imu_axes as usize,
                imu_mode,
                mains_mode,
            )?),
        })
    }

    /// Reset runtime filter and adaptive IMU weights while retaining ASR calibration.
    pub fn reset(&self) -> Result<(), HostBindingError> {
        let mut guard = self
            .inner
            .lock()
            .map_err(|_| HostBindingError::LockPoisoned)?;
        guard.reset();
        Ok(())
    }

    /// Calibrate Online ASR from a channel-major flat baseline buffer (`n_channels * n_samples`).
    pub fn calibrate_asr_flat(
        &self,
        baseline_flat: Vec<f64>,
        n_samples: u32,
    ) -> Result<(), HostBindingError> {
        let mut guard = self
            .inner
            .lock()
            .map_err(|_| HostBindingError::LockPoisoned)?;
        guard.calibrate_asr_flat(&baseline_flat, n_samples as usize)?;
        Ok(())
    }

    /// Clean a channel-major EEG block with optional IMU reference data.
    pub fn process_block_flat(
        &self,
        eeg_flat: Vec<f64>,
        n_samples: u32,
        imu_flat: Option<Vec<f64>>,
    ) -> Result<HostArtifactBlockOutput, HostBindingError> {
        let mut guard = self
            .inner
            .lock()
            .map_err(|_| HostBindingError::LockPoisoned)?;
        let mut buf = eeg_flat;
        let summary =
            guard.process_block_flat_in_place(&mut buf, n_samples as usize, imu_flat.as_deref())?;
        Ok(HostArtifactBlockOutput::from_parts(buf, summary))
    }
}
