/* SPDX-License-Identifier: AGPL-3.0-or-later
 * Commercial license available
 * © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
 * © Code 2020–2027 Miroslav Šotek. All rights reserved.
 * ORCID: 0009-0009-3560-0851
 * Contact: www.anulum.li | protoscience@anulum.li
 * Fluctara — Stable Versioned C99 ABI for Native Desktop and Mobile Hosts
 */

#ifndef FLUCTARA_HOST_H
#define FLUCTARA_HOST_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/*
 * Caller Contract (Memory, Lifetime, Alignment, Empty Blocks, Serialization):
 *
 * 1. Output-only buffers (`out_interleaved_stereo`, `out_mono`, `out_info`,
 *    `out_frames`, `out_telemetry`, `out_forecast`, `out_report`): MAY point to
 *    ordinary uninitialized writable storage. When element count > 0, pointers
 *    MUST be non-null, naturally aligned for their element/struct type, and
 *    non-overlapping with any input buffer. Misaligned pointers fail closed with
 *    `FLUCTARA_HOST_ERR_INVALID_ARG`.
 * 2. In-place read-modify-write buffers (`interleaved_stereo` on limiter / DC
 *    blocker, `eeg_flat_in_out` on artifact cleaning) and read-only inputs MUST
 *    contain initialized, naturally aligned values for the full element count.
 * 3. Buffer & handle lifetime: callers retain ownership of all caller buffers
 *    and keep them valid for the synchronous duration of each call. Opaque
 *    handles returned by `*_create` remain valid until the matching `*_destroy`
 *    (passing `NULL` to `*_destroy` is a safe no-op; use-after-free is invalid).
 * 4. Per-handle call serialization: opaque handles are NOT internally locked;
 *    callers MUST serialize concurrent calls to the same handle externally.
 *    Independent handles may be used concurrently on separate threads.
 * 5. Empty-block contract: `num_frames == 0` on binaural synthesis, isochronic
 *    synthesis, limiter, DC blocker, and closed-loop rendering is a strict
 *    state-preserving no-op returning `FLUCTARA_HOST_OK` (null buffer allowed).
 */

/** Semantic major ABI version for the Fluctara native host binary contract. */
#define FLUCTARA_HOST_ABI_VERSION 1u

/** Fixed number of double-precision telemetry entries returned by closed-loop rendering. */
#define FLUCTARA_HOST_TELEMETRY_LEN 16u

/** Caller-safe status codes returned across the C ABI boundary. */
typedef enum FluctaraHostStatus {
    FLUCTARA_HOST_OK = 0,
    FLUCTARA_HOST_ERR_NULL_POINTER = 1,
    FLUCTARA_HOST_ERR_INVALID_ARG = 2,
    FLUCTARA_HOST_ERR_ENGINE = 3,
    FLUCTARA_HOST_ERR_PANIC = 4
} FluctaraHostStatus;

/** Version and POD layout descriptor verified by native hosts at startup. */
typedef struct FluctaraHostAbiInfo {
    uint32_t abi_version;
    uint32_t abi_info_size;
    uint32_t telemetry_size;
    uint32_t sspe_forecast_size;
    uint32_t artifact_report_size;
    uint32_t closedloop_telemetry_len;
} FluctaraHostAbiInfo;

/** Fixed 16-element closed-loop engine telemetry snapshot. */
typedef struct FluctaraHostClosedLoopTelemetry {
    double values[FLUCTARA_HOST_TELEMETRY_LEN];
} FluctaraHostClosedLoopTelemetry;

/** Causal State-Space Phase Estimator (SSPE) Kalman forecast snapshot. */
typedef struct FluctaraHostSspeForecast {
    double horizon_s;
    double predicted_phase_rad;
    double predicted_amplitude;
    double resultant_length;
    double circular_variance;
    double phase_std_rad;
    double phase_variance_rad2;
    double tangential_variance;
    double state_mean_0;
    double state_mean_1;
    double state_cov_00;
    double state_cov_01;
    double state_cov_11;
} FluctaraHostSspeForecast;

/** Telemetry produced by one ArtifactPipeline cleaning block. */
typedef struct FluctaraHostArtifactReport {
    uint32_t mode_code;
    uint32_t asr_rejected_components;
    double active_mains_hz;
    double imu_cancelled_rms;
    uint32_t block_vetoed;
    uint32_t micro_veto_mask;
} FluctaraHostArtifactReport;

/** Opaque handle for the stateful DSP audio synthesizer. */
typedef struct FluctaraHostSynthesizer FluctaraHostSynthesizer;

/** Opaque handle for the lookahead true-peak stereo limiter. */
typedef struct FluctaraHostLimiter FluctaraHostLimiter;

/** Opaque handle for the symmetric stereo DC blocker. */
typedef struct FluctaraHostDcBlocker FluctaraHostDcBlocker;

/** Opaque handle for the real-time closed-loop acoustic engine. */
typedef struct FluctaraHostClosedLoop FluctaraHostClosedLoop;

/** Opaque handle for the causal SSPE Kalman phase forecaster. */
typedef struct FluctaraHostSspe FluctaraHostSspe;

/** Opaque handle for the online ASR / IMU-RLS / mains-notch artifact pipeline. */
typedef struct FluctaraHostArtifactPipeline FluctaraHostArtifactPipeline;

/** Return the compiled C ABI version constant. */
uint32_t fluctara_host_abi_version(void);

/** Populate a FluctaraHostAbiInfo layout descriptor for runtime ABI verification. */
FluctaraHostStatus fluctara_host_abi_info(FluctaraHostAbiInfo *out_info);

/* --- DSP Engine --- */

