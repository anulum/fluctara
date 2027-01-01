// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Native Desktop & Mobile Host Core

//! Unified Rust host core exposing Fluctara's DSP, closed-loop, and signal-conditioning engines
//! behind two complementary binary contracts:
//!
//! 1. **Versioned C99 ABI ([`c_abi`], `include/fluctara_host.h`):** opaque handles, explicit
//!    `#[repr(C)]` layout descriptors, caller-safe status codes, and a `catch_unwind` panic
//!    firewall suitable for C, C++, desktop Tauri hosts, and embedded audio bridges.
//! 2. **UniFFI multi-language bindings ([`uniffi_api`]):** type-safe Swift, Kotlin, and Python
//!    bindings generated directly from the compiled library for future desktop and mobile hosts.
//!
//! Both surfaces delegate to the identical pure-Rust algorithms compiled into `fluctara-wasm`
//! (`fluctara-dsp-core`, `fluctara-audio` with default features disabled, `fluctara-closedloop`,
//! and `fluctara-signal`). Outputs are deterministic algorithmic results and do not establish
//! hardware output calibration, acoustic delivery, or clinical claims.

#![deny(missing_docs)]

uniffi::setup_scaffolding!();

/// Stable versioned C99 ABI exports (`fluctara_host_*`) with panic firewall.
#[allow(unsafe_code, reason = "C ABI pointer validation and exported symbols")]
pub mod c_abi;
/// Allocation-bounded safe Rust engine wrappers shared by C ABI and UniFFI.
pub mod engine;
/// UniFFI multi-language bindings (`Swift`, `Kotlin`, `Python`) for native hosts.
pub mod uniffi_api;

pub use c_abi::{
    FluctaraHostAbiInfo, FluctaraHostArtifactPipeline, FluctaraHostArtifactReport,
    FluctaraHostClosedLoop, FluctaraHostClosedLoopTelemetry, FluctaraHostDcBlocker,
    FluctaraHostLimiter, FluctaraHostSspe, FluctaraHostSspeForecast, FluctaraHostStatus,
    FluctaraHostSynthesizer,
};
pub use engine::{
    CoreArtifactPipeline, CoreArtifactSummary, CoreAudioSynthesizer, CoreClosedLoopEngine,
    CoreDcBlocker, CoreSspeForecaster, CoreTruePeakLimiter, HOST_ABI_VERSION, HostCoreError,
};
pub use uniffi_api::{
    HostAbiMetadata, HostArtifactBlockOutput, HostArtifactPipeline, HostAudioSynthesizer,
    HostBindingError, HostClosedLoopEngine, HostDcBlocker, HostSspeForecast, HostSspeForecaster,
    HostTruePeakLimiter, host_abi_metadata,
};

#[cfg(test)]
mod closedloop_concurrency;

#[cfg(test)]
#[allow(unsafe_code, reason = "in-process calls through the public C ABI")]
mod tests {
    use super::*;

    #[test]
    fn slow_wave_cues_of_a_native_host_wait_for_the_default_sleep_gate() {
        let mut engine = CoreClosedLoopEngine::new(48_000, 0).expect("engine");
        engine.set_route_profile(6.0, false, true).expect("route");
        let mut peak = 0.0_f32;
        // 20 s of a 0.85 Hz, 60 uV slow wave, loud and steady enough to start cues without a gate.
        for packet in 0..200_u32 {
            let now_ms = f64::from(packet) * 100.0;
            let eeg: Vec<f64> = (0..25)
                .map(|k| {
                    let t = f64::from(packet * 25 + k) / 250.0;
                    60.0 * (core::f64::consts::TAU * 0.85 * t).cos()
                })
                .collect();
            engine
                .ingest_samples(0, &eeg, 250.0, 500_000, 0, now_ms)
                .expect("packet");
            let mut pcm = vec![0.0_f32; 2 * 4_800];
            for (quantum, block) in pcm.chunks_mut(2 * 120).enumerate() {
                engine
                    .render_interleaved_into(now_ms + quantum as f64 * 2.5, block)
                    .expect("quantum");
            }
            peak = pcm.iter().fold(peak, |p, v| p.max(v.abs()));
        }
        assert_eq!(peak, 0.0);
        assert_eq!(engine.telemetry()[3], 6.0);
        assert_eq!(engine.telemetry()[11], 0.0);
    }

