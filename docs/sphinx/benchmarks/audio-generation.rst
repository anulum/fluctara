Audio generation performance
============================

Measure the compiled native engine and the complete resource pipeline separately. Synthesis timings alone exclude WAV encoding, encryption, database writes and retained-result verification. Compare runs only when hardware, native build, sample format, duration and concurrency match.

Native timing
-------------

With the compiled extension and benchmark dependencies installed, run from the backend checkout:

.. code-block:: bash

   .venv/bin/python -m pytest benchmarks/python/bench_audio.py --benchmark-only
   cargo bench --manifest-path fluctara-rs/Cargo.toml -p fluctara-audio --bench audio_bench

Keep the actual benchmark output and build identity. A skipped native benchmark is not a performance result. This page does not claim a Rust-versus-NumPy speedup without paired measurements.

Resource pipeline memory
------------------------

.. code-block:: bash

   .venv/bin/python benchmarks/python/profile_audio_resources.py --output /secure/evidence/audio-memory.json

Create the private output directory first and use a new report path for each run.

The profile runs six fresh Linux processes: 1- and 10-second stereo binaural renders at 48 kHz/24 bit with 1, 2 and 4 concurrent workers. Each case uses a temporary SQLite database and synthetic encryption key, then verifies actual WAV shape, identical output hashes and completed admission counts. It records elapsed time, baseline process high-water RSS, peak RSS in bytes, response size and retained ciphertext size. The baseline is already a high-water mark, so subtracting it is not an exact live-allocation measurement. A separate retrieval_python_peak_bytes field measures Python allocations traced during one verified retained-result read. It is not RSS and does not include all native allocations; compare it only with the same output format, runtime and profiling setup. The command refuses an existing report path and writes mode 0600.

These measurements exclude HTTP/server baseline, ZIP generation, model inference and production traffic. They do not establish a safe worker count, long-duration bound or whole-server memory guarantee. Encryption expands retained bytes, and concurrent responses remain in memory during the measurement. Collect production-equivalent measurements before choosing capacity and concurrency settings.

Candidate ASGI memory
---------------------

.. code-block:: bash

   .venv/bin/python benchmarks/python/profile_audio_http.py --seconds 10 --workers 4 --output /secure/evidence/audio-http-memory.json

This second profile starts the actual application with disposable databases and signed synthetic authentication, submits independent requests through the ASGI middleware/routes, and retrieves each original result without consuming another unit. Run each case in a fresh Linux process; supported worker counts are 1, 2 and 4 and durations are 1 or 10 seconds. Reports distinguish baseline high-water RSS, the render peak and the peak after retained-result retrieval. The in-process HTTP client contributes to these numbers. They exclude a separate TCP/Uvicorn server, external load balancer and production traffic, and are not directly comparable to systemd cgroup memory accounting.

Retained-result HTTP recovery validates the complete encrypted result before a successful response starts. For file-backed custody it copies encrypted envelopes to an anonymous temporary file beside the billing database, closes the validation transaction, and decrypts one bounded chunk at a time through a streaming response. It does not create a plaintext temporary file or a response-sized byte buffer. Concurrent downloads still require one encrypted spool per response plus server, encryption and transport overhead. The browser currently collects the response in one Blob. Measure the Uvicorn process with external clients and production-equivalent storage before selecting a download-concurrency or filesystem-capacity limit.

Direct generator memory and time
--------------------------------

The direct generators render and encode one block of 65 536 frames at a time.
Measured on 2026-09-14 in fresh processes, one per render, on an 11th Gen
Intel Core i5-11600K (6 cores, 12 threads) under a load average of 11–16.
"Whole file" is the previous renderer, which built each file in memory,
measured the same way the same evening; memory is the rise in peak resident
memory over the imported application, and time includes reading the whole
body. Times on the loaded host varied by up to about 1.5 times between runs,
so only larger differences are meaningful.

.. code-block:: bash

   .venv/bin/python benchmarks/python/profile_audio_generators.py --output engine.jsonl
   # with fluctara_engine unimportable, for the Python backend:
   .venv/bin/python benchmarks/python/profile_audio_generators.py --output python.jsonl

