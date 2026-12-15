<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Dependency floors and typing objects for Python 3.14
-->

# Changed (2026-12-15 — dependency floors and typing objects for Python 3.14)

- The lowest supported pydantic is 2.12.1, NumPy 2.3.2 and SQLAlchemy 2.0.41:
  the first releases that install and run on CPython 3.14. pydantic 2.10 needs
  a pydantic-core that does not build for 3.14 and 2.12.0 cannot build one of
  the models; NumPy 1.26 does not build for 3.14; SQLAlchemy before 2.0.31
  fails on import and before 2.0.41 cannot build the mapped models.
- Public type aliases (`FrameEnvelope`, `ActuationContract`,
  `ActiveSensingContract`, `ParameterValue`, `ParameterPoint`,
  `ChannelSamples`, `EvidenceValue`, `MessageClass`,
  `OptionalMailPurpose`) are `type` statements, and `BaseRepository` and
  `AccountState` declare their type parameters in the class header instead
  of subclassing `typing.Generic`; the module-level `TypeVar` objects `T`
  and `Result` they replaced are gone. Code that subscripts these names in
  annotations is unaffected.