    #[test]
    fn c_abi_and_uniffi_match_bit_for_bit_across_all_three_engines() {
        // 1. ABI version & layout info
        assert_eq!(c_abi::fluctara_host_abi_version(), HOST_ABI_VERSION);
        let mut info = FluctaraHostAbiInfo {
            abi_version: 0,
            abi_info_size: 0,
            telemetry_size: 0,
            sspe_forecast_size: 0,
            artifact_report_size: 0,
            closedloop_telemetry_len: 0,
        };
        assert_eq!(
            // SAFETY: `info` is a live, exclusively borrowed struct of the type the call writes.
            unsafe { c_abi::fluctara_host_abi_info(&mut info) },
            FluctaraHostStatus::Ok
        );
        assert_eq!(info.abi_version, HOST_ABI_VERSION);
        assert_eq!(info.closedloop_telemetry_len, 16);
        assert_eq!(
            // SAFETY: null is the refusal case the function checks before any write.
            unsafe { c_abi::fluctara_host_abi_info(core::ptr::null_mut()) },
            FluctaraHostStatus::NullPointer
        );
        assert_eq!(host_abi_metadata().abi_version, HOST_ABI_VERSION);

        // 2. DSP binaural + isochronic + limiter + DC blocker parity
        let synth_u = HostAudioSynthesizer::new(48_000).expect("synth");
        let bin_u = synth_u
            .generate_binaural(200.0, 10.0, 0.4, 256)
            .expect("bin");
        let iso_u = synth_u
            .generate_isochronic(220.0, 8.0, 0.5, 0.5, 256)
            .expect("iso");

        let synth_c = c_abi::fluctara_host_synth_create(48_000);
        assert!(!synth_c.is_null());
        let mut bin_c = vec![0.0_f32; 512];
        let mut iso_c = vec![0.0_f32; 256];
        assert_eq!(
            // SAFETY: `synth_c` is a live handle; `bin_c` holds 512 `f32` values, two channels of
            // 256 frames.
            unsafe {
                c_abi::fluctara_host_synth_generate_binaural(
                    synth_c,
                    200.0,
                    10.0,
                    0.4,
                    256,
                    bin_c.as_mut_ptr(),
                )
            },
            FluctaraHostStatus::Ok
        );
        assert_eq!(
            // SAFETY: `synth_c` is a live handle; `iso_c` holds 256 `f32` values, one per frame.
            unsafe {
                c_abi::fluctara_host_synth_generate_isochronic(
                    synth_c,
                    220.0,
                    8.0,
                    0.5,
                    0.5,
                    256,
                    iso_c.as_mut_ptr(),
                )
            },
            FluctaraHostStatus::Ok
        );
        assert_eq!(bin_u, bin_c);
        assert_eq!(iso_u, iso_c);
        // SAFETY: `synth_c` is a live handle and is not used after this call.
        unsafe { c_abi::fluctara_host_synth_destroy(synth_c) };

        let lim_u = HostTruePeakLimiter::new(48_000, -1.0, 5.0, 50.0).expect("lim");
        let dc_u = HostDcBlocker::new(48_000, 10.0).expect("dc");
        let mut loud = bin_u.iter().map(|&v| v * 3.0 + 0.15).collect::<Vec<_>>();
        let dc_out_u = dc_u.process_interleaved(loud.clone()).expect("dc proc");
        let lim_out_u = lim_u
            .process_interleaved(dc_out_u.clone())
            .expect("lim proc");

        let dc_c = c_abi::fluctara_host_dc_blocker_create(48_000, 10.0);
        let lim_c = c_abi::fluctara_host_limiter_create(48_000, -1.0, 5.0, 50.0);
        assert_eq!(
            // SAFETY: `dc_c` is a live handle; `loud` holds 512 values, two channels of 256 frames.
            unsafe {
                c_abi::fluctara_host_dc_blocker_process_interleaved(dc_c, loud.as_mut_ptr(), 256)
            },
            FluctaraHostStatus::Ok
        );
        assert_eq!(loud, dc_out_u);
        assert_eq!(
            // SAFETY: `lim_c` is a live handle; `loud` holds 512 values, two channels of 256
            // frames.
            unsafe {
                c_abi::fluctara_host_limiter_process_interleaved(lim_c, loud.as_mut_ptr(), 256)
            },
            FluctaraHostStatus::Ok
        );
        assert_eq!(loud, lim_out_u);
        // SAFETY: both handles are live and are not used after these calls.
        unsafe {
            c_abi::fluctara_host_dc_blocker_destroy(dc_c);
            c_abi::fluctara_host_limiter_destroy(lim_c);
        }

        // 3. Closed-loop engine parity on primary RSA slot 2 + zero-frame no-op
        let cl_u = HostClosedLoopEngine::new(48_000, 2).expect("cl");
        cl_u.set_route_profile(12.0, false, true).expect("route");
        assert!(cl_u.render_interleaved(0, 10.0).expect("empty").is_empty());
        let rr = vec![950.0, 960.0, 975.0, 980.0, 970.0, 955.0, 945.0, 950.0];
        cl_u.ingest_samples(2, rr.clone(), 1.0, 500_000, 0, 10.0)
            .expect("ingest");
        let pcm_u = cl_u.render_interleaved(128, 10.0).expect("render");
        assert!(pcm_u.iter().filter(|v| v.abs() > 1e-6).count() >= 200);
        let tel_u = cl_u.telemetry().expect("tel");

        let cl_c = c_abi::fluctara_host_closedloop_create(48_000, 2);
        assert_eq!(
            // SAFETY: `cl_c` is a live handle from `fluctara_host_closedloop_create`.
            unsafe { c_abi::fluctara_host_closedloop_set_route_profile(cl_c, 12.0, false, true) },
            FluctaraHostStatus::Ok
        );
        assert_eq!(
            // SAFETY: `cl_c` is a live handle; zero frames write nothing, so the null buffer is
            // never written.
            unsafe {
                c_abi::fluctara_host_closedloop_render_interleaved(
                    cl_c,
                    0,
                    10.0,
                    core::ptr::null_mut(),
                )
            },
            FluctaraHostStatus::Ok
        );
        assert_eq!(
            // SAFETY: `cl_c` is a live handle; `rr` provides `rr.len()` readable `f64` values.
            unsafe {
                c_abi::fluctara_host_closedloop_ingest_samples(
                    cl_c,
                    2,
                    rr.as_ptr(),
                    rr.len(),
                    1.0,
                    500_000,
                    0,
                    10.0,
                )
            },
            FluctaraHostStatus::Ok
        );
        let mut pcm_c = vec![0.0_f32; 256];
        assert_eq!(
            // SAFETY: `cl_c` is a live handle; `pcm_c` holds 256 `f32` values, two channels of 128
            // frames.
            unsafe {
                c_abi::fluctara_host_closedloop_render_interleaved(
                    cl_c,
                    128,
                    10.0,
                    pcm_c.as_mut_ptr(),
                )
            },
            FluctaraHostStatus::Ok
        );
        let mut tel_c = FluctaraHostClosedLoopTelemetry { values: [0.0; 16] };
        assert_eq!(
            // SAFETY: `cl_c` is a live handle; `tel_c` is an exclusively borrowed telemetry struct.
            unsafe { c_abi::fluctara_host_closedloop_telemetry(cl_c, &mut tel_c) },
            FluctaraHostStatus::Ok
        );
        assert_eq!(pcm_u, pcm_c);
        assert_eq!(tel_u.as_slice(), tel_c.values.as_slice());
        // SAFETY: `cl_c` is a live handle and is not used after this call.
        unsafe { c_abi::fluctara_host_closedloop_destroy(cl_c) };

        // 4. Signal engine (SSPE + ArtifactPipeline) parity
        let sspe_u =
            HostSspeForecaster::new(250.0, 10.0, 0.99, 0.01, 0.05, 1.0, true).expect("sspe");
        let samples: Vec<f64> = (0..128)
            .map(|i| (core::f64::consts::TAU * 10.0 * (i as f64) / 250.0).sin())
            .collect();
        let f_u = sspe_u.update_batch(samples.clone()).expect("batch");
        let p_u = sspe_u.predict_horizon(0.02).expect("horizon");

        let sspe_c = c_abi::fluctara_host_sspe_create(250.0, 10.0, 0.99, 0.01, 0.05, 1.0, true);
        let mut f_c = FluctaraHostSspeForecast {
            horizon_s: 0.0,
            predicted_phase_rad: 0.0,
            predicted_amplitude: 0.0,
            resultant_length: 0.0,
            circular_variance: 0.0,
            phase_std_rad: 0.0,
            phase_variance_rad2: 0.0,
            tangential_variance: 0.0,
            state_mean_0: 0.0,
            state_mean_1: 0.0,
            state_cov_00: 0.0,
            state_cov_01: 0.0,
            state_cov_11: 0.0,
        };
        let mut p_c = f_c;
        assert_eq!(
            // SAFETY: `sspe_c` is a live handle; `samples` provides `samples.len()` readable values
            // and `f_c` is exclusively borrowed.
            unsafe {
                c_abi::fluctara_host_sspe_update_batch(
                    sspe_c,
                    samples.as_ptr(),
                    samples.len(),
                    &mut f_c,
                )
            },
            FluctaraHostStatus::Ok
        );
        assert_eq!(
            // SAFETY: `sspe_c` is a live handle; `p_c` is exclusively borrowed.
            unsafe { c_abi::fluctara_host_sspe_predict_horizon(sspe_c, 0.02, &mut p_c) },
            FluctaraHostStatus::Ok
        );
        assert_eq!(
            f_u.predicted_phase_rad.to_bits(),
            f_c.predicted_phase_rad.to_bits()
        );
        assert_eq!(
            p_u.phase_variance_rad2.to_bits(),
            p_c.phase_variance_rad2.to_bits()
        );
        // SAFETY: `sspe_c` is a live handle and is not used after this call.
        unsafe { c_abi::fluctara_host_sspe_destroy(sspe_c) };

        let art_u = HostArtifactPipeline::new(250.0, 4, 3, 0, 2).expect("art");
        let eeg: Vec<f64> = (0..4 * 64)
            .map(|i| 15.0 * (core::f64::consts::TAU * 10.0 * (i as f64) / 250.0).sin())
            .collect();
        let imu = vec![0.01_f64; 3 * 64];
        let out_u = art_u
            .process_block_flat(eeg.clone(), 64, Some(imu.clone()))
            .expect("art proc");

        let art_c = c_abi::fluctara_host_artifact_create(250.0, 4, 3, 0, 2);
        let mut eeg_c = eeg;
        let mut rep_c = FluctaraHostArtifactReport {
            mode_code: 99,
            asr_rejected_components: 99,
            active_mains_hz: 0.0,
            imu_cancelled_rms: 0.0,
            block_vetoed: 99,
            micro_veto_mask: 99,
        };
        assert_eq!(
            // SAFETY: `art_c` is a live handle; `eeg_c` holds 4 x 64 values, `imu` 3 x 64 and
            // `rep_c` is exclusively borrowed.
            unsafe {
                c_abi::fluctara_host_artifact_process_block_flat(
                    art_c,
                    eeg_c.as_mut_ptr(),
                    64,
                    imu.as_ptr(),
                    &mut rep_c,
                )
            },
            FluctaraHostStatus::Ok
        );
        assert_eq!(out_u.cleaned_eeg_flat, eeg_c);
        assert_eq!(out_u.mode_code, rep_c.mode_code);
        assert_eq!(out_u.micro_veto_mask, rep_c.micro_veto_mask);
        // SAFETY: `art_c` is a live handle and is not used after this call.
        unsafe { c_abi::fluctara_host_artifact_destroy(art_c) };
    }

