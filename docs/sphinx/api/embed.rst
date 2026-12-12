.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Embeddable Regulation SDK

Embeddable Regulation SDK
==========================

``fluctara.embed`` is an in-process, Python-only regulation interface for a
host application that supplies biometric coherence. It needs no Fluctara HTTP
server, database, or device connection. It returns a proposed entrainment
beat; the host owns signal acquisition, consent, audio rendering, output
limits, stop controls, and lifecycle. This interface alone does not qualify a
device, establish a clinical indication, or authorise treatment.

Feed a reading
--------------

.. code-block:: python

   from fluctara.embed import BiometricReading, RegulationSession

   session = RegulationSession(base_beat_hz=10.0, target_coherence=0.6)
   decision = session.observe(BiometricReading(coherence=0.35))
   print(decision.target_beat_hz, decision.adjusted, decision.rationale)

The host supplies a normalised coherence value in ``[0, 1]``; out-of-range
values raise ``ValueError``. The optional ``BiometricReading.timestamp`` is
informational. Regulation cadence uses the controller's monotonic clock and
``min_interval_s`` (5 seconds by default), so a reading inside that interval
returns ``adjusted=False`` and holds the beat. The first reading can adjust
immediately. ``RegulationDecision`` contains ``target_beat_hz``, the effective
``delta_hz``, source ``coherence``, ``adjusted``, band-boundary flags, and a
human-readable ``rationale``.

Biometric and rule-driven shifts are clamped to the controller's 0.5–40 Hz
beat band. The host must still validate the complete audio/device output,
volume, permissions, and stop behaviour; the SDK returns a number, not an audio
stream or a safety certification.

Other session operations
------------------------

``observe_stream(channels, sample_rate)`` accepts equal-rate EEG samples as one
sequence or NumPy array per channel, conditions them through ``fluctara.normalisation``, derives a
quality-weighted phase-coherence estimate, and then calls ``observe``. This
path imports SciPy and the normalisation layer lazily; hosts that
supply coherence directly need not invoke it. The host remains responsible
for acquisition quality, sample-rate provenance, and whether EEG-derived
coherence is appropriate for its use.

``apply_protocol_shift(delta_hz)`` applies a rule-driven beat shift within the
same band and returns a decision with ``coherence=None``. ``guidance(model)``
delegates to ``DoseResponseAdvisor`` and returns prior-labelled advisories
for an unfitted ``DoseResponseModel``; these are not individual efficacy
predictions. ``recent(n)`` returns up to the last ``n`` decisions, oldest
first, from a bounded in-memory history (200 decisions). ``reset()`` clears
the controller and that history and returns to the baseline beat.

There is no public ``snapshot()`` or ``restore()`` contract. After process
restart, construct a fresh session and re-establish host authority before
output. Do not persist private controller fields or assume that replaying
decision history restores PID state. The separate :doc:`privacy-sovereign
edge runtime <edge_runtime>` has its own signed-package, custody, and
stop-control contract; this lightweight SDK does not inherit those
guarantees.
