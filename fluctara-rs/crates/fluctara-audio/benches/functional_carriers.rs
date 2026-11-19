// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Criterion benchmarks for functional carriers, mastering, and LAeq dose

//! Measure two-second (`96,000`-frame) 48 kHz stereo workloads shared with Python and V8.

use std::hint::black_box;
use std::time::Duration;

use criterion::{Criterion, criterion_group, criterion_main};
use fluctara_audio::{
    AcousticDoseTracker, ChordVoicing, DEFAULT_CEILING_DBTP, DEFAULT_TARGET_LUFS,
    HarmonicTriadConfig, TuningProfile, VelvetPinkConfig, generate_harmonic_triad,
    generate_velvet_pink_carrier, normalise_lufs_dbtp,
};

fn functional_carrier_benches(c: &mut Criterion) {
    let mut group = c.benchmark_group("functional-carriers");
    group.sample_size(12);
    group.warm_up_time(Duration::from_millis(150));
    group.measurement_time(Duration::from_secs(1));

    let triad_cfg = HarmonicTriadConfig {
        sample_rate_hz: 48_000,
        num_samples: 96_000,
        tuning: TuningProfile::CosmicOctave13610,
        root_hz: None,
        voicing: ChordVoicing::GoldenPhi,
        beat_hz: 7.83,
        envelope_depth: 0.2,
        amplitude: 0.45,
    };
    let velvet_cfg = VelvetPinkConfig {
        sample_rate_hz: 48_000,
        num_samples: 96_000,
        alpha: 1.0,
        center_hz: 220.0,
        q_factor: 5.0,
        velvet_density_hz: 1_800.0,
        velvet_mix: 0.35,
        modulation_hz: 10.0,
        modulation_depth: 0.65,
        interaural_phase_offset_rad: 0.0,
        amplitude: 0.35,
        seed: 42,
    };
    let (sample_left, sample_right) =
        generate_harmonic_triad(&triad_cfg).expect("declared triad configuration must validate");

    group.bench_function("harmonic_triad_2s_48khz_stereo", |bench| {
        bench.iter(|| {
            black_box(
                generate_harmonic_triad(black_box(&triad_cfg))
                    .expect("declared triad configuration must validate"),
            )
        });
    });

    group.bench_function("velvet_pink_2s_48khz_stereo", |bench| {
        bench.iter(|| {
            black_box(
                generate_velvet_pink_carrier(black_box(&velvet_cfg))
                    .expect("declared velvet configuration must validate"),
            )
        });
    });

    group.bench_function("lufs_dbtp_master_2s_48khz_stereo", |bench| {
        bench.iter(|| {
            black_box(
                normalise_lufs_dbtp(
                    black_box(&sample_left),
                    black_box(&sample_right),
                    48_000,
                    DEFAULT_TARGET_LUFS,
                    DEFAULT_CEILING_DBTP,
                )
                .expect("declared stereo buffer must normalise"),
            )
        });
    });

    group.bench_function("iec61672_laeq_dose_2s_48khz_stereo", |bench| {
        bench.iter(|| {
            let mut tracker =
                AcousticDoseTracker::new(48_000, 94.0).expect("declared sample rate must validate");
            black_box(
                tracker
                    .ingest_stereo(black_box(&sample_left), black_box(&sample_right))
                    .expect("declared stereo buffer must meter"),
            )
        });
    });

    group.finish();
}

criterion_group!(benches, functional_carrier_benches);
criterion_main!(benches);
