// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Real-Time Stereo Block Processor Trait

//! Allocation-free stereo block processing interface for real-time audio callbacks.

/// Zero-allocation stereo block DSP processor.
///
/// Implementations process caller-owned planar `left` and `right` `f32` slices in place
/// without performing any heap allocation, blocking synchronisation, or system calls.
/// When `left.len() != right.len()`, implementations visit `left.len().min(right.len())`
/// frames cleanly without panicking.
pub trait StereoBlockProcessor {
    /// Process or render one stereo audio block in place (`[-1.0, 1.0]` nominal full scale).
    fn process_block(&mut self, left: &mut [f32], right: &mut [f32]);

    /// Reset internal filter, oscillator, or PRNG state to deterministic initial conditions.
    fn reset(&mut self);
}
