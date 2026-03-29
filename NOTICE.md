<!--
SPDX-License-Identifier: AGPL-3.0-or-later | Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Third-Party Notices
-->

# Third-Party Notices

Fluctara includes or depends on the following open-source software:

## Rust Crates

| Crate | License | Usage |
|-------|---------|-------|
| serde | MIT/Apache-2.0 | Serialisation |
| serde_json | MIT/Apache-2.0 | JSON parsing |
| thiserror | MIT/Apache-2.0 | Error handling |
| num-complex | MIT/Apache-2.0 | Complex arithmetic |
| ndarray | MIT/Apache-2.0 | N-dimensional arrays |
| rand | MIT/Apache-2.0 | Random number generation |
| parking_lot | MIT/Apache-2.0 | Synchronisation primitives |
| pyo3 | MIT/Apache-2.0 | Python FFI bindings |
| criterion | MIT/Apache-2.0 | Benchmarking (dev only) |

## Python Packages

| Package | License | Usage |
|---------|---------|-------|
| FastAPI | MIT | HTTP/WebSocket API framework |
| uvicorn | BSD-3 | ASGI server |
| Pydantic | MIT | Data validation |
| NumPy | BSD-3 | Numerical computation |
| SQLAlchemy | MIT | ORM / database |
| Alembic | MIT | Database migrations |
| structlog | MIT/Apache-2.0 | Structured logging |

All dependencies are dynamically linked or imported at runtime. No
third-party source code is vendored in this repository.
