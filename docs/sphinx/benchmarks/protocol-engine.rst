Protocol Engine Performance
============================

The protocol runner is driven once per update for the whole of a session, so
``tick`` and ``snapshot`` are the calls whose cost is paid repeatedly. Every
figure below is a Criterion median with its 95% confidence interval, measured on
the ``fluctara-entrainment`` crate.

Measured on an 11th Gen Intel Core i5-11600K @ 3.90 GHz (12 threads),
rustc 1.98.1, ``cargo bench`` (release profile, LTO enabled).

Per-update cost
----------------

.. list-table::
   :header-rows: 1
   :widths: 40 30 30

   * - Operation
     - Median
     - 95% CI
   * - ``tick`` within a phase
     - 391 ps
     - 385–398 ps
   * - ``tick`` crossing every phase
     - 33.4 ns
     - 30.8–35.7 ns
   * - ``snapshot`` past the transition
     - 6.74 ns
     - 6.69–6.79 ns
   * - ``snapshot`` during a transition
     - 7.01 ns
     - 6.95–7.06 ns
   * - ``tick`` + ``snapshot`` per update
     - 7.55 ns
     - 7.49–7.62 ns

A phase boundary costs about 85× a steady tick, because that is the only time
the advance loop iterates. Interpolating between two targets during a transition
costs about 4% more than reading a settled phase — the transition branch is not
where the time goes.

Whole session
--------------

.. list-table::
   :header-rows: 1
   :widths: 40 30 30

   * - Operation
     - Median
     - 95% CI
   * - ``deep_focus`` swept at 50 Hz (76,500 updates)
     - 168 µs
     - 166–171 µs
   * - Band classification, 64-point sweep
     - 101 ns
     - 100–102 ns
   * - ``FrequencyTarget::from_band``
     - 527 ps
     - 520–534 ps
   * - ``all_protocols`` catalogue construction
     - 81.1 ns
     - 80.1–82.3 ns

A 25.5-minute protocol swept at a 50 Hz update rate costs 168 µs in total, or
about 2.2 ns per update once the loop amortises. The runner is not a
performance constraint on session playback at any realistic update rate.

Cost of reaching the engine from Python
----------------------------------------

The protocol runner has one implementation. ``fluctara.entrainment.runner``
is a binding over it, not a second engine — it imports ``fluctara_engine`` and
raises when the extension is absent — so there is no algorithm to compare
across languages. What there is to measure is the crossing, and the API layer
pays it on every call.

Measured with ``timeit`` (200,000 calls, 7 repeats, median) on the same machine
against the installed extension:

.. list-table::
   :header-rows: 1
   :widths: 34 22 22 22

   * - Operation
     - Rust, native
     - Through PyO3
     - Ratio
   * - ``tick(0.02)``
     - 0.391 ns
     - 50.5 ns
     - ~129×
   * - ``snapshot()``
     - 6.74 ns
     - 535 ns
     - ~79×
   * - ``tick`` + ``snapshot``
     - 7.55 ns
     - 537 ns
     - ~71×

**The crossing dominates.** ``snapshot`` costs 6.74 ns inside the engine and
535 ns through the binding, because the binding builds a Python dictionary for
every call. Driving the runner from Python at an audio frame rate would spend
almost all of its time constructing dictionaries, not advancing the protocol.
The combined call costs no more than ``snapshot`` alone at this scale, which is
what a 50 ns ``tick`` disappearing into a 535 ns call looks like.

Scope and limits
-----------------

These measure the protocol engine's own arithmetic and the cost of calling it
from Python. They do not measure audio synthesis, device scheduling, or
delivered timing, and they are single-machine figures rather than a
cross-platform matrix. The PyO3 figures are taken against the installed
extension build, not a fresh one.

Two figures in the first run of this suite were wrong and were corrected before
being recorded here: the phase-advance tick had protocol construction inside its
timed closure, and the combined update measured *faster* than the snapshot alone
because the runner stayed in registers in one benchmark and was re-read from
memory in another. Both now use the same access discipline, and the combined
figure exceeds each of its parts, as it must.
