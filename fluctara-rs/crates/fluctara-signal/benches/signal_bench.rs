// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Signal Benches
//! Criterion workloads for existing signal primitives.
//!
//! The 44,100-sample biquad buffer and filter state persist across iterations;
//! the 1024-point FFT also repeatedly transforms its mutated complex buffer.
//! Welch uses 4096 constant samples at 256 Hz,256-sample segments/50% overlap.
//! Permutation entropy uses 1024 constant samples with order 3/delay 1.
//! These workload definitions are not validation or independent fresh-input
//! timing experiments; published timing requires an actual bounded benchmark run.

use criterion::{Criterion, criterion_group, criterion_main};
use fluctara_signal::artifact::{ArtifactBlockScratch, ArtifactPipeline, ArtifactPipelineConfig};
use fluctara_signal::fft::FFTProcessor;
use fluctara_signal::filters::{BiquadFilter, FilterType};
use fluctara_signal::loopback_qual::{
    LoopbackProbeConfig, analyze_loopback_capture, build_loopback_probe,
};
use fluctara_signal::phase_forecaster::{BurgArPredictor, SspeConfig, SspePhaseForecaster};
use fluctara_signal::sensor_projector::{
    ChannelProjectionConfig, PhaseEstimatorMode, SensorProjector,
};
use fluctara_types::frame::{
    ChannelDescriptor, FRAME_SCHEMA_V1, FrameHeader, PrivacyClass, SampleLayout, SamplePayload,
    SamplingRate, SignalFrame, SourceIdentity,
};
use fluctara_types::time::{SCIENTIFIC_TIME_SCHEMA_V1, TimeOrigin, TimePoint, TimeRole};
use num_complex::Complex64;
use std::collections::BTreeMap;
use std::hint::black_box;

fn bench_biquad_filter_1s(c: &mut Criterion) {
    let mut filter = BiquadFilter::new(FilterType::Lowpass, 44100.0, 1000.0, 0.707);
    let mut buffer = vec![0.1f64; 44100];
    c.bench_function("biquad_filter_1s", |b| {
        b.iter(|| filter.process_buffer(black_box(&mut buffer)))
    });
}

fn bench_fft_1024(c: &mut Criterion) {
    let mut buf = vec![Complex64::new(0.1, 0.0); 1024];
    let proc = FFTProcessor::new(44100.0, 1024);
    c.bench_function("fft_in_place_1024", |b| {
        b.iter(|| proc.fft_in_place(black_box(&mut buf)))
    });
}

fn bench_welch_psd_4096(c: &mut Criterion) {
    let signal = vec![0.1f64; 4096];
    c.bench_function("welch_psd_4096", |b| {
        b.iter(|| fluctara_signal::fft::welch_psd(black_box(&signal), 256.0, 256, 0.5))
    });
}

fn bench_permutation_entropy_1024(c: &mut Criterion) {
    let signal = vec![0.1f64; 1024];
    c.bench_function("permutation_entropy_1024", |b| {
        b.iter(|| fluctara_signal::eeg::permutation_entropy(black_box(&signal), 3, 1))
    });
}

fn bench_sensor_projector_4ch_256hz_32samples(c: &mut Criterion) {
    let mut projector = SensorProjector::new();
    for ch in 0..4u16 {
        projector
            .configure_channel(
                "eeg.bus",
                ch,
                ChannelProjectionConfig {
                    mode: PhaseEstimatorMode::CausalQuadraturePll,
                    center_hz: Some(10.0),
                    transport_latency_s: 0.003,
                    transport_jitter_s: 0.0005,
                    kuramoto_obs_idx: Some(ch as usize),
                },
            )
            .expect("valid bench channel config");
    }
    let channels: Vec<ChannelDescriptor> = (0..4u16)
        .map(|idx| ChannelDescriptor {
            index: idx,
            channel_id: format!("ch{idx}"),
            measure_id: "eeg.potential".into(),
            unit_ucum: "uV".into(),
            axes: vec![],
            body_site: None,
        })
        .collect();
    let mut samples = Vec::with_capacity(4 * 32);
    for ch in 0..4 {
        for n in 0..32 {
            let phase = 2.0 * core::f64::consts::PI * 10.0 * (n as f64) / 256.0 + 0.3 * (ch as f64);
            samples.push(25.0 * libm::cos(phase));
        }
    }
    let frame = SignalFrame {
        header: FrameHeader {
            schema: FRAME_SCHEMA_V1.into(),
            frame_id: "eeg.bus:1".into(),
            stream_id: "eeg.bus".into(),
            source: SourceIdentity {
                source_id: "bench-eeg".into(),
                source_kind: "neuro.eeg".into(),
                manufacturer: None,
                model: None,
                firmware: None,
                hardware_id_hash: None,
                simulated: true,
            },
            time: TimePoint {
                schema: SCIENTIFIC_TIME_SCHEMA_V1.into(),
                role: TimeRole::SyntheticSimulation,
                origin: TimeOrigin::Synthetic,
                domain_id: "simulation:eeg.bus".into(),
                epoch_id: "bench-epoch".into(),
                ticks: 1_000_000,
                sequence: Some(1),
                uncertainty_ns: 500_000,
            },
            privacy_class: PrivacyClass::Health,
            authorization_refs: vec![],
            quality: vec![],
            calibration_refs: vec![],
            transformation_refs: vec![],
        },
        sampling_rate: SamplingRate {
            numerator_hz: 256,
            denominator: 1,
        },
        sample_count: 32,
        layout: SampleLayout::ChannelMajor,
        channels,
        samples: SamplePayload::Float64(samples),
        missing: vec![],
        extensions: BTreeMap::new(),
    };
    c.bench_function("sensor_projector_4ch_256hz_32samples", |b| {
        b.iter(|| {
            projector
                .ingest_frame(black_box(&frame))
                .expect("valid frame")
        })
    });
}

