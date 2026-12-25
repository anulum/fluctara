// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Browser bindings of the harmony engine and the tuning lattices

//! Browser bindings of the harmony engine and the tuning lattices.

use crate::{WasmTonnetzHarmonyEngine, wasm_tuning_lattice_frequency_hz};
use fluctara_audio::{
    TonnetzConfig, TonnetzEntrainmentMode, TonnetzHarmonyEngine, TuningLatticeKind, TuningProfile,
};

const RATE: u32 = 48_000;

fn engine(seed: u64, profile: u8, anchor_hz: f64, mode: u8) -> WasmTonnetzHarmonyEngine {
    WasmTonnetzHarmonyEngine::new(RATE, 8.0, seed, profile, anchor_hz, mode).expect("valid engine")
}

#[test]
fn every_transform_code_is_its_own_inverse_and_names_the_expected_triad() {
    // From C major: P gives C minor, L E minor, R A minor, N F minor and S C sharp minor.
    for (code, root) in [(0_u8, 0.0), (1, 4.0), (2, 9.0), (3, 5.0), (4, 1.0)] {
        let mut harmony = engine(1, 0, 0.0, 0);
        let tonic = harmony.snapshot_vec();
        assert_eq!(tonic[..3], [0.0, 0.0, 0.0]);
        let moved = harmony.apply_transform_code(code).expect("known transform");
        assert_eq!(moved[..3], [root, 1.0, 1.0], "transform {code}");
        assert_eq!(harmony.snapshot_vec(), moved);
        let back = harmony.apply_transform_code(code).expect("known transform");
        assert_eq!(back[..3], [0.0, 0.0, 2.0], "transform {code} twice");
        assert!(back[7].abs() < 1.0e-9, "tonic drift {} cents", back[7]);
    }
}

#[test]
fn the_profile_code_or_the_given_anchor_sets_the_reference_frequency() {
    let profiles = [
        TuningProfile::Standard440,
        TuningProfile::Verdi432,
        TuningProfile::CosmicOctave13610,
        TuningProfile::SchumannHarmonic783,
        TuningProfile::GoldenLatticePhi,
    ];
    for (code, profile) in (0_u8..).zip(profiles) {
        assert_eq!(
            engine(1, code, 0.0, 1).snapshot_vec()[3],
            profile.default_root_hz()
        );
        assert_eq!(engine(1, code, 200.0, 1).snapshot_vec()[3], 200.0);
    }
}

#[test]
fn the_seed_decides_the_progression_and_a_reset_repeats_it() {
    let walk = |harmony: &mut WasmTonnetzHarmonyEngine| -> Vec<[f64; 2]> {
        (0..64)
            .map(|step| {
                let chord = harmony.step_procedural();
                assert_eq!(chord[2], f64::from(step + 1));
                assert!(chord[7].abs() < 1.0e-9);
                [chord[0], chord[1]]
            })
            .collect()
    };
    let mut harmony = engine(7, 0, 0.0, 0);
    let first = walk(&mut harmony);
    harmony.reset();
    assert_eq!(walk(&mut harmony), first);
    assert_eq!(walk(&mut engine(7, 0, 0.0, 0)), first);
    assert_ne!(walk(&mut engine(8, 0, 0.0, 0)), first);
}

#[test]
fn interleaved_output_equals_the_native_engine_in_every_mode_and_block_size() {
    let modes = [
        TonnetzEntrainmentMode::BinauralDichotic,
        TonnetzEntrainmentMode::AmplitudeModulated,
        TonnetzEntrainmentMode::Hybrid,
    ];
    for (code, mode) in (0_u8..).zip(modes) {
        let mut config = TonnetzConfig::default_for(RATE, 8.0, 11);
        config.entrainment_mode = mode;
        let mut native = TonnetzHarmonyEngine::new(config).expect("valid engine");
        let (mut left, mut right) = (vec![0.0_f32; 4096], vec![0.0_f32; 4096]);
        native
            .process_block(&mut left, &mut right)
            .expect("native block");
        let expected: Vec<f32> = left
            .into_iter()
            .zip(right)
            .flat_map(|(l, r)| [l, r])
            .collect();
        assert!(expected.iter().any(|sample| sample.abs() > 0.01));

        let mut harmony = engine(11, 0, 0.0, code);
        let mut rendered = Vec::new();
        for frames in [1024_usize, 128, 2944] {
            rendered.extend(
                harmony
                    .render_stereo_interleaved(frames)
                    .expect("valid block"),
            );
        }
        assert_eq!(rendered, expected, "mode {code}");
    }
}

#[test]
fn a_lower_gain_lowers_the_level_without_restarting_the_progression() {
    let peak = |samples: &[f32]| samples.iter().fold(0.0_f32, |high, s| high.max(s.abs()));
    let mut harmony = engine(3, 0, 0.0, 1);
    let loud = peak(
        &harmony
            .render_stereo_interleaved(9_600)
            .expect("valid block"),
    );
    harmony.step_procedural();
    harmony
        .configure_dynamics(6.0, 0.35, 0.45, 0.35, 0.05)
        .expect("valid dynamics");
    harmony
        .render_stereo_interleaved(4_800)
        .expect("the ramp is over");
    let quiet = peak(
        &harmony
            .render_stereo_interleaved(9_600)
            .expect("valid block"),
    );
    assert!(
        quiet > 0.0 && quiet < 0.4 * loud,
        "peak {loud} became {quiet}"
    );
    assert_eq!(harmony.snapshot_vec()[2], 1.0);
}

#[test]
fn every_named_lattice_starts_at_the_anchor_and_repeats_after_its_period() {
    for name in [
        "five_limit_just",
        "pythagorean",
        "shruti_22",
        "maqam_rast",
        "maqam_hijaz",
        "maqam_bayati",
        "pelog",
        "slendro",
        "bohlen_pierce",
    ] {
        let kind = TuningLatticeKind::parse(name).expect("known lattice");
        let period = i32::try_from(kind.degree_count()).expect("small scale");
        let hz = |degree| wasm_tuning_lattice_frequency_hz(name, 220.0, degree).expect("in range");
        assert_eq!(hz(0), 220.0, "{name}");
        assert!(
            (hz(period) / 220.0 - kind.period_ratio()).abs() < 1.0e-12,
            "{name}"
        );
        assert!(
            (220.0 / hz(-period) - kind.period_ratio()).abs() < 1.0e-12,
            "{name}"
        );
        assert!(
            (1..period).all(|degree| hz(degree) > hz(degree - 1)),
            "{name}"
        );
    }
}
