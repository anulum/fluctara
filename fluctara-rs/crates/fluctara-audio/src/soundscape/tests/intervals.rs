// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Local interval observations and spectral evidence

//! Local interval observations and spectral evidence.

use super::super::probes::required_interval_frames;
use super::*;
struct IntervalCapture {
    carrier: Vec<Vec<f32>>,
    reconstructed: Vec<Vec<f32>>,
    bed: Vec<Vec<f32>>,
}

fn interval_capture(frames: usize) -> IntervalCapture {
    let carrier = vec![
        sine(400.0, 0.3, 48_000, frames, 0.0),
        sine(410.0, 0.3, 48_000, frames, 0.0),
    ];
    let reconstructed = carrier.clone();
    IntervalCapture {
        carrier,
        reconstructed,
        bed: vec![
            sine(1_000.0, 0.001, 48_000, frames, 0.0),
            sine(1_000.0, 0.001, 48_000, frames, 0.3),
        ],
    }
}

fn interval(label: &str, start_frame: usize, frame_count: usize) -> ObservationInterval {
    ObservationInterval {
        label: label.into(),
        start_frame,
        frame_count,
    }
}

#[test]
fn local_observation_reports_spectral_evidence_when_the_interval_earns_it() {
    let capture = interval_capture(96_000);
    let probe = binaural_config(96_000).probes[0].clone();
    let observed = observe_probe_interval(
        &probe,
        &capture.carrier,
        &capture.reconstructed,
        &capture.bed,
        48_000,
        &interval("steady", 24_000, 48_000),
    )
    .expect("interval fits the capture");
    assert_eq!(observed.required_frames, 48_000);
    assert!(observed.spectral.is_some());
    assert!(observed.spectral.expect("earned").passed);
}

#[test]
fn local_observation_withholds_spectral_evidence_from_a_short_interval() {
    // A hundred milliseconds around a transition cannot carry a 10 Hz beat
    // or resolve a 1 Hz band. `observe_probe` would still return a verdict,
    // because it scales its own tolerance by the length it is handed, and
    // that verdict would assert periods nothing observed.
    let capture = interval_capture(96_000);
    let probe = binaural_config(96_000).probes[0].clone();
    let observed = observe_probe_interval(
        &probe,
        &capture.carrier,
        &capture.reconstructed,
        &capture.bed,
        48_000,
        &interval("transition", 47_000, 4_800),
    )
    .expect("interval fits the capture");
    assert!(observed.spectral.is_none());
    assert_eq!(observed.required_frames, 48_000);
    assert_eq!(observed.cycle_hz, Some(10.0));
    // The sample-wise comparison needs no cycles, so it is still reported.
    assert!(observed.reconstruction_max_abs_error < 1.0e-9);
}

#[test]
fn local_observation_measures_only_inside_its_interval() {
    let mut capture = interval_capture(96_000);
    // A defect well outside the interval must not appear in its error.
    capture.reconstructed[0][90_000] = 1.0;
    let probe = binaural_config(96_000).probes[0].clone();
    let inside = observe_probe_interval(
        &probe,
        &capture.carrier,
        &capture.reconstructed,
        &capture.bed,
        48_000,
        &interval("clean", 0, 4_800),
    )
    .expect("interval fits the capture");
    assert!(inside.reconstruction_max_abs_error < 1.0e-9);
    let over = observe_probe_interval(
        &probe,
        &capture.carrier,
        &capture.reconstructed,
        &capture.bed,
        48_000,
        &interval("defective", 88_000, 4_800),
    )
    .expect("interval fits the capture");
    assert!(over.reconstruction_max_abs_error > 0.5);
}

#[test]
fn a_refused_interval_still_reports_exact_local_checks() {
    // The point of the local checks: a transition gets no spectrum and must
    // not therefore be silent about what it can measure.
    let capture = interval_capture(96_000);
    let probe = binaural_config(96_000).probes[0].clone();
    let observed = observe_probe_interval(
        &probe,
        &capture.carrier,
        &capture.reconstructed,
        &capture.bed,
        48_000,
        &interval("transition", 47_000, 4_800),
    )
    .expect("interval fits the capture");
    assert!(observed.spectral.is_none());
    assert!((observed.local.peak_abs_carrier - 0.3).abs() < 0.01);
    assert_eq!(
        observed.local.peak_abs_carrier,
        observed.local.peak_abs_reconstructed
    );
    // An exact reproduction adds no discontinuity of its own.
    assert_eq!(observed.local.excess_step, 0.0);
    assert!(observed.local.max_sample_step_carrier > 0.0);
}

#[test]
fn a_discontinuity_the_reference_does_not_have_shows_as_excess_step() {
    // A click at a crossfade is exactly this shape: the reproduction jumps
    // where the reference does not.
    let mut capture = interval_capture(96_000);
    capture.reconstructed[0][47_500] = 0.9;
    let probe = binaural_config(96_000).probes[0].clone();
    let observed = observe_probe_interval(
        &probe,
        &capture.carrier,
        &capture.reconstructed,
        &capture.bed,
        48_000,
        &interval("clicked", 47_000, 4_800),
    )
    .expect("interval fits the capture");
    assert!(observed.local.excess_step > 0.5);
    assert!(observed.local.peak_abs_reconstructed > observed.local.peak_abs_carrier);
    // The sample-wise error sees it too; the two agree rather than compete.
    assert!(observed.reconstruction_max_abs_error > 0.5);
}

#[test]
fn local_observation_requirement_takes_the_longer_of_cycle_and_resolution() {
    let mut probe = binaural_config(4).probes[0].clone();
    // Wide band, slow beat: the cycle binds. 4 cycles of 0.1 Hz at 48 kHz.
    probe.spectral_half_width_hz = 10.0;
    probe.secondary_carrier_hz = Some(400.1);
    let (_, frames) = required_interval_frames(&probe, 48_000);
    assert_eq!(frames, 1_920_000);
    // Narrow band, fast beat: the resolution binds.
    probe.spectral_half_width_hz = 0.5;
    probe.secondary_carrier_hz = Some(440.0);
    let (cycle, frames) = required_interval_frames(&probe, 48_000);
    assert_eq!(cycle, Some(40.0));
    assert_eq!(frames, 96_000);
}

#[test]
fn local_observation_refuses_an_interval_it_cannot_honour() {
    let capture = interval_capture(4_800);
    let probe = binaural_config(4_800).probes[0].clone();
    let refuse = |chosen: ObservationInterval| {
        observe_probe_interval(
            &probe,
            &capture.carrier,
            &capture.reconstructed,
            &capture.bed,
            48_000,
            &chosen,
        )
        .expect_err("interval must be refused")
    };
    assert!(refuse(interval("empty", 0, 0)).contains("empty"));
    assert!(refuse(interval("past", 4_000, 1_000)).contains("beyond"));
    assert!(refuse(interval("overflow", usize::MAX, 2)).contains("overflows"));
    let mut channelless = probe.clone();
    channelless.channels = vec![];
    assert!(
        observe_probe_interval(
            &channelless,
            &capture.carrier,
            &capture.reconstructed,
            &capture.bed,
            48_000,
            &interval("any", 0, 100),
        )
        .expect_err("a probe with no channels is refused")
        .contains("no channels")
    );
    let mut missing = probe.clone();
    missing.channels = vec![0, 7];
    assert!(
        observe_probe_interval(
            &missing,
            &capture.carrier,
            &capture.reconstructed,
            &capture.bed,
            48_000,
            &interval("any", 0, 100),
        )
        .expect_err("an unknown channel is refused")
        .contains("no channel 7")
    );
}
