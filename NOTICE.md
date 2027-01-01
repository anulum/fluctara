<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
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

## Sphinx Cross-Reference Inventories

The reference build uses unmodified indexes of public names and links.
Each publisher's licence applies to its own index. The licence texts are in
`LICENSES/`.

| Material | Source and holder | Licence | Files |
|----------|-------------------|---------|-------|
| [Python inventory](https://docs.python.org/3/objects.inv) | [Python](https://docs.python.org/3/license.html), © 2001 Python Software Foundation. All Rights Reserved. | PSF-2.0 | `docs/sphinx/_intersphinx/python.inv` |
| [NumPy inventory](https://numpy.org/doc/stable/objects.inv) | [NumPy](https://numpy.org/doc/stable/license.html), © 2005–2025 NumPy Developers | BSD-3-Clause | `docs/sphinx/_intersphinx/numpy.inv` |
| [FastAPI inventory](https://fastapi.tiangolo.com/objects.inv) | [FastAPI](https://github.com/fastapi/fastapi/blob/master/LICENSE), © 2018 Sebastián Ramírez | MIT | `docs/sphinx/_intersphinx/fastapi.inv` |
| [SQLAlchemy inventory](https://docs.sqlalchemy.org/en/20/objects.inv) | [SQLAlchemy](https://docs.sqlalchemy.org/en/20/copyright.html), © 2005–2026 Michael Bayer and contributors | MIT | `docs/sphinx/_intersphinx/sqlalchemy.inv` |

## Adapted Data and Fonts

The repository contains the following material by others, each under its own
licence. `REUSE.toml` records the licence of every file, `LICENSES/` holds the
licence texts, and Fluctara's changes are its own work.

| Material | Source and holder | Licence | Files |
|----------|-------------------|---------|-------|
| Female and male reference organs, simplified and reoriented | [HuBMAP 3D Reference Organ Set for Female](https://doi.org/10.48539/HBM637.DWBM.744) and [for Male](https://doi.org/10.48539/HBM833.WZWN.425), v1.10, © 2026 Kristen Browne and Heidi Schlehlein, HuBMAP | CC-BY-4.0 | `docs/site/js/sensory-female-data.js`, `docs/site/js/sensory-male-data.js`, `docs/site/js/atlas-body.js`, `docs/site/js/atlas-body-sections.js`, `docs/site/human-holonomic-atlas/body.html`, `docs/site/human-holonomic-atlas/offline/body.html.txt`, `scripts/atlas/body.html`, `scripts/atlas/body-sections.json`, `docs/site/human-holonomic-atlas/index.html`, `scripts/atlas/index.html` |
| Organs, vessels and limbs, selected and simplified | [BodyParts3D](https://dbarchive.biosciencedbc.jp/data/bodyparts3d/LATEST/README_e.html), © The Database Center for Life Science | CC-BY-4.0 | `docs/site/js/sensory-body-data.js`, `docs/site/js/sensory-head-data.js`, `docs/site/js/sensory-limbs-data.js`, `docs/site/js/sensory-peripheral-data.js`, `docs/site/js/sensory-thorax-data.js` |
| Peripheral nerve curves, selected and fitted to the skin | [Z-Anatomy](https://github.com/Z-Anatomy/Models-of-human-anatomy), Kousaku Okubo, Gauthier Kervyn, Marcin Zielinski and Lluis Vinent, derived from BodyParts3D | CC-BY-SA-4.0 | `docs/site/js/sensory-nerves-data.js` |
| Forearm sections, cropped, quantised and coloured | [Alvar v17.0.0](https://doi.org/10.5281/zenodo.14901199), © 2025 Otto Kangasmaa, based on Alvar © 2018 Ilkka Laakso and Tuukka Lehtinen | CC-BY-SA-4.0 | `docs/site/js/atlas-index.js`, `docs/site/human-holonomic-atlas/index.html`, `scripts/atlas/atlas.js`, `scripts/atlas/index.html` |
| Tissue conductivity values | [O. Kangasmaa, I. Laakso and G. Schmid, Bioelectromagnetics (2025)](https://doi.org/10.1002/bem.22541) and [C. Aydinalp, S. Joof and T. Yilmaz, Diagnostics 11, 338 (2021)](https://doi.org/10.3390/diagnostics11020338) | CC-BY-4.0 | `docs/site/js/atlas-index.js`, `docs/site/human-holonomic-atlas/index.html`, `scripts/atlas/atlas.js`, `scripts/atlas/index.html` |
| Values for changing body conditions | [Morin et al. (2020)](https://doi.org/10.1038/s41598-020-73684-y) and [S. Ley et al. (2019)](https://doi.org/10.3390/s19071707) | CC-BY-4.0 | `docs/site/js/atlas-conditions.js`, `docs/site/human-holonomic-atlas/conditions.html`, `docs/site/human-holonomic-atlas/offline/conditions.html.txt`, `scripts/atlas/conditions.html` |
| Registration of the reference bodies | BodyParts3D and HuBMAP, as above | CC-BY-4.0 | `tests/fixtures/sensory/calibration-v1.json` |
| Audiowide font, extended Latin subset | © 2012 Brian J. Bonislawsky DBA Astigmatic (AOETI) | OFL-1.1 | `docs/site/fonts/audiowide-latin-ext.woff2` |