    #[test]
    fn c_abi_rejects_null_pointers_and_invalid_parameters_cleanly() {
        assert!(c_abi::fluctara_host_synth_create(0).is_null());
        assert!(c_abi::fluctara_host_closedloop_create(48_000, 99).is_null());
        assert!(c_abi::fluctara_host_artifact_create(250.0, 4, 3, 9, 0).is_null());
        assert_eq!(
            // SAFETY: null is the refusal case the function checks first.
            unsafe { c_abi::fluctara_host_synth_reset(core::ptr::null_mut()) },
            FluctaraHostStatus::NullPointer
        );
        assert_eq!(
            // SAFETY: the null handle is refused before the null output buffer could be written.
            unsafe {
                c_abi::fluctara_host_closedloop_render_interleaved(
                    core::ptr::null_mut(),
                    128,
                    0.0,
                    core::ptr::null_mut(),
                )
            },
            FluctaraHostStatus::NullPointer
        );
        // Uninitialized output buffers (MaybeUninit) & misaligned pointer refusal
        let synth = c_abi::fluctara_host_synth_create(48_000);
        assert!(!synth.is_null());
        let mut uninit_bin = [core::mem::MaybeUninit::<f32>::uninit(); 16];
        assert_eq!(
            // SAFETY: `synth` is a live handle; eight frames write 16 `f32` values into
            // `uninit_bin` without reading them.
            unsafe {
                c_abi::fluctara_host_synth_generate_binaural(
                    synth,
                    200.0,
                    10.0,
                    0.4,
                    8,
                    uninit_bin.as_mut_ptr().cast::<f32>(),
                )
            },
            FluctaraHostStatus::Ok
        );
        let init_vals: Vec<f32> = uninit_bin
            .iter()
            // SAFETY: the binaural call above initialised all 16 slots of `uninit_bin`.
            .map(|slot| unsafe { slot.assume_init() })
            .collect();
        assert!(init_vals.iter().all(|v| v.is_finite()));
        let mut raw_bytes = [0xA5_u8; 64];
        // SAFETY: offset 1 stays inside the 64-byte `raw_bytes`; the pointer is only passed to a
        // call that refuses it.
        let misaligned = unsafe { raw_bytes.as_mut_ptr().add(1).cast::<f32>() };
        assert_eq!(
            // SAFETY: `synth` is a live handle; the misaligned pointer is refused before any write.
            unsafe {
                c_abi::fluctara_host_synth_generate_binaural(synth, 200.0, 10.0, 0.4, 4, misaligned)
            },
            FluctaraHostStatus::InvalidArg
        );
        // SAFETY: `synth` is a live handle and is not used after this call.
        unsafe { c_abi::fluctara_host_synth_destroy(synth) };

        // Safe null destroys must never crash
        // SAFETY: a null handle is the documented no-op case of each destroy function.
        unsafe {
            c_abi::fluctara_host_synth_destroy(core::ptr::null_mut());
            c_abi::fluctara_host_limiter_destroy(core::ptr::null_mut());
            c_abi::fluctara_host_dc_blocker_destroy(core::ptr::null_mut());
            c_abi::fluctara_host_closedloop_destroy(core::ptr::null_mut());
            c_abi::fluctara_host_sspe_destroy(core::ptr::null_mut());
            c_abi::fluctara_host_artifact_destroy(core::ptr::null_mut());
        }
    }
}
