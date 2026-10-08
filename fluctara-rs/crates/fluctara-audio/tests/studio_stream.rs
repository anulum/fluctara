// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Public procedural Studio stream qualification

//! Exercise bounded native state, actual samples, replay and refusal through public APIs.

use fluctara_audio::NoiseColor;
use fluctara_audio::studio_stream::{
    MAX_STUDIO_BLOCK_FRAMES, StudioNoiseStream, StudioStreamError, StudioTonalConfig,
    StudioTonalStream,
};
use std::f64::consts::{FRAC_PI_2, TAU};

fn config(rate: u32, pulse: f64, isochronic: bool) -> StudioTonalConfig {
    StudioTonalConfig {
        sample_rate: rate,
        left_hz: 220.0,
        right_hz: if isochronic { 220.0 } else { 220.0 + pulse },
        pulse_hz: pulse,
        amplitude: 0.25,
        isochronic,
        duty_cycle: 0.5,
        edge_samples: 220,
        initial_phase: [0.5, 1.0, 2.0],
    }
}

#[test]
fn tonal_partitioning_reset_and_phase_custody_preserve_exact_samples() {
    for rate in [44_100, 48_000] {
        for pulse in [0.1, 1.6, 100.0] {
            for isochronic in [false, true] {
                let declaration = config(rate, pulse, isochronic);
                let mut whole = StudioTonalStream::new(declaration).unwrap();
                let expected = whole.generate(4096).unwrap();
                let mut split = StudioTonalStream::new(declaration).unwrap();
                let first = split.generate(127).unwrap();
                assert_eq!(split.generate(0).unwrap(), (vec![], vec![]));
                let second = split.generate(3969).unwrap();
                let joined = ([first.0, second.0].concat(), [first.1, second.1].concat());
                assert_eq!(joined, expected);
                assert_eq!(split.phase(), whole.phase());
                assert!(
                    expected
                        .0
                        .iter()
                        .chain(&expected.1)
                        .all(|value| { value.is_finite() && value.abs() <= 0.25 })
                );
                split.reset();
                assert_eq!(split.generate(4096).unwrap(), expected);
                for (index, hz) in [declaration.left_hz, declaration.right_hz, pulse]
                    .into_iter()
                    .enumerate()
                {
                    let phase = (declaration.initial_phase[index]
                        + TAU * hz * 4096.0 / f64::from(rate))
                        % TAU;
                    assert!((split.phase()[index] - phase).abs() < 1e-10);
                }
            }
        }
    }
}

#[test]
fn tonal_output_has_authored_amplitude_and_stereo_phase() {
    let mut declaration = config(48_000, 10.0, false);
    declaration.initial_phase = [FRAC_PI_2, 0.0, 0.0];
    let mut stream = StudioTonalStream::new(declaration).unwrap();
    let (left, right) = stream.generate(4800).unwrap();
    assert_eq!(left[0], 0.25);
    assert_eq!(right[0], 0.0);
    let left_projection: f64 = left
        .iter()
        .enumerate()
        .map(|(frame, value)| f64::from(*value) * (TAU * 220.0 * frame as f64 / 48_000.0).cos())
        .sum::<f64>()
        * 2.0
        / 4800.0;
    let right_projection: f64 = right
        .iter()
        .enumerate()
        .map(|(frame, value)| f64::from(*value) * (TAU * 230.0 * frame as f64 / 48_000.0).sin())
        .sum::<f64>()
        * 2.0
        / 4800.0;
    assert!((left_projection - 0.25).abs() < 1e-7);
    assert!((right_projection - 0.25).abs() < 1e-7);
}

#[test]
fn pulse_duty_and_cosine_edges_are_observed_in_actual_pcm() {
    for edge in [0, 220, 48_000] {
        let mut declaration = config(48_000, 100.0, true);
        declaration.left_hz = 1000.0;
        declaration.right_hz = 1000.0;
        declaration.initial_phase = [FRAC_PI_2, FRAC_PI_2, 0.0];
        declaration.edge_samples = edge;
        let mut stream = StudioTonalStream::new(declaration).unwrap();
        let (left, right) = stream.generate(960).unwrap();
        assert_eq!(left, right);
        assert_eq!(left[0], if edge == 0 { 0.25 } else { 0.0 });
        assert!(left[241..479].iter().all(|value| *value == 0.0));
        assert!(left[721..959].iter().all(|value| *value == 0.0));
        assert!(left[1..240].iter().any(|value| value.abs() > 0.1));
    }
}