fn bench_sspe_update_and_predict_sample(c: &mut Criterion) {
    let cfg = SspeConfig::narrowband(256.0, 6.0).expect("valid sspe bench config");
    let mut forecaster = SspePhaseForecaster::new(cfg).expect("forecaster");
    for n in 0..256 {
        let y = libm::cos(core::f64::consts::TAU * 6.0 * (n as f64) / 256.0);
        forecaster.update(y).expect("warmup");
    }
    let mut idx = 256_usize;
    c.bench_function("sspe_update_and_predict_sample", |b| {
        b.iter(|| {
            let y = libm::cos(core::f64::consts::TAU * 6.0 * (idx as f64) / 256.0);
            idx = idx.wrapping_add(1);
            forecaster.update(black_box(y)).expect("update");
            black_box(
                forecaster
                    .predict_horizon(black_box(0.035))
                    .expect("predict"),
            )
        })
    });
}

fn bench_artifact_pipeline_8ch_asr_imu_rls_128samples(c: &mut Criterion) {
    let fs = 256.0;
    let n_ch = 8_usize;
    let cal: Vec<Vec<f64>> = (0..n_ch)
        .map(|ch| {
            (0..1024)
                .map(|t| {
                    let s = (t as f64) / fs;
                    10.0 * libm::sin(core::f64::consts::TAU * 10.0 * s + 0.15 * (ch as f64))
                        + 2.0 * libm::cos(core::f64::consts::TAU * (3.0 + ch as f64) * s)
                })
                .collect()
        })
        .collect();
    let cal_refs: Vec<&[f64]> = cal.iter().map(Vec::as_slice).collect();
    let cfg = ArtifactPipelineConfig::default_for(fs, n_ch, 3).expect("valid 8-ch config");
    let mut pipe = ArtifactPipeline::new(cfg).expect("pipeline");
    pipe.calibrate_asr(&cal_refs).expect("cal");
    let mut scratch = ArtifactBlockScratch::new(n_ch);
    let base_eeg: Vec<Vec<f64>> = (0..n_ch)
        .map(|ch| {
            (0..128)
                .map(|t| {
                    let s = (t as f64) / fs;
                    let blink = if ch < 2 && (20..84).contains(&t) {
                        220.0 * libm::sin(core::f64::consts::PI * ((t - 20) as f64) / 64.0)
                    } else {
                        0.0
                    };
                    10.0 * libm::sin(core::f64::consts::TAU * 10.0 * s)
                        + 20.0 * libm::sin(core::f64::consts::TAU * 60.0 * s)
                        + blink
                })
                .collect()
        })
        .collect();
    let mut work_eeg = base_eeg.clone();
    let imu: Vec<Vec<f64>> = (0..3)
        .map(|ax| {
            (0..128)
                .map(|t| {
                    libm::sin(core::f64::consts::TAU * (1.5 + 0.5 * ax as f64) * (t as f64) / fs)
                })
                .collect()
        })
        .collect();
    let imu_refs: Vec<&[f64]> = imu.iter().map(Vec::as_slice).collect();
    c.bench_function("artifact_pipeline_8ch_asr_imu_rls_128samples", |b| {
        b.iter(|| {
            for (dst, src) in work_eeg.iter_mut().zip(base_eeg.iter()) {
                dst.copy_from_slice(src);
            }
            let mut slices: Vec<&mut [f64]> = work_eeg.iter_mut().map(Vec::as_mut_slice).collect();
            pipe.process_block_into(
                black_box(&mut slices),
                Some(black_box(&imu_refs)),
                black_box(&mut scratch),
            )
            .expect("8-ch ASR bench");
        })
    });
}

