// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Global-Allocator Zero-Allocation Audio-Thread Proof

//! Integration test proving zero heap allocations inside every `fluctara-dsp-core`
//! `process_block` kernel during steady-state real-time audio rendering.

#![allow(
    unsafe_code,
    reason = "test-only instrumentation of the system allocator"
)]

use std::alloc::{GlobalAlloc, Layout, System};
use std::cell::Cell;

use fluctara_dsp_core::{
    BinauralCore, DeclickSlew, IsochronicCore, KWeightingStereo, NoiseColor, NoiseCore,
    StereoBiquad, StereoBlockProcessor, StudioNoiseCore, StudioTonalConfig, StudioTonalCore,
    VelvetPinkCore, VelvetPinkCoreConfig, bandpass_biquad,
};

struct CountingAllocator;

thread_local! {
    static COUNTING_ACTIVE: Cell<bool> = const { Cell::new(false) };
    static ALLOC_COUNT: Cell<usize> = const { Cell::new(0) };
}

// SAFETY: every method forwards the caller's pointer and layout to `System` unchanged and only
// counts calls, so `System` upholds the `GlobalAlloc` contract.
unsafe impl GlobalAlloc for CountingAllocator {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        let _ = COUNTING_ACTIVE.try_with(|active| {
            if active.get() {
                let _ = ALLOC_COUNT.try_with(|count| count.set(count.get().saturating_add(1)));
            }
        });
        // SAFETY: `layout` comes unchanged from the caller, who upholds `GlobalAlloc::alloc`'s
        // contract.
        unsafe { System.alloc(layout) }
    }

    unsafe fn alloc_zeroed(&self, layout: Layout) -> *mut u8 {
        let _ = COUNTING_ACTIVE.try_with(|active| {
            if active.get() {
                let _ = ALLOC_COUNT.try_with(|count| count.set(count.get().saturating_add(1)));
            }
        });
        // SAFETY: `layout` comes unchanged from the caller, who upholds
        // `GlobalAlloc::alloc_zeroed`'s contract.
        unsafe { System.alloc_zeroed(layout) }
    }

    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        let _ = COUNTING_ACTIVE.try_with(|active| {
            if active.get() {
                let _ = ALLOC_COUNT.try_with(|count| count.set(count.get().saturating_add(1)));
            }
        });
        // SAFETY: `ptr` was allocated by this allocator, that is by `System`, with `layout`, as the
        // caller guarantees.
        unsafe { System.realloc(ptr, layout, new_size) }
    }

    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        // SAFETY: `ptr` was allocated by this allocator, that is by `System`, with `layout`, as the
        // caller guarantees.
        unsafe { System.dealloc(ptr, layout) }
    }
}

#[global_allocator]
static GLOBAL_ALLOC: CountingAllocator = CountingAllocator;

fn assert_zero_alloc_processor<P: StereoBlockProcessor>(label: &str, proc: &mut P) {
    let mut left = [0.0_f32; 256];
    let mut right = [0.0_f32; 256];
    for (i, (l, r)) in left.iter_mut().zip(right.iter_mut()).enumerate() {
        *l = ((i as f32) * 0.01).sin() * 0.25;
        *r = ((i as f32) * 0.013).cos() * 0.25;
    }

    ALLOC_COUNT.with(|count| count.set(0));
    COUNTING_ACTIVE.with(|active| active.set(true));
    for _ in 0..32 {
        proc.process_block(&mut left, &mut right);
    }
    COUNTING_ACTIVE.with(|active| active.set(false));
    let allocs = ALLOC_COUNT.with(Cell::get);

    assert_eq!(
        allocs, 0,
        "{label}: expected 0 heap allocations in steady-state process_block, observed {allocs}"
    );
    assert!(
        left.iter().all(|s| s.is_finite()) && right.iter().all(|s| s.is_finite()),
        "{label}: emitted non-finite samples"
    );
}

#[test]
fn all_dsp_core_processors_perform_zero_heap_allocations_in_process_block() {
    let mut tonal = StudioTonalCore::new(StudioTonalConfig {
        sample_rate: 48_000,
        left_hz: 220.0,
        right_hz: 226.0,
        pulse_hz: 6.0,
        amplitude: 0.25,
        isochronic: true,
        duty_cycle: 0.5,
        edge_samples: 240,
        initial_phase: [0.1, 0.2, 0.3],
    })
    .expect("valid tonal config");
    tonal
        .set_frequencies_and_amplitude(224.0, 232.0, 8.0, 0.3)
        .expect("retune");
    assert_zero_alloc_processor("StudioTonalCore", &mut tonal);

    let mut studio_noise = StudioNoiseCore::new(42, NoiseColor::Pink, 0.2).expect("noise");
    studio_noise.set_amplitude(0.35).expect("ramp");
    assert_zero_alloc_processor("StudioNoiseCore", &mut studio_noise);

    let mut noise = NoiseCore::with_sample_rate(12345, 48_000);
    for color in [
        NoiseColor::White,
        NoiseColor::Pink,
        NoiseColor::Brown,
        NoiseColor::Blue,
        NoiseColor::Violet,
    ] {
        noise.set_params(color, 0.2);
        assert_zero_alloc_processor("NoiseCore", &mut noise);
    }

    let mut binaural = BinauralCore::new(48_000, 220.0, 6.0, 0.25).expect("binaural");
    assert!(binaural.set_targets(225.0, 7.5, 0.3));
    assert_zero_alloc_processor("BinauralCore", &mut binaural);

    let mut iso = IsochronicCore::new(48_000, 220.0, 10.0, 0.25, 0.5, 240).expect("iso");
    assert!(iso.set_targets(240.0, 12.0, 0.3));
    assert_zero_alloc_processor("IsochronicCore", &mut iso);

    let mut k_weight = KWeightingStereo::new(48_000).expect("k-weighting");
    assert_zero_alloc_processor("KWeightingStereo", &mut k_weight);

    let mut biquad = StereoBiquad::new(bandpass_biquad(48_000, 440.0, 4.0));
    assert_zero_alloc_processor("StereoBiquad", &mut biquad);

    let mut velvet = VelvetPinkCore::new(VelvetPinkCoreConfig {
        sample_rate_hz: 48_000,
        alpha: 1.0,
        center_hz: 400.0,
        q_factor: 2.0,
        velvet_density_hz: 2_000.0,
        velvet_mix: 0.65,
        gain: 0.25,
        seed: 77,
    })
    .expect("velvet");
    assert_zero_alloc_processor("VelvetPinkCore", &mut velvet);

    let mut declick = DeclickSlew::for_sample_rate(0.0, 48_000);
    declick.set_target_gain(0.8);
    assert_zero_alloc_processor("DeclickSlew", &mut declick);
}

#[test]
fn counting_allocator_witness_detects_real_heap_allocation() {
    ALLOC_COUNT.with(|count| count.set(0));
    COUNTING_ACTIVE.with(|active| active.set(true));
    let mut v = Vec::<f32>::with_capacity(4);
    v.push(1.0);
    std::hint::black_box(&v);
    COUNTING_ACTIVE.with(|active| active.set(false));
    let allocs = ALLOC_COUNT.with(Cell::get);
    assert!(
        allocs >= 1,
        "counting allocator must observe real heap allocations, got {allocs}"
    );
}