#[test]
fn invalid_tonal_declarations_refuse_before_constructing_state() {
    let valid = config(44_100, 1.6, true);
    let mut cases = vec![];
    for rate in [0, 7999, 192_001] {
        cases.push(StudioTonalConfig {
            sample_rate: rate,
            ..valid
        });
    }
    for hz in [f64::NAN, f64::INFINITY, -1.0, 0.0, 22_051.0] {
        cases.push(StudioTonalConfig {
            left_hz: hz,
            ..valid
        });
        cases.push(StudioTonalConfig {
            right_hz: hz,
            ..valid
        });
    }
    for pulse in [f64::NAN, f64::INFINITY, -0.1, 22_051.0] {
        cases.push(StudioTonalConfig {
            pulse_hz: pulse,
            ..valid
        });
    }
    for duty in [f64::NAN, f64::INFINITY, -0.1, 0.0, 1.0, 1.1] {
        cases.push(StudioTonalConfig {
            duty_cycle: duty,
            ..valid
        });
    }
    for phase in [f64::NAN, f64::INFINITY, -0.1, TAU] {
        cases.push(StudioTonalConfig {
            initial_phase: [phase, 0.0, 0.0],
            ..valid
        });
    }
    for declaration in cases {
        let failure = StudioTonalStream::new(declaration)
            .err()
            .expect("invalid configuration must refuse construction");
        assert_eq!(failure, StudioStreamError::InvalidTonalConfiguration);
        assert_eq!(failure.to_string(), "Invalid Studio tonal configuration");
    }
    for amplitude in [f64::NAN, f64::INFINITY, -0.1, 1.1] {
        let failure = StudioTonalStream::new(StudioTonalConfig { amplitude, ..valid })
            .err()
            .expect("invalid amplitude must refuse construction");
        assert_eq!(failure, StudioStreamError::InvalidAmplitude);
        assert_eq!(
            failure.to_string(),
            "Studio amplitude must be finite and within zero to one"
        );
    }
}

#[test]
fn noise_partitions_and_reset_replay_every_existing_worklet_colour() {
    for color in [
        NoiseColor::White,
        NoiseColor::Pink,
        NoiseColor::Brown,
        NoiseColor::Blue,
        NoiseColor::Violet,
    ] {
        for seed in [0, 42, u32::MAX] {
            let mut whole = StudioNoiseStream::new(seed, color, 0.25).unwrap();
            let expected = whole.generate(4096).unwrap();
            let mut split = StudioNoiseStream::new(seed, color, 0.25).unwrap();
            let first = split.generate(127).unwrap();
            assert!(split.generate(0).unwrap().is_empty());
            let second = split.generate(3969).unwrap();
            assert_eq!([first, second].concat(), expected);
            assert!(
                expected
                    .iter()
                    .all(|value| value.is_finite() && value.abs() <= 0.25)
            );
            split.reset();
            assert_eq!(split.generate(4096).unwrap(), expected);
        }
    }
}

#[test]
fn actual_xorshift32_white_samples_match_the_existing_player_sequence() {
    let mut noise = StudioNoiseStream::new(42, NoiseColor::White, 1.0).unwrap();
    let samples = noise.generate(3).unwrap();
    // Independently computed integer states for the player's seed42 xorshift32.
    for (actual, state) in samples
        .iter()
        .zip([11_355_432_u32, 2_836_018_348, 476_557_059])
    {
        let expected = (f64::from(state) / 2_147_483_648.0 - 1.0) as f32;
        assert_eq!(*actual, expected);
    }
}

#[test]
fn oversized_blocks_leave_both_generators_unchanged() {
    let mut tonal = StudioTonalStream::new(config(44_100, 1.6, true)).unwrap();
    let before = tonal.phase();
    let failure = tonal
        .generate(MAX_STUDIO_BLOCK_FRAMES + 1)
        .expect_err("oversized block must refuse without advancing state");
    assert_eq!(failure, StudioStreamError::TooManyFrames);
    assert_eq!(
        failure.to_string(),
        "Studio stream block exceeds 65536 frames"
    );
    assert_eq!(tonal.phase(), before);
    let mut noise = StudioNoiseStream::new(42, NoiseColor::Pink, 0.25).unwrap();
    assert_eq!(
        noise.generate(MAX_STUDIO_BLOCK_FRAMES + 1),
        Err(StudioStreamError::TooManyFrames)
    );
    let mut untouched = StudioNoiseStream::new(42, NoiseColor::Pink, 0.25).unwrap();
    assert_eq!(
        noise.generate(128).unwrap(),
        untouched.generate(128).unwrap()
    );
    for amplitude in [f64::NAN, f64::INFINITY, -0.1, 1.1] {
        assert!(matches!(
            StudioNoiseStream::new(42, NoiseColor::Pink, amplitude),
            Err(StudioStreamError::InvalidAmplitude)
        ));
    }
}
