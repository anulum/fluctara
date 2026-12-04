// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Audio synthesis benchmarks

//! Criterion workloads for the actual audio generators, mixers and observers.
//!
//! Model-unavailable timing measures refusal rather than model inference.
//! Native-only workloads are absent when the `native` feature is disabled.

use criterion::{Criterion, criterion_group, criterion_main};

use fluctara_audio::binaural::BinauralGenerator;
use fluctara_audio::chaos::{AttractorType, ChaosEngine};
use fluctara_audio::convolution_ir::{
    StereoPartitionedConvolver, SyntheticRoomPreset, generate_synthetic_room_ir,
};
#[cfg(feature = "native")]
use fluctara_audio::cymatics::chladni_pattern;
#[cfg(feature = "native")]
use fluctara_audio::generative::{GenerativeConfig, GenerativeEngine};
use fluctara_audio::isochronic::IsochronicGenerator;
use fluctara_audio::mixer::{CarrierConfig, MixerConfig, MultiCarrierMixer};
use fluctara_audio::monaural::{MonauralBeatGenerator, SpatialAmProcessor};
use fluctara_audio::noise::{NoiseColor, NoiseGenerator};
use fluctara_audio::quality::{QualityConfig, analyze_quality};
use fluctara_audio::soundscape::{
    BedRoute, ENVIRONMENTAL_MIX_SCHEMA, EnvironmentalKind, EnvironmentalMixConfig,
    EnvironmentalSource, IntegrityProbe, PROCEDURAL_SOURCE_VERSION, ProbeKind,
    apply_ultrasonic_bed_guard, mix_environmental_soundscape,
};
use fluctara_audio::soundscape_library::{
    ACTIVE_SOURCE_VERSION, SOUNDSCAPE_BUILD_SCHEMA, SoundscapeBuildRequest,
    build_procedural_soundscape_asset,
};
use fluctara_audio::spatial::{Position3D, SpatialProcessor};
use fluctara_audio::tonnetz_harmony::{TonnetzConfig, TonnetzHarmonyEngine};
use fluctara_audio::virtual_bass::{
    DEFAULT_DC_BLOCKER_HZ, DEFAULT_LIMITER_CEILING_DBTP, DEFAULT_LIMITER_LOOKAHEAD_MS,
    DEFAULT_LIMITER_RELEASE_MS, LookaheadTruePeakLimiter, SymmetricDcBlocker, VirtualBassConfig,
    VirtualBassProcessor,
};

fn bench_binaural_1s(c: &mut Criterion) {
    let bg = BinauralGenerator::default();
    c.bench_function("binaural_1s_44100", |b| {
        b.iter(|| bg.generate(400.0, 10.0, 0.8, 0.0, 44100))
    });
}

fn bench_isochronic_1s(c: &mut Criterion) {
    let ig = IsochronicGenerator::default();
    c.bench_function("isochronic_1s_44100", |b| {
        b.iter(|| ig.generate(340.0, 40.0, 0.6, 0.5, 220, 44100))
    });
}

fn bench_pink_noise_1s(c: &mut Criterion) {
    let mut ng = NoiseGenerator::new(42);
    c.bench_function("pink_noise_1s_44100", |b| {
        b.iter(|| {
            ng.reset();
            ng.generate(NoiseColor::Pink, 0.8, 44100)
        })
    });
}

fn bench_spatial_1s(c: &mut Criterion) {
    let sp = SpatialProcessor::default();
    let mono: Vec<f32> = (0..44100).map(|i| ((i as f32) * 0.05).sin()).collect();
    let pos = Position3D {
        azimuth: 45.0,
        elevation: 15.0,
        distance: 2.0,
    };
    c.bench_function("spatial_1s_44100", |b| {
        b.iter(|| sp.spatialize(&mono, &pos, 400.0))
    });
}

fn bench_mixer_3_carriers_1s(c: &mut Criterion) {
    let mixer = MultiCarrierMixer::new(MixerConfig {
        carriers: vec![
            CarrierConfig::binaural(400.0, 10.0, 0.8),
            CarrierConfig::binaural(200.0, 4.0, 0.6),
            CarrierConfig::isochronic(300.0, 40.0, 0.5),
        ],
        ramp_seconds: 0.1,
        ..MixerConfig::default()
    });
    c.bench_function("mixer_3carriers_1s_44100", |b| {
        b.iter(|| mixer.generate(44100))
    });
}

#[cfg(feature = "native")]
fn bench_generative_unavailable(c: &mut Criterion) {
    let cfg = GenerativeConfig {
        model_path: "non_existent.onnx".to_string(),
        latent_dim: 128,
        sample_rate: 44100,
    };
    let mut engine = GenerativeEngine::new(cfg);
    let latent = engine.create_latent(400.0, 10.0, 0.5);

    c.bench_function("generative_unavailable", |b| {
        b.iter(|| engine.generate(latent.clone()))
    });
}

