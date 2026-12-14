.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Acquisition provenance and quality

Acquisition provenance and quality
==================================

The read-only acquisition sidecar assesses canonical signal frames; it does
not qualify hardware, persist samples, expose a live quality UI or authorise
closed-loop output. See the `acquisition manual
<../../manual/api/acquisition/>`_ for the adapter matrix, privacy flow,
fixture provenance, offline EDF/WFDB reader validation contracts and current
limitations.

Offline replay uses :class:`fluctara.replay.edf.EdfReader` (16-bit EDF/EDF+;
24-bit BDF raises :class:`NotImplementedError`) and
:class:`fluctara.replay.wfdb.WfdbReader` (single-``.dat`` WFDB formats 16 and
212; mixed, unsupported, or multi-file records raise
:class:`NotImplementedError`). Both readers validate header invariants on open
(``n_signals >= 1``, finite positive rate/duration, non-negative record/sample
counts, matching EDF ``header_bytes``, positive ``samples_per_record``, finite
physical ranges and WFDB gains), reject negative, out-of-range, or boolean
channel indices and boolean window bounds with :class:`ValueError`, and reject
truncated sample payloads with :class:`ValueError`.

.. automodule:: fluctara.devices.acquisition
   :members:
   :undoc-members:

.. automodule:: fluctara.replay.edf
   :members:
   :undoc-members:

.. automodule:: fluctara.replay.wfdb
   :members:
   :undoc-members:
