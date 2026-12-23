<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Compiled oscillator program decoder
-->

# Compiled oscillator program decoder

From the repository root on Linux x86-64, install Rust nightly-2026-12-06
and a C++ compiler. Run the same check as the compiled-decoder-fuzz job
in Defensive Testing.

```sh
rustup toolchain install nightly-2026-12-06 --profile minimal
bash tools/qualification/fuzz/run.sh
```

This isolated Cargo workspace builds the real physics crate with
AddressSanitizer and libFuzzer coverage instrumentation. Each smoke run
uses seed 424242, 1024 executions, a 16 KiB input limit, a ten-second
per-input timeout and a 1024 MiB RSS limit. The job runs on the workflow's
weekly schedule or manual dispatch. Use the recorded input for exact replay
because mutation order can vary between builds.

The synthetic corpus contains an uncalibrated compiler output at the
largest unsigned 64-bit seed and an incomplete object with a seed one
above that maximum. A third program, coherent.json, starts all 16 oscillators
at 0.033 radians. Its initial global order must be one. On the pinned build,
rounding during accumulation puts the unbounded result just above one,
so the fixture also catches removal of the upper clamp.

At startup the harness also changes only the seed in
the maximum-seed fixture and requires rejection. It checks the initial state
of every accepted program through the same JSON constructor exposed by
the Python binding. Non-UTF-8 input has no representation in that string API.

To reproduce the positive fixture with the project Python environment, run

```sh
PYTHONPATH=src python - <<'PY' | cmp - tools/qualification/fuzz/corpus/max-seed.json
import json
from fluctara.scpn.kuramoto_compiler import KuramotoProtocolCompiler

program = KuramotoProtocolCompiler.compile(seed=2**64 - 1)
print(json.dumps(program.payload, separators=(",", ":"), allow_nan=False))
PY
```

To reproduce the coherent boundary case, change only the phases and digest.

```sh
PYTHONPATH=src python - <<'PYTHON' | cmp - tools/qualification/fuzz/corpus/coherent.json
import json
from fluctara.scpn.kuramoto_compiler import compute_program_sha256

with open("tools/qualification/fuzz/corpus/max-seed.json") as source:
    program = json.load(source)
program["initial_phases_rad"] = [0.033] * 16
program["program_sha256"] = compute_program_sha256(program)
print(json.dumps(program, separators=(",", ":"), allow_nan=False))
PYTHON
```

## Replay

The runner discards newly discovered inputs after each smoke run.
It retains failing inputs in the `decoder-artifacts` directory under
CARGO_TARGET_DIR, which defaults to tools/qualification/fuzz/target.
After CI failures, download compiled-decoder-replay within seven days
if libFuzzer emitted an input. Build or initialisation failures can
happen before any input is saved. Inspect the job log in that case.

Pass the recovered file as the only argument, as in this corpus replay.

```sh
bash tools/qualification/fuzz/run.sh tools/qualification/fuzz/corpus/max-seed.json
```

Reproduce on the failing revision first. Keep minimised synthetic
regressions in the corpus with an explicit expected outcome. Never add
recorded user sessions or calibration records.

## Continuous fuzzing

The `continuous-fuzzing` job of the same weekly workflow runs this target in
ClusterFuzzLite batch mode for twenty minutes with AddressSanitizer.
`.clusterfuzzlite/build.sh` builds it with `cargo fuzz build -O` in the pinned
OSS-Fuzz Rust image and ships `corpus/` as the seed corpus. To reproduce that
build locally, install cargo-fuzz and run, from `tools/qualification`:

```sh
cargo +nightly fuzz build -O --fuzz-dir fuzz
```