fn bench_binaural_30min(c: &mut Criterion) {
    let bg = BinauralGenerator::default();
    let samples = 44100 * 60 * 30; // 30 minutes
    c.bench_function("binaural_30min", |b| {
        b.iter(|| bg.generate(400.0, 10.0, 0.8, 0.0, samples))
    });
}

fn bench_chaos_modulated_1s(c: &mut Criterion) {
    let bg = BinauralGenerator::default();
    let mut ce = ChaosEngine::new(AttractorType::Lorenz, 0.01);
    c.bench_function("chaos_modulated_1s", |b| {
        b.iter(|| bg.generate_chaos_modulated(400.0, 10.0, 0.8, 0.0, &mut ce, 0.5, 44100))
    });
}

#[cfg(feature = "native")]
fn bench_cymatics_chladni_256(c: &mut Criterion) {
    c.bench_function("cymatics_chladni_256", |b| {
        b.iter(|| chladni_pattern(256, 3, 5, 440.0).expect("bounded benchmark inputs"))
    });
}

fn bench_audio_quality_1s_48000(c: &mut Criterion) {
    let sample_rate = 48_000;
    let channels = vec![
        (0..sample_rate)
            .map(|frame| {
                (0.1 * (std::f64::consts::TAU * 997.0 * f64::from(frame) / 48_000.0).sin()) as f32
            })
            .collect::<Vec<_>>(),
        (0..sample_rate)
            .map(|frame| {
                (0.1 * (std::f64::consts::TAU * 1_013.0 * f64::from(frame) / 48_000.0 + 0.4).sin())
                    as f32
            })
            .collect::<Vec<_>>(),
    ];
    let config = QualityConfig {
        max_true_peak_dbtp: 0.0,
        ..QualityConfig::default()
    };
    c.bench_function("audio_quality_1s_48000", |b| {
        b.iter(|| analyze_quality(&channels, &[24_000], &config))
    });
}

fn bench_environmental_mix_1s_48000(c: &mut Criterion) {
    let sample_rate = 48_000;
    let frames = sample_rate as usize;
    let carrier = vec![
        (0..frames)
            .map(|frame| {
                (0.2 * (std::f64::consts::TAU * 400.0 * frame as f64 / 48_000.0).sin()) as f32
            })
            .collect::<Vec<_>>(),
        (0..frames)
            .map(|frame| {
                (0.2 * (std::f64::consts::TAU * 410.0 * frame as f64 / 48_000.0).sin()) as f32
            })
            .collect::<Vec<_>>(),
    ];
    let config = EnvironmentalMixConfig {
        schema_version: ENVIRONMENTAL_MIX_SCHEMA.into(),
        source: EnvironmentalSource {
            kind: EnvironmentalKind::Rain,
            source_id: "benchmark-rain".into(),
            source_version: PROCEDURAL_SOURCE_VERSION.into(),
            seed: 42,
            granular: None,
        },
        sample_rate_hz: sample_rate,
        start_frame: 0,
        frame_count: frames,
        carrier_gain_db: 0.0,
        bed_gain_db: -36.0,
        true_peak_ceiling_dbtp: -1.0,
        channel_map: vec!["left_ear".into(), "right_ear".into()],
        bed_routes: vec![
            BedRoute {
                source_channel: 0,
                output_channel: 0,
                gain_db: 0.0,
            },
            BedRoute {
                source_channel: 0,
                output_channel: 1,
                gain_db: 0.0,
            },
        ],
        probes: vec![IntegrityProbe {
            probe_id: "benchmark-binaural".into(),
            kind: ProbeKind::Binaural,
            channels: vec![0, 1],
            carrier_hz: 400.0,
            secondary_carrier_hz: Some(410.0),
            modulation_hz: None,
            spectral_half_width_hz: 1.0,
            min_spectral_margin_db: 6.0,
            min_temporal_margin_db: None,
        }],
        crossfade: None,
        bed_to_carrier_ratio_db: None,
    };
    c.bench_function("environmental_mix_1s_48000", |b| {
        b.iter(|| mix_environmental_soundscape(&carrier, &config).unwrap())
    });
}

fn bench_soundscape_library_build_1s_48000(c: &mut Criterion) {
    let request = SoundscapeBuildRequest {
        schema_version: SOUNDSCAPE_BUILD_SCHEMA.into(),
        source_id: "procedural-gentle-rain".into(),
        source_version: ACTIVE_SOURCE_VERSION.into(),
        sample_rate_hz: 48_000,
        start_frame: 0,
        frame_count: 48_000,
    };
    c.bench_function("soundscape_library_build_1s_48000", |b| {
        b.iter(|| build_procedural_soundscape_asset(&request).unwrap())
    });
}

