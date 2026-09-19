.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Cosmic Kernel Backends

Cosmic kernel backends
======================

The cosmic kernels with a compiled counterpart give the same results on both
backends; the benchmark checks each pair agrees within 1e-6 before reporting
it. Figures are the lowest and highest per-call median of three runs of 15
batches of 2 000 calls, measured on 2026-09-14 on an 11th Gen Intel Core
i5-11600K @ 3.90 GHz (6 cores, 12 threads) under a load average of 10–12,
Python 3.12.13, engine built with rustc 1.98.1 in release mode.

.. code-block:: bash

   .venv/bin/python benchmarks/python/bench_cosmic_backends.py --output report.json

.. list-table::
   :header-rows: 1

   * - Kernel
     - Compiled engine
     - Python
   * - ``equatorial_to_galactic`` (Sgr A*)
     - 710–894 ns
     - 890–1231 ns
   * - ``planetary_frequency_hz`` (365.256 d)
     - 595–861 ns
     - 759–964 ns
   * - CGP angular separation
     - 535–649 ns
     - 180–203 ns
   * - Whole-sign houses, 78.22° N (polar Ascendant)
     - 5.1–6.4 µs
     - 4.9–5.8 µs
   * - Whole-sign houses, 47.37° N
     - 4.9–8.0 µs
     - 4.4–9.3 µs

Each call crosses from Python into the engine, and for these scalar kernels
that crossing costs as much as the arithmetic: the engine is at most about 1.4
times faster for the galactic conversion, slower for the angular separation,
and indistinguishable for the houses, whose time is spent in the Python code
around the Ascendant. The compiled forms matter where a kernel runs inside a
longer engine computation, not when Python calls them one value at a time. The
spread between runs on a loaded host is up to 1.8 times for the houses, so
only differences larger than that are meaningful.
