// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Actual Studio scalar stream benchmarks

//! Bounded core workloads shared with Python and shipped worklet comparisons.
//! Results describe construction and generation on the current host; they do
//! not include codecs, encrypted publication, network or hosted cost acceptance.

use std::hint::black_box;
use std::time::Duration;

use criterion::{Criterion, criterion_group, criterion_main};
use fluctara_audio::NoiseColor;
use fluctara_audio::studio_stream::{StudioNoiseStream, StudioTonalConfig, StudioTonalStream};

/// Measure exactly 48000 frames under the same parameters as the other runtime lanes.
fn studio_streams(c: &mut Criterion) {
    let mut group = c.benchmark_group("studio-stream");
    group.sample_size(10);
    group.warm_up_time(Duration::from_millis(100));
    group.measurement_time(Duration::from_secs(1));
    for rate in [44100, 48000] {
        for (kind, isochronic) in [("binaural", false), ("isochronic", true)] {
            let config = StudioTonalConfig {
                sample_rate: rate,
                left_hz: 220.0,
                right_hz: if isochronic { 220.0 } else { 230.0 },
                pulse_hz: if isochronic { 1.6 } else { 10.0 },
                amplitude: 0.25,
                isochronic,
                duty_cycle: 0.5,
                edge_samples: 220,
                initial_phase: [0.0; 3],
            };
            group.bench_function(format!("{kind}-{rate}"), |bench| {
                bench.iter(|| {
                    let mut stream = StudioTonalStream::new(black_box(config))
                        .expect("declared benchmark configuration must validate");
                    black_box(stream.generate(48000).expect("bounded declared frames"))
                });
            });
        }
    }
    for (name, color) in [
        ("white", NoiseColor::White),
        ("pink", NoiseColor::Pink),
        ("brown", NoiseColor::Brown),
        ("blue", NoiseColor::Blue),
        ("violet", NoiseColor::Violet),
    ] {
        group.bench_function(format!("noise-{name}"), |bench| {
            bench.iter(|| {
                let mut stream = StudioNoiseStream::new(42, color, 0.25)
                    .expect("declared benchmark configuration must validate");
                black_box(stream.generate(48000).expect("bounded declared frames"))
            });
        });
    }
    group.finish();
}

criterion_group!(benches, studio_streams);
criterion_main!(benches);
