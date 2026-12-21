// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Allocation guard for the heuristic NLI scorer

//! Guard that repeated scoring returns the memory it takes.
//!
//! `HeuristicNli::score` once called `String::leak` on both of its lowercased
//! arguments to satisfy the borrow checker, surrendering roughly 156 bytes on
//! every call — 152 MiB over a million of them. Nothing failed: the scores were
//! correct, the tests passed, and the process simply grew.
//!
//! The guard is a counting allocator rather than a resident-memory reading.
//! Resident memory depends on the allocator's own arena behaviour and on the
//! operating system, so a threshold over it is a different number on every
//! platform and would be a flaky test on some. Counting allocations and
//! deallocations is exact, deterministic, and identical everywhere.
//!
//! This is a separate integration binary because a global allocator is
//! process-wide: installing it here keeps the accounting to this one test
//! rather than perturbing every other test in the crate.

#![allow(
    unsafe_code,
    reason = "test-only instrumentation of the system allocator"
)]

use std::alloc::{GlobalAlloc, Layout, System};
use std::sync::atomic::{AtomicUsize, Ordering};

use fluctara_core::nli::{HeuristicNli, NliBackend};

static ALLOCATED: AtomicUsize = AtomicUsize::new(0);
static FREED: AtomicUsize = AtomicUsize::new(0);

/// Allocator that records how many bytes were taken and how many given back.
struct Counting;

// SAFETY: every method forwards to the system allocator unchanged and only adds
// relaxed counter arithmetic, which introduces no ordering requirement of its
// own and cannot affect the validity of the returned pointers.
unsafe impl GlobalAlloc for Counting {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        ALLOCATED.fetch_add(layout.size(), Ordering::Relaxed);
        // SAFETY: `layout` comes unchanged from the caller, who upholds `GlobalAlloc::alloc`'s
        // contract.
        unsafe { System.alloc(layout) }
    }

    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        FREED.fetch_add(layout.size(), Ordering::Relaxed);
        // SAFETY: `ptr` was allocated by this allocator, that is by `System`, with `layout`, as the
        // caller guarantees.
        unsafe { System.dealloc(ptr, layout) }
    }
}

#[global_allocator]
static ALLOCATOR: Counting = Counting;

/// Bytes outstanding right now: taken minus given back.
fn outstanding() -> usize {
    ALLOCATED.load(Ordering::Relaxed) - FREED.load(Ordering::Relaxed)
}

#[test]
fn scoring_returns_every_allocation_it_takes() {
    let nli = HeuristicNli;
    let premise = "the sky is blue and the scpn has sixteen layers of oversight";
    let hypothesis = "the scpn director layer supervises sixteen coherence layers";

    // Score once before measuring. The first call through any path can populate
    // process-wide state that is allocated once and legitimately never freed,
    // and counting that as a leak would make the guard fail for a correct
    // implementation.
    let baseline_score = nli.score(premise, hypothesis);

    let before = outstanding();
    for _ in 0..10_000 {
        assert_eq!(nli.score(premise, hypothesis), baseline_score);
    }
    let growth = outstanding().saturating_sub(before);

    // The leak was ~156 bytes a call, so ten thousand calls grew by well over a
    // megabyte. A correct implementation returns to its starting point; the
    // allowance here is for incidental test-harness allocation, not for the
    // scorer, and is three orders of magnitude below the defect it catches.
    assert!(
        growth < 4096,
        "scoring leaked {growth} bytes over 10 000 calls"
    );
}
