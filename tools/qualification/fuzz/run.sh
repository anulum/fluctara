#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Instrument the decoder and its harness on Linux x86-64.
set -euo pipefail
root=$(cd "$(dirname "$0")" && pwd)
target=x86_64-unknown-linux-gnu
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$root/target}"
if (( $# > 1 )) || { (( $# == 1 )) && [[ ! -f $1 || $(wc -c < "$1") -gt 16384 ]]; }; then
    echo "usage: $0 [replay-file of at most 16384 bytes]" >&2
    exit 2
fi
export RUSTFLAGS="-Zsanitizer=address -Cpasses=sancov-module -Cllvm-args=-sanitizer-coverage-level=3 -Cllvm-args=-sanitizer-coverage-inline-8bit-counters -Cllvm-args=-sanitizer-coverage-pc-table -Cllvm-args=-sanitizer-coverage-trace-compares"
cargo +nightly-2026-12-06 build --locked --manifest-path "$root/Cargo.toml" --target "$target"
binary="$CARGO_TARGET_DIR/$target/debug/compiled_decoder"
limits=(-seed=424242 -max_len=16384 -timeout=10 -rss_limit_mb=1024)
if (( $# == 1 )); then
    exec "$binary" "${limits[@]}" -runs=1 "$1"
fi
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$CARGO_TARGET_DIR/decoder-artifacts"
"$binary" "${limits[@]}" -runs=1024 -artifact_prefix="$CARGO_TARGET_DIR/decoder-artifacts/" "$work" "$root/corpus"
