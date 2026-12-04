// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Stateless granular render of recorded ambient material

//! Stateless ambience drawn from recorded material on an absolute grain lattice.
//!
//! Grains are laid on a fixed lattice: grain `k` begins at `k · hop`, every grain
//! is `grain_frames` long, and `hop = grain_frames / overlap`. The grains
//! covering an output frame are therefore an arithmetic range computed from that
//! frame alone — no scan from the start of a session, no accumulator, and frame
//! two billion costs what frame zero costs. A span renders identically whether
//! requested whole or in pieces, which is what lets the transport keep
//! `pcm_sha256` a function of the request.
//!
//! Grains cut from unrelated places are mutually incoherent, so their *powers*
//! add rather than their amplitudes. The condition that must hold is therefore on
//! the squared window, and for `sin(πx)` it holds exactly: the sum over an
//! overlap of `D ≥ 2` is `D/2` for every position, because the cosine terms of the
//! double-angle expansion sum to zero over a full cycle. Scaling by `√(2/D)`
//! gives constant expected power for incoherent material after startup. Correlated
//! grains can still change level; this is not an output peak cap or a guarantee
//! against audible repetition, and deterministic draws can choose a place again.
//!
//! # Parity
//!
//! This is the compiled counterpart of `fluctara.audio.ambient_granular`, and the
//! two must agree bit for bit or a Python-side render and a native render of the
//! same source stop being the same audio. Every operation is ordered to make that
//! achievable rather than approximate: the draw is `crate::soundscape::hash_unit`
//! itself rather than a reimplementation, accumulation is `f64` and narrows to
//! `f32` once at the end, and grains are summed in ascending order so each output
//! sample sees the same addition sequence on both sides. The fixture
//! `tests/fixtures/ambient_granular_parity_v1.json` pins the agreement and is
//! checked by both implementations.
//!
//! # Boundaries
//!
//! This module reads material and returns samples. It does not load a grain
//! library from disk, decide which library a source uses, enforce a use window,
//! or judge whether the result resembles the environment it is named after — the
//! last of which is a listening judgement no measurement here substitutes for.

// Keep the module's documentation guard as well as the whole-crate guard.
#![deny(missing_docs)]

use std::ops::Range;

use crate::soundscape::hash_unit;

/// Lane on which a grain's clip is drawn.
pub const CLIP_LANE: u64 = 0;
/// Lane on which a grain's read offset within that clip is drawn.
pub const OFFSET_LANE: u64 = 1;
/// Fewest simultaneous grains; below two the squared-window identity does not hold.
pub const MIN_OVERLAP: usize = 2;
/// Most simultaneous grains, bounding the work one output frame can cost.
pub const MAX_OVERLAP: usize = 16;

/// Modulation rates heard as roughness rather than as movement, in hertz.
///
/// Standard psychoacoustics rather than a measurement made here. The grain rate
/// is where any residual coherence between overlapping grains would appear;
/// perfectly incoherent material carries none, and real recordings are only
/// approximately incoherent at short lags. Nothing enforces this — see
/// [`GrainSchedule::grain_rate_hz`], which exists so a schedule can be placed
/// against the band knowingly.
pub const ROUGHNESS_BAND_HZ: (f64, f64) = (15.0, 70.0);

/// One clip's extent within the material, in frames.
///
/// The render needs only where each recording begins and how long it is; the
/// manifest that carries provenance and digests belongs to the library format.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct GrainClipExtent {
    /// First frame of this clip within the material.
    pub start_frame: usize,
    /// Number of frames belonging to this clip.
    pub frame_count: usize,
}

/// How long grains are and how many sound at once.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct GrainSchedule {
    grain_frames: usize,
    overlap: usize,
}

