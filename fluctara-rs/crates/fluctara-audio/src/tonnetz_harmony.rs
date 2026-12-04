// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Neo-Riemannian 5-Limit Just-Intonation Tonnetz Procedural Harmony Engine

//! Deterministic Neo-Riemannian Tonnetz procedural harmony engine over 5-limit Just Intonation
//! with a bounded tonic lattice preventing cumulative syntonic-comma (`81/80`) pitch drift.
//!
//! ### Mathematical Model
//!
//! 1. **Neo-Riemannian Group Actions (`P`, `L`, `R`, `N`, `S`):**
//!    Major and minor triads are represented as `(root_pc, mode)` in $\mathbb{Z}_{12} \times \{\text{Major}, \text{Minor}\}$
//!    (Lewin 1987; Cohn 1998, *J. Music Theory* 42(2):167–180). Each primitive operator is an
//!    exact involution ($T(T(x)) = x$) moving at most two voices by one or two semitones:
//!    - `P` (Parallel): swaps major/minor on the same root;
//!    - `L` (Leading-Tone Exchange): $\text{Maj}(r) \leftrightarrow \text{Min}(r + 4)$;
//!    - `R` (Relative): $\text{Maj}(r) \leftrightarrow \text{Min}(r + 9)$;
//!    - `N` (Nebenverwandt $= R \circ L \circ P$): $\text{Maj}(r) \leftrightarrow \text{Min}(r + 5)$;
//!    - `S` (Slide $= L \circ P \circ R$): $\text{Maj}(r) \leftrightarrow \text{Min}(r + 1)$.
//! 2. **Root-Anchored 5-Limit Just-Intonation Lattice (Zero Wolves, Zero Comma Drift):**
//!    Applying relative pure-fifth ($3/2$) and pure-third ($5/4$) ratios multiplicatively around
//!    comma-pump cycles such as $(N \circ P)^4 \circ L \circ P$ accumulates one **syntonic comma**
//!    ($81/80 \approx 21.506\;\text{cents}$) per 10-step cycle, drifting by more than a semitone
//!    over 60 transitions. Conversely, pinning all three tones of every triad onto a single fixed
//!    12-note Ptolemaic table introduces wolf thirds ($\pm 41.06\;\text{cents}$) and wolf fifths
//!    ($\pm 21.51\;\text{cents}$) on 12 of the 24 triads. To guarantee **both** exact pure
//!    5-limit triads on all 24 major/minor chords **and** zero cumulative tonic pitch drift over
//!    arbitrarily long sessions (30+ minutes), every chord anchors its **root** strictly onto the
//!    canonical 12-pitch-class 5-limit lattice (`1/1, 16/15, 9/8, 6/5, 5/4, 4/3, 45/32, 3/2, 8/5,
//!    5/3, 9/5, 15/8` relative to `anchor_hz`) and tunes its third ($5/4$ major or $6/5$ minor)
//!    and fifth ($3/2$) pure relative to that anchored root. Roots never leave the lattice, so
//!    returning to the tonic restores exact `1/1` (`0.0 cents` drift) forever while every voiced
//!    triad has `0.00 cents` internal third and fifth error.
//! 3. **Parsimonious Voice Leading & Phase-Locked Entrainment:**
//!    Across each chord transition, the engine selects the permutation and register placement
//!    in $[0.5\,f_0, 2.5\,f_0]$ minimising aggregate log-frequency (cent) movement across the
//!    three voices and glides smoothly with a raised-cosine curve (`>= 50 ms`) so output
//!    blocks contain zero clicks. Dichotic binaural beat offset ($\pm f_{\text{beat}} / 2$) or
//!    phase-locked amplitude modulation locks continuously to the fundamental and consonant
//!    harmonics.
//! 4. **Cross-Target IEEE-754 Determinism:**
//!    All transcendentals route through [`libm`] and progression sampling uses a self-contained
//!    128-bit `Pcg64Mcg` PRNG (O'Neill 2014), yielding identical waveforms across `x86_64`,
//!    PyO3, and `wasm32`.
//!
//! ### Scientific Scope Boundary
//!
//! Procedural harmonic entrainment beds are exploratory acoustic comfort layers; their
//! presence does not establish clinical, physiological, or therapeutic efficacy.

use core::f64::consts::{PI, TAU};
use fluctara_dsp_core::{LinearParameterRamp, studio_parameter_ramp_frames};
use serde::{Deserialize, Serialize};

use crate::functional::{
    DEFAULT_CEILING_DBTP, DEFAULT_TARGET_LUFS, LoudnessMasterResult, TuningProfile,
    normalise_lufs_dbtp,
};

/// Canonical 12-pitch-class 5-limit Just Intonation lattice anchored to tonic `1/1`, containing
/// Ptolemy's intense diatonic scale (`1/1, 9/8, 5/4, 4/3, 3/2, 5/3, 15/8`) and 5-limit chromatics
/// (`16/15, 6/5, 45/32, 8/5, 9/5`).
///
/// Every coordinate is bounded to `[1.0, 2.0)` relative to the session reference pitch,
/// preventing unbounded `81/80` syntonic-comma accumulation across arbitrary Neo-Riemannian walks.
pub const CANONICAL_5LIMIT_RATIOS: [(u32, u32); 12] = [
    (1, 1),   // 0:  C   (0.00 c)   - unison / tonic
    (16, 15), // 1:  C#  (111.73 c) - 5-limit diatonic semitone
    (9, 8),   // 2:  D   (203.91 c) - major whole tone
    (6, 5),   // 3:  Eb  (315.64 c) - pure minor third
    (5, 4),   // 4:  E   (386.31 c) - pure major third
    (4, 3),   // 5:  F   (498.04 c) - pure fourth
    (45, 32), // 6:  F#  (590.22 c) - 5-limit augmented fourth
    (3, 2),   // 7:  G   (701.96 c) - pure fifth
    (8, 5),   // 8:  Ab  (813.69 c) - pure minor sixth
    (5, 3),   // 9:  A   (884.36 c) - pure major sixth
    (9, 5),   // 10: Bb  (1017.60 c)- pure minor seventh
    (15, 8),  // 11: B   (1088.27 c)- pure major seventh
];

/// Exact syntonic comma ratio `81 / 80` (`21.506289596714746 cents`).
pub const SYNTONIC_COMMA_RATIO: f64 = 81.0 / 80.0;

/// Minimum admitted reference anchor frequency in Hz (strictly audible).
pub const MIN_TONNETZ_ANCHOR_HZ: f64 = 65.0;

/// Maximum admitted reference anchor frequency in Hz.
pub const MAX_TONNETZ_ANCHOR_HZ: f64 = 880.0;

/// Maximum admitted entrainment beat/AM frequency in Hz.
pub const MAX_TONNETZ_BEAT_HZ: f64 = 45.0;

/// Minimum chord hold duration in seconds.
pub const MIN_CHORD_DURATION_S: f64 = 0.5;

/// Maximum chord hold duration in seconds.
pub const MAX_CHORD_DURATION_S: f64 = 120.0;

/// Minimum voice-leading crossfade / glide transition duration in seconds.
pub const MIN_TRANSITION_S: f64 = 0.05;

/// Triad quality on the Neo-Riemannian Tonnetz.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TriadMode {
    /// Major triad `(r, r + 4, r + 7) mod 12`.
    Major,
    /// Minor triad `(r, r + 3, r + 7) mod 12`.
    Minor,
}

/// Primitive Neo-Riemannian Tonnetz involutions (Lewin 1987; Cohn 1998).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "UPPERCASE")]
pub enum TonnetzTransform {
    /// Parallel (`Major(r) <-> Minor(r)`): moves 3rd by 1 semitone.
    P,
    /// Leading-Tone Exchange (`Major(r) <-> Minor(r + 4)`): moves root/fifth by 1 semitone.
    L,
    /// Relative (`Major(r) <-> Minor(r + 9)`): moves fifth/root by 2 semitones.
    R,
    /// Nebenverwandt (`R · L · P`, `Major(r) <-> Minor(r + 5)`): subdominant minor exchange.
    N,
    /// Slide (`L · P · R`, `Major(r) <-> Minor(r + 1)`): preserves the shared third.
    S,
}

impl TonnetzTransform {
    /// All five canonical Neo-Riemannian operators in stable order.
    pub const ALL: [Self; 5] = [Self::P, Self::L, Self::R, Self::N, Self::S];

    /// Parse a single-letter Neo-Riemannian transform name (`"P"`, `"L"`, `"R"`, `"N"`, `"S"`).
    ///
    /// # Errors
    /// Returns an error string when `value` is not a recognised transform.
    pub fn parse(value: &str) -> Result<Self, String> {
        match value.trim().to_ascii_uppercase().as_str() {
            "P" => Ok(Self::P),
            "L" => Ok(Self::L),
            "R" => Ok(Self::R),
            "N" => Ok(Self::N),
            "S" => Ok(Self::S),
            other => Err(format!("unsupported_tonnetz_transform:{other}")),
        }
    }

    /// Return the single-letter canonical label of this transform.
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::P => "P",
            Self::L => "L",
            Self::R => "R",
            Self::N => "N",
            Self::S => "S",
        }
    }
}

/// A triad coordinate on the 12-tone Neo-Riemannian Tonnetz.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct TriadState {
    /// Root pitch class in `0..12` (`0 = tonic`).
    pub root_pc: u8,
    /// Triad quality (`Major` or `Minor`).
    pub mode: TriadMode,
}

