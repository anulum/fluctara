// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Concurrent host closed-loop calls

//! Exercise concurrent calls through the UniFFI closed-loop engine.

#[cfg(fluctara_loom)]
use loom::{sync::Arc, thread};
#[cfg(not(fluctara_loom))]
use std::{sync::Arc, thread};

use fluctara_closedloop::worklet_engine::TrustAdmissionCode;

use crate::HostClosedLoopEngine;

const FRAMES: u32 = 128;
const TIME_MS: f64 = 10.0;
const ENGINE_STACK_BYTES: usize = 2 * 1024 * 1024;

/// Admit a real RSA sensor packet on a measured route.
fn configured_engine() -> HostClosedLoopEngine {
    let engine = HostClosedLoopEngine::new(48_000, 2).expect("valid RSA mode");
    engine
        .set_route_profile(12.0, false, true)
        .expect("measured route");
    engine
        .ingest_samples(
            2,
            vec![950.0, 960.0, 975.0, 980.0, 970.0, 955.0, 945.0, 950.0],
            1.0,
            500_000,
            0,
            TIME_MS,
        )
        .expect("valid RR packet");
    engine
}

/// Record the output and final telemetry for one permitted call order.
fn serial_order(overflow_first: bool) -> (Vec<f32>, u32, Vec<f64>) {
    let engine = configured_engine();
    let (pcm, admission) = if overflow_first {
        let admission = engine
            .report_ring_overflow(1, TIME_MS)
            .expect("record a dropped slot");
        let pcm = engine
            .render_interleaved(FRAMES, TIME_MS)
            .expect("render after overflow");
        (pcm, admission)
    } else {
        let pcm = engine
            .render_interleaved(FRAMES, TIME_MS)
            .expect("render before overflow");
        let admission = engine
            .report_ring_overflow(1, TIME_MS)
            .expect("record a dropped slot");
        (pcm, admission)
    };
    (pcm, admission, engine.telemetry().expect("final telemetry"))
}

/// A renderer racing an overflow report must observe one complete order.
fn verify_render_and_overflow_order() {
    let render_first = serial_order(false);
    let overflow_first = serial_order(true);
    assert!(render_first.0.iter().any(|sample| sample.abs() > 1e-6));
    assert_ne!(render_first.0, overflow_first.0);

    let engine = Arc::new(configured_engine());
    let sensor = Arc::clone(&engine);
    let audio = Arc::clone(&engine);
    let report = thread::Builder::new()
        .spawn(move || {
            sensor
                .report_ring_overflow(1, TIME_MS)
                .expect("record a concurrent dropped slot")
        })
        .expect("start overflow reporter");
    let render = thread::Builder::new()
        .stack_size(ENGINE_STACK_BYTES)
        .spawn(move || {
            audio
                .render_interleaved(FRAMES, TIME_MS)
                .expect("render during sensor contention")
        })
        .expect("start renderer");
    let pcm = render.join().expect("renderer completes");
    let admission = report.join().expect("overflow report completes");
    let observed = (pcm, admission, engine.telemetry().expect("final telemetry"));
    assert_eq!(admission, TrustAdmissionCode::Off as u32);
    assert!([render_first, overflow_first].contains(&observed));
}

/// Exercise the Rust host calls with checked schedules or native threads.
#[test]
fn render_and_overflow_are_serializable() {
    #[cfg(fluctara_loom)]
    loom::model(|| {
        thread::Builder::new()
            .stack_size(ENGINE_STACK_BYTES)
            .spawn(verify_render_and_overflow_order)
            .expect("start model coordinator")
            .join()
            .expect("complete model schedule");
    });
    #[cfg(not(fluctara_loom))]
    for _ in 0..32 {
        verify_render_and_overflow_order();
    }
}