fn bench_burg_ar_p12_fit_and_forecast(c: &mut Criterion) {
    let mut burg = BurgArPredictor::new(12, 192).expect("burg");
    for n in 0..192 {
        let y = libm::cos(core::f64::consts::TAU * 6.0 * (n as f64) / 256.0);
        burg.push_sample(y).expect("warmup");
    }
    let mut out = [0.0_f64; 16];
    c.bench_function("burg_ar_p12_fit_and_forecast_16", |b| {
        b.iter(|| {
            burg.fit().expect("fit");
            burg.forecast_into(black_box(&mut out)).expect("forecast");
            black_box(out[15])
        })
    });
}

fn bench_artifact_pipeline_4ch_fallback_imu_rls_128samples(c: &mut Criterion) {
    let fs = 256.0;
    let cfg = ArtifactPipelineConfig::default_for(fs, 4, 3).expect("valid 4-ch config");
    let mut pipe = ArtifactPipeline::new(cfg).expect("pipeline");
    let mut scratch = ArtifactBlockScratch::new(4);
    let base_eeg: Vec<Vec<f64>> = (0..4)
        .map(|_| {
            (0..128)
                .map(|t| 10.0 * libm::sin(core::f64::consts::TAU * 10.0 * (t as f64) / fs))
                .collect()
        })
        .collect();
    let mut work_eeg = base_eeg.clone();
    let imu: Vec<Vec<f64>> = (0..3)
        .map(|ax| {
            (0..128)
                .map(|t| {
                    libm::sin(core::f64::consts::TAU * (1.5 + 0.5 * ax as f64) * (t as f64) / fs)
                })
                .collect()
        })
        .collect();
    let imu_refs: Vec<&[f64]> = imu.iter().map(Vec::as_slice).collect();
    c.bench_function("artifact_pipeline_4ch_fallback_imu_rls_128samples", |b| {
        b.iter(|| {
            for (dst, src) in work_eeg.iter_mut().zip(base_eeg.iter()) {
                dst.copy_from_slice(src);
            }
            let mut slices: Vec<&mut [f64]> = work_eeg.iter_mut().map(Vec::as_mut_slice).collect();
            pipe.process_block_into(
                black_box(&mut slices),
                Some(black_box(&imu_refs)),
                black_box(&mut scratch),
            )
            .expect("4-ch fallback bench");
        })
    });
}

fn bench_loopback_golay_2048_3run(c: &mut Criterion) {
    let cfg = LoopbackProbeConfig::default_for(48_000).expect("valid loopback cfg");
    let plan = build_loopback_probe(cfg).expect("valid probe plan");
    let delay = 696usize; // 14.5 ms at 48 kHz
    let mut recorded = vec![0.0_f64; plan.total_capture_samples];
    for (idx, &s) in plan.samples.iter().enumerate() {
        if idx + delay < recorded.len() {
            recorded[idx + delay] = f64::from(s) * 0.8;
        }
    }
    c.bench_function("loopback_golay_2048_3run_48khz", |b| {
        b.iter(|| {
            let res = analyze_loopback_capture(black_box(cfg), black_box(&recorded))
                .expect("loopback bench");
            black_box(res.round_trip_latency_ms)
        })
    });
}

fn bench_analyze_voice_1s_16khz(c: &mut Criterion) {
    let sr = 16_000.0_f64;
    let samples: Vec<f64> = (0..16_000)
        .map(|i| {
            let t = i as f64 / sr;
            0.6 * (std::f64::consts::TAU * 150.0 * t).sin()
                + 0.25 * (std::f64::consts::TAU * 300.0 * t).sin()
                + 0.1 * (std::f64::consts::TAU * 450.0 * t).sin()
        })
        .collect();
    c.bench_function("analyze_voice_1s_16khz", |b| {
        b.iter(|| {
            black_box(fluctara_signal::voice_analysis::analyze_voice(
                black_box(&samples),
                sr,
            ))
        })
    });
}

criterion_group!(
    benches,
    bench_biquad_filter_1s,
    bench_fft_1024,
    bench_welch_psd_4096,
    bench_permutation_entropy_1024,
    bench_sensor_projector_4ch_256hz_32samples,
    bench_sspe_update_and_predict_sample,
    bench_burg_ar_p12_fit_and_forecast,
    bench_artifact_pipeline_8ch_asr_imu_rls_128samples,
    bench_artifact_pipeline_4ch_fallback_imu_rls_128samples,
    bench_loopback_golay_2048_3run,
    bench_analyze_voice_1s_16khz
);
criterion_main!(benches);