impl TriadState {
    /// Construct a triad normalised modulo 12.
    #[must_use]
    pub const fn new(root_pc: u8, mode: TriadMode) -> Self {
        Self {
            root_pc: root_pc % 12,
            mode,
        }
    }

    /// Tonic major triad `(0, Major)`.
    #[must_use]
    pub const fn tonic_major() -> Self {
        Self {
            root_pc: 0,
            mode: TriadMode::Major,
        }
    }

    /// Return the three pitch classes `(root, third, fifth)` in `0..12`.
    #[must_use]
    pub const fn pitch_classes(self) -> [u8; 3] {
        let third_offset = match self.mode {
            TriadMode::Major => 4,
            TriadMode::Minor => 3,
        };
        [
            self.root_pc % 12,
            (self.root_pc + third_offset) % 12,
            (self.root_pc + 7) % 12,
        ]
    }

    /// Apply one exact Neo-Riemannian involution (`P`, `L`, `R`, `N`, or `S`).
    #[must_use]
    pub const fn apply(self, transform: TonnetzTransform) -> Self {
        let r = self.root_pc % 12;
        match (self.mode, transform) {
            (TriadMode::Major, TonnetzTransform::P) => Self::new(r, TriadMode::Minor),
            (TriadMode::Minor, TonnetzTransform::P) => Self::new(r, TriadMode::Major),
            (TriadMode::Major, TonnetzTransform::L) => Self::new((r + 4) % 12, TriadMode::Minor),
            (TriadMode::Minor, TonnetzTransform::L) => Self::new((r + 8) % 12, TriadMode::Major),
            (TriadMode::Major, TonnetzTransform::R) => Self::new((r + 9) % 12, TriadMode::Minor),
            (TriadMode::Minor, TonnetzTransform::R) => Self::new((r + 3) % 12, TriadMode::Major),
            (TriadMode::Major, TonnetzTransform::N) => Self::new((r + 5) % 12, TriadMode::Minor),
            (TriadMode::Minor, TonnetzTransform::N) => Self::new((r + 7) % 12, TriadMode::Major),
            (TriadMode::Major, TonnetzTransform::S) => Self::new((r + 1) % 12, TriadMode::Minor),
            (TriadMode::Minor, TonnetzTransform::S) => Self::new((r + 11) % 12, TriadMode::Major),
        }
    }

    /// Return the three exact 5-limit Just Intonation frequency ratios in `[1.0, 2.0)`:
    /// the root is anchored strictly on [`CANONICAL_5LIMIT_RATIOS`] (zero cumulative tonic drift)
    /// and the third (`5/4` major or `6/5` minor) and fifth (`3/2`) are tuned pure relative to
    /// that root (zero wolf intervals across all 24 major and minor triads).
    #[must_use]
    pub fn five_limit_ratios(self) -> [f64; 3] {
        let pairs = self.five_limit_fraction_pairs();
        [
            f64::from(pairs[0].0) / f64::from(pairs[0].1),
            f64::from(pairs[1].0) / f64::from(pairs[1].1),
            f64::from(pairs[2].0) / f64::from(pairs[2].1),
        ]
    }

    /// Return the exact reduced integer fraction pairs `(num, den)` in `[1.0, 2.0)` for this triad:
    /// root anchored on [`CANONICAL_5LIMIT_RATIOS`], third (`5/4` or `6/5`) and fifth (`3/2`)
    /// tuned pure from the anchored root.
    #[must_use]
    pub const fn five_limit_fraction_pairs(self) -> [(u32, u32); 3] {
        let (rn, rd) = CANONICAL_5LIMIT_RATIOS[(self.root_pc % 12) as usize];
        let (third_n, third_d) = match self.mode {
            TriadMode::Major => (5_u32, 4_u32),
            TriadMode::Minor => (6_u32, 5_u32),
        };
        [
            (rn, rd),
            fold_reduced_fraction(rn * third_n, rd * third_d),
            fold_reduced_fraction(rn * 3, rd * 2),
        ]
    }
}

const fn gcd_u32(mut a: u32, mut b: u32) -> u32 {
    while b != 0 {
        let r = a % b;
        a = b;
        b = r;
    }
    a
}

/// Octave-fold `num / den` into `[1.0, 2.0)` and reduce to lowest terms.
const fn fold_reduced_fraction(mut num: u32, mut den: u32) -> (u32, u32) {
    while num >= 2 * den {
        den *= 2;
    }
    while num < den {
        num *= 2;
    }
    let g = gcd_u32(num, den);
    (num / g, den / g)
}

/// Return the canonical 5-limit Just Intonation frequency ratio in `[1.0, 2.0)` for `pitch_class % 12`.
#[must_use]
pub fn canonical_five_limit_ratio(pitch_class: u8) -> f64 {
    let (num, den) = CANONICAL_5LIMIT_RATIOS[(pitch_class % 12) as usize];
    f64::from(num) / f64::from(den)
}

/// Compute the cumulative pitch drift (in cents) that *would* occur if a sequence of
/// Neo-Riemannian transforms were evaluated by unanchored multiplicative relative 5-limit ratios
/// instead of the root-anchored lattice.
///
/// Useful as a mathematical diagnostic and negative-control witness: repeating the 10-step
/// comma pump `(N -> P)^4 -> L -> P` accumulates `-1` syntonic comma (`80/81`, `-21.506 cents`)
/// per cycle, exceeding `100 cents` after 60 transitions, whereas [`TonnetzHarmonyEngine`]
/// keeps voiced tonic drift strictly at `0.0 cents`.
#[must_use]
pub fn unanchored_multiplicative_comma_drift_cents(
    start: TriadState,
    transforms: &[TonnetzTransform],
) -> f64 {
    let mut state = start;
    // Track unanchored root frequency ratio relative to starting tonic = 1.0 using pure
    // 5-limit relative steps: P = 1/1; L = 5/4 (Maj->Min) / 4/5; R = 5/3 / 3/5;
    // N = 4/3 / 3/4; S = 25/24 / 24/25.
    let mut unanchored_root = canonical_five_limit_ratio(start.root_pc);
    for &t in transforms {
        let factor = match (state.mode, t) {
            (_, TonnetzTransform::P) => 1.0,
            (TriadMode::Major, TonnetzTransform::L) => 5.0 / 4.0,
            (TriadMode::Minor, TonnetzTransform::L) => 4.0 / 5.0,
            (TriadMode::Major, TonnetzTransform::R) => 5.0 / 3.0,
            (TriadMode::Minor, TonnetzTransform::R) => 3.0 / 5.0,
            (TriadMode::Major, TonnetzTransform::N) => 4.0 / 3.0,
            (TriadMode::Minor, TonnetzTransform::N) => 3.0 / 4.0,
            (TriadMode::Major, TonnetzTransform::S) => 25.0 / 24.0,
            (TriadMode::Minor, TonnetzTransform::S) => 24.0 / 25.0,
        };
        unanchored_root *= factor;
        // Octave-fold into [1.0, 2.0) while preserving exact syntonic-comma accumulation!
        while unanchored_root >= 2.0 {
            unanchored_root *= 0.5;
        }
        while unanchored_root < 1.0 {
            unanchored_root *= 2.0;
        }
        state = state.apply(t);
    }
    let anchored_root = canonical_five_limit_ratio(state.root_pc);
    let mut ratio = unanchored_root / anchored_root;
    // Wrap octave mismatch into [sqrt(0.5), sqrt(2)] before measuring cent deviation.
    while ratio > core::f64::consts::SQRT_2 {
        ratio *= 0.5;
    }
    while ratio < 0.5 * core::f64::consts::SQRT_2 {
        ratio *= 2.0;
    }
    1200.0 * libm::log2(ratio)
}

/// Entrainment modulation routing applied across the procedural Tonnetz harmonic bed.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TonnetzEntrainmentMode {
    /// Dichotic binaural split (`left = f - beat/2`, `right = f + beat/2`) on the
    /// triad fundamentals with strictly diotic 2nd/3rd overtones at `2*f` and `3*f`
    /// so `harmonic_warmth > 0` never emits unintended `2*beat_hz` or `3*beat_hz`
    /// beats (headphone mode).
    BinauralDichotic,
    /// Phase-locked sinusoidal amplitude modulation `1 - depth/2 + (depth/2) cos(2*pi*beat*t)`
    /// symmetric across L & R (speaker / mono / unilateral-hearing friendly).
    AmplitudeModulated,
    /// Combined subtle binaural split on the fundamental plus symmetric AM envelope.
    Hybrid,
}

/// Validated configuration for [`TonnetzHarmonyEngine`].
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct TonnetzConfig {
    /// Audio sample rate in Hz (`8_000..=192_000`).
    pub sample_rate: u32,
    /// Reference tuning anchor profile (determines default anchor when `anchor_hz` is `None`).
    pub tuning_profile: TuningProfile,
    /// Optional explicit session reference anchor frequency in Hz (`65.0..=880.0`).
    pub anchor_hz: Option<f64>,
    /// Entrainment beat or AM frequency in Hz (`0.0..=45.0`).
    pub beat_hz: f64,
    /// Entrainment routing mode (`BinauralDichotic`, `AmplitudeModulated`, or `Hybrid`).
    pub entrainment_mode: TonnetzEntrainmentMode,
    /// Amplitude modulation depth in `[0.0, 0.85]` (used in `AmplitudeModulated` and `Hybrid`).
    pub am_depth: f64,
    /// Hold duration per chord in seconds (`0.5..=120.0`).
    pub chord_duration_s: f64,
    /// Voice-leading glide duration in seconds (`0.05..=chord_duration_s`).
    pub transition_s: f64,
    /// Warm harmonic overtone richness in `[0.0, 1.0]` (`0.0` = pure triad sines, `1.0` = warm 2nd+3rd).
    pub harmonic_warmth: f64,
    /// Output nominal linear gain before mastering (`0.01..=0.8`).
    pub gain: f64,
    /// Deterministic 64-bit seed governing procedural Neo-Riemannian progression.
    pub seed: u64,
}

