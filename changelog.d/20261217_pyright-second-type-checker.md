<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Pyright as a second type checker
-->

# Added (2026-12-17 — Pyright as a second type checker)

- CI's mypy job now also runs Pyright 1.1.414 over `src/fluctara`, in standard mode, and preflight runs it too.
  - The configuration lives in `[tool.pyright]`.
  - Pyright and the optional coherence auditor it resolves come from a new hash-locked set, `requirements-ci-pyright-py3.14.txt`.
- Getting to zero errors took 266 fixes. None changes behaviour, and no suppression comment was added:
  - Optional imports are declared for type checkers through `TYPE_CHECKING`: the engine, pylsl, Prometheus, OpenTelemetry, BrainFlow, Bleak, Sentry, Redis and others.
  - Protocol methods get stub bodies.
  - Narrowing is made explicit where library annotations are incomplete.
- Three small robustness fixes came out of it:
  - The audio admission answers 429 instead of risking a NameError.
  - The password-breach check and the S3 recovery export import their clients before the `try` whose handlers name them.
