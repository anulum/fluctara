.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Optical fNIRS and HD-DOT API

Optical fNIRS and HD-DOT
========================

**Modules:** ``src/fluctara/devices/optical/``, ``src/fluctara/research/bids_nirs.py``, ``src/fluctara/research/bids_nirs_validation.py``, ``src/fluctara/api/v1/optical.py``
**Prefix:** ``/api/v1/optical``

Non-invasive optical CW/TD-fNIRS and HD-DOT processing, lazy-``h5py`` SNIRF v1.1
HDF5 codecs, Lab Streaming Layer (LSL) local-runtime profiles, and BIDS-NIRS
v1.9.0 export. All hardware profiles carry ``ADAPTER_IMPLEMENTED_UNQUALIFIED``
until real bench qualification succeeds, and local LSL intake is refused under
the hosted production profile.

.. list-table::
   :header-rows: 1
   :widths: 10 30 22 38

   * - Method
     - Path
     - Access
     - Description
   * - GET
     - ``/api/v1/optical/profiles``
     - Authenticated reference
     - List non-invasive optical fNIRS and HD-DOT LSL profiles.
   * - POST
     - ``/api/v1/optical/mbll``
     - Authenticated + ``PUR-BIOMETRIC``
     - Run Modified Beer–Lambert Law conversion and optional short-separation scalp regression.
   * - POST
     - ``/api/v1/optical/bids-nirs-export``
     - Authenticated + ``PUR-BIOMETRIC`` + 1 export unit
     - Export consented optical recordings as a validated BIDS-NIRS v1.9.0 ZIP archive (HTTP 503 if ``h5py`` is absent).

.. automodule:: fluctara.devices.optical.prahl_hemoglobin_1999
   :members:

.. automodule:: fluctara.devices.optical.mbll
   :members: SHORT_SEPARATION_MAX_MM, MbllResult, compute_mbll, differential_pathlength_factor, extinction_coefficients, regress_short_separation

.. automodule:: fluctara.devices.optical.snirf_reader
   :members:

.. automodule:: fluctara.devices.optical.fnirs_lsl
   :members:

.. automodule:: fluctara.research.bids_nirs
   :members: BidsNirsRecording, export_bids_nirs_dataset

.. automodule:: fluctara.research.bids_nirs_validation
   :members:

.. automodule:: fluctara.api.v1.optical
   :members:
