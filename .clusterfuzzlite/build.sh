#!/bin/bash -eu
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Build the decoder fuzzer and its seed corpus for ClusterFuzzLite

# The base image's compiler is older than the workspace's rust-version. Use the
# nightly that tools/qualification/fuzz/run.sh pins for the same target.
export RUSTUP_TOOLCHAIN=nightly-2026-12-06
rustup toolchain install "$RUSTUP_TOOLCHAIN" --profile minimal

cd "$SRC/fluctara/tools/qualification"
cargo fuzz build -O --fuzz-dir fuzz
cp fuzz/target/x86_64-unknown-linux-gnu/release/compiled_decoder "$OUT/"
zip -j "$OUT/compiled_decoder_seed_corpus.zip" fuzz/corpus/*.json