impl TonnetzConfig {
    /// Create a validated default 48 kHz procedural Tonnetz configuration at `220 Hz` / `6 Hz` theta.
    #[must_use]
    pub const fn default_for(sample_rate: u32, beat_hz: f64, seed: u64) -> Self {
        Self {
            sample_rate,
            tuning_profile: TuningProfile::Standard440,
            anchor_hz: None,
            beat_hz,
            entrainment_mode: TonnetzEntrainmentMode::BinauralDichotic,
            am_depth: 0.35,
            chord_duration_s: 6.0,
            transition_s: 0.35,
            harmonic_warmth: 0.45,
            gain: 0.25,
            seed,
        }
    }

    /// Resolve the active reference anchor frequency in Hz from `anchor_hz` or `tuning_profile`.
    #[must_use]
    pub fn resolved_anchor_hz(&self) -> f64 {
        self.anchor_hz
            .unwrap_or_else(|| self.tuning_profile.default_root_hz())
    }

    /// Validate all physical, musical, and Nyquist bounds.
    ///
    /// # Errors
    /// Returns a descriptive error string when any parameter violates its bounds.
    pub fn validate(&self) -> Result<(), String> {
        if !(8_000..=192_000).contains(&self.sample_rate) {
            return Err("sample_rate must be in [8000, 192000] Hz".to_string());
        }
        let anchor = self.resolved_anchor_hz();
        if !anchor.is_finite() || !(MIN_TONNETZ_ANCHOR_HZ..=MAX_TONNETZ_ANCHOR_HZ).contains(&anchor)
        {
            return Err(format!(
                "anchor_hz must be finite in [{MIN_TONNETZ_ANCHOR_HZ}, {MAX_TONNETZ_ANCHOR_HZ}] Hz"
            ));
        }
        if !self.beat_hz.is_finite() || !(0.0..=MAX_TONNETZ_BEAT_HZ).contains(&self.beat_hz) {
            return Err(format!(
                "beat_hz must be finite in [0.0, {MAX_TONNETZ_BEAT_HZ}] Hz"
            ));
        }
        if !self.am_depth.is_finite() || !(0.0..=0.85).contains(&self.am_depth) {
            return Err("am_depth must be finite in [0.0, 0.85]".to_string());
        }
        if !self.chord_duration_s.is_finite()
            || !(MIN_CHORD_DURATION_S..=MAX_CHORD_DURATION_S).contains(&self.chord_duration_s)
        {
            return Err(format!(
                "chord_duration_s must be finite in [{MIN_CHORD_DURATION_S}, {MAX_CHORD_DURATION_S}] s"
            ));
        }
        if !self.transition_s.is_finite()
            || self.transition_s < MIN_TRANSITION_S
            || self.transition_s > self.chord_duration_s
        {
            return Err(format!(
                "transition_s must be finite in [{MIN_TRANSITION_S}, chord_duration_s]"
            ));
        }
        if !self.harmonic_warmth.is_finite() || !(0.0..=1.0).contains(&self.harmonic_warmth) {
            return Err("harmonic_warmth must be finite in [0.0, 1.0]".to_string());
        }
        if !self.gain.is_finite() || !(0.01..=0.8).contains(&self.gain) {
            return Err("gain must be finite in [0.01, 0.8]".to_string());
        }
        // Dichotic splits must keep the lowest possible register voice (0.5 * anchor)
        // at or above 20 Hz without asymmetric clamping that would collapse beat_hz.
        let uses_dichotic_split = matches!(
            self.entrainment_mode,
            TonnetzEntrainmentMode::BinauralDichotic | TonnetzEntrainmentMode::Hybrid
        );
        let min_voice_hz = 0.5 * anchor;
        if uses_dichotic_split && (min_voice_hz - 0.5 * self.beat_hz) < 20.0 {
            return Err(format!(
                "minimum voice frequency ({min_voice_hz:.2} Hz) minus 0.5 * beat_hz ({:.2} Hz) must be >= 20.0 Hz",
                0.5 * self.beat_hz
            ));
        }
        // Highest 3rd harmonic at 2.5x register must remain well below Nyquist.
        if 3.0 * 2.5 * anchor + self.beat_hz >= 0.48 * f64::from(self.sample_rate) {
            return Err("anchor_hz harmonic partials exceed safe Nyquist margin".to_string());
        }
        Ok(())
    }
}

/// Self-contained 128-bit PCG64-MCG generator guaranteeing cross-target IEEE-754 determinism.
#[derive(Debug, Clone)]
struct Pcg64Mcg {
    state: u128,
}

impl Pcg64Mcg {
    const MULTIPLIER: u128 = 0x2360_ED05_1FC6_5DA4_4385_DF64_9FCC_F645;

    fn from_seed(seed: u64) -> Self {
        let mut x = (seed as u128) | 1;
        x = x.wrapping_mul(Self::MULTIPLIER);
        x ^= x >> 64;
        Self { state: x | 1 }
    }

    #[inline]
    fn next_u64(&mut self) -> u64 {
        self.state = self.state.wrapping_mul(Self::MULTIPLIER);
        let xorshifted = ((self.state >> 64) ^ self.state) as u64;
        let rot = (self.state >> 122) as u32;
        xorshifted.rotate_right(rot)
    }

    #[inline]
    fn next_unit_f64(&mut self) -> f64 {
        let bits = self.next_u64() >> 11;
        (bits as f64) * (1.0 / ((1_u64 << 53) as f64))
    }
}

/// Nearest bounded-register placement of `ratio * anchor_hz` to `prev_hz` inside
/// `[0.5 * anchor_hz, 2.5 * anchor_hz]`.
#[inline]
fn nearest_register_hz(base_hz: f64, prev_hz: f64, min_hz: f64, max_hz: f64) -> f64 {
    let candidates = [0.5 * base_hz, base_hz, 2.0 * base_hz];
    let mut best = base_hz.clamp(min_hz, max_hz);
    let mut best_dist = f64::INFINITY;
    for cand in candidates {
        if cand >= min_hz && cand <= max_hz {
            let d = libm::log2(cand / prev_hz).abs();
            if d < best_dist {
                best_dist = d;
                best = cand;
            }
        }
    }
    best
}

/// Assign the three pitch classes of `target` to the three voice slots minimising aggregate
/// cent (log-frequency) voice-leading distance from `prev_freqs`.
#[must_use]
pub fn parsimonious_voice_lead(
    prev_freqs: [f64; 3],
    target: TriadState,
    anchor_hz: f64,
) -> [f64; 3] {
    let ratios = target.five_limit_ratios();
    let bases = [
        anchor_hz * ratios[0],
        anchor_hz * ratios[1],
        anchor_hz * ratios[2],
    ];
    let min_hz = 0.5 * anchor_hz;
    let max_hz = 2.5 * anchor_hz;
    const PERMS: [[usize; 3]; 6] = [
        [0, 1, 2],
        [0, 2, 1],
        [1, 0, 2],
        [1, 2, 0],
        [2, 0, 1],
        [2, 1, 0],
    ];
    let mut best_freqs = bases;
    let mut best_cost = f64::INFINITY;
    for perm in PERMS {
        let f0 = nearest_register_hz(bases[perm[0]], prev_freqs[0], min_hz, max_hz);
        let f1 = nearest_register_hz(bases[perm[1]], prev_freqs[1], min_hz, max_hz);
        let f2 = nearest_register_hz(bases[perm[2]], prev_freqs[2], min_hz, max_hz);
        // Penalise accidental voice unison collisions slightly so three distinct chord tones remain audible.
        let mut cost = libm::log2(f0 / prev_freqs[0]).abs()
            + libm::log2(f1 / prev_freqs[1]).abs()
            + libm::log2(f2 / prev_freqs[2]).abs();
        if (f0 - f1).abs() < 1.0 || (f1 - f2).abs() < 1.0 || (f0 - f2).abs() < 1.0 {
            cost += 0.25;
        }
        if cost < best_cost {
            best_cost = cost;
            best_freqs = [f0, f1, f2];
        }
    }
    best_freqs
}

/// Immutable diagnostic snapshot of [`TonnetzHarmonyEngine`].
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct TonnetzSnapshot {
    /// Active triad on the Tonnetz.
    pub triad: TriadState,
    /// Last applied Neo-Riemannian transform (`None` at initial tonic).
    pub last_transform: Option<TonnetzTransform>,
    /// Total chord transitions executed since construction or reset.
    pub transition_count: u64,
    /// Total stereo frames rendered since construction or reset.
    pub rendered_frames: u64,
    /// Session anchor frequency in Hz (`1/1` lattice origin).
    pub anchor_hz: f64,
    /// Current target frequencies of the three harmonic voices in Hz.
    pub voice_freqs_hz: [f64; 3],
    /// Exact tonic drift from `anchor_hz` in cents (strictly `0.0` on bounded tonic lattice).
    pub tonic_drift_cents: f64,
}

