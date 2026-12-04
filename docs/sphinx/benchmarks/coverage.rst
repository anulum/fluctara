Benchmark Coverage
===================

Which crates carry benchmarks, and why |metric:rust_unbenched_crates| do not.
Measured by inspection of the workspace, not asserted: every crate with a
``benches/`` directory is listed as covered, and every one without is accounted
for here.

Covered — |metric:rust_benched_crates| of |metric:rust_crates| crates
------------------------------------------------------------------------

``analytics``, ``audio``, ``closedloop``, ``consciousness``, ``core``,
``entrainment``, ``evs``, ``physics``, ``protocols``, ``sc``, ``signal``,
``ssgf``, ``types``.

Results for the four added most recently are published here:
:doc:`protocol-engine`, :doc:`consciousness-gate`, :doc:`closed-loop` and
:doc:`contract-types`.

Not covered, with reasons
--------------------------

``fluctara-wasm``, ``fluctara-worklet-wasm`` and ``fluctara-python``
    All three declare ``crate-type = ["cdylib"]`` and expose no ``rlib``, so a
    Criterion benchmark cannot link against them. Their functions also require
    the host they were built for — ``wasm-bindgen`` / ``AudioWorkletGlobalScope``
    in the browser targets, a Python interpreter in the PyO3 binding — and
    cannot run on a native benchmark target at all. They are marshalling layers:
    the numerical work they wrap lives in ``fluctara-audio``,
    ``fluctara-closedloop``, ``fluctara-signal`` and ``fluctara-entrainment``,
    which are benchmarked.

    The cost of *reaching* the engine through the Python binding is measured
    instead, and it is the number that matters for that layer: see
    :doc:`protocol-engine`, where a call costing 6.74 ns natively costs 535 ns
    through PyO3.

``fluctara-host-core``
    Versioned C-ABI and UniFFI marshalling layer for desktop and mobile hosts.
    It exposes handles over ``fluctara-dsp-core``, ``fluctara-audio``,
    ``fluctara-closedloop`` and ``fluctara-signal``; the numerical work lives in
    the underlying crates rather than the FFI wrapper.

``fluctara-dsp-core``
    Allocation-free ``#![no_std]`` real-time audio DSP kernels (oscillators,
    biquads, K-weighting, coloured/velvet-pink noise and de-click parameter
    ramps) re-exported and exercised through ``fluctara-audio`` synthesis
    benchmarks rather than a duplicate standalone Criterion suite.

``fluctara-onnx``
    Process-wide ONNX Runtime ``OnceLock`` environment singleton and SHA-256
    model-digest verification. It runs at session startup and model load rather
    than in a per-frame numerical loop.

``fluctara-llm``
    Compatibility facade (``ArcaneSapienceEngine``) built on ``fluctara-onnx``.
    It attempts to open an optional ONNX session when a model path exists, while
    ``generate_response`` returns deterministic formatted text and does not
    tokenise input or execute model inference. Benchmarking it would measure
    ``format!`` rather than inference; it becomes measurable when tokenised
    inference lands.

What would change this
-----------------------

- Tokenised ONNX inference landing in ``fluctara-llm`` makes that crate
  measurable, and it should be benchmarked in the same commit that implements
  it.
- Benchmarking ``wasm``, ``worklet-wasm``, ``host-core`` or ``python`` end to
  end needs each host's own tooling — a browser/worklet runtime harness, a
  native FFI harness, or a Python-side timing harness like the one used for the
  PyO3 figures — rather than Criterion. That is a different measurement from the
  ones on this page and would belong on its own.

.. |metric:rust_benched_crates| replace:: 13
.. |metric:rust_unbenched_crates| replace:: 7
.. |metric:rust_crates| replace:: 20
