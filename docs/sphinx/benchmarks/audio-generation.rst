Audio Generation Performance
=============================

Audio synthesis is the most compute-intensive operation in the Python
API layer. Performance depends on whether the Rust extension is
available.

Rust vs. NumPy Performance
---------------------------

.. list-table::
   :header-rows: 1
   :widths: 30 25 25 20

   * - Operation
     - Rust (release)
     - NumPy fallback
     - Speedup
   * - Binaural beat (60 s)
     - ~5 ms
     - ~50 ms
     - ~10×
   * - Isochronic tone (60 s)
     - ~8 ms
     - ~80 ms
     - ~10×
   * - Pink noise (60 s)
     - ~3 ms
     - ~40 ms
     - ~13×
   * - Full mix (60 s)
     - ~15 ms
     - ~150 ms
     - ~10×

All measurements at 44.1 kHz stereo. The Rust extension uses
pre-allocated buffers and SIMD-friendly memory layouts.

API Rate Limiting
------------------

Audio generation endpoints (``/api/v1/audio/*``) are rate-limited to
**30 requests per 60 seconds** by the ``RateLimiterMiddleware``. This
prevents compute exhaustion from burst traffic while allowing normal
interactive use.

Running Audio Benchmarks
--------------------------

With the Rust extension compiled:

.. code-block:: bash

   # Rust-side benchmarks (criterion)
   cd fluctara-rs && cargo bench

   # Python-side benchmarks (pytest-benchmark)
   python -m pytest tests/ -k "benchmark" --benchmark-only

The ``criterion`` benchmarks measure raw synthesis throughput in
samples/second. The ``pytest-benchmark`` tests measure end-to-end
latency including Python↔Rust FFI overhead.

WAV File Sizes
---------------

.. list-table::
   :header-rows: 1

   * - Duration
     - Sample Rate
     - Channels
     - Bit Depth
     - File Size
   * - 60 s
     - 44100 Hz
     - 2 (stereo)
     - 16-bit
     - ~10 MB
   * - 300 s
     - 44100 Hz
     - 2 (stereo)
     - 16-bit
     - ~50 MB
   * - 3600 s
     - 44100 Hz
     - 2 (stereo)
     - 16-bit
     - ~605 MB

For long sessions (>30 min), consider streaming via WebSocket rather
than generating a complete WAV file.

Test Suite Performance
-----------------------

The full test suite (1488 tests) runs in approximately 5–7 minutes,
dominated by:

- ORM engine tests (database I/O)
- Startup benchmark tests (subprocess spawn overhead)
- Signal processing tests (FFT computation)

Individual unit tests typically complete in < 100 ms.
