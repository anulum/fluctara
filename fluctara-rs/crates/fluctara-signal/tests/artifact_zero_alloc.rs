// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Online ASR & IMU-RLS Zero-Allocation Steady-State Verification

//! Integration test proving strictly zero heap allocations in steady-state calls to
//! [`ArtifactPipeline::process_block_into`] across 8-channel Online ASR (including
//! active blink subspace reconstruction, auto 60 Hz mains lock, IMU-RLS, and micro-veto)
//! and 4-channel micro-veto fallback.

#![allow(
    unsafe_code,
    reason = "test-only instrumentation of the system allocator"
)]

use core::alloc::{GlobalAlloc, Layout};
use core::cell::Cell;
use core::f64::consts::{PI, TAU};
use std::alloc::System;

use fluctara_signal::artifact::{
    ArtifactBlockScratch, ArtifactCleaningMode, ArtifactPipeline, ArtifactPipelineConfig,
};

struct CountingAllocator;

thread_local! {
    static COUNTING: Cell<bool> = const { Cell::new(false) };
    static ALLOC_COUNT: Cell<usize> = const { Cell::new(0) };
    static DEALLOC_COUNT: Cell<usize> = const { Cell::new(0) };
    static REALLOC_COUNT: Cell<usize> = const { Cell::new(0) };
}

#[global_allocator]
static GLOBAL: CountingAllocator = CountingAllocator;

// SAFETY: every method forwards the caller's pointer and layout to `System` unchanged and only
// counts calls, so `System` upholds the `GlobalAlloc` contract.
unsafe impl GlobalAlloc for CountingAllocator {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        let _ = COUNTING.try_with(|flag| {
            if flag.get() {
                let _ = ALLOC_COUNT.try_with(|c| c.set(c.get().saturating_add(1)));
            }
        });
        // SAFETY: `layout` comes unchanged from the caller, who upholds `GlobalAlloc::alloc`'s
        // contract.
        unsafe { System.alloc(layout) }
    }

    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        let _ = COUNTING.try_with(|flag| {
            if flag.get() {
                let _ = DEALLOC_COUNT.try_with(|c| c.set(c.get().saturating_add(1)));
            }
        });
        // SAFETY: `ptr` was allocated by this allocator, that is by `System`, with `layout`, as the
        // caller guarantees.
        unsafe { System.dealloc(ptr, layout) }
    }

    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        let _ = COUNTING.try_with(|flag| {
            if flag.get() {
                let _ = REALLOC_COUNT.try_with(|c| c.set(c.get().saturating_add(1)));
            }
        });
        // SAFETY: `ptr` was allocated by this allocator, that is by `System`, with `layout`, as the
        // caller guarantees.
        unsafe { System.realloc(ptr, layout, new_size) }
    }
}

fn measure_allocs<F: FnOnce()>(f: F) -> (usize, usize, usize) {
    ALLOC_COUNT.with(|c| c.set(0));
    DEALLOC_COUNT.with(|c| c.set(0));
    REALLOC_COUNT.with(|c| c.set(0));
    COUNTING.with(|flag| flag.set(true));
    f();
    COUNTING.with(|flag| flag.set(false));
    (
        ALLOC_COUNT.with(Cell::get),
        DEALLOC_COUNT.with(Cell::get),
        REALLOC_COUNT.with(Cell::get),
    )
}

#[test]
fn counting_allocator_witness_observes_heap_allocation_on_same_thread() {
    let (a, d, _r) = measure_allocs(|| {
        let mut v = Vec::<f64>::with_capacity(8);
        v.push(1.0);
        std::hint::black_box(&v);
    });
    assert!(
        a >= 1 && d >= 1,
        "thread-local counting allocator must observe real heap alloc/dealloc, got ({a}, {d})"
    );
}

