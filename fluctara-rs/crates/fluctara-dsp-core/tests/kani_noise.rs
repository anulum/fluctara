// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Symbolic proof for the native DSP pseudorandom generator

//! Prove the first two xorshift transitions preserve a usable state.

#![cfg(kani)]

use fluctara_dsp_core::Xorshift64;

/// Every seed, including the zero fallback, yields two non-zero words.
#[kani::proof]
fn xorshift_outputs_remain_nonzero() {
    let mut generator = Xorshift64::new(kani::any::<u64>());
    assert_ne!(generator.next_u64(), 0);
    assert_ne!(generator.next_u64(), 0);
}
