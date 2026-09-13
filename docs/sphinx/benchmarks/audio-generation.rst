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

Rate and capacity controls
--------------------------

The current audio HTTP rate limit is 30 requests per 60 seconds per client IP. A request-rate limit does not bound concurrent memory use. Resource admission and ciphertext storage capacity are separate controls; neither a successful short benchmark nor spare disk space proves a large render will fit process memory.

PCM size calculations
---------------------

Uncompressed PCM payload bytes equal frame count × channels × bytes per sample; WAV headers add further bytes. At 44.1 kHz, stereo, 16 bit, 60 seconds is 10,584,000 payload bytes, 300 seconds is 52,920,000 bytes and 3,600 seconds is 635,040,000 bytes. These are format calculations, not measured memory peaks or guaranteed supported durations.
