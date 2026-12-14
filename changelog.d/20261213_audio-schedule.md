<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Personal Audio Schedule Strict Contracts and Solar Week Validation
-->

# Fixed (2026-12-13 — Personal audio schedule strict contracts and solar week validation)

- Hardened `SchedulePreferences` and `build_week()` in `src/fluctara/scheduling/audio_schedule.py` to enforce strict integer, boolean, string, wall-time, and finite paired coordinate inputs; reject unpaired or out-of-range coordinate overrides and non-boolean `include_brac`; ignore boolean and non-finite (`NaN`/`inf`) tracker readings during daily trend aggregation; and normalise legacy stored rule payloads (including `rules: null` and retired keys) in `AudioScheduleStore.get()`.
- Completed remaining docstrings across `fluctara.scheduling.audio_schedule` and `tests/integration/test_audio_schedule.py`, replaced `monkeypatch` with pure-stdlib environment management, raised `audio_schedule.py` scoped coverage from 94% to 100% dual-environment statement and branch coverage, and updated `docs/manual/api/audio-schedule.md` and `docs/sphinx/api/audio-schedule.rst` with SPDX headers, heading parity, and Sphinx `automodule` coverage.