/// Measure the octave-folded signed deviation (in cents) of the voiced pitch closest to `anchor_hz`.
fn voiced_tonic_drift_cents(voices: [f64; 3], anchor_hz: f64) -> f64 {
    let mut best_abs = f64::INFINITY;
    let mut best_signed = 0.0_f64;
    for f in voices {
        let mut r = f / anchor_hz;
        while r >= core::f64::consts::SQRT_2 {
            r *= 0.5;
        }
        while r < 0.5 * core::f64::consts::SQRT_2 {
            r *= 2.0;
        }
        let cents = 1200.0 * libm::log2(r);
        if cents.abs() < best_abs {
            best_abs = cents.abs();
            best_signed = cents;
        }
    }
    best_signed
}

/// Real-time deterministic Neo-Riemannian 5-limit Just-Intonation Tonnetz harmony engine.
///
/// Steady-state [`Self::process_block`] performs **zero heap allocations** and uses pure-Rust
/// [`libm`] transcendentals for exact `x86_64` / PyO3 / `wasm32` parity.
#[derive(Debug, Clone)]
pub struct TonnetzHarmonyEngine {
    config: TonnetzConfig,
    anchor_hz: f64,
    inv_sr: f64,
    triad: TriadState,
    last_transform: Option<TonnetzTransform>,
    transition_count: u64,
    rendered_frames: u64,
    last_tonic_root_drift_cents: f64,
    // Voice-leading glide state (3 voices: start_hz -> target_hz over transition_frames).
    start_freqs_hz: [f64; 3],
    target_freqs_hz: [f64; 3],
    current_freqs_hz: [f64; 3],
    chord_frames: u64,
    transition_frames: u64,
    frame_in_chord: u64,
    // Phase accumulators in [0, 2*pi) for left, right, and diotic centre overtones + AM LFO.
    phase_l: [f64; 3],
    phase_r: [f64; 3],
    phase_c: [f64; 3],
    am_phase: f64,
    // 12 ms linear parameter smoothers for click-free live dynamics updates.
    ramp_frames: usize,
    harmonic_warmth_ramp: LinearParameterRamp,
    am_depth_ramp: LinearParameterRamp,
    gain_ramp: LinearParameterRamp,
    rng: Pcg64Mcg,
}

impl TonnetzHarmonyEngine {
    /// Construct and validate a deterministic [`TonnetzHarmonyEngine`].
    ///
    /// # Errors
    /// Returns an error string when [`TonnetzConfig::validate`] fails.
    pub fn new(config: TonnetzConfig) -> Result<Self, String> {
        config.validate()?;
        let anchor_hz = config.resolved_anchor_hz();
        let sr_f = f64::from(config.sample_rate);
        let triad = TriadState::tonic_major();
        let r = triad.five_limit_ratios();
        let initial_freqs = [anchor_hz * r[0], anchor_hz * r[1], anchor_hz * r[2]];
        let chord_frames = libm::round(config.chord_duration_s * sr_f).max(1.0) as u64;
        let transition_frames =
            (libm::round(config.transition_s * sr_f).max(1.0) as u64).min(chord_frames);
        let last_tonic_root_drift_cents = voiced_tonic_drift_cents(initial_freqs, anchor_hz);
        let ramp_frames = studio_parameter_ramp_frames(config.sample_rate);
        let harmonic_warmth_ramp = LinearParameterRamp::new(config.harmonic_warmth);
        let am_depth_ramp = LinearParameterRamp::new(config.am_depth);
        let gain_ramp = LinearParameterRamp::new(config.gain);
        Ok(Self {
            config,
            anchor_hz,
            inv_sr: 1.0 / sr_f,
            triad,
            last_transform: None,
            transition_count: 0,
            rendered_frames: 0,
            last_tonic_root_drift_cents,
            start_freqs_hz: initial_freqs,
            target_freqs_hz: initial_freqs,
            current_freqs_hz: initial_freqs,
            chord_frames,
            transition_frames,
            frame_in_chord: transition_frames, // start settled on tonic triad
            phase_l: [0.0; 3],
            phase_r: [0.0; 3],
            phase_c: [0.0; 3],
            am_phase: 0.0,
            ramp_frames,
            harmonic_warmth_ramp,
            am_depth_ramp,
            gain_ramp,
            rng: Pcg64Mcg::from_seed(config.seed),
        })
    }

    /// Update chord timing, harmonic warmth, AM depth, and gain in place without resetting
    /// oscillator phases, ramping timbre and level parameters linearly over 12 ms.
    ///
    /// # Errors
    /// Validates the candidate configuration atomically and returns an error string without
    /// mutating engine state if any parameter is out of range.
    pub fn configure_dynamics(
        &mut self,
        chord_duration_s: f64,
        transition_s: f64,
        harmonic_warmth: f64,
        am_depth: f64,
        gain: f64,
    ) -> Result<(), String> {
        let mut candidate = self.config;
        candidate.chord_duration_s = chord_duration_s;
        candidate.transition_s = transition_s;
        candidate.harmonic_warmth = harmonic_warmth;
        candidate.am_depth = am_depth;
        candidate.gain = gain;
        candidate.validate()?;

        let sr_f = f64::from(candidate.sample_rate);
        let new_chord_frames = libm::round(candidate.chord_duration_s * sr_f).max(1.0) as u64;
        let new_transition_frames =
            (libm::round(candidate.transition_s * sr_f).max(1.0) as u64).min(new_chord_frames);

        // Preserve any in-progress glide without jumping by rebasing from current_freqs_hz.
        if self.frame_in_chord < self.transition_frames {
            self.start_freqs_hz = self.current_freqs_hz;
            self.frame_in_chord = 0;
        } else {
            self.frame_in_chord = self
                .frame_in_chord
                .max(new_transition_frames)
                .min(new_chord_frames);
        }

        self.config = candidate;
        self.chord_frames = new_chord_frames;
        self.transition_frames = new_transition_frames;
        if self.rendered_frames == 0 {
            // Pre-render configuration snaps immediately so WASM callers configuring
            // dynamics right after construction match `TonnetzHarmonyEngine::new` bit-for-bit.
            self.harmonic_warmth_ramp.snap(candidate.harmonic_warmth);
            self.am_depth_ramp.snap(candidate.am_depth);
            self.gain_ramp.snap(candidate.gain);
        } else {
            self.harmonic_warmth_ramp
                .set_target(candidate.harmonic_warmth, self.ramp_frames);
            self.am_depth_ramp
                .set_target(candidate.am_depth, self.ramp_frames);
            self.gain_ramp.set_target(candidate.gain, self.ramp_frames);
        }
        Ok(())
    }

    /// Borrow the validated [`TonnetzConfig`].
    #[must_use]
    pub const fn config(&self) -> &TonnetzConfig {
        &self.config
    }

    /// Return the instantaneous frequencies (in Hz) of the three voices at the current sample.
    #[must_use]
    pub const fn current_freqs_hz(&self) -> [f64; 3] {
        self.current_freqs_hz
    }

    /// Return the current immutable [`TonnetzSnapshot`].
    ///
    /// `tonic_drift_cents` is measured directly from the voiced root frequency against
    /// `anchor_hz` whenever the tonic root (`root_pc == 0`) sounds.
    #[must_use]
    pub fn snapshot(&self) -> TonnetzSnapshot {
        TonnetzSnapshot {
            triad: self.triad,
            last_transform: self.last_transform,
            transition_count: self.transition_count,
            rendered_frames: self.rendered_frames,
            anchor_hz: self.anchor_hz,
            voice_freqs_hz: self.target_freqs_hz,
            tonic_drift_cents: self.last_tonic_root_drift_cents,
        }
    }

    /// Apply an explicit Neo-Riemannian transform (`P`, `L`, `R`, `N`, or `S`), initiating a
    /// smooth zero-click parsimonious voice-leading transition on the root-anchored 5-limit lattice.
    pub fn apply_transform(&mut self, transform: TonnetzTransform) -> TonnetzSnapshot {
        let next = self.triad.apply(transform);
        let next_freqs = parsimonious_voice_lead(self.current_freqs_hz, next, self.anchor_hz);
        self.start_freqs_hz = self.current_freqs_hz;
        self.target_freqs_hz = next_freqs;
        self.triad = next;
        if next.root_pc == 0 {
            self.last_tonic_root_drift_cents = voiced_tonic_drift_cents(next_freqs, self.anchor_hz);
        }
        self.last_transform = Some(transform);
        self.transition_count = self.transition_count.saturating_add(1);
        self.frame_in_chord = 0;
        self.snapshot()
    }

    /// Deterministically advance one procedural Neo-Riemannian step using the seeded PRNG with
    /// gentle tonic gravity so long progressions stay consonant and never repeat mechanically.
    pub fn step_procedural(&mut self) -> TonnetzSnapshot {
        let chosen = self.choose_next_transform();
        self.apply_transform(chosen)
    }

    fn choose_next_transform(&mut self) -> TonnetzTransform {
        // Avoid immediate back-and-forth self-inversion (T(T(x)) = x) and favour small-step
        // P/L/R motions plus occasional N/S colour shifts, with mild gravity toward tonic C (0).
        let u = self.rng.next_unit_f64();
        let mut weights = [0.24_f64, 0.28, 0.24, 0.14, 0.10]; // [P, L, R, N, S]
        for (idx, &cand) in TonnetzTransform::ALL.iter().enumerate() {
            if self.last_transform == Some(cand) {
                weights[idx] *= 0.10;
            }
            let next = self.triad.apply(cand);
            // Mild tonic gravity when far from tonic (root_pc != 0) toward chords sharing tonic pc 0.
            let pcs = next.pitch_classes();
            if pcs[0] == 0 || pcs[1] == 0 || pcs[2] == 0 {
                weights[idx] *= 1.35;
            }
        }
        let sum: f64 = weights.iter().sum();
        let mut acc = 0.0;
        let threshold = u * sum;
        for (idx, &w) in weights.iter().enumerate() {
            acc += w;
            if threshold <= acc {
                return TonnetzTransform::ALL[idx];
            }
        }
        TonnetzTransform::L
    }

