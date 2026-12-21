// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Disk library allocation bounds

//! Exercise oversized disk inputs through the public grain-library loader.

#![allow(
    unsafe_code,
    reason = "test-only instrumentation of the system allocator"
)]

use fluctara_audio::grain_library::{GRAIN_LIBRARY_SCHEMA, load_library};
use serde_json::json;
use std::alloc::{GlobalAlloc, Layout, System};
use std::fs;
use std::sync::atomic::{AtomicUsize, Ordering};

static LARGEST: AtomicUsize = AtomicUsize::new(0);

/// Record the largest individual allocation without changing allocation behavior.
struct Counting;

// SAFETY: each operation forwards the original pointer and layout to System.
unsafe impl GlobalAlloc for Counting {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        LARGEST.fetch_max(layout.size(), Ordering::Relaxed);
        // SAFETY: `layout` comes unchanged from the caller, who upholds `GlobalAlloc::alloc`'s
        // contract.
        unsafe { System.alloc(layout) }
    }
    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        // SAFETY: `ptr` was allocated by this allocator, that is by `System`, with `layout`, as the
        // caller guarantees.
        unsafe { System.dealloc(ptr, layout) }
    }
}

#[global_allocator]
static ALLOCATOR: Counting = Counting;

/// Remove the owned test directory even if an assertion unwinds.
struct Directory(std::path::PathBuf);
impl Drop for Directory {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

/// Oversized files fail before allocating their on-disk extent.
#[test]
fn disk_reads_respect_manifest_and_payload_limits() {
    let root = std::env::temp_dir().join(format!("fluctara-grain-bound-{}", std::process::id()));
    fs::create_dir(&root).unwrap();
    let directory = Directory(root);
    let manifest = directory.0.join("manifest.json");
    fs::File::create(&manifest)
        .unwrap()
        .set_len(32 * 1024 * 1024)
        .unwrap();
    LARGEST.store(0, Ordering::Relaxed);
    assert_eq!(
        load_library(&directory.0).unwrap_err(),
        "library manifest is too large"
    );
    assert!(LARGEST.load(Ordering::Relaxed) < 4 * 1024 * 1024);

    fs::write(
        &manifest,
        serde_json::to_vec(&json!({
            "schema_version": GRAIN_LIBRARY_SCHEMA,
            "library_id": "rain", "library_version": "allocation-test",
            "sample_rate_hz": 44100, "total_frames": 44100,
            "samples_sha256": "0".repeat(64),
            "clips": [{"clip_id": "000", "source_name": "rain.wav",
                "start_frame": 0, "frame_count": 44100, "peak": 0.2}]
        }))
        .unwrap(),
    )
    .unwrap();
    fs::File::create(directory.0.join("samples.f32"))
        .unwrap()
        .set_len(32 * 1024 * 1024)
        .unwrap();
    LARGEST.store(0, Ordering::Relaxed);
    assert_eq!(
        load_library(&directory.0).unwrap_err(),
        "library payload length does not match the clip table"
    );
    assert!(LARGEST.load(Ordering::Relaxed) < 2 * 1024 * 1024);
}