#[test]
fn steady_state_8ch_asr_and_4ch_fallback_perform_zero_heap_allocations() {
    let fs = 256.0;
    let n_ch = 8_usize;
    let cal: Vec<Vec<f64>> = (0..n_ch)
        .map(|ch| {
            (0..1024)
                .map(|t| {
                    let s = (t as f64) / fs;
                    10.0 * libm::sin(TAU * 10.0 * s + 0.15 * (ch as f64))
                        + 2.0 * libm::cos(TAU * (3.0 + ch as f64) * s)
                })
                .collect()
        })
        .collect();
    let cal_refs: Vec<&[f64]> = cal.iter().map(Vec::as_slice).collect();

    let cfg8 = ArtifactPipelineConfig::default_for(fs, n_ch, 3).expect("valid 8-ch config");
    let mut pipe8 = ArtifactPipeline::new(cfg8).expect("8-ch pipeline");
    pipe8.calibrate_asr(&cal_refs).expect("calibrate 8-ch ASR");
    assert_eq!(pipe8.active_mode(), ArtifactCleaningMode::OnlineAsr);

    let mut scratch8 = ArtifactBlockScratch::new(n_ch);
    let mut eeg8: Vec<Vec<f64>> = (0..n_ch)
        .map(|ch| {
            (0..128)
                .map(|t| {
                    let s = (t as f64) / fs;
                    let blink = if ch < 2 && (20..84).contains(&t) {
                        260.0 * libm::sin(PI * ((t - 20) as f64) / 64.0)
                    } else {
                        0.0
                    };
                    10.0 * libm::sin(TAU * 10.0 * s) + 25.0 * libm::sin(TAU * 60.0 * s) + blink
                })
                .collect()
        })
        .collect();
    let imu8: Vec<Vec<f64>> = (0..3)
        .map(|ax| {
            (0..128)
                .map(|t| libm::sin(TAU * (1.5 + 0.6 * ax as f64) * (t as f64) / fs))
                .collect()
        })
        .collect();
    let mut eeg8_slices: Vec<&mut [f64]> = eeg8.iter_mut().map(Vec::as_mut_slice).collect();
    let imu8_slices: Vec<&[f64]> = imu8.iter().map(Vec::as_slice).collect();

    // Even including auto 60 Hz mains lock + active ASR SVD/Jacobi reconstruction + IMU-RLS!
    let (a8, d8, r8) = measure_allocs(|| {
        pipe8
            .process_block_into(&mut eeg8_slices, Some(&imu8_slices), &mut scratch8)
            .expect("zero-alloc 8-ch ASR block");
    });
    assert_eq!(
        (a8, d8, r8),
        (0, 0, 0),
        "8-ch Online ASR + auto-mains + IMU-RLS must allocate 0 bytes in steady state"
    );
    assert_eq!(scratch8.active_mains_hz, Some(60.0));
    assert!(scratch8.asr_rejected_components >= 1);

    // Verify 4-ch Muse fallback path is also strictly zero-allocation.
    let cfg4 = ArtifactPipelineConfig::default_for(fs, 4, 3).expect("valid 4-ch config");
    let mut pipe4 = ArtifactPipeline::new(cfg4).expect("4-ch pipeline");
    let mut scratch4 = ArtifactBlockScratch::new(4);
    let mut eeg4 = vec![vec![5.0_f64; 128]; 4];
    let mut eeg4_slices: Vec<&mut [f64]> = eeg4.iter_mut().map(Vec::as_mut_slice).collect();
    let (a4, d4, r4) = measure_allocs(|| {
        pipe4
            .process_block_into(&mut eeg4_slices, Some(&imu8_slices), &mut scratch4)
            .expect("zero-alloc 4-ch fallback block");
    });
    assert_eq!(
        (a4, d4, r4),
        (0, 0, 0),
        "4-ch fallback + IMU-RLS + micro-veto must allocate 0 bytes in steady state"
    );
    assert_eq!(
        scratch4.mode,
        ArtifactCleaningMode::ChannelMicroVetoFallback
    );
}
