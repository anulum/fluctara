.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Cosmic Kernel Backends

Cosmic kernel backends
======================

These measurements were taken on 2026-10-04 after adding finite-reciprocal validation to planetary_frequency_hz. The seven kernels agreed between the compiled and reference calculations within 1e-6 in every run. The figures are local observations, not a latency guarantee.

Method
------

The host was an Intel Core i5-11600K @ 3.90 GHz, x86_64, with 12 logical CPUs, Python 3.12.14 and rustc 1.98.1. Both native artifacts used normal optimised release builds, without coverage instrumentation. Three serial runs each used 15 batches of 2,000 calls per kernel and backend. Each cell shows the median of the three per-run medians, followed by their minimum–maximum range.

The compiled column includes the public Python facade and its scalar PyO3 call. For the reference column the existing benchmark temporarily makes engine_function lookups return None; it times the actual Python arithmetic without repeated failed-import costs. Separate functional tests exercise a real ImportError for the optional extension and the generated compiled wheel.

The host was shared: the baseline one-minute load was 27.11–29.75 and the corrected runs recorded 34.27–34.56. Unchanged kernels also varied substantially. The validation adds a reciprocal finiteness check before backend selection; these three samples do not isolate its cost from scheduling noise or establish a stable speedup or regression.

.. code-block:: bash

   .venv/bin/python benchmarks/python/bench_cosmic_backends.py --calls 2000 --repeats 15 --output report.json

Current Python/backend comparison
---------------------------------

.. list-table::
   :header-rows: 1

   * - Kernel
     - Compiled engine: median (range)
     - Python reference: median (range)
   * - equatorial_to_galactic (Sgr A*)
     - 1120.99 ns (1028.67–1458.42)
     - 1308.75 ns (1090.05–2420.69)
   * - planetary_frequency_hz (365.256 d)
     - 855.15 ns (716.37–1702.59)
     - 1080.84 ns (914.75–1596.59)
   * - planetary_frequency_hz (smallest accepted period)
     - 2297.56 ns (2010.72–2821.61)
     - 37515.20 ns (30615.26–38583.48)
   * - planetary_frequency_hz (largest accepted period)
     - 2570.56 ns (1895.26–2579.11)
     - 31232.45 ns (29866.68–32338.18)
   * - CGP angular separation
     - 1023.00 ns (836.92–1062.02)
     - 358.31 ns (348.07–411.90)
   * - Whole-sign houses, 78.22° N
     - 10429.05 ns (7963.58–10548.53)
     - 11013.42 ns (6531.64–11294.81)
   * - Whole-sign houses, 47.37° N
     - 10488.97 ns (6948.34–12155.34)
     - 9386.41 ns (9357.81–10183.31)

The boundary kernels use exact IEEE-754 periods: 0x0.0000308b9141ap-1022 days (about 6.438292415e-314) and 0x1.845c8a0ce5128p+1007 days (about 2.0806633505350874e303). Their outputs remain 511.9999999917345 Hz and 128 Hz. The adjacent periods outside that domain are refused before the octave loops: the Python facade raises ValueError and native Rust/raw PyO3 return NaN. All 119 accepted qualification inputs retained their exact baseline output bits across native Rust, Python reference, raw PyO3 and the compiled Python facade. This is musical arithmetic, not a planetary emission or a biological effect.

Before and after the reciprocal check
-------------------------------------

.. list-table::
   :header-rows: 1

   * - Period workload
     - Compiled: baseline → corrected median
     - Python: baseline → corrected median
   * - planetary_frequency_hz (365.256 d)
     - 814.16 → 855.15 ns
     - 890.48 → 1080.84 ns
   * - planetary_frequency_hz (smallest accepted period)
     - 2023.75 → 2297.56 ns
     - 37950.12 → 37515.20 ns
   * - planetary_frequency_hz (largest accepted period)
     - 2178.00 → 2570.56 ns
     - 31969.54 → 31232.45 ns

Direct Rust calls
-----------------

The direct Rust measurements exclude Python dispatch. The same source-linked harness was compiled before and after the correction with ``rustc --edition 2024 -O -C lto=yes -C codegen-units=1``. Each of three serial runs used 15 batches of 10,000 calls for each listed period. Both the input and output passed through std::hint::black_box. The corrected column uses the same median/range convention as above; these periods are representative valid inputs, not the exact boundary kernels in the Python comparison.

.. list-table::
   :header-rows: 1

   * - Period
     - Baseline median
     - Corrected median (range)
   * - 1e-313 d
     - 1448.96 ns
     - 1236.15 ns (1202.07–1475.72)
   * - 1e-09 d
     - 5.66 ns
     - 6.73 ns (4.71–7.35)
   * - 365.256 d
     - 26.08 ns
     - 29.07 ns (23.53–31.07)
   * - 1e+303 d
     - 1221.32 ns
     - 1227.30 ns (1164.80–1431.69)

For a direct Rust comparison, save this harness as cgp-timing.rs in the backend checkout root. Compile it with the flags above and run it three times. Each line prints period bits followed by total batch nanoseconds; divide by 10,000 to obtain nanoseconds per call.

.. code-block:: rust

   #[path = "fluctara-rs/crates/fluctara-physics/src/cgp.rs"]
   mod cgp;
   use std::hint::black_box;
   use std::time::Instant;

   fn main() {
       for period in [1e-313_f64, 1e-9, 365.256, 1e303] {
           for _ in 0..15 {
               let start = Instant::now();
               for _ in 0..10_000 {
                   black_box(cgp::planetary_frequency_hz(black_box(period)));
               }
               println!("{:016x} {}", period.to_bits(), start.elapsed().as_nanos());
           }
       }
   }

Historical snapshot: 2026-09-14
-------------------------------

The following results are retained as a dated snapshot, not as current performance figures. They were measured on 2026-09-14 on the same CPU model under a load average of 10–12, with Python 3.12.13 and rustc 1.98.1 release builds. Each range is the lowest–highest per-call median from three runs of 15 batches of 2,000 calls. The original five-kernel comparison did not include the accepted period extremes.

.. list-table::
   :header-rows: 1

   * - Kernel
     - Compiled engine range
     - Python reference range
   * - equatorial_to_galactic (Sgr A*)
     - 710–894 ns
     - 890–1231 ns
   * - planetary_frequency_hz (365.256 d)
     - 595–861 ns
     - 759–964 ns
   * - CGP angular separation
     - 535–649 ns
     - 180–203 ns
   * - Whole-sign houses, 78.22° N
     - 5.1–6.4 µs
     - 4.9–5.8 µs
   * - Whole-sign houses, 47.37° N
     - 4.9–8.0 µs
     - 4.4–9.3 µs
