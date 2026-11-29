/* SPDX-License-Identifier: AGPL-3.0-or-later
 * Commercial license available
 * © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
 * © Code 2020–2026 Miroslav Šotek. All rights reserved.
 * ORCID: 0009-0009-3560-0851
 * Contact: www.anulum.li | protoscience@anulum.li
 * Fluctara — Real C99 ABI Verification and Nondegenerate Shared-Fixture Parity Emitter
 */

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "fluctara_host.h"

#define TAU 6.283185307179586476925286766559

static uint32_t f32_to_bits(float v) {
    uint32_t bits = 0u;
    memcpy(&bits, &v, sizeof(bits));
    return bits;
}

static uint64_t f64_to_bits(double v) {
    uint64_t bits = 0u;
    memcpy(&bits, &v, sizeof(bits));
    return bits;
}

static void print_f32_bits_array(const float *buf, size_t len) {
    putchar('[');
    for (size_t i = 0; i < len; ++i) {
        if (i > 0) putchar(',');
        printf("%u", f32_to_bits(buf[i]));
    }
    putchar(']');
}

static void print_f64_bits_array(const double *buf, size_t len) {
    putchar('[');
    for (size_t i = 0; i < len; ++i) {
        if (i > 0) putchar(',');
        printf("\"%llu\"", (unsigned long long)f64_to_bits(buf[i]));
    }
    putchar(']');
}