.. list-table::
   :header-rows: 1

   * - Render (44.1 kHz, 16-bit)
     - Engine memory, whole file
     - Engine memory, streamed
     - Engine time, whole
     - Engine time, streamed
     - Python memory, whole file
     - Python memory, streamed
     - Python time, whole
     - Python time, streamed
   * - ``/binaural`` 300 s
     - 1126 MB
     - 8.5 MB
     - 2.4 s
     - 1.1 s
     - 608 MB
     - 8.9 MB
     - 4.4 s
     - 1.3 s
   * - ``/monaural`` 300 s
     - 1126 MB
     - 8.9 MB
     - 2.3 s
     - 0.9 s
     - 607 MB
     - 9.4 MB
     - 4.4 s
     - 1.3 s
   * - ``/isochronic`` 300 s
     - 569 MB
     - 10.1 MB
     - 2.2 s
     - 2.4 s
     - 999 MB
     - 10.3 MB
     - 4.9 s
     - 2.9 s
   * - ``/noise`` white 300 s
     - 569 MB
     - 8.0 MB
     - 1.3 s
     - 2.2 s
     - 357 MB
     - 9.2 MB
     - 1.6 s
     - 0.5 s
   * - ``/noise`` pink 300 s
     - 569 MB
     - 7.7 MB
     - 1.5 s
     - 1.9 s
     - 357 MB
     - 9.3 MB
     - 9.8 s
     - 32.7 s
   * - ``/mix`` 32 carriers 60 s
     - 235 MB
     - 15.9 MB
     - 1.1 s
     - 2.4 s
     - 144 MB
     - 10.7 MB
     - 10.6 s
     - 6.8 s
   * - ``/chaos`` 300 s
     - 569 MB
     - 10.6 MB
     - 1.6 s
     - 3.8 s
     - 355 MB
     - 8.0 MB
     - 12.5 s
     - 41.8 s
   * - ``/binaural/chaos`` 300 s
     - 1126 MB
     - 16.1 MB
     - 2.8 s
     - 4.1 s
     - 506 MB
     - 10.2 MB
     - 16.8 s
     - 31.1 s
   * - ``/isochronic/chaos`` 300 s
     - 569 MB
     - 11.3 MB
     - 1.8 s
     - 2.8 s
     - 683 MB
     - 9.2 MB
     - 18.9 s
     - 30.0 s
   * - ``/multichannel`` 32 carriers 30 s
     - 3510 MB
     - 8.2 MB
     - 8.9 s
     - 6.7 s
     - 698 MB
     - 8.3 MB
     - 4.7 s
     - 5.4 s

Memory no longer follows the duration on either backend. A streamed render
reads its signal once to check it before writing, and ``/chaos`` reads its
attractor once more to normalise it, so renders whose Python backend runs a
per-sample loop — pink and other shaped noise, the chaos generators — take up
to about 3.3 times longer than the whole-file renderer without the engine.
With the engine, ``/mix`` uses the mixer's ``generate_range``; its NumPy form
is about three times slower for 32 carriers. White noise is faster on the
Python backend than through the engine, whose samples cross into Python as a
list. An hour at 44.1 kHz, a 4.29 GB WAV and a 3.39 GB stem archive also
stayed within 17 MB with the engine; the API reference lists those renders.

Rate and capacity controls
--------------------------

The current audio HTTP rate limit is 30 requests per 60 seconds per client IP. A request-rate limit does not bound concurrent memory use. Resource admission and ciphertext storage capacity are separate controls; neither a successful short benchmark nor spare disk space proves a large render will fit process memory.

PCM size calculations
---------------------

Uncompressed PCM payload bytes equal frame count × channels × bytes per sample; WAV headers add further bytes. At 44.1 kHz, stereo, 16 bit, 60 seconds is 10,584,000 payload bytes, 300 seconds is 52,920,000 bytes and 3,600 seconds is 635,040,000 bytes. These are format calculations, not measured memory peaks or guaranteed supported durations.