impl GrainSchedule {
    /// Build a schedule, rejecting one that cannot tile.
    ///
    /// # Errors
    ///
    /// Returns `Err` when the overlap is outside `MIN_OVERLAP..=MAX_OVERLAP`, the
    /// grain is not at least one frame, or the grain length is not a whole number
    /// of hops — the last of which would leave the squared window with a
    /// remainder and put a ripple at the grain rate.
    pub fn new(grain_frames: usize, overlap: usize) -> Result<Self, String> {
        if !(MIN_OVERLAP..=MAX_OVERLAP).contains(&overlap) {
            return Err("overlap is outside the permitted range".to_string());
        }
        if grain_frames < 1 {
            return Err("grain length must be at least one frame".to_string());
        }
        if !grain_frames.is_multiple_of(overlap) {
            return Err("grain length is not a whole number of hops".to_string());
        }
        Ok(Self {
            grain_frames,
            overlap,
        })
    }

    /// Return the grain length in frames.
    pub fn grain_frames(&self) -> usize {
        self.grain_frames
    }

    /// Return how many grains sound simultaneously.
    pub fn overlap(&self) -> usize {
        self.overlap
    }

    /// Return the distance between consecutive grain onsets, exactly.
    pub fn hop_frames(&self) -> usize {
        self.grain_frames / self.overlap
    }

    /// Return how often a grain starts, in hertz.
    ///
    /// Compare against [`ROUGHNESS_BAND_HZ`] before choosing a schedule: a rate
    /// inside that band turns any residual coherence between overlapping grains
    /// into audible buzz, and the material decides how much residue there is.
    ///
    /// # Errors
    ///
    /// Returns `Err` when the sample rate is zero.
    pub fn grain_rate_hz(&self, sample_rate_hz: u32) -> Result<f64, String> {
        if sample_rate_hz == 0 {
            return Err("sample rate must be positive".to_string());
        }
        Ok(f64::from(sample_rate_hz) / self.hop_frames() as f64)
    }
}

/// Return the amplitude envelope applied to every grain.
///
/// `sin(π (p + ½) / L)` for `p` in `[0, L)`. The half-frame offset keeps the
/// envelope symmetric, wastes no sample at either end, and is what makes the
/// squared-window sum exact at every output frame rather than only away from the
/// boundaries.
pub fn grain_window(grain_frames: usize) -> Vec<f64> {
    (0..grain_frames)
        .map(|position| {
            (std::f64::consts::PI * (position as f64 + 0.5) / grain_frames as f64).sin()
        })
        .collect()
}

/// Return the grain numbers whose extent intersects a span.
///
/// Computed from the span alone. Grain numbers start at zero, so a span at the
/// very beginning of a session simply has fewer grains covering it.
///
/// # Errors
///
/// Returns `Err` when the span covers no frames or its extent overflows.
pub fn active_grains(
    schedule: &GrainSchedule,
    start_frame: u64,
    frame_count: usize,
) -> Result<Range<u64>, String> {
    if frame_count < 1 {
        return Err("frame_count must be at least one frame".to_string());
    }
    let hop = schedule.hop_frames() as u64;
    let grain = schedule.grain_frames as u64;
    let first = start_frame.saturating_sub(grain) / hop + u64::from(start_frame >= grain);
    let last = start_frame
        .checked_add(frame_count as u64 - 1)
        .ok_or_else(|| "span extends beyond the frame index".to_string())?
        / hop;
    Ok(first..last + 1)
}

/// Return how many distinct grains each clip can supply.
///
/// A clip shorter than a grain contributes nothing rather than being read across
/// its boundary into the next clip's recording, which would splice two unrelated
/// places together at full level.
///
/// # Errors
///
/// Returns `Err` when no clip is long enough to supply a grain.
pub fn admissible_offsets(
    clips: &[GrainClipExtent],
    grain_frames: usize,
) -> Result<Vec<i64>, String> {
    let counts: Vec<i64> = clips
        .iter()
        .map(|clip| (clip.frame_count + 1).saturating_sub(grain_frames) as i64)
        .collect();
    if counts.iter().sum::<i64>() < 1 {
        return Err("no clip is long enough for a grain of this length".to_string());
    }
    Ok(counts)
}

