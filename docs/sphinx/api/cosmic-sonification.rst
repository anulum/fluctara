.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — COSMIC Sonification Compiler

COSMIC Sonification Compiler
============================

The COSMIC sonification compiler turns a small, explicitly versioned dataset
into an auditionable sinusoidal representation. It is a representation tool,
not evidence that a source affects sound, a person, biology, or any physical
system. Compilation stores nothing and performs no physical output.

Contract
--------

``SonificationCompileRequest`` binds all inputs needed to reproduce one build:

* a dataset identity and version;
* complete embedded :class:`~fluctara.cosmic.provenance.CosmicRecord`
  snapshots;
* two to 256 strictly ordered points, each linked to one or more embedded
  source-record IDs, with explicit missing values and optional numeric
  uncertainty;
* one pitch mapping and optional amplitude and stereo-pan mappings;
* declared input/output ranges, linear or base-10 scaling, outlier and
  missingness policy, uncertainty treatment, sample rate and frames per point;
* an offset-aware compilation instant and a reject-or-label staleness policy;
* exact compiler and renderer versions.

Input and output bounds are part of the contract. Frequency stays between 80
and 1,000 Hz, peak linear amplitude at or below 0.25, and pan between -1 and
+1. The frame budget is 1,500,000. Missing values may create an explicitly
silent point or hold the previous value; a first missing value cannot silently
invent that previous value. An entirely silent audition is rejected.

Rendering and quality
---------------------

Rust owns the phase-continuous renderer and the Python implementation is a
supported deterministic fallback. Adjacent control points are linearly
interpolated, while a raised-cosine session envelope removes abrupt starts and
stops. Exact asset reproducibility is asserted for the same request, renderer
backend and version; the backend identity is therefore included in the
passport and receipt rather than hidden.

Every successful build passes the v2 Audio Quality Kernel. The archive binds
the frame-major PCM, 24-bit WAVE, quality receipt, sonification IR, mapping
passport, build receipt and accessible text transcript by SHA-256. The quality
receipt is objective signal evidence only; it does not establish audibility,
hearing safety, efficacy, standards conformance, release approval or sale.

API
---

``GET /api/v1/cosmic/sonification/schema`` returns the runtime request and IR
schemas. ``POST /api/v1/cosmic/sonification/compile`` is authenticated and
returns a deterministic ZIP with:

* ``audition.wav``;
* ``audition_transcript.txt``;
* ``sonification_ir.json``;
* ``mapping_passport.json``;
* ``quality_receipt.json``; and
* ``build_receipt.json``.

The response never autoplays. A consuming interface must provide labelled
play/pause and seek controls and retain the included transcript and
representation-only boundary.

Python API
----------

.. automodule:: fluctara.cosmic.sonification
   :members:
   :undoc-members:
   :show-inheritance:
