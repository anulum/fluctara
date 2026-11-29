// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Closed-Loop Artifact Cleaning Gate Bridge

//! Zero-allocation bridge coupling [`fluctara_signal::ArtifactPipeline`] directly into
//! [`ClosedLoopAudioEngine::ingest_samples`] with deterministic [`fluctara_signal::RealtimeQualityFlag`]
//! propagation.
//!
//! When an EEG block breaches amplitude, excess-kurtosis, or EMG micro-veto ceilings (or
//! Online ASR rejects all components), every mapped channel is marked
//! [`fluctara_signal::RealtimeQualityFlag::Invalid`] so Tier-1 sub-cycle actuation holds safely without
//! firing on movement or ocular artefacts.

use fluctara_signal::RealtimeQualityFlag;
use fluctara_signal::artifact::{
    ArtifactBlockScratch, ArtifactCleaningMode, ArtifactError, ArtifactPipeline,
    ArtifactPipelineConfig,
};

use crate::worklet_engine::{ClosedLoopAudioEngine, ClosedLoopEngineError};

/// Error emitted by [`ClosedLoopArtifactGate`].
#[derive(Debug, Clone, PartialEq)]
pub enum ClosedLoopArtifactError {
    /// Underlying artifact pipeline configuration or runtime error.
    Artifact(ArtifactError),
    /// Underlying closed-loop worklet engine ingestion error.
    Engine(ClosedLoopEngineError),
    /// Channel index mapped into a closed-loop slot exceeds configured EEG channel count.
    ChannelOutOfRange {
        /// Requested EEG channel index.
        channel: usize,
        /// Configured EEG channel count.
        n_channels: usize,
    },
}

impl core::fmt::Display for ClosedLoopArtifactError {
    fn fmt(&self, f: &mut core::fmt::Formatter<'_>) -> core::fmt::Result {
        match self {
            Self::Artifact(e) => write!(f, "artifact pipeline error: {e}"),
            Self::Engine(e) => write!(f, "closed-loop engine error: {e}"),
            Self::ChannelOutOfRange {
                channel,
                n_channels,
            } => write!(
                f,
                "EEG channel index {channel} out of range for {n_channels}-channel pipeline"
            ),
        }
    }
}

impl std::error::Error for ClosedLoopArtifactError {}

/// Preallocated real-time artifact gate feeding cleaned EEG blocks and quality flags into
/// [`ClosedLoopAudioEngine`].
#[derive(Debug, Clone)]
pub struct ClosedLoopArtifactGate {
    pipeline: ArtifactPipeline,
    scratch: ArtifactBlockScratch,
}

impl ClosedLoopArtifactGate {
    /// Construct a new preallocated closed-loop artifact gate from a validated
    /// [`ArtifactPipelineConfig`].
    ///
    /// # Errors
    /// Returns [`ClosedLoopArtifactError::Artifact`] if `config` is invalid.
    pub fn new(config: ArtifactPipelineConfig) -> Result<Self, ClosedLoopArtifactError> {
        let n_channels = config.n_channels;
        let pipeline = ArtifactPipeline::new(config).map_err(ClosedLoopArtifactError::Artifact)?;
        Ok(Self {
            pipeline,
            scratch: ArtifactBlockScratch::new(n_channels),
        })
    }

    /// Calibrate Online ASR from a clean resting baseline recording (`>= 8` channels).
    ///
    /// # Errors
    /// Returns [`ClosedLoopArtifactError::Artifact`] on `< 8` channels or unclean baseline.
    pub fn calibrate_asr(
        &mut self,
        baseline_channels: &[&[f64]],
    ) -> Result<(), ClosedLoopArtifactError> {
        self.pipeline
            .calibrate_asr(baseline_channels)
            .map_err(ClosedLoopArtifactError::Artifact)
    }

    /// Active cleaning policy (`OnlineAsr` strictly when `n_channels >= 8` and calibrated).
    #[must_use]
    pub const fn active_mode(&self) -> ArtifactCleaningMode {
        self.pipeline.active_mode()
    }

    /// Borrow the latest zero-allocation per-block artifact telemetry scratch buffer.
    #[must_use]
    pub const fn last_scratch(&self) -> &ArtifactBlockScratch {
        &self.scratch
    }

    /// Reset runtime notch/IMU/ASR crossfade state while retaining calibration.
    pub fn reset_runtime(&mut self) {
        self.pipeline.reset_runtime();
    }