int main(void) {
    /* 1. Verify ABI version and POD struct sizeof contract using uninitialized output struct */
    if (fluctara_host_abi_version() != FLUCTARA_HOST_ABI_VERSION) {
        fprintf(stderr, "ABI version mismatch\n");
        return 10;
    }
    FluctaraHostAbiInfo info; /* deliberately uninitialized per C output-only contract */
    if (fluctara_host_abi_info(&info) != FLUCTARA_HOST_OK) {
        fprintf(stderr, "abi_info failed\n");
        return 11;
    }
    if (info.abi_version != FLUCTARA_HOST_ABI_VERSION ||
        info.abi_info_size != (uint32_t)sizeof(FluctaraHostAbiInfo) ||
        info.telemetry_size != (uint32_t)sizeof(FluctaraHostClosedLoopTelemetry) ||
        info.sspe_forecast_size != (uint32_t)sizeof(FluctaraHostSspeForecast) ||
        info.artifact_report_size != (uint32_t)sizeof(FluctaraHostArtifactReport) ||
        info.closedloop_telemetry_len != FLUCTARA_HOST_TELEMETRY_LEN) {
        fprintf(stderr, "ABI struct layout mismatch\n");
        return 12;
    }

    /* 2. Null-pointer, invalid-argument, and misaligned-pointer refusal contracts */
    if (fluctara_host_abi_info(NULL) != FLUCTARA_HOST_ERR_NULL_POINTER) return 13;
    if (fluctara_host_synth_create(0u) != NULL) return 14;
    if (fluctara_host_closedloop_create(48000u, 99u) != NULL) return 15;
    {
        FluctaraHostSynthesizer *align_synth = fluctara_host_synth_create(48000u);
        if (!align_synth) return 16;
        uint8_t raw_bytes[64];
        memset(raw_bytes, 0xA5, sizeof(raw_bytes));
        float *misaligned = (float *)(raw_bytes + 1);
        if (fluctara_host_synth_generate_binaural(align_synth, 200.0, 10.0, 0.4f, 4u, misaligned) !=
            FLUCTARA_HOST_ERR_INVALID_ARG) {
            return 17;
        }
        fluctara_host_synth_destroy(align_synth);
    }

    /* 3. DSP fixture: empty-block continuity + uninitialized/poisoned output buffers + binaural & isochronic */
    FluctaraHostSynthesizer *synth_fresh = fluctara_host_synth_create(48000u);
    FluctaraHostSynthesizer *synth_after_empty = fluctara_host_synth_create(48000u);
    if (!synth_fresh || !synth_after_empty) return 20;

    /* Zero-frame calls MUST succeed (even with NULL output) and leave state untouched */
    if (fluctara_host_synth_generate_binaural(synth_after_empty, 999.0, 42.0, 0.9f, 0u, NULL) !=
        FLUCTARA_HOST_OK) return 21;
    if (fluctara_host_synth_generate_isochronic(synth_after_empty, 999.0, 20.0, 0.9f, 0.5, 0u, NULL) !=
        FLUCTARA_HOST_OK) return 22;

    float bin1[64 * 2];         /* deliberately uninitialized */
    float bin1_empty[64 * 2];
    memset(bin1_empty, 0xA5, sizeof(bin1_empty));
    float bin2[64 * 2];         /* deliberately uninitialized */
    float iso[64];              /* deliberately uninitialized */
    float iso_empty[64];
    memset(iso_empty, 0xA5, sizeof(iso_empty));

    if (fluctara_host_synth_generate_binaural(synth_fresh, 200.0, 10.0, 0.4f, 64u, bin1) != FLUCTARA_HOST_OK) return 23;
    if (fluctara_host_synth_generate_binaural(synth_after_empty, 200.0, 10.0, 0.4f, 64u, bin1_empty) != FLUCTARA_HOST_OK) return 24;
    if (memcmp(bin1, bin1_empty, sizeof(bin1)) != 0) {
        fprintf(stderr, "Empty-block binaural state continuity failed\n");
        return 25;
    }
    if (fluctara_host_synth_generate_binaural(synth_fresh, 240.0, 12.0, 0.8f, 64u, bin2) != FLUCTARA_HOST_OK) return 26;
    if (fluctara_host_synth_generate_isochronic(synth_fresh, 220.0, 8.0, 0.5f, 0.5, 64u, iso) != FLUCTARA_HOST_OK) return 27;
    if (fluctara_host_synth_generate_isochronic(synth_after_empty, 220.0, 8.0, 0.5f, 0.5, 64u, iso_empty) != FLUCTARA_HOST_OK) return 28;
    if (memcmp(iso, iso_empty, sizeof(iso)) != 0) {
        fprintf(stderr, "Empty-block isochronic state continuity failed\n");
        return 29;
    }

    /* 4. Independent DC blocker (128 frames) & post-delay true-peak limiter (512 frames past 250-frame lookahead) */
    float dc_buf[128 * 2];
    float lim_buf[512 * 2];
    if (fluctara_host_synth_generate_binaural(synth_fresh, 220.0, 10.0, 0.5f, 128u, dc_buf) != FLUCTARA_HOST_OK) return 30;
    for (size_t i = 0; i < 128u * 2u; ++i) {
        dc_buf[i] = dc_buf[i] + 0.35f;
    }
    if (fluctara_host_synth_generate_binaural(synth_fresh, 260.0, 12.0, 0.9f, 512u, lim_buf) != FLUCTARA_HOST_OK) return 31;
    for (size_t i = 0; i < 512u * 2u; ++i) {
        lim_buf[i] = lim_buf[i] * 2.5f;
    }
    fluctara_host_synth_destroy(synth_fresh);
    fluctara_host_synth_destroy(synth_after_empty);

    float dc_in_copy[128 * 2];
    float lim_in_copy[512 * 2];
    memcpy(dc_in_copy, dc_buf, sizeof(dc_buf));
    memcpy(lim_in_copy, lim_buf, sizeof(lim_buf));

    FluctaraHostDcBlocker *dc = fluctara_host_dc_blocker_create(48000u, 10.0);
    FluctaraHostLimiter *lim = fluctara_host_limiter_create(48000u, -1.0, 5.0, 50.0);
    if (!dc || !lim) return 32;
    size_t lat_frames; /* deliberately uninitialized */
    if (fluctara_host_limiter_latency_frames(lim, &lat_frames) != FLUCTARA_HOST_OK || lat_frames != 250u) return 33;
    if (fluctara_host_dc_blocker_process_interleaved(dc, dc_buf, 128u) != FLUCTARA_HOST_OK) return 34;
    if (fluctara_host_limiter_process_interleaved(lim, lim_buf, 512u) != FLUCTARA_HOST_OK) return 35;
    fluctara_host_dc_blocker_destroy(dc);
    fluctara_host_limiter_destroy(lim);

    /* Assert nondegenerate post-delay limiter output (> 500 nonzero samples) */
    size_t lim_nonzero = 0u;
    for (size_t i = 0; i < 512u * 2u; ++i) {
        if (fabsf(lim_buf[i]) > 1e-6f) ++lim_nonzero;
    }
    if (lim_nonzero < 500u) {
        fprintf(stderr, "Degenerate limiter output: %zu nonzero\n", lim_nonzero);
        return 36;
    }

    /* 5. Closed-loop 0.1 Hz RSA fed on PRIMARY SLOT 2 + empty-block no-op check + uninitialized PCM */
    FluctaraHostClosedLoop *cl = fluctara_host_closedloop_create(48000u, 2u);
    FluctaraHostClosedLoop *cl_empty = fluctara_host_closedloop_create(48000u, 2u);
    if (!cl || !cl_empty) return 40;
    if (fluctara_host_closedloop_set_route_profile(cl, 12.0, false, true) != FLUCTARA_HOST_OK) return 41;
    if (fluctara_host_closedloop_set_route_profile(cl_empty, 12.0, false, true) != FLUCTARA_HOST_OK) return 42;
    /* Zero-frame closed-loop render MUST be a state-preserving no-op returning OK */
    if (fluctara_host_closedloop_render_interleaved(cl_empty, 0u, 12.0, NULL) != FLUCTARA_HOST_OK) return 43;

    const double rr_samples[8] = {950.0, 960.0, 975.0, 980.0, 970.0, 955.0, 945.0, 950.0};
    if (fluctara_host_closedloop_ingest_samples(cl, 2u, rr_samples, 8u, 1.0, 500000u, 0u, 10.0) != FLUCTARA_HOST_OK) return 44;
    if (fluctara_host_closedloop_ingest_samples(cl_empty, 2u, rr_samples, 8u, 1.0, 500000u, 0u, 10.0) != FLUCTARA_HOST_OK) return 45;

    float cl_pcm[128 * 2];       /* deliberately uninitialized */
    float cl_pcm_empty[128 * 2];
    memset(cl_pcm_empty, 0xA5, sizeof(cl_pcm_empty));
    FluctaraHostClosedLoopTelemetry cl_tel; /* deliberately uninitialized */
    if (fluctara_host_closedloop_render_interleaved(cl, 128u, 12.0, cl_pcm) != FLUCTARA_HOST_OK) return 46;
    if (fluctara_host_closedloop_render_interleaved(cl_empty, 128u, 12.0, cl_pcm_empty) != FLUCTARA_HOST_OK) return 47;
    if (memcmp(cl_pcm, cl_pcm_empty, sizeof(cl_pcm)) != 0) {
        fprintf(stderr, "Empty-block closed-loop state continuity failed\n");
        return 48;
    }
    if (fluctara_host_closedloop_telemetry(cl, &cl_tel) != FLUCTARA_HOST_OK) return 49;
    fluctara_host_closedloop_destroy(cl);
    fluctara_host_closedloop_destroy(cl_empty);

    size_t cl_nonzero = 0u;
    for (size_t i = 0; i < 128u * 2u; ++i) {
        if (fabsf(cl_pcm[i]) > 1e-6f) ++cl_nonzero;
    }
    if (cl_nonzero < 200u) {
        fprintf(stderr, "Degenerate closed-loop RSA output: %zu nonzero\n", cl_nonzero);
        return 50;
    }

    /* 6. SSPE Kalman phase forecaster fixture */
    FluctaraHostSspe *sspe = fluctara_host_sspe_create(250.0, 10.0, 0.99, 0.01, 0.05, 1.0, true);
    if (!sspe) return 60;
    double sspe_in[64];
    for (size_t i = 0; i < 64u; ++i) {
        sspe_in[i] = 25.0 * cos(TAU * 10.0 * (double)i / 250.0);
    }
    FluctaraHostSspeForecast sspe_upd;  /* deliberately uninitialized */
    FluctaraHostSspeForecast sspe_pred; /* deliberately uninitialized */
    if (fluctara_host_sspe_update_batch(sspe, sspe_in, 64u, &sspe_upd) != FLUCTARA_HOST_OK) return 61;
    if (fluctara_host_sspe_predict_horizon(sspe, 0.02, &sspe_pred) != FLUCTARA_HOST_OK) return 62;
    fluctara_host_sspe_destroy(sspe);

    /* 7A. Artifact pipeline — uncalibrated 4-channel micro-veto fallback fixture */
    FluctaraHostArtifactPipeline *art_fb = fluctara_host_artifact_create(250.0, 4u, 3u, 0u, 2u);
    if (!art_fb) return 70;
    double eeg_fb_in[4 * 64];
    double eeg_fb_clean[4 * 64];
    double imu_fb_in[3 * 64];
    for (size_t ch = 0; ch < 4u; ++ch) {
        for (size_t i = 0; i < 64u; ++i) {
            double v = 12.0 * sin(TAU * (8.0 + (double)ch) * (double)i / 250.0) +
                       4.0 * sin(TAU * 50.0 * (double)i / 250.0);
            eeg_fb_in[ch * 64u + i] = v;
            eeg_fb_clean[ch * 64u + i] = v;
        }
    }
    for (size_t ax = 0; ax < 3u; ++ax) {
        for (size_t i = 0; i < 64u; ++i) {
            imu_fb_in[ax * 64u + i] = 0.02 * cos(TAU * (1.5 + (double)ax) * (double)i / 250.0);
        }
    }
    FluctaraHostArtifactReport art_fb_rep; /* deliberately uninitialized */
    if (fluctara_host_artifact_process_block_flat(art_fb, eeg_fb_clean, 64u, imu_fb_in, &art_fb_rep) !=
        FLUCTARA_HOST_OK) return 71;
    fluctara_host_artifact_destroy(art_fb);
    if (art_fb_rep.mode_code != 1u) {
        fprintf(stderr, "Expected fallback mode_code 1, got %u\n", art_fb_rep.mode_code);
        return 72;
    }

    /* 7B. Artifact pipeline — calibrated 8-channel Online ASR fixture (3.0 s clean baseline + spike burst) */
    FluctaraHostArtifactPipeline *art_asr = fluctara_host_artifact_create(250.0, 8u, 3u, 0u, 2u);
    if (!art_asr) return 75;
    enum { ASR_CAL_SAMPLES = 750, ASR_BLK_SAMPLES = 64 };
    double *asr_cal = (double *)malloc(8u * ASR_CAL_SAMPLES * sizeof(double));
    double asr_eeg_in[8 * ASR_BLK_SAMPLES];
    double asr_eeg_clean[8 * ASR_BLK_SAMPLES];
    double asr_imu_in[3 * ASR_BLK_SAMPLES];
    if (!asr_cal) return 76;
    for (size_t ch = 0; ch < 8u; ++ch) {
        for (size_t i = 0; i < (size_t)ASR_CAL_SAMPLES; ++i) {
            double t = (double)i / 250.0;
            double v = 8.0 * sin(TAU * (6.5 + 0.9 * (double)ch) * t + 0.37 * (double)ch) +
                       5.0 * cos(TAU * (11.3 + 1.3 * (double)ch) * t + 0.71 * (double)ch) +
                       3.0 * sin(TAU * (19.7 + 0.6 * (double)ch) * t + 1.13 * (double)ch);
            asr_cal[ch * (size_t)ASR_CAL_SAMPLES + i] = v;
        }
    }
    if (fluctara_host_artifact_calibrate_asr_flat(art_asr, asr_cal, (size_t)ASR_CAL_SAMPLES) !=
        FLUCTARA_HOST_OK) {
        fprintf(stderr, "ASR calibration failed\n");
        free(asr_cal);
        return 77;
    }
    for (size_t ch = 0; ch < 8u; ++ch) {
        for (size_t i = 0; i < (size_t)ASR_BLK_SAMPLES; ++i) {
            double t = (double)i / 250.0;
            double v = 8.0 * sin(TAU * (6.5 + 0.9 * (double)ch) * t + 0.37 * (double)ch) +
                       5.0 * cos(TAU * (11.3 + 1.3 * (double)ch) * t + 0.71 * (double)ch);
            /* Inject a large localized ocular/motion burst on channels 0 & 1 */
            if (ch < 2u && i >= 16u && i < 48u) {
                v += 350.0 * sin(TAU * 4.0 * (double)(i - 16u) / 32.0);
            }
            asr_eeg_in[ch * (size_t)ASR_BLK_SAMPLES + i] = v;
            asr_eeg_clean[ch * (size_t)ASR_BLK_SAMPLES + i] = v;
        }
    }
    for (size_t ax = 0; ax < 3u; ++ax) {
        for (size_t i = 0; i < (size_t)ASR_BLK_SAMPLES; ++i) {
            asr_imu_in[ax * (size_t)ASR_BLK_SAMPLES + i] =
                0.01 * cos(TAU * (1.5 + (double)ax) * (double)i / 250.0);
        }
    }
    FluctaraHostArtifactReport art_asr_rep; /* deliberately uninitialized */
    if (fluctara_host_artifact_process_block_flat(art_asr, asr_eeg_clean, (size_t)ASR_BLK_SAMPLES, asr_imu_in, &art_asr_rep) !=
        FLUCTARA_HOST_OK) {
        free(asr_cal);
        return 78;
    }
    fluctara_host_artifact_destroy(art_asr);
    if (art_asr_rep.mode_code != 0u || art_asr_rep.asr_rejected_components < 1u) {
        fprintf(stderr, "Expected calibrated OnlineAsr mode=0 with >=1 rejected component, got mode=%u rej=%u\n",
                art_asr_rep.mode_code, art_asr_rep.asr_rejected_components);
        free(asr_cal);
        return 79;
    }

    /* Emit deterministic IEEE-754 bit-exact JSON payload */
    const double sspe_pred_vec[13] = {
        sspe_pred.horizon_s,
        sspe_pred.predicted_phase_rad,
        sspe_pred.predicted_amplitude,
        sspe_pred.resultant_length,
        sspe_pred.circular_variance,
        sspe_pred.phase_std_rad,
        sspe_pred.phase_variance_rad2,
        sspe_pred.tangential_variance,
        sspe_pred.state_mean_0,
        sspe_pred.state_mean_1,
        sspe_pred.state_cov_00,
        sspe_pred.state_cov_01,
        sspe_pred.state_cov_11
    };

    printf("{\"abi_version\":%u,\"limiter_latency_frames\":%zu,\"binaural_block1_bits\":",
           info.abi_version, lat_frames);
    print_f32_bits_array(bin1, 64u * 2u);
    printf(",\"binaural_block2_bits\":");
    print_f32_bits_array(bin2, 64u * 2u);
    printf(",\"isochronic_bits\":");
    print_f32_bits_array(iso, 64u);
    printf(",\"dc_in_bits\":");
    print_f32_bits_array(dc_in_copy, 128u * 2u);
    printf(",\"dc_out_bits\":");
    print_f32_bits_array(dc_buf, 128u * 2u);
    printf(",\"limiter_in_bits\":");
    print_f32_bits_array(lim_in_copy, 512u * 2u);
    printf(",\"limiter_out_bits\":");
    print_f32_bits_array(lim_buf, 512u * 2u);
    printf(",\"closedloop_pcm_bits\":");
    print_f32_bits_array(cl_pcm, 128u * 2u);
    printf(",\"closedloop_telemetry_bits\":");
    print_f64_bits_array(cl_tel.values, FLUCTARA_HOST_TELEMETRY_LEN);
    printf(",\"sspe_in_bits\":");
    print_f64_bits_array(sspe_in, 64u);
    printf(",\"sspe_predict_bits\":");
    print_f64_bits_array(sspe_pred_vec, 13u);
    printf(",\"eeg_fb_in_bits\":");
    print_f64_bits_array(eeg_fb_in, 4u * 64u);
    printf(",\"imu_fb_in_bits\":");
    print_f64_bits_array(imu_fb_in, 3u * 64u);
    printf(",\"artifact_fb_cleaned_bits\":");
    print_f64_bits_array(eeg_fb_clean, 4u * 64u);
    printf(",\"artifact_fb_mode_code\":%u,\"artifact_fb_vetoed\":%u,\"artifact_fb_mask\":%u",
           art_fb_rep.mode_code, art_fb_rep.block_vetoed, art_fb_rep.micro_veto_mask);
    printf(",\"asr_cal_bits\":");
    print_f64_bits_array(asr_cal, 8u * (size_t)ASR_CAL_SAMPLES);
    printf(",\"asr_eeg_in_bits\":");
    print_f64_bits_array(asr_eeg_in, 8u * (size_t)ASR_BLK_SAMPLES);
    printf(",\"asr_imu_in_bits\":");
    print_f64_bits_array(asr_imu_in, 3u * (size_t)ASR_BLK_SAMPLES);
    printf(",\"artifact_asr_cleaned_bits\":");
    print_f64_bits_array(asr_eeg_clean, 8u * (size_t)ASR_BLK_SAMPLES);
    printf(",\"artifact_asr_mode_code\":%u,\"artifact_asr_rejected\":%u,\"artifact_asr_vetoed\":%u,\"artifact_asr_mask\":%u}\n",
           art_asr_rep.mode_code, art_asr_rep.asr_rejected_components,
           art_asr_rep.block_vetoed, art_asr_rep.micro_veto_mask);
    free(asr_cal);
    return 0;
}