FluctaraHostSynthesizer *fluctara_host_synth_create(uint32_t sample_rate_hz);
void fluctara_host_synth_destroy(FluctaraHostSynthesizer *handle);
FluctaraHostStatus fluctara_host_synth_reset(FluctaraHostSynthesizer *handle);
FluctaraHostStatus fluctara_host_synth_generate_binaural(
    FluctaraHostSynthesizer *handle,
    double carrier_hz,
    double beat_hz,
    float amplitude,
    size_t num_frames,
    float *out_interleaved_stereo
);
FluctaraHostStatus fluctara_host_synth_generate_isochronic(
    FluctaraHostSynthesizer *handle,
    double carrier_hz,
    double pulse_hz,
    float amplitude,
    double duty_cycle,
    size_t num_frames,
    float *out_mono
);

FluctaraHostLimiter *fluctara_host_limiter_create(
    uint32_t sample_rate_hz,
    double ceiling_dbtp,
    double lookahead_ms,
    double release_ms
);
void fluctara_host_limiter_destroy(FluctaraHostLimiter *handle);
FluctaraHostStatus fluctara_host_limiter_latency_frames(
    const FluctaraHostLimiter *handle,
    size_t *out_frames
);
FluctaraHostStatus fluctara_host_limiter_reset(FluctaraHostLimiter *handle);
FluctaraHostStatus fluctara_host_limiter_process_interleaved(
    FluctaraHostLimiter *handle,
    float *interleaved_stereo,
    size_t num_frames
);

FluctaraHostDcBlocker *fluctara_host_dc_blocker_create(
    uint32_t sample_rate_hz,
    double cutoff_hz
);
void fluctara_host_dc_blocker_destroy(FluctaraHostDcBlocker *handle);
FluctaraHostStatus fluctara_host_dc_blocker_reset(FluctaraHostDcBlocker *handle);
FluctaraHostStatus fluctara_host_dc_blocker_process_interleaved(
    FluctaraHostDcBlocker *handle,
    float *interleaved_stereo,
    size_t num_frames
);

/* --- Closed-Loop Engine --- */

/*
 * Mode 0 (slow-wave sleep cues) stays silent until the slot 0 EEG has shown 60 s of sustained
 * N2/N3 activity, and stops for 30 s at each sign of waking. The engine attaches this default
 * sleep gate by itself, for packets of 64 to 2048 Hz. Until the gate opens, telemetry value 3
 * (the refusal code) is 6.
 */

FluctaraHostClosedLoop *fluctara_host_closedloop_create(
    uint32_t sample_rate_hz,
    uint32_t mode_code
);
void fluctara_host_closedloop_destroy(FluctaraHostClosedLoop *handle);
FluctaraHostStatus fluctara_host_closedloop_reset(FluctaraHostClosedLoop *handle);
FluctaraHostStatus fluctara_host_closedloop_set_route_profile(
    FluctaraHostClosedLoop *handle,
    double output_latency_ms,
    bool is_bluetooth_a2dp,
    bool latency_measured
);
FluctaraHostStatus fluctara_host_closedloop_report_ring_overflow(
    FluctaraHostClosedLoop *handle,
    uint32_t dropped_slots,
    double host_now_ms,
    uint32_t *out_trust_code
);
FluctaraHostStatus fluctara_host_closedloop_ingest_samples(
    FluctaraHostClosedLoop *handle,
    size_t slot_idx,
    const double *samples,
    size_t sample_count,
    double sample_rate_hz,
    uint64_t clock_uncertainty_ns,
    uint32_t quality_flag_code,
    double host_enqueue_ms
);
FluctaraHostStatus fluctara_host_closedloop_render_interleaved(
    FluctaraHostClosedLoop *handle,
    size_t num_frames,
    double host_now_ms,
    float *out_interleaved_stereo
);
FluctaraHostStatus fluctara_host_closedloop_telemetry(
    const FluctaraHostClosedLoop *handle,
    FluctaraHostClosedLoopTelemetry *out_telemetry
);

/* --- Signal Engine --- */

FluctaraHostSspe *fluctara_host_sspe_create(
    double sample_rate_hz,
    double center_hz,
    double damping_a,
    double process_noise_var,
    double observation_noise_var,
    double initial_cov,
    bool adaptive_rms
);
void fluctara_host_sspe_destroy(FluctaraHostSspe *handle);
FluctaraHostStatus fluctara_host_sspe_reset(FluctaraHostSspe *handle);
FluctaraHostStatus fluctara_host_sspe_update_batch(
    FluctaraHostSspe *handle,
    const double *samples,
    size_t sample_count,
    FluctaraHostSspeForecast *out_forecast
);
FluctaraHostStatus fluctara_host_sspe_predict_horizon(
    const FluctaraHostSspe *handle,
    double horizon_s,
    FluctaraHostSspeForecast *out_forecast
);

FluctaraHostArtifactPipeline *fluctara_host_artifact_create(
    double sample_rate_hz,
    size_t n_channels,
    size_t imu_axes,
    uint8_t imu_mode,
    uint8_t mains_mode
);
void fluctara_host_artifact_destroy(FluctaraHostArtifactPipeline *handle);
FluctaraHostStatus fluctara_host_artifact_reset(FluctaraHostArtifactPipeline *handle);
FluctaraHostStatus fluctara_host_artifact_calibrate_asr_flat(
    FluctaraHostArtifactPipeline *handle,
    const double *baseline_flat,
    size_t n_samples
);
FluctaraHostStatus fluctara_host_artifact_process_block_flat(
    FluctaraHostArtifactPipeline *handle,
    double *eeg_flat_in_out,
    size_t n_samples,
    const double *imu_flat_optional,
    FluctaraHostArtifactReport *out_report
);

#ifdef __cplusplus
}
#endif

#endif /* FLUCTARA_HOST_H */
