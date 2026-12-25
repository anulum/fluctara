// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Tonnetz harmony and tuning lattices

//! Tonnetz harmony and tuning lattices for WebAssembly hosts.

use fluctara_audio::{
    TonnetzConfig, TonnetzEntrainmentMode, TonnetzHarmonyEngine, TonnetzTransform, TriadMode,
    TuningLatticeKind, TuningProfile,
};
use wasm_bindgen::prelude::*;

fn parse_tuning_profile_code(code: u8) -> Result<TuningProfile, JsValue> {
    match code {
        0 => Ok(TuningProfile::Standard440),
        1 => Ok(TuningProfile::Verdi432),
        2 => Ok(TuningProfile::CosmicOctave13610),
        3 => Ok(TuningProfile::SchumannHarmonic783),
        4 => Ok(TuningProfile::GoldenLatticePhi),
        _ => Err(JsValue::from_str(
            "tuning_profile_code must be 0..=4 (Standard440, Verdi432, Cosmic136.10, Schumann7.83, GoldenPhi)",
        )),
    }
}

fn parse_entrainment_mode_code(code: u8) -> Result<TonnetzEntrainmentMode, JsValue> {
    match code {
        0 => Ok(TonnetzEntrainmentMode::BinauralDichotic),
        1 => Ok(TonnetzEntrainmentMode::AmplitudeModulated),
        2 => Ok(TonnetzEntrainmentMode::Hybrid),
        _ => Err(JsValue::from_str(
            "entrainment_mode_code must be 0 (BinauralDichotic), 1 (AmplitudeModulated), or 2 (Hybrid)",
        )),
    }
}

fn parse_transform_code(code: u8) -> Result<TonnetzTransform, JsValue> {
    match code {
        0 => Ok(TonnetzTransform::P),
        1 => Ok(TonnetzTransform::L),
        2 => Ok(TonnetzTransform::R),
        3 => Ok(TonnetzTransform::N),
        4 => Ok(TonnetzTransform::S),
        _ => Err(JsValue::from_str(
            "transform_code must be 0 (P), 1 (L), 2 (R), 3 (N), or 4 (S)",
        )),
    }
}

/// Lean numeric-ABI WebAssembly binding for [`TonnetzHarmonyEngine`]: deterministic
/// Neo-Riemannian (`P, L, R, N, S`) 5-limit Just-Intonation procedural harmony engine with a
/// bounded tonic lattice preventing `81/80` syntonic-comma pitch drift.
#[wasm_bindgen]
pub struct WasmTonnetzHarmonyEngine {
    inner: TonnetzHarmonyEngine,
    left_scratch: Vec<f32>,
    right_scratch: Vec<f32>,
}

#[wasm_bindgen]
impl WasmTonnetzHarmonyEngine {
    /// Construct a validated [`WasmTonnetzHarmonyEngine`].
    ///
    /// - `tuning_profile_code`: `0 = Standard440`, `1 = Verdi432`, `2 = CosmicOctave13610`,
    ///   `3 = SchumannHarmonic783`, `4 = GoldenLatticePhi`.
    /// - `anchor_hz`: pass `<= 0.0` to use the tuning profile's default root frequency.
    /// - `entrainment_mode_code`: `0 = BinauralDichotic`, `1 = AmplitudeModulated`, `2 = Hybrid`.
    #[wasm_bindgen(constructor)]
    pub fn new(
        sample_rate: u32,
        beat_hz: f64,
        seed: u64,
        tuning_profile_code: u8,
        anchor_hz: f64,
        entrainment_mode_code: u8,
    ) -> Result<WasmTonnetzHarmonyEngine, JsValue> {
        let mut cfg = TonnetzConfig::default_for(sample_rate, beat_hz, seed);
        cfg.tuning_profile = parse_tuning_profile_code(tuning_profile_code)?;
        cfg.anchor_hz = if anchor_hz > 0.0 {
            Some(anchor_hz)
        } else {
            None
        };
        cfg.entrainment_mode = parse_entrainment_mode_code(entrainment_mode_code)?;
        let inner = TonnetzHarmonyEngine::new(cfg).map_err(|e| JsValue::from_str(&e))?;
        Ok(Self {
            inner,
            left_scratch: Vec::new(),
            right_scratch: Vec::new(),
        })
    }

