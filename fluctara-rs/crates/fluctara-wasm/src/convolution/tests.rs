// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Browser bindings of the partitioned convolvers

//! Browser bindings of the partitioned convolvers.

use crate::{WasmPartitionedConvolver, WasmStereoPartitionedConvolver};

fn response(taps: usize) -> Vec<f32> {
    (0..taps)
        .map(|n| 0.5 * (-(n as f32) / 200.0).exp())
        .collect()
}

#[test]
fn a_longer_response_needs_more_partitions_and_more_memory() {
    let mut last = (0, 0);
    for (taps, partitions) in [(128_usize, Some(1)), (129, Some(2)), (24_000, None)] {
        let mut convolver =
            WasmPartitionedConvolver::new(&response(taps), 48_000).expect("valid response");
        let now = (
            convolver.num_partitions(),
            convolver.estimated_memory_bytes(),
        );
        assert!(
            now.0 > last.0 && now.1 > last.1,
            "{taps} taps: {now:?} after {last:?}"
        );
        assert!(
            partitions.is_none_or(|expected| now.0 == expected),
            "{taps} taps: {now:?}"
        );
        convolver.reset();
        assert_eq!(
            (
                convolver.num_partitions(),
                convolver.estimated_memory_bytes()
            ),
            now
        );
        last = now;
    }
}

#[test]
fn the_stereo_convolver_shares_its_transform_plans_between_both_sides() {
    let taps = response(24_000);
    let mono = WasmPartitionedConvolver::new(&taps, 48_000)
        .expect("valid response")
        .estimated_memory_bytes();
    let mut stereo =
        WasmStereoPartitionedConvolver::new(&taps, &taps, 48_000, 0.4).expect("valid responses");
    let bytes = stereo.estimated_memory_bytes();
    assert!(
        bytes > mono && bytes < 2 * mono,
        "mono {mono}, stereo {bytes}"
    );
    for wet in [0.0, 1.0] {
        stereo
            .set_wet_mix(wet)
            .expect("both ends of the range are taken");
    }
    stereo.reset();
    assert_eq!(stereo.estimated_memory_bytes(), bytes);
}
