#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Run scoped native Rust qualification checks

set -euo pipefail

if [[ $# != 2 ]]; then
    printf 'Usage: %s MODE OUTPUT_DIRECTORY\n' "$0" >&2
    exit 2
fi

mode=$1
mkdir -p -- "$2"
output=$(realpath -- "$2")
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
CARGO_TARGET_DIR=$(realpath -m -- "${CARGO_TARGET_DIR:-$output/target-$mode}")
export CARGO_TARGET_DIR
cd "$root/fluctara-rs"

case "$mode" in
    miri)
        cargo miri test --locked -p fluctara-dsp-core --features alloc --lib fft::tests
        ;;
    kani)
        cargo kani -p fluctara-dsp-core --tests --harness xorshift_outputs_remain_nonzero
        ;;
    loom)
        RUSTFLAGS="--cfg fluctara_loom" cargo test --locked -p fluctara-host-core --lib \
            closedloop_concurrency::render_and_overflow_are_serializable -- --exact
        ;;
    asan)
        ASAN_OPTIONS=halt_on_error=1 RUSTFLAGS=-Zsanitizer=address \
            cargo test --locked -Zbuild-std --target x86_64-unknown-linux-gnu -p fluctara-host-core --lib
        ;;
    tsan)
        TSAN_OPTIONS=halt_on_error=1 RUSTFLAGS=-Zsanitizer=thread \
            cargo test --locked -Zbuild-std --target x86_64-unknown-linux-gnu -p fluctara-host-core --lib \
            closedloop_concurrency::render_and_overflow_are_serializable -- --exact
        ;;
    ubsan)
        cargo build --locked -p fluctara-host-core --lib
        host=crates/fluctara-host-core
        "${CC:-cc}" -std=c11 -Wall -Wextra -Werror -fsanitize=undefined -fno-sanitize-recover=undefined \
            "$host/tests/c_abi_smoke.c" -I"$host/include" -L"$CARGO_TARGET_DIR/debug" \
            -Wl,-rpath,"$CARGO_TARGET_DIR/debug" -lfluctara_host_core -lm -o "$output/c_abi_ubsan"
        UBSAN_OPTIONS=halt_on_error=1 "$output/c_abi_ubsan" > "$output/c_abi_ubsan.json"
        jq -e '.abi_version >= 1 and (.binaural_block1_bits | length > 0)' "$output/c_abi_ubsan.json"
        ;;
    careful)
        cargo careful test --locked -p fluctara-dsp-core --features alloc --lib fft::tests
        ;;
    powerset)
        cargo hack check --locked --workspace --feature-powerset --all-targets
        ;;
    msrv)
        minimum=$(cargo metadata --locked --format-version 1 --no-deps | jq -er '
            [.packages[].rust_version] | unique
            | if length == 1 and .[0] != null then .[0] else error("inconsistent workspace MSRV") end
        ')
        if [[ $minimum =~ ^[0-9]+\.[0-9]+$ ]]; then
            minimum+=.0
        fi
        read -r _ compiler _ <<< "$(rustc --version)"
        if [[ $compiler != "$minimum" ]]; then
            printf 'Expected Rust %s for the minimum-version lane, found %s\n' "$minimum" "$compiler" >&2
            exit 1
        fi
        cargo check --locked --workspace --all-targets
        cargo test --locked -p fluctara-dsp-core --features alloc --lib fft::tests
        ;;
    coverage)
        cargo llvm-cov --locked --workspace --lib --tests --branch --json --summary-only \
            --output-path "$output/rust-coverage.json"
        jq -e --slurpfile floor "$root/tools/rust_coverage_floor.json" '
            def meets($minimum):
                .count > 0 and $minimum.count > 0
                and .covered * $minimum.count >= $minimum.covered * .count;
            ($floor[0].schema_version == 1)
            and (.type == "llvm.coverage.json.export")
            and (.data | length == 1)
            and (.data[0].totals as $totals
                | ($totals.lines | meets($floor[0].lines))
                and ($totals.branches | meets($floor[0].branches)))
        ' "$output/rust-coverage.json"
        ;;
    *)
        printf 'Unknown Rust validation mode %s\n' "$mode" >&2
        exit 2
        ;;
esac
