Contract Types Performance
===========================

Canonical JSON and its digest sit on the evidence path: a receipt is only
comparable if two producers canonicalise identically, and every comparison pays
this cost. Figures are Criterion medians with 95% confidence intervals, measured
on an 11th Gen Intel Core i5-11600K @ 3.90 GHz, rustc 1.98.1, release with LTO.

Canonicalisation and digest
----------------------------

.. list-table::
   :header-rows: 1
   :widths: 34 22 22 22

   * - Document
     - Canonical JSON
     - Canonical + SHA-256
     - Digest share
   * - 8 measurement rows
     - 4.94 µs
     - 7.14 µs
     - 31%
   * - 128 measurement rows
     - 95.4 µs
     - 108 µs
     - 12%

Sixteen times the rows costs about nineteen times the time, so the cost is
carried by the document and is close to linear in it. **Canonicalisation
dominates, not hashing** — at 128 rows the SHA-256 pass is 12% of the total, so
a receipt path that felt slow would be spending its time in serialisation.

Cheap arithmetic
-----------------

.. list-table::
   :header-rows: 1
   :widths: 45 25 30

   * - Operation
     - Median
     - 95% CI
   * - ``TickPeriod::delta_ns``
     - 4.74 ns
     - 4.72–4.77 ns
   * - ``elapsed_ticks``, monotonic
     - 679 ps
     - 672–686 ps
   * - ``elapsed_ticks``, counter wrapped
     - 939 ps
     - 926–955 ps
   * - ``clamp_score``, finite input
     - 887 ps
     - 881–894 ps
   * - ``clamp_score``, NaN input
     - 715 ps
     - 711–718 ps

The wrap branch costs about 38% more than the monotonic one, which is the only
material difference among these.

Scope and limits
-----------------

**The NaN figure excludes logging.** ``clamp_score`` emits ``log::warn!`` on a
non-finite input, and no logger is installed in a benchmark process, so the macro
compiles to a level check that fails. It reads as *cheaper* than the finite path
for that reason alone. Under a configured sink — formatting a message with a
float, then writing it — a run that feeds NaN repeatedly would cost far more than
this table suggests. Treat 715 ps as the arithmetic, not as the cost of the
event.

These measure the crate's own serialisation and arithmetic on a synthetic
document. They do not measure transport, storage, or agreement between two
independent canonicalisers — which is a correctness question, not a performance
one, and is not answered here.