    /// Reconfigure timing, warmth, amplitude modulation depth, and nominal gain smoothly
    /// over 12 ms without resetting oscillator phases or progression state.
    pub fn configure_dynamics(
        &mut self,
        chord_duration_s: f64,
        transition_s: f64,
        harmonic_warmth: f64,
        am_depth: f64,
        gain: f64,
    ) -> Result<(), JsValue> {
        self.inner
            .configure_dynamics(
                chord_duration_s,
                transition_s,
                harmonic_warmth,
                am_depth,
                gain,
            )
            .map_err(|e| JsValue::from_str(&e))
    }

    /// Apply one Neo-Riemannian transform (`0=P, 1=L, 2=R, 3=N, 4=S`) and return the packed
    /// snapshot `[root_pc, mode (0=Major,1=Minor), transition_count, anchor_hz, f0, f1, f2, tonic_drift_cents]`.
    pub fn apply_transform_code(&mut self, transform_code: u8) -> Result<Vec<f64>, JsValue> {
        let t = parse_transform_code(transform_code)?;
        let s = self.inner.apply_transform(t);
        Ok(vec![
            f64::from(s.triad.root_pc),
            match s.triad.mode {
                TriadMode::Major => 0.0,
                TriadMode::Minor => 1.0,
            },
            s.transition_count as f64,
            s.anchor_hz,
            s.voice_freqs_hz[0],
            s.voice_freqs_hz[1],
            s.voice_freqs_hz[2],
            s.tonic_drift_cents,
        ])
    }

    /// Advance one seeded procedural Neo-Riemannian step and return the packed snapshot vector.
    pub fn step_procedural(&mut self) -> Vec<f64> {
        let s = self.inner.step_procedural();
        vec![
            f64::from(s.triad.root_pc),
            match s.triad.mode {
                TriadMode::Major => 0.0,
                TriadMode::Minor => 1.0,
            },
            s.transition_count as f64,
            s.anchor_hz,
            s.voice_freqs_hz[0],
            s.voice_freqs_hz[1],
            s.voice_freqs_hz[2],
            s.tonic_drift_cents,
        ]
    }

    /// Return the current packed snapshot `[root_pc, mode, transition_count, anchor_hz, f0, f1, f2, tonic_drift_cents]`.
    pub fn snapshot_vec(&self) -> Vec<f64> {
        let s = self.inner.snapshot();
        vec![
            f64::from(s.triad.root_pc),
            match s.triad.mode {
                TriadMode::Major => 0.0,
                TriadMode::Minor => 1.0,
            },
            s.transition_count as f64,
            s.anchor_hz,
            s.voice_freqs_hz[0],
            s.voice_freqs_hz[1],
            s.voice_freqs_hz[2],
            s.tonic_drift_cents,
        ]
    }

    /// Render `frames` interleaved stereo samples (`L, R, L, R, ...`) matching `x86_64`/PyO3 bit-for-bit.
    pub fn render_stereo_interleaved(&mut self, frames: usize) -> Result<Vec<f32>, JsValue> {
        if frames == 0 || frames > fluctara_audio::MAX_FUNCTIONAL_SAMPLES {
            return Err(JsValue::from_str("frames out of valid range"));
        }
        if self.left_scratch.len() < frames {
            self.left_scratch.resize(frames, 0.0);
            self.right_scratch.resize(frames, 0.0);
        }
        self.inner
            .process_block(
                &mut self.left_scratch[..frames],
                &mut self.right_scratch[..frames],
            )
            .map_err(|e| JsValue::from_str(&e))?;
        let mut out = Vec::with_capacity(frames * 2);
        for i in 0..frames {
            out.push(self.left_scratch[i]);
            out.push(self.right_scratch[i]);
        }
        Ok(out)
    }

    /// Reset progression state, voice phases, and PRNG back to initial tonic state.
    pub fn reset(&mut self) {
        self.inner.reset();
    }
}

/// Resolve an exact microtonal tuning lattice frequency in hertz for `lattice`, `anchor_hz`, and signed `degree`.
#[wasm_bindgen]
pub fn wasm_tuning_lattice_frequency_hz(
    lattice: &str,
    anchor_hz: f64,
    degree: i32,
) -> Result<f64, JsValue> {
    let kind = TuningLatticeKind::parse(lattice).map_err(|e| JsValue::from_str(&e))?;
    kind.degree_frequency_hz(anchor_hz, degree)
        .map_err(|e| JsValue::from_str(&e))
}

#[cfg(test)]
mod tests;
