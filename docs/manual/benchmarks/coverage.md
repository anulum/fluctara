# Benchmark Coverage

Which crates carry benchmarks, and why four do not. Measured by inspection of the workspace, not asserted: every crate with a `benches/` directory is listed as covered, and every one without is accounted for here.

## Covered — 13 of 17 crates

`analytics`, `audio`, `closedloop`, `consciousness`, `core`, `entrainment`, `evs`, `physics`, `protocols`, `sc`, `signal`, `ssgf`, `types`.

Results for the four added most recently are published here: [Protocol Engine Performance](protocol-engine.md), [Consciousness Gate Performance](consciousness-gate.md), [Closed-Loop Control Performance](closed-loop.md) and [Contract Types Performance](contract-types.md).

## Not covered, with reasons

`fluctara-wasm` and `fluctara-python`  
Both declare `crate-type = ["cdylib"]` and expose no `rlib`, so a Criterion benchmark cannot link against them. Their functions also require the host they were built for — `js_sys::Float32Array` in one case, a Python interpreter in the other — and cannot run on a native benchmark target at all. Both are marshalling layers: the work they wrap lives in `fluctara-audio`, `fluctara-closedloop`, `fluctara-entrainment`, `fluctara-physics` and `fluctara-signal`, which are benchmarked.

The cost of *reaching* the engine through the Python binding is measured instead, and it is the number that matters for those layers: see [Protocol Engine Performance](protocol-engine.md), where a call costing 6.74 ns natively costs 535 ns through PyO3.

`fluctara-llm`  
Eighty lines with no inference. `generate_response` returns a formatted string and its own documentation says it "does not perform model inference". Benchmarking it would measure `format!` and publish the result under the name of a language-model path. It becomes measurable when the ONNX integration listed as remaining on the roadmap actually lands.

`fluctara-onnx`  
One accessor that builds the process ONNX Runtime environment once and returns it. It performs no computation of its own; its only cost is ONNX Runtime's one-time initialisation, which is paid by and belongs to the engines that load models. A benchmark would time `OnceLock` access.

## What would change this

- ONNX integration landing in `fluctara-llm` makes that crate measurable, and it should be benchmarked in the same commit that implements it.
- Benchmarking `wasm` or `python` end to end needs each host's own tooling — a wasm runtime harness, or a Python-side timing harness like the one used for the PyO3 figures — rather than Criterion. That is a different measurement from the ones on this page and would belong on its own.
