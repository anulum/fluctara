Consciousness Gate Performance
===============================

Vietoris–Rips persistence is the expensive call in this layer, and its cost
grows steeply with the point count. Every figure is a Criterion median with its
95% confidence interval, measured on the ``fluctara-consciousness`` crate.

Measured on an 11th Gen Intel Core i5-11600K @ 3.90 GHz (12 threads),
rustc 1.98.1, ``cargo bench`` (release profile, LTO enabled). The point cloud is
a deterministic noisy circle, so the persistence pass does the work it would do
on an embedded signal rather than degenerating on collinear points.

Persistence cost against cloud size
------------------------------------

.. list-table::
   :header-rows: 1
   :widths: 25 25 30 20

   * - Points
     - Median
     - 95% CI
     - Versus 16 points
   * - 16
     - 195 µs
     - 191–199 µs
     - 1×
   * - 24
     - 1.17 ms
     - 1.15–1.19 ms
     - 6.0×
   * - 32
     - 4.47 ms
     - 4.39–4.55 ms
     - 22.9×
   * - 48
     - 25.8 ms
     - 25.5–26.2 ms
     - **132×**

Tripling the cloud costs about 132 times as much, which is close to a fourth-power
growth. This is the number to consult before widening ``window_size`` or
``subsample_max``: the cost is not linear in the window and a modest-looking
increase is not a modest increase in time.

Observer step
--------------

.. list-table::
   :header-rows: 1
   :widths: 45 25 30

   * - Operation
     - Median
     - 95% CI
   * - Step that runs the persistence pass
     - 1.60 ms
     - 1.55–1.65 ms
   * - Step skipped by the cadence
     - 8.08 µs
     - 7.67–8.51 µs
   * - ``h1_max_lifetime`` on a computed diagram
     - 1.80 ns
     - 1.75–1.85 ns
   * - ``PGBOEngine::compute`` (n=16)
     - 296 ns
     - 286–307 ns

**The shipped default computes on every step.** ``TCBOConfig::compute_every_n``
defaults to ``1``, so the cadence test is always satisfied and each step pays the
full 1.60 ms — an upper bound of roughly 625 steps per second for the observer.
A skipped step costs 8.08 µs, about 198 times less, so raising the cadence is the
lever: at ``compute_every_n = 8`` the amortised step falls to roughly 200 µs.

Reading a summary off an already-computed diagram is free by comparison —
``h1_max_lifetime`` is under two nanoseconds — so there is no reason to recompute
a diagram to re-read it.

Scope and limits
-----------------

These measure the crate's own arithmetic on a synthetic cloud. They do not
measure sensor acquisition, and they say nothing about whether the models mean
anything: as the crate's own documentation states, the outputs do not detect,
measure, or classify any biological state.

One figure in the first run of this suite was wrong and was corrected before
being recorded. A benchmark named for the cadence "skip" used the default
configuration, where ``compute_every_n = 1`` means no step is ever skipped; it
therefore reported the full persistence pass, 1.48 ms, as the cost of a skip.
Measuring the skip requires configuring a wider cadence, and the true figure is
8.08 µs — two orders of magnitude apart.