    /// Render a contiguous stereo block into `left` and `right` with **zero heap allocations**.
    ///
    /// Automatically triggers seeded procedural Neo-Riemannian voice-leading transitions every
    /// `chord_duration_s`.
    ///
    /// # Errors
    /// Returns an error string if `left.len() != right.len()` (never panics on the audio thread).
    pub fn process_block(&mut self, left: &mut [f32], right: &mut [f32]) -> Result<(), String> {
        if left.len() != right.len() {
            return Err(format!(
                "TonnetzHarmonyEngine::process_block requires equal left ({}) and right ({}) lengths",
                left.len(),
                right.len()
            ));
        }
        let beat_half = match self.config.entrainment_mode {
            TonnetzEntrainmentMode::BinauralDichotic | TonnetzEntrainmentMode::Hybrid => {
                0.5 * self.config.beat_hz
            }
            TonnetzEntrainmentMode::AmplitudeModulated => 0.0,
        };
        let use_am = matches!(
            self.config.entrainment_mode,
            TonnetzEntrainmentMode::AmplitudeModulated | TonnetzEntrainmentMode::Hybrid
        );
        // Gentle voice amplitude weighting: fundamental/root slightly stronger for pitch clarity.
        const VOICE_WEIGHTS: [f64; 3] = [1.08, 0.96, 0.96];
        let am_inc = TAU * self.config.beat_hz * self.inv_sr;
        let inv_trans = 1.0 / (self.transition_frames as f64);

        for (l_slot, r_slot) in left.iter_mut().zip(right.iter_mut()) {
            let warmth = self.harmonic_warmth_ramp.next_sample();
            let am_depth_now = self.am_depth_ramp.next_sample();
            let gain_now = self.gain_ramp.next_sample();
            let am_depth = if use_am { am_depth_now } else { 0.0 };
            let w2 = 0.28 * warmth;
            let w3 = 0.10 * warmth;
            let voice_norm = gain_now / (3.0 * (1.0 + w2 + w3));
            if self.frame_in_chord >= self.chord_frames {
                let chosen = self.choose_next_transform();
                let next = self.triad.apply(chosen);
                let next_freqs =
                    parsimonious_voice_lead(self.current_freqs_hz, next, self.anchor_hz);
                self.start_freqs_hz = self.current_freqs_hz;
                self.target_freqs_hz = next_freqs;
                self.triad = next;
                if next.root_pc == 0 {
                    self.last_tonic_root_drift_cents =
                        voiced_tonic_drift_cents(next_freqs, self.anchor_hz);
                }
                self.last_transform = Some(chosen);
                self.transition_count = self.transition_count.saturating_add(1);
                self.frame_in_chord = 0;
            }

            let glide = if self.frame_in_chord < self.transition_frames {
                let u = (self.frame_in_chord as f64) * inv_trans;
                0.5 * (1.0 - libm::cos(PI * u))
            } else {
                1.0
            };

            let am_env = if use_am && self.config.beat_hz > 0.0 {
                let env = (1.0 - 0.5 * am_depth) + 0.5 * am_depth * libm::cos(self.am_phase);
                self.am_phase += am_inc;
                if self.am_phase >= TAU {
                    self.am_phase -= TAU;
                }
                env
            } else {
                1.0
            };

            let mut sum_l = 0.0_f64;
            let mut sum_r = 0.0_f64;
            for (v, &weight) in VOICE_WEIGHTS.iter().enumerate() {
                let f = self.start_freqs_hz[v]
                    + glide * (self.target_freqs_hz[v] - self.start_freqs_hz[v]);
                self.current_freqs_hz[v] = f;
                let split =
                    if self.config.entrainment_mode == TonnetzEntrainmentMode::Hybrid && v > 0 {
                        0.0
                    } else {
                        beat_half
                    };
                let f_l = f - split;
                let f_r = f + split;
                let pl = self.phase_l[v];
                let pr = self.phase_r[v];
                let pc = self.phase_c[v];

                // Keep 2nd and 3rd overtones strictly diotic at 2*f and 3*f so dichotic
                // modes never emit unintended 2*beat_hz or 3*beat_hz binaural beats.
                let overtones = w2 * libm::sin(2.0 * pc) + w3 * libm::sin(3.0 * pc);
                let sig_l = libm::sin(pl) + overtones;
                let sig_r = libm::sin(pr) + overtones;
                sum_l += weight * sig_l;
                sum_r += weight * sig_r;

                let mut next_pl = pl + TAU * f_l * self.inv_sr;
                if next_pl >= TAU {
                    next_pl = libm::fmod(next_pl, TAU);
                }
                let mut next_pr = pr + TAU * f_r * self.inv_sr;
                if next_pr >= TAU {
                    next_pr = libm::fmod(next_pr, TAU);
                }
                let mut next_pc = pc + TAU * f * self.inv_sr;
                if next_pc >= TAU {
                    next_pc = libm::fmod(next_pc, TAU);
                }
                self.phase_l[v] = next_pl;
                self.phase_r[v] = next_pr;
                self.phase_c[v] = next_pc;
            }

            let scale = voice_norm * am_env;
            *l_slot = (sum_l * scale) as f32;
            *r_slot = (sum_r * scale) as f32;
            self.frame_in_chord += 1;
            self.rendered_frames = self.rendered_frames.saturating_add(1);
        }
        Ok(())
    }

    /// Render `frames` stereo samples and master linearly to `target_lufs` / `ceiling_dbtp`
    /// (default `-16.0 LUFS` / `-1.0 dBTP`) via ITU-R BS.1770-5 loudness mastering.
    ///
    /// # Errors
    /// Returns an error string when `frames == 0`, exceeds `MAX_FUNCTIONAL_SAMPLES`, or mastering fails.
    pub fn render_mastered_stereo(
        &mut self,
        frames: usize,
        target_lufs: Option<f64>,
        ceiling_dbtp: Option<f64>,
    ) -> Result<LoudnessMasterResult, String> {
        if frames == 0 || frames > crate::functional::MAX_FUNCTIONAL_SAMPLES {
            return Err(format!(
                "frames must be in [1, {}]",
                crate::functional::MAX_FUNCTIONAL_SAMPLES
            ));
        }
        let mut left = vec![0.0_f32; frames];
        let mut right = vec![0.0_f32; frames];
        self.process_block(&mut left, &mut right)?;
        normalise_lufs_dbtp(
            &left,
            &right,
            self.config.sample_rate,
            target_lufs.unwrap_or(DEFAULT_TARGET_LUFS),
            ceiling_dbtp.unwrap_or(DEFAULT_CEILING_DBTP),
        )
    }