fn bench_virtual_bass_and_master_chain_128frames_48000(c: &mut Criterion) {
    let sr = 48_000_u32;
    let mut monaural = MonauralBeatGenerator::new(sr, 220.0, 10.0, 0.7).unwrap();
    let mut spatial_am = SpatialAmProcessor::new(sr, 8.0, 0.5, 0.0).unwrap();
    let mut vb_cfg = VirtualBassConfig::default_for_rate(sr);
    vb_cfg.enabled = true;
    let mut vb = VirtualBassProcessor::new(vb_cfg).unwrap();
    let mut dc = SymmetricDcBlocker::new(sr, DEFAULT_DC_BLOCKER_HZ).unwrap();
    let mut limiter = LookaheadTruePeakLimiter::new(
        sr,
        DEFAULT_LIMITER_CEILING_DBTP,
        DEFAULT_LIMITER_LOOKAHEAD_MS,
        DEFAULT_LIMITER_RELEASE_MS,
    )
    .unwrap();
    let mut left = vec![0.0_f32; 128];
    let mut right = vec![0.0_f32; 128];
    c.bench_function("virtual_bass_master_chain_128frames_48000", |b| {
        b.iter(|| {
            monaural.process_block(&mut left, &mut right).unwrap();
            spatial_am
                .process_stereo_in_place(&mut left, &mut right)
                .unwrap();
            vb.process_stereo_in_place(&mut left, &mut right).unwrap();
            dc.process_stereo_in_place(&mut left, &mut right).unwrap();
            limiter
                .process_stereo_in_place(&mut left, &mut right)
                .unwrap();
        })
    });
}

fn bench_tonnetz_harmony_blocks(c: &mut Criterion) {
    let cfg = TonnetzConfig::default_for(48_000, 6.0, 2026);
    let mut engine = TonnetzHarmonyEngine::new(cfg).expect("valid tonnetz bench config");
    let mut left_128 = vec![0.0_f32; 128];
    let mut right_128 = vec![0.0_f32; 128];
    c.bench_function("tonnetz_harmony_128frames_48000", |b| {
        b.iter(|| {
            engine
                .process_block(&mut left_128, &mut right_128)
                .expect("block")
        })
    });

    let mut left_1s = vec![0.0_f32; 48_000];
    let mut right_1s = vec![0.0_f32; 48_000];
    c.bench_function("tonnetz_harmony_1s_48000", |b| {
        b.iter(|| {
            engine
                .process_block(&mut left_1s, &mut right_1s)
                .expect("block")
        })
    });
}

fn bench_partitioned_convolution_128frames_48000(c: &mut Criterion) {
    let sr = 48_000_u32;
    let (ir_l, ir_r) =
        generate_synthetic_room_ir(SyntheticRoomPreset::HypogeumModal, sr, 8.0).unwrap();
    let mut conv = StereoPartitionedConvolver::new(&ir_l, &ir_r, sr, 0.5).unwrap();
    let mut left = [0.25_f32; 128];
    let mut right = [-0.25_f32; 128];
    c.bench_function("partitioned_convolution_8s_128frames_48000", |b| {
        b.iter(|| {
            conv.process_stereo_block_128(&mut left, &mut right)
                .unwrap()
        })
    });
}

fn bench_ultrasonic_bed_guard(c: &mut Criterion) {
    for &(label, rate) in &[
        ("ultrasonic_bed_guard_1s_48000", 48_000_u32),
        ("ultrasonic_bed_guard_1s_192000", 192_000_u32),
    ] {
        let frames = rate as usize;
        let bed: Vec<f32> = (0..frames)
            .map(|frame| {
                let t = frame as f64 / f64::from(rate);
                (0.25 * (std::f64::consts::TAU * 4_000.0 * t).sin()
                    + 0.15 * (std::f64::consts::TAU * 18_500.0 * t).sin()) as f32
            })
            .collect();
        c.bench_function(label, |b| {
            b.iter(|| apply_ultrasonic_bed_guard(&bed, rate).unwrap())
        });
    }
}

criterion_group!(
    benches,
    bench_binaural_1s,
    bench_isochronic_1s,
    bench_pink_noise_1s,
    bench_spatial_1s,
    bench_mixer_3_carriers_1s,
    bench_binaural_30min,
    bench_chaos_modulated_1s,
    bench_audio_quality_1s_48000,
    bench_environmental_mix_1s_48000,
    bench_soundscape_library_build_1s_48000,
    bench_ultrasonic_bed_guard,
    bench_partitioned_convolution_128frames_48000,
    bench_virtual_bass_and_master_chain_128frames_48000,
    bench_tonnetz_harmony_blocks,
);

// The generative and cymatics paths live behind the `native` feature. Without it
// they are absent from the run rather than substituted, so a build configured
// without native support reports no figure for them instead of a misleading one.
#[cfg(feature = "native")]
criterion_group!(
    native_benches,
    bench_generative_unavailable,
    bench_cymatics_chladni_256,
);

#[cfg(feature = "native")]
criterion_main!(benches, native_benches);
#[cfg(not(feature = "native"))]
criterion_main!(benches);