    /// Clean an EEG block in place with zero heap allocation and forward mapped `(channel_idx, slot_idx)`
    /// streams into `engine.ingest_samples` with per-channel [`RealtimeQualityFlag`] provenance.
    ///
    /// # Errors
    /// Returns [`ClosedLoopArtifactError`] on invalid shapes, non-finite inputs, out-of-range
    /// channel indices, or closed-loop engine ingestion errors.
    pub fn clean_and_ingest(
        &mut self,
        engine: &mut ClosedLoopAudioEngine,
        eeg: &mut [&mut [f64]],
        imu: Option<&[&[f64]]>,
        channel_to_slot: &[(usize, usize)],
        uncertainty_ns: u64,
        now_ms: f64,
    ) -> Result<bool, ClosedLoopArtifactError> {
        let n_channels = self.pipeline.config().n_channels;
        for &(ch, _slot) in channel_to_slot {
            if ch >= n_channels {
                return Err(ClosedLoopArtifactError::ChannelOutOfRange {
                    channel: ch,
                    n_channels,
                });
            }
        }
        self.pipeline
            .process_block_into(eeg, imu, &mut self.scratch)
            .map_err(ClosedLoopArtifactError::Artifact)?;

        let fs = self.pipeline.config().sample_rate_hz;
        for &(ch, slot) in channel_to_slot {
            let flag: RealtimeQualityFlag = self.scratch.channel_quality_flag(ch);
            engine
                .ingest_samples(slot, eeg[ch], fs, uncertainty_ns, flag, now_ms)
                .map_err(ClosedLoopArtifactError::Engine)?;
        }
        Ok(self.scratch.block_vetoed)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::worklet_engine::{
        AudioRouteLatencyProfile, ClosedLoopActuationMode, SensorSlotConfig,
    };
    use core::f64::consts::{PI, TAU};
    use fluctara_signal::PhaseEstimatorMode;

    #[test]
    fn four_channel_gate_vetoes_blink_into_invalid_quality_flag_on_closedloop_engine() {
        let fs = 256.0;
        let cfg = ArtifactPipelineConfig::default_for(fs, 4, 3).expect("4-ch config");
        let mut gate = ClosedLoopArtifactGate::new(cfg).expect("gate");
        assert_eq!(
            gate.active_mode(),
            ArtifactCleaningMode::ChannelMicroVetoFallback
        );

        let mut engine =
            ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::SwsPlas).expect("engine");
        engine
            .set_route_profile(AudioRouteLatencyProfile {
                output_latency_ms: 8.0,
                is_bluetooth_a2dp: false,
                latency_measured: true,
            })
            .expect("route");
        engine
            .configure_sensor_slot(
                0,
                SensorSlotConfig {
                    mode: PhaseEstimatorMode::CausalQuadraturePll,
                    center_hz: 10.0,
                    transport_latency_s: 0.005,
                    transport_jitter_s: 0.001,
                    kuramoto_obs_idx: Some(0),
                    unit_is_seconds: false,
                },
            )
            .expect("slot");

        // Feed clean 10 Hz EEG -> block_vetoed = false, quality flag = Normal.
        let mut clean: Vec<Vec<f64>> = (0..4)
            .map(|_| {
                (0..128)
                    .map(|t| 10.0 * libm::sin(TAU * 10.0 * (t as f64) / fs))
                    .collect()
            })
            .collect();
        let imu = vec![vec![0.0_f64; 128]; 3];
        let imu_refs: Vec<&[f64]> = imu.iter().map(Vec::as_slice).collect();
        let mut clean_slices: Vec<&mut [f64]> = clean.iter_mut().map(Vec::as_mut_slice).collect();
        let vetoed_clean = gate
            .clean_and_ingest(
                &mut engine,
                &mut clean_slices,
                Some(&imu_refs),
                &[(0, 0)],
                500_000,
                100.0,
            )
            .expect("clean ingest");
        assert!(!vetoed_clean);
        assert_eq!(
            gate.last_scratch().channel_quality_flag(0),
            RealtimeQualityFlag::Normal
        );

        // Inject 320 uV blink on ch 0 -> block_vetoed = true, quality flag = Invalid.
        let mut blink = clean;
        for (idx, sample) in blink[0].iter_mut().enumerate().take(44).skip(20) {
            *sample += 320.0 * libm::sin(PI * ((idx - 20) as f64) / 24.0);
        }
        let mut blink_slices: Vec<&mut [f64]> = blink.iter_mut().map(Vec::as_mut_slice).collect();
        let vetoed_blink = gate
            .clean_and_ingest(
                &mut engine,
                &mut blink_slices,
                Some(&imu_refs),
                &[(0, 0)],
                500_000,
                600.0,
            )
            .expect("blink ingest");
        assert!(vetoed_blink);
        assert_eq!(
            gate.last_scratch().channel_quality_flag(0),
            RealtimeQualityFlag::Invalid
        );
    }
}
