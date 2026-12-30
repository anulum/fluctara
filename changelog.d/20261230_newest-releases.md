<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Newest releases of the dependencies
-->

# Changed (2026-12-30 — newest releases of the dependencies)

- Move FastAPI to 0.170.6. It no longer repeats the values of a request parameter
  whose list type has a name of its own, and reads such a name in the return type
  of a stream.
- Move boto3-stubs to 1.45.10 and types-jsonschema to 4.26.0.20261230 (type
  check only).