/// Return the frame each grain starts reading the material at.
///
/// Two draws per grain on separate lanes, so which clip and where within it are
/// uncorrelated. Clips are weighted by how many distinct grains each can supply,
/// so the material is sampled evenly across its length rather than evenly across
/// recordings.
///
/// # Errors
///
/// Returns `Err` when the material cannot supply grains of this length.
pub fn grain_reads(
    clips: &[GrainClipExtent],
    schedule: &GrainSchedule,
    seed: u64,
    grains: Range<u64>,
) -> Result<Vec<usize>, String> {
    let counts = admissible_offsets(clips, schedule.grain_frames)?;
    let mut cumulative = Vec::with_capacity(counts.len());
    let mut running = 0_i64;
    for count in &counts {
        running += count;
        cumulative.push(running);
    }
    let total = running as f64;
    Ok(grains
        .map(|number| {
            let target = hash_unit(seed, number, CLIP_LANE) * total;
            let chosen = cumulative.partition_point(|&edge| (edge as f64) <= target);
            let within =
                (hash_unit(seed, number, OFFSET_LANE) * counts[chosen] as f64).floor() as usize;
            clips[chosen].start_frame + within
        })
        .collect())
}

/// Render a span of ambience from recorded material, as a function of seed and frame.
///
/// Rendering a span whole and rendering it in pieces give identical samples,
/// because every grain's identity and position come from its own number and
/// nothing else.
/// Samples are raw finite mono f32 material; the kernel checks clip extents and
/// checked frame-index arithmetic, and does not validate sample finiteness,
/// impose a frame-allocation cap or limit output peaks. Use a checked library
/// and bounded output span.
///
/// # Errors
///
/// Returns `Err` when the span is not renderable, grain-onset or grain-end
/// arithmetic overflows `u64`, the material cannot supply grains of this
/// length, or a clip extent falls outside the material.
pub fn render_grains(
    samples: &[f32],
    clips: &[GrainClipExtent],
    schedule: &GrainSchedule,
    seed: u64,
    start_frame: u64,
    frame_count: usize,
) -> Result<Vec<f32>, String> {
    for clip in clips {
        if clip
            .start_frame
            .checked_add(clip.frame_count)
            .is_none_or(|end| end > samples.len())
        {
            return Err("clip extent falls outside the material".to_string());
        }
    }
    let span_end = start_frame
        .checked_add(frame_count as u64)
        .ok_or_else(|| "span extends beyond the frame index".to_string())?;
    let grains = active_grains(schedule, start_frame, frame_count)?;
    let reads = grain_reads(clips, schedule, seed, grains.clone())?;
    let window = grain_window(schedule.grain_frames);
    let grain = schedule.grain_frames as u64;
    let hop = schedule.hop_frames() as u64;

    let mut rendered = vec![0.0_f64; frame_count];
    for (index, number) in grains.enumerate() {
        let onset = number
            .checked_mul(hop)
            .ok_or_else(|| "grain onset extends beyond the frame index".to_string())?;
        let grain_end = onset
            .checked_add(grain)
            .ok_or_else(|| "grain extent extends beyond the frame index".to_string())?;
        let low = onset.max(start_frame);
        let high = grain_end.min(span_end);
        let first = (low - onset) as usize;
        let last = (high - onset) as usize;
        let read = reads[index];
        let offset = (low - start_frame) as usize;
        for position in first..last {
            rendered[offset + position - first] +=
                window[position] * f64::from(samples[read + position]);
        }
    }
    let scale = (2.0 / schedule.overlap as f64).sqrt();
    Ok(rendered
        .into_iter()
        .map(|sample| (sample * scale) as f32)
        .collect())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::Value;

    const PARITY: &str = include_str!("../../../../tests/fixtures/ambient_granular_parity_v1.json");

    /// Decode the fixture's raw bit patterns into samples.
    fn from_bits(values: &[Value]) -> Vec<f32> {
        values
            .iter()
            .map(|value| f32::from_bits(value.as_u64().expect("bit pattern") as u32))
            .collect()
    }

    /// Overlapping grains carry constant power, so the bed cannot breathe.
    #[test]
    fn squared_window_tiles_exactly() {
        for overlap in [2usize, 3, 4, 8, 16] {
            let schedule = GrainSchedule::new(240 * overlap, overlap).expect("schedule");
            let window = grain_window(schedule.grain_frames());
            let hop = schedule.hop_frames();
            for position in 0..schedule.grain_frames() {
                let tiled: f64 = (0..overlap)
                    .map(|step| {
                        let index = (position + step * hop) % schedule.grain_frames();
                        window[index] * window[index]
                    })
                    .sum();
                assert!((tiled - overlap as f64 / 2.0).abs() < 1e-12);
            }
        }
    }

    /// The fixture both implementations read pins them to the same samples.
    ///
    /// Bit patterns rather than decimal text: a differing accumulation order shows
    /// up in the last bits, which a decimal round trip would hide.
    #[test]
    fn matches_the_python_implementation_bit_for_bit() {
        let document: Value = serde_json::from_str(PARITY).expect("fixture");
        let samples = from_bits(document["samples_f32_bits"].as_array().expect("material"));
        let clips: Vec<GrainClipExtent> = document["clips"]
            .as_array()
            .expect("clips")
            .iter()
            .map(|clip| GrainClipExtent {
                start_frame: clip["start_frame"].as_u64().expect("start") as usize,
                frame_count: clip["frame_count"].as_u64().expect("count") as usize,
            })
            .collect();

        for case in document["cases"].as_array().expect("cases") {
            let schedule = GrainSchedule::new(
                case["grain_frames"].as_u64().expect("grain") as usize,
                case["overlap"].as_u64().expect("overlap") as usize,
            )
            .expect("schedule");
            let rendered = render_grains(
                &samples,
                &clips,
                &schedule,
                case["seed"].as_u64().expect("seed"),
                case["start_frame"].as_u64().expect("start"),
                case["frame_count"].as_u64().expect("count") as usize,
            )
            .expect("render");
            let expected = from_bits(case["expected_f32_bits"].as_array().expect("expected"));
            assert_eq!(rendered.len(), expected.len());
            for (index, (left, right)) in rendered.iter().zip(&expected).enumerate() {
                assert_eq!(
                    left.to_bits(),
                    right.to_bits(),
                    "sample {index} of case seed {}",
                    case["seed"]
                );
            }
        }
    }

    /// Bounded streaming and bit-exact seek both rest on this equality.
    #[test]
    fn a_span_renders_the_same_whole_or_in_ragged_pieces() {
        let samples: Vec<f32> = (0..40_000)
            .map(|index| ((index as f64 * 0.37).sin() * 0.2) as f32)
            .collect();
        let clips = [
            GrainClipExtent {
                start_frame: 0,
                frame_count: 25_000,
            },
            GrainClipExtent {
                start_frame: 25_000,
                frame_count: 15_000,
            },
        ];
        let schedule = GrainSchedule::new(1_200, 4).expect("schedule");
        let start = 1_000_000_007_u64;

        let whole = render_grains(&samples, &clips, &schedule, 99, start, 6_000).expect("whole");
        let mut pieces = Vec::new();
        for (offset, count) in [(0_u64, 733_usize), (733, 1), (734, 4_000), (4_734, 1_266)] {
            pieces.extend(
                render_grains(&samples, &clips, &schedule, 99, start + offset, count)
                    .expect("piece"),
            );
        }

        assert_eq!(whole, pieces);
    }

    /// Short material is skipped rather than read across its own end into the next recording.
    #[test]
    fn a_clip_shorter_than_a_grain_is_never_read() {
        let clips = [
            GrainClipExtent {
                start_frame: 0,
                frame_count: 5_000,
            },
            GrainClipExtent {
                start_frame: 5_000,
                frame_count: 100,
            },
        ];
        let schedule = GrainSchedule::new(1_200, 4).expect("schedule");

        let counts = admissible_offsets(&clips, schedule.grain_frames()).expect("counts");
        let reads = grain_reads(&clips, &schedule, 8, 0..500).expect("reads");

        assert_eq!(counts, vec![3_801, 0]);
        assert!(reads.iter().all(|&read| read < 5_000));
    }

    /// A schedule is rejected where it is built, not where it renders wrongly.
    #[test]
    fn a_schedule_that_cannot_tile_is_refused() {
        assert!(GrainSchedule::new(1_000, 1).is_err());
        assert!(GrainSchedule::new(1_000, 17).is_err());
        assert!(GrainSchedule::new(0, 4).is_err());
        assert!(GrainSchedule::new(999, 4).is_err());
    }

    /// A schedule's grain rate is a number to place against the roughness band, not a thing to infer.
    #[test]
    fn the_grain_rate_is_reported_and_needs_a_sample_rate() {
        let schedule = GrainSchedule::new(38_400, 8).expect("schedule");
        assert!((schedule.grain_rate_hz(48_000).expect("rate") - 10.0).abs() < 1e-12);
        assert!(schedule.grain_rate_hz(48_000).expect("rate") < ROUGHNESS_BAND_HZ.0);
        assert!(schedule.grain_rate_hz(0).is_err());
    }

    /// A grain longer than every recording cannot be cut from any of them.
    #[test]
    fn material_that_cannot_supply_a_grain_is_refused() {
        let clips = [GrainClipExtent {
            start_frame: 0,
            frame_count: 100,
        }];
        let schedule = GrainSchedule::new(1_200, 4).expect("schedule");
        assert!(render_grains(&[0.0; 100], &clips, &schedule, 1, 0, 400).is_err());
    }

    /// A clip table describing frames the material does not have is refused before any read.
    #[test]
    fn a_clip_extent_outside_the_material_is_refused() {
        let clips = [GrainClipExtent {
            start_frame: 0,
            frame_count: 5_000,
        }];
        let schedule = GrainSchedule::new(1_200, 4).expect("schedule");
        assert!(render_grains(&[0.0; 100], &clips, &schedule, 1, 0, 400).is_err());
    }

    /// The span is checked before any grain is placed or any material read.
    #[test]
    fn an_empty_span_is_refused() {
        let schedule = GrainSchedule::new(1_200, 4).expect("schedule");
        assert!(active_grains(&schedule, 0, 0).is_err());
    }

    /// Grain numbers start at zero, so the opening of a session is not padded.
    #[test]
    fn the_first_span_of_a_session_has_fewer_grains_covering_it() {
        let schedule = GrainSchedule::new(400, 4).expect("schedule");
        assert_eq!(active_grains(&schedule, 0, 1).expect("grains"), 0..1);
        assert_eq!(active_grains(&schedule, 400, 1).expect("grains"), 1..5);
    }

    /// Frame indices near u64::MAX return an error cleanly instead of overflowing.
    #[test]
    fn extreme_frame_indices_return_overflow_error_instead_of_panicking() {
        let schedule = GrainSchedule::new(400, 4).expect("schedule");
        let clips = [GrainClipExtent {
            start_frame: 0,
            frame_count: 800,
        }];
        let samples = vec![0.01_f32; 800];
        assert!(render_grains(&samples, &clips, &schedule, 1, u64::MAX - 50, 10).is_err());
        assert!(render_grains(&samples, &clips, &schedule, 1, u64::MAX, 1).is_err());
    }
}
