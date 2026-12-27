# Benchmark Coverage

Which crates carry benchmarks, and why seven do not. Measured by inspection of the workspace, not asserted: every crate with a `benches/` directory is listed as covered, and every one without is accounted for here.

## Covered — 13 of 20 crates

`analytics`, `audio`, `closedloop`, `consciousness`, `core`, `entrainment`, `evs`, `physics`, `protocols`, `sc`, `signal`, `ssgf`, `types`.

Results for the four added most recently are published here: [Protocol Engine Performance](protocol-engine.md), [Consciousness Gate Performance](consciousness-gate.md), [Closed-Loop Control Performance](closed-loop.md) and [Contract Types Performance](contract-types.md).

## Not covered, with reasons

`fluctara-wasm`, `fluctara-worklet-wasm` and `fluctara-python`  
All three declare `crate-type = ["cdylib"]` and expose no `rlib`, so a Criterion benchmark cannot link against them. Their functions also require the host they were built for — `wasm-bindgen` or `AudioWorkletGlobalScope` in the browser, a Python interpreter for the PyO3 binding — and cannot run on a native benchmark target at all. They are marshalling layers: the work they wrap lives in `fluctara-audio`, `fluctara-closedloop`, `fluctara-signal` and `fluctara-entrainment`, which are benchmarked.

The cost of *reaching* the engine through the Python binding is measured instead, and it is the number that matters for that layer: see [Protocol Engine Performance](protocol-engine.md), where a call costing 6.74 ns natively costs 535 ns through PyO3.

`fluctara-host-core`  
The versioned C ABI and UniFFI layer for desktop and mobile hosts. It exposes handles over `fluctara-dsp-core`, `fluctara-audio`, `fluctara-closedloop` and `fluctara-signal`; the numerical work lives in those crates.

`fluctara-dsp-core`  
Allocation-free `#![no_std]` audio kernels (oscillators, biquads, K-weighting, coloured noise and parameter ramps). They are exercised through the synthesis benchmarks of `fluctara-audio`, not through a second suite.

`fluctara-onnx`  
The shared accessor checks AVX2 support on x86-64 before the first ONNX Runtime initialisation. It caches either the environment or the refusal. Model loading pays that one-time cost. Timing subsequent calls would measure access to the cached result.

`fluctara-llm`  
A compatibility facade built on `fluctara-onnx`. It tries to open an optional ONNX session when a model path exists, while `generate_response` returns deterministic formatted text and executes no model inference. Benchmarking it would measure `format!`. It becomes measurable when tokenised inference lands.

## What would change this

- Tokenised ONNX inference landing in `fluctara-llm` makes that crate measurable, and it should be benchmarked in the same commit that implements it.
- Benchmarking `wasm`, `worklet-wasm`, `host-core` or `python` end to end needs each host's own tooling — a browser or worklet harness, or a Python-side timing harness like the one used for the PyO3 figures — rather than Criterion. That is a different measurement from the ones on this page and would belong on its own.
