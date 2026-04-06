// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Audio synthesis benchmarks

use criterion::{Criterion, criterion_group, criterion_main};

use fluctara_audio::binaural::BinauralGenerator;
use fluctara_audio::cymatics::{chladni_pattern, faraday_pattern};
use fluctara_audio::chaos::{AttractorType, ChaosEngine};
use fluctara_audio::generative::{GenerativeConfig, GenerativeEngine};
use fluctara_audio::isochronic::IsochronicGenerator;
use fluctara_audio::mixer::{CarrierConfig, MixerConfig, MultiCarrierMixer};
use fluctara_audio::noise::{NoiseColor, NoiseGenerator};
use fluctara_audio::spatial::{Position3D, SpatialProcessor};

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

fn bench_generative_inference(c: &mut Criterion) {
    let cfg = GenerativeConfig {
        model_path: "non_existent.onnx".to_string(),
        latent_dim: 128,
        sample_rate: 44100,
    };
    let mut engine = GenerativeEngine::new(cfg);
    let latent = engine.create_latent(400.0, 10.0, 0.5);

    c.bench_function("generative_fallback_1024", |b| {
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


fn bench_cymatics_chladni_256(c: &mut Criterion) {
    c.bench_function("cymatics_chladni_256", |b| {
        b.iter(|| chladni_pattern(256, 3, 5, 440.0))
    });
}

criterion_group!(
    benches,
    bench_binaural_1s,
    bench_isochronic_1s,
    bench_pink_noise_1s,
    bench_spatial_1s,
    bench_mixer_3_carriers_1s,
    bench_generative_inference,
    bench_binaural_30min,
    bench_chaos_modulated_1s,
    bench_cymatics_chladni_256,
);
criterion_main!(benches);
