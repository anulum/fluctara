<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Replay Readers Changelog Fragment
-->

# Fixed (2026-12-13 — Replay readers)

- Hardened `fluctara.replay.edf.EdfReader` and `fluctara.replay.wfdb.WfdbReader` to validate EDF/WFDB header invariants (`header_bytes`, signal count, record/sample count, finite positive duration/sample rate, positive `samples_per_record`, finite physical ranges and gains), reject multi-file WFDB headers with `NotImplementedError`, reject out-of-range or boolean channel indices and boolean window bounds with `ValueError`, and fail closed with `ValueError` on truncated `.dat` sample payloads.
- Documented all public and private symbols and unit tests across `src/fluctara/replay/{edf,wfdb}.py` and `tests/unit/test_replay_{edf,wfdb}.py`, replaced the NumPy `memmap` global override in `test_replay_edf.py` with direct weakref observation, and updated the acquisition manual and Sphinx API reference in parity.