    /// Reset progression state, voice phases, and PRNG back to initial tonic state.
    pub fn reset(&mut self) {
        let triad = TriadState::tonic_major();
        let r = triad.five_limit_ratios();
        let initial_freqs = [
            self.anchor_hz * r[0],
            self.anchor_hz * r[1],
            self.anchor_hz * r[2],
        ];
        self.triad = triad;
        self.last_transform = None;
        self.transition_count = 0;
        self.rendered_frames = 0;
        self.last_tonic_root_drift_cents = voiced_tonic_drift_cents(initial_freqs, self.anchor_hz);
        self.start_freqs_hz = initial_freqs;
        self.target_freqs_hz = initial_freqs;
        self.current_freqs_hz = initial_freqs;
        self.frame_in_chord = self.transition_frames;
        self.phase_l = [0.0; 3];
        self.phase_r = [0.0; 3];
        self.phase_c = [0.0; 3];
        self.am_phase = 0.0;
        self.harmonic_warmth_ramp.snap(self.config.harmonic_warmth);
        self.am_depth_ramp.snap(self.config.am_depth);
        self.gain_ramp.snap(self.config.gain);
        self.rng = Pcg64Mcg::from_seed(self.config.seed);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn neo_riemannian_transforms_are_exact_involutions_and_satisfy_group_identities() {
        for root in 0..12_u8 {
            for mode in [TriadMode::Major, TriadMode::Minor] {
                let tri = TriadState::new(root, mode);
                for t in TonnetzTransform::ALL {
                    assert_eq!(
                        tri.apply(t).apply(t),
                        tri,
                        "transform {t:?} must be an involution on {tri:?}"
                    );
                }
                // N = R(L(P(x))) and S = L(P(R(x))) (note right-to-left vs left-to-right composition).
                assert_eq!(
                    tri.apply(TonnetzTransform::N),
                    tri.apply(TonnetzTransform::R)
                        .apply(TonnetzTransform::L)
                        .apply(TonnetzTransform::P),
                    "N must equal P(L(R(x))) == R(L(P(x))) on {tri:?}"
                );
                assert_eq!(
                    tri.apply(TonnetzTransform::S),
                    tri.apply(TonnetzTransform::L)
                        .apply(TonnetzTransform::P)
                        .apply(TonnetzTransform::R),
                    "S must equal R(P(L(x))) == L(P(R(x))) on {tri:?}"
                );
            }
        }
        // Verify all seven Ptolemy 5-limit diatonic ratios are exact.
        let expected_diatonic: [(u8, (u32, u32)); 7] = [
            (0, (1, 1)),
            (2, (9, 8)),
            (4, (5, 4)),
            (5, (4, 3)),
            (7, (3, 2)),
            (9, (5, 3)),
            (11, (15, 8)),
        ];
        for (pc, frac) in expected_diatonic {
            assert_eq!(CANONICAL_5LIMIT_RATIOS[pc as usize], frac);
            let r = canonical_five_limit_ratio(pc);
            assert!((r - f64::from(frac.0) / f64::from(frac.1)).abs() < 1.0e-15);
        }
    }

    #[test]
    fn thirty_minute_progression_has_zero_syntonic_comma_drift_while_unanchored_drifts_over_100c() {
        // The 10-step comma pump (N -> P)^4 -> L -> P returns to C Major on Z_12 while multiplying
        // an unanchored 5-limit root by (4/3)^4 * (5/4) = 320/81 -> octave-folded 160/81 vs 2/1,
        // drifting by exactly -1 syntonic comma (80/81 = -21.506290 cents) per cycle.
        let comma_cycle = [
            TonnetzTransform::N,
            TonnetzTransform::P,
            TonnetzTransform::N,
            TonnetzTransform::P,
            TonnetzTransform::N,
            TonnetzTransform::P,
            TonnetzTransform::N,
            TonnetzTransform::P,
            TonnetzTransform::L,
            TonnetzTransform::P,
        ];
        // Verify 1 cycle returns to exact C Major (0, Major) on Z_12 while drifting by -1 syntonic comma!
        let mut s = TriadState::tonic_major();
        for &t in &comma_cycle {
            s = s.apply(t);
        }
        assert_eq!(s, TriadState::tonic_major());
        let one_cycle_cents =
            unanchored_multiplicative_comma_drift_cents(TriadState::tonic_major(), &comma_cycle);
        assert!(
            (one_cycle_cents + 21.5062895967).abs() < 1.0e-5,
            "1 comma pump cycle must drift by -1 syntonic comma (-21.506 c), got {one_cycle_cents:.6}"
        );

        // 6 cycles = 60 transitions (> 40): unanchored multiplicative drifts by -129.04 cents (> 100 c)!
        let mut sixty_steps = Vec::with_capacity(60);
        for _ in 0..6 {
            sixty_steps.extend_from_slice(&comma_cycle);
        }
        let unanchored_60 =
            unanchored_multiplicative_comma_drift_cents(TriadState::tonic_major(), &sixty_steps);
        assert!(
            unanchored_60.abs() > 100.0,
            "unanchored 60-step comma pump must exceed 100 cents drift, got {unanchored_60:.3}"
        );

        // 2. Bounded tonic lattice engine across a full 30-minute progression (360 chords at 5 s/chord)
        //    PLUS 60 comma-pump transitions keeps tonic drift strictly within ±1 cent (exact 0.0 c)!
        let mut cfg = TonnetzConfig::default_for(48_000, 6.0, 2026);
        cfg.chord_duration_s = 5.0;
        let mut engine = TonnetzHarmonyEngine::new(cfg).expect("valid config");
        for &t in &sixty_steps {
            let snap = engine.apply_transform(t);
            assert!(
                snap.tonic_drift_cents.abs() < 1.0e-9,
                "bounded tonic lattice must maintain 0 cents drift, got {}",
                snap.tonic_drift_cents
            );
        }
        // Returning to C Major must restore exact 220.0 Hz fundamental (within octave placement).
        assert_eq!(engine.snapshot().triad, TriadState::tonic_major());
        let snap_after_pump = engine.snapshot();
        let nearest_tonic_err_cents = snap_after_pump
            .voice_freqs_hz
            .iter()
            .map(|&f| {
                let mut r = f / 220.0;
                while r >= 2.0 {
                    r *= 0.5;
                }
                while r < 1.0 {
                    r *= 2.0;
                }
                let c = 1200.0 * libm::log2(r);
                c.min(1200.0 - c)
            })
            .fold(f64::INFINITY, f64::min);
        assert!(
            nearest_tonic_err_cents < 1.0e-9,
            "tonic fundamental drifted by {nearest_tonic_err_cents} cents after 60 comma-pump steps!"
        );

        // Run 360 procedural transitions (30 minutes at 5 s/chord) and verify zero drift & bounded register.
        for _ in 0..360 {
            let snap = engine.step_procedural();
            assert!(snap.tonic_drift_cents.abs() < 1.0);
            for &f in &snap.voice_freqs_hz {
                assert!(
                    (110.0..=550.0).contains(&f),
                    "voice frequency {f} Hz escaped bounded register [110, 550] Hz"
                );
            }
        }
    }

    #[test]
    fn voice_leading_transitions_are_click_free_and_master_to_minus16_lufs_minus1_dbtp() {
        let mut cfg = TonnetzConfig::default_for(48_000, 6.0, 777);
        cfg.chord_duration_s = 1.0;
        cfg.transition_s = 0.25;
        let mut engine = TonnetzHarmonyEngine::new(cfg).expect("valid config");

        // Render 3.0 s spanning two full chord transitions (at t=1.0 s and t=2.0 s).
        let mastered = engine
            .render_mastered_stereo(48_000 * 3, None, None)
            .expect("mastered render");
        assert!(
            (mastered.output_lufs - (-16.0)).abs() <= 0.5,
            "expected -16 LUFS +- 0.5, got {:.3}",
            mastered.output_lufs
        );
        assert!(
            mastered.output_true_peak_dbtp <= -1.0 + 1.0e-3,
            "expected <= -1.0 dBTP, got {:.3}",
            mastered.output_true_peak_dbtp
        );

        // Verify zero-click sample continuity across all 144,000 stereo frames including transitions!
        let mut max_delta = 0.0_f32;
        for i in 1..mastered.left.len() {
            let dl = (mastered.left[i] - mastered.left[i - 1]).abs();
            let dr = (mastered.right[i] - mastered.right[i - 1]).abs();
            max_delta = max_delta.max(dl).max(dr);
        }
        // Derive the click bound analytically from peak mastered amplitude (<= 10^(-1/20) = 0.891)
        // times the maximum harmonic angular velocity (3rd partial at 2.5x anchor + beat/2).
        let max_partial_hz = 3.0 * 2.5 * cfg.resolved_anchor_hz() + 0.5 * cfg.beat_hz;
        let analytic_max_slope = (0.892 * TAU * max_partial_hz / f64::from(cfg.sample_rate)) as f32;
        assert!(
            max_delta < analytic_max_slope * 1.15,
            "detected discontinuity/click across Tonnetz transition: max |Δsample| = {max_delta:.4} >= bound {:.4}",
            analytic_max_slope * 1.15
        );
        assert!(engine.snapshot().transition_count >= 2);
    }

    #[test]
    fn configure_dynamics_snaps_before_first_frame_and_ramps_mid_stream() {
        let mut direct_cfg = TonnetzConfig::default_for(48_000, 6.0, 12345);
        direct_cfg.chord_duration_s = 0.5;
        direct_cfg.transition_s = 0.1;
        direct_cfg.harmonic_warmth = 0.5;
        direct_cfg.am_depth = 0.35;
        direct_cfg.gain = 0.25;
        let mut direct = TonnetzHarmonyEngine::new(direct_cfg).expect("direct config");
        direct.apply_transform(TonnetzTransform::L);

        let mut configured =
            TonnetzHarmonyEngine::new(TonnetzConfig::default_for(48_000, 6.0, 12345))
                .expect("default config");
        configured
            .configure_dynamics(0.5, 0.1, 0.5, 0.35, 0.25)
            .expect("pre-render configure_dynamics");
        configured.apply_transform(TonnetzTransform::L);

        let mut dl = vec![0.0_f32; 1024];
        let mut dr = vec![0.0_f32; 1024];
        let mut cl = vec![0.0_f32; 1024];
        let mut cr = vec![0.0_f32; 1024];
        direct
            .process_block(&mut dl, &mut dr)
            .expect("direct render");
        configured
            .process_block(&mut cl, &mut cr)
            .expect("configured render");
        assert_eq!(
            dl, cl,
            "pre-render configure_dynamics must match direct construction bit-for-bit"
        );
        assert_eq!(
            dr, cr,
            "pre-render configure_dynamics must match direct construction bit-for-bit"
        );

        // Mid-stream configure_dynamics must ramp linearly rather than snapping.
        configured
            .configure_dynamics(0.5, 0.1, 0.5, 0.35, 0.75)
            .expect("mid-stream configure_dynamics");
        let mut post_l = vec![0.0_f32; 64];
        let mut post_r = vec![0.0_f32; 64];
        configured
            .process_block(&mut post_l, &mut post_r)
            .expect("post render");
        assert!(
            (post_l[0] - cl[1023]).abs() < 0.05,
            "mid-stream gain update must glide without step click"
        );
    }

    #[test]
    fn binaural_dichotic_overtones_are_diotic_without_harmonic_beats_or_wrap_clicks() {
        let sr = 48_000_u32;
        let mut cfg = TonnetzConfig::default_for(sr, 4.0, 2026);
        cfg.anchor_hz = Some(220.0);
        cfg.entrainment_mode = TonnetzEntrainmentMode::BinauralDichotic;
        cfg.chord_duration_s = 10.0;
        cfg.harmonic_warmth = 1.0;
        cfg.gain = 0.5;
        let mut engine = TonnetzHarmonyEngine::new(cfg).expect("valid config");

        let n = 48_000;
        let mut left = vec![0.0_f32; n];
        let mut right = vec![0.0_f32; n];
        engine
            .process_block(&mut left, &mut right)
            .expect("render block");

        let dft_mag = |buf: &[f64], freq_hz: f64| -> f64 {
            let mut re = 0.0_f64;
            let mut im = 0.0_f64;
            let w = TAU * freq_hz / f64::from(sr);
            for (i, &s) in buf.iter().enumerate() {
                let angle = w * (i as f64);
                re += s * libm::cos(angle);
                im -= s * libm::sin(angle);
            }
            2.0 * libm::hypot(re, im) / (buf.len() as f64)
        };

        let diff: Vec<f64> = left
            .iter()
            .zip(right.iter())
            .map(|(&l, &r)| f64::from(l) - f64::from(r))
            .collect();
        let sum: Vec<f64> = left
            .iter()
            .zip(right.iter())
            .map(|(&l, &r)| f64::from(l) + f64::from(r))
            .collect();

        assert!(dft_mag(&diff, 218.0) > 0.05);
        assert!(dft_mag(&diff, 222.0) > 0.05);
        assert!(dft_mag(&sum, 440.0) > 0.02, "2nd harmonic missing from L+R");
        assert!(
            dft_mag(&sum, 660.0) > 0.008,
            "3rd harmonic missing from L+R"
        );
        for spurious_hz in [436.0, 440.0, 444.0, 654.0, 660.0, 666.0] {
            let mag = dft_mag(&diff, spurious_hz);
            assert!(
                mag < 1.0e-5,
                "spurious dichotic overtone energy {mag:.3e} detected in L-R at {spurious_hz} Hz"
            );
        }

        let mut max_delta = 0.0_f32;
        for i in 1..n {
            max_delta = max_delta
                .max((left[i] - left[i - 1]).abs())
                .max((right[i] - right[i - 1]).abs());
        }
        assert!(
            max_delta < 0.08,
            "detected phase-wrap discontinuity in Tonnetz overtones: max_delta={max_delta}"
        );
    }

    #[test]
    fn validate_refuses_dichotic_low_register_beat_collapse_and_allows_am() {
        let mut cfg = TonnetzConfig::default_for(48_000, 40.0, 1);
        cfg.anchor_hz = Some(65.0);
        cfg.entrainment_mode = TonnetzEntrainmentMode::BinauralDichotic;
        assert!(TonnetzHarmonyEngine::new(cfg).is_err());

        cfg.entrainment_mode = TonnetzEntrainmentMode::Hybrid;
        assert!(TonnetzHarmonyEngine::new(cfg).is_err());

        cfg.entrainment_mode = TonnetzEntrainmentMode::BinauralDichotic;
        cfg.beat_hz = 25.1;
        assert!(TonnetzHarmonyEngine::new(cfg).is_err());
        cfg.beat_hz = 25.0;
        assert!(TonnetzHarmonyEngine::new(cfg).is_ok());

        cfg.entrainment_mode = TonnetzEntrainmentMode::AmplitudeModulated;
        cfg.beat_hz = 40.0;
        assert!(TonnetzHarmonyEngine::new(cfg).is_ok());
    }

    #[test]
    fn seeded_engine_is_bit_exact_across_runs_and_chunk_sizes() {
        let cfg = TonnetzConfig::default_for(48_000, 8.0, 9999);
        let mut e1 = TonnetzHarmonyEngine::new(cfg).expect("e1");
        let mut e2 = TonnetzHarmonyEngine::new(cfg).expect("e2");

        let mut l1 = vec![0.0_f32; 4096];
        let mut r1 = vec![0.0_f32; 4096];
        e1.process_block(&mut l1, &mut r1).expect("block");

        let mut l2 = vec![0.0_f32; 4096];
        let mut r2 = vec![0.0_f32; 4096];
        for chunk in 0..32 {
            let s = chunk * 128;
            e2.process_block(&mut l2[s..s + 128], &mut r2[s..s + 128])
                .expect("chunk");
        }
        assert_eq!(l1, l2);
        assert_eq!(r1, r2);

        // Unequal L/R lengths must return Err rather than panicking on the audio thread.
        let mut short_r = vec![0.0_f32; 16];
        assert!(e1.process_block(&mut l1, &mut short_r).is_err());
    }

    fn interval_error_cents(a_hz: f64, b_hz: f64, target_ratio: f64) -> f64 {
        let mut r = (b_hz / a_hz) / target_ratio;
        while r >= core::f64::consts::SQRT_2 {
            r *= 0.5;
        }
        while r < 0.5 * core::f64::consts::SQRT_2 {
            r *= 2.0;
        }
        (1200.0 * libm::log2(r)).abs()
    }

    fn verify_triad_voices_pure_5limit(triad: TriadState, voices: [f64; 3], anchor_hz: f64) {
        let expected_root_ratio = canonical_five_limit_ratio(triad.root_pc);
        let expected_third = match triad.mode {
            TriadMode::Major => 5.0 / 4.0,
            TriadMode::Minor => 6.0 / 5.0,
        };
        let root_idx = (0..3)
            .min_by(|&i, &j| {
                let ei = interval_error_cents(anchor_hz, voices[i], expected_root_ratio);
                let ej = interval_error_cents(anchor_hz, voices[j], expected_root_ratio);
                ei.partial_cmp(&ej).unwrap_or(core::cmp::Ordering::Equal)
            })
            .expect("root voice");
        let root_hz = voices[root_idx];
        assert!(
            interval_error_cents(anchor_hz, root_hz, expected_root_ratio) < 0.01,
            "{triad:?}: root voice off canonical lattice"
        );
        let others: [f64; 2] = match root_idx {
            0 => [voices[1], voices[2]],
            1 => [voices[0], voices[2]],
            _ => [voices[0], voices[1]],
        };
        let err_a = interval_error_cents(root_hz, others[0], expected_third)
            .max(interval_error_cents(root_hz, others[1], 1.5));
        let err_b = interval_error_cents(root_hz, others[1], expected_third)
            .max(interval_error_cents(root_hz, others[0], 1.5));
        let worst = err_a.min(err_b);
        assert!(
            worst < 0.01,
            "{triad:?}: voiced triad impure by {worst:.4} cents (voices={voices:?})"
        );
    }

    #[test]
    fn all_24_voiced_triads_and_360_chord_walks_are_pure_5limit_within_0_01_cents() {
        let anchor_hz = 220.0;
        // 1. Check all 24 triads via shortest BFS Neo-Riemannian paths from C Major.
        for root in 0..12_u8 {
            for mode in [TriadMode::Major, TriadMode::Minor] {
                let target = TriadState::new(root, mode);
                let mut queue = std::collections::VecDeque::new();
                let mut visited = std::collections::HashSet::new();
                queue.push_back((TriadState::tonic_major(), Vec::<TonnetzTransform>::new()));
                visited.insert(TriadState::tonic_major());
                let path = loop {
                    let (cur, p) = queue.pop_front().expect("all 24 triads are connected");
                    if cur == target {
                        break p;
                    }
                    for t in TonnetzTransform::ALL {
                        let nxt = cur.apply(t);
                        if visited.insert(nxt) {
                            let mut np = p.clone();
                            np.push(t);
                            queue.push_back((nxt, np));
                        }
                    }
                };
                let cfg = TonnetzConfig::default_for(48_000, 6.0, 42);
                let mut eng = TonnetzHarmonyEngine::new(cfg).expect("eng");
                for t in path {
                    eng.apply_transform(t);
                }
                let snap = eng.snapshot();
                assert_eq!(snap.triad, target);
                verify_triad_voices_pure_5limit(target, snap.voice_freqs_hz, anchor_hz);
            }
        }

        // 2. 360-chord procedural walks across 5 seeds: 0/360 impure chords!
        for seed in [2026_u64, 1, 42, 777, 9999] {
            let cfg = TonnetzConfig::default_for(48_000, 6.0, seed);
            let mut eng = TonnetzHarmonyEngine::new(cfg).expect("eng");
            for _ in 0..360 {
                let snap = eng.step_procedural();
                verify_triad_voices_pure_5limit(snap.triad, snap.voice_freqs_hz, anchor_hz);
            }
        }
    }

    #[test]
    fn raised_cosine_glide_voice_leading_minimisation_and_register_bounds_verified() {
        // 1. Raised-cosine glide trajectory (kills NC-2 instant step).
        let mut cfg = TonnetzConfig::default_for(48_000, 0.0, 1);
        cfg.chord_duration_s = 2.0;
        cfg.transition_s = 0.20; // 9600 frames
        let mut eng = TonnetzHarmonyEngine::new(cfg).expect("eng");
        let start_e = eng.snapshot().voice_freqs_hz[1]; // E = 220 * 5/4 = 275 Hz
        let snap_cm = eng.apply_transform(TonnetzTransform::P);
        let end_eb = snap_cm.voice_freqs_hz[1]; // Eb = 220 * 6/5 = 264 Hz
        assert!((start_e - 275.0).abs() < 1e-6 && (end_eb - 264.0).abs() < 1e-6);

        let mut l = vec![0.0_f32; 2400];
        let mut r = vec![0.0_f32; 2400];
        // After 25% of transition (2400 frames): 0.5*(1 - cos(pi/4)) ~= 0.14645
        eng.process_block(&mut l, &mut r).expect("q1");
        let f_25 = eng.current_freqs_hz()[1];
        let expected_25 = start_e + 0.5 * (1.0 - libm::cos(PI * 0.25)) * (end_eb - start_e);
        assert!(
            (f_25 - expected_25).abs() < 0.15,
            "25% glide mismatch: got {f_25:.3} Hz, expected {expected_25:.3} Hz"
        );
        // After 50% of transition (4800 frames): midpoint 269.5 Hz
        eng.process_block(&mut l, &mut r).expect("q2");
        let f_50 = eng.current_freqs_hz()[1];
        assert!(
            (f_50 - 0.5 * (start_e + end_eb)).abs() < 0.15,
            "50% glide mismatch: got {f_50:.3} Hz"
        );

        // 2. Parsimonious voice leading minimises total cent motion (kills NC-4 un-permuted).
        let c_maj = [220.0, 275.0, 330.0];
        let a_min_freqs = parsimonious_voice_lead(
            c_maj,
            TriadState::tonic_major().apply(TonnetzTransform::R),
            220.0,
        );
        let total_cents: f64 = c_maj
            .iter()
            .zip(a_min_freqs.iter())
            .map(|(&a, &b)| (1200.0 * libm::log2(b / a)).abs())
            .sum();
        // C and E hold (0 c), G -> A moves ~182.4 c; un-permuted [A, C, E] exceeds 1,000 c!
        assert!(
            total_cents < 250.0,
            "C Maj -> A Min voice leading must move <= 250 c total, got {total_cents:.1} c"
        );

        // 3. Register upper bound 2.5x anchor_hz (kills NC-5 4x loosening).
        let anchor_hi = 440.0;
        let high_prev = [1050.0, 1080.0, 1090.0];
        let placed = parsimonious_voice_lead(
            high_prev,
            TriadState::new(11, TriadMode::Major), // B root = 15/8 * 440 = 825 Hz (2x = 1650 Hz > 2.5x!)
            anchor_hi,
        );
        for f in placed {
            assert!(
                (0.5 * anchor_hi..=2.5 * anchor_hi).contains(&f),
                "register bound [220, 1100] violated: got {f:.2} Hz"
            );
        }
    }

    #[test]
    fn entrainment_modes_produce_exact_binaural_split_and_am_depth() {
        let sr = 48_000_u32;
        let n = 48_000_usize; // 1.0 s

        // 1. BinauralDichotic: L and R carrier fundamentals differ by exact beat_hz = 6.0 Hz (kills NC-7).
        let mut cfg_bin = TonnetzConfig::default_for(sr, 6.0, 7);
        cfg_bin.anchor_hz = Some(220.0);
        cfg_bin.harmonic_warmth = 0.0;
        cfg_bin.chord_duration_s = 10.0;
        cfg_bin.entrainment_mode = TonnetzEntrainmentMode::BinauralDichotic;
        let mut eng_bin = TonnetzHarmonyEngine::new(cfg_bin).expect("bin");
        let mut l = vec![0.0_f32; n];
        let mut r = vec![0.0_f32; n];
        eng_bin.process_block(&mut l, &mut r).expect("bin render");
        let tone_mag = |buf: &[f32], hz: f64| -> f64 {
            let (mut re, mut im) = (0.0_f64, 0.0_f64);
            for (i, &x) in buf.iter().enumerate() {
                let (s, c) = libm::sincos(TAU * hz * (i as f64) / f64::from(sr));
                re += f64::from(x) * c;
                im -= f64::from(x) * s;
            }
            libm::hypot(re, im) / (buf.len() as f64)
        };
        assert!(
            tone_mag(&l, 217.0) > 10.0 * tone_mag(&l, 220.0),
            "left channel must concentrate at f - beat/2 (217 Hz)"
        );
        assert!(
            tone_mag(&r, 223.0) > 10.0 * tone_mag(&r, 220.0),
            "right channel must concentrate at f + beat/2 (223 Hz)"
        );

        // 2. AmplitudeModulated: L == R and 6 Hz envelope modulation matches am_depth = 0.60 (kills NC-6).
        let mut cfg_am = cfg_bin;
        cfg_am.entrainment_mode = TonnetzEntrainmentMode::AmplitudeModulated;
        cfg_am.am_depth = 0.60;
        let mut eng_am = TonnetzHarmonyEngine::new(cfg_am).expect("am");
        eng_am.process_block(&mut l, &mut r).expect("am render");
        assert_eq!(l, r, "AmplitudeModulated mode must produce identical L & R");
        // Measure short-window RMS at AM peak (cos(2*pi*6*t) = +1 -> env = 1.0) vs trough (-1 -> env = 0.40).
        let mut peak_sq = 0.0_f64;
        let mut peak_cnt = 0_usize;
        let mut trough_sq = 0.0_f64;
        let mut trough_cnt = 0_usize;
        for (i, &x) in l.iter().enumerate() {
            let phase = (6.0 * (i as f64) / f64::from(sr)) % 1.0;
            if phase < 0.05 || phase > 0.95 {
                peak_sq += f64::from(x) * f64::from(x);
                peak_cnt += 1;
            } else if (0.45..=0.55).contains(&phase) {
                trough_sq += f64::from(x) * f64::from(x);
                trough_cnt += 1;
            }
        }
        let rms_peak = libm::sqrt(peak_sq / (peak_cnt as f64));
        let rms_trough = libm::sqrt(trough_sq / (trough_cnt as f64));
        let ratio = rms_trough / rms_peak;
        assert!(
            (ratio - (1.0 - cfg_am.am_depth)).abs() < 0.04,
            "AM trough/peak ratio {ratio:.3} must match 1 - am_depth = {:.3}",
            1.0 - cfg_am.am_depth
        );

        // 3. Hybrid: root voice splits by 6 Hz binaurally while AM at 6 Hz (depth 0.60) places
        //    exact sidebands at f_L +- 6 Hz with carrier-to-sideband ratio (1 - d/2)/(d/4) = 14/3.
        let mut cfg_hyb = cfg_am;
        cfg_hyb.entrainment_mode = TonnetzEntrainmentMode::Hybrid;
        let mut eng_hyb = TonnetzHarmonyEngine::new(cfg_hyb).expect("hyb");
        eng_hyb.process_block(&mut l, &mut r).expect("hyb render");
        let expected_cs_ratio = (1.0 - 0.5 * cfg_hyb.am_depth) / (0.25 * cfg_hyb.am_depth);
        assert!(
            tone_mag(&l, 217.0) > 10.0 * tone_mag(&l, 220.0)
                && ((tone_mag(&l, 217.0) / tone_mag(&l, 223.0)) - expected_cs_ratio).abs() < 0.2,
            "Hybrid L must split root to 217 Hz with AM sideband ratio ~{expected_cs_ratio:.2}"
        );
        assert!(
            tone_mag(&r, 223.0) > 10.0 * tone_mag(&r, 220.0)
                && ((tone_mag(&r, 223.0) / tone_mag(&r, 217.0)) - expected_cs_ratio).abs() < 0.2,
            "Hybrid R must split root to 223 Hz with AM sideband ratio ~{expected_cs_ratio:.2}"
        );
    }

    #[test]
    fn configure_dynamics_ramps_smoothly_without_resetting_oscillator_phases() {
        let sr = 48_000_u32;
        let mut cfg = TonnetzConfig::default_for(sr, 6.0, 2026);
        cfg.entrainment_mode = TonnetzEntrainmentMode::Hybrid;
        cfg.gain = 0.6;
        cfg.harmonic_warmth = 0.8;
        cfg.am_depth = 0.5;
        let mut eng = TonnetzHarmonyEngine::new(cfg).expect("tonnetz");

        // Advance mid-cycle so oscillator phases and triad progression are non-zero.
        let _ = eng.apply_transform(TonnetzTransform::R);
        let mut pre_l = vec![0.0_f32; 2_400];
        let mut pre_r = vec![0.0_f32; 2_400];
        eng.process_block(&mut pre_l, &mut pre_r).unwrap();
        let last_pre_l = *pre_l.last().unwrap();
        let snap_before = eng.snapshot();
        let phase_before = eng.phase_l;

        // Invalid dynamics update must fail closed without mutating anything.
        assert!(eng.configure_dynamics(0.0, 0.5, 0.2, 0.1, 0.2).is_err());
        assert_eq!(eng.phase_l, phase_before);

        // Live dynamics change must keep phases continuous (no reset to 0) and avoid boundary click.
        eng.configure_dynamics(6.0, 0.4, 0.1, 0.1, 0.15)
            .expect("valid dynamics update");
        assert_eq!(eng.phase_l, phase_before);
        assert_eq!(eng.snapshot().triad, snap_before.triad);
        assert_eq!(
            eng.snapshot().transition_count,
            snap_before.transition_count
        );

        let mut post_l = vec![0.0_f32; 1_024];
        let mut post_r = vec![0.0_f32; 1_024];
        eng.process_block(&mut post_l, &mut post_r).unwrap();

        let boundary_jump = (post_l[0] - last_pre_l).abs();
        let max_natural_step = pre_l
            .windows(2)
            .map(|w| (w[1] - w[0]).abs())
            .fold(0.0_f32, f32::max);
        assert!(
            boundary_jump <= max_natural_step * 1.5 + 1e-4,
            "configure_dynamics caused phase reset / click: boundary_jump={boundary_jump} vs natural={max_natural_step}"
        );
    }
}
