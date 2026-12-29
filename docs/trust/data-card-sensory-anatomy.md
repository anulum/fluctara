<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Data card: sensory reference anatomy
-->

# Data card: sensory reference anatomy

Fluctara serves eight packs of 3D reference anatomy at
`GET /api/v1/catalogue/anatomy/{pack}`. Sensory and Devices use six. The thorax view
loads `thorax`. The whole BodyParts3D view adds `head`, `nerves` and `body`. Selecting
a HuBMAP reference loads `female` or `male`. The API keeps `peripheral` and `limbs` for
earlier clients. The Human Holonomic Atlas overview uses sections cut from the two
original HuBMAP models.

Fluctara ships no trained model. The seven `.onnx` files under `tests/fixtures/generative/`
are small hand-built graphs that test how the model loader refuses malformed input; they
were not trained on any data, so no model card applies.

## Packs

| Pack | Source | Licence | Builder | SHA-256 of the served pack (base64) |
| --- | --- | --- | --- | --- |
| `female` | HuBMAP 3D Reference Organ Set for Female, v1.10, Kristen Browne and Heidi Schlehlein, [doi:10.48539/HBM637.DWBM.744](https://doi.org/10.48539/HBM637.DWBM.744) | CC-BY-4.0 | `scripts/build_sensory_hra.py` | `baDrIiK4Y4y7eHpRYPM/qITNqhMOijrGphrOfqQSvXE=` |
| `male` | HuBMAP 3D Reference Organ Set for Male, v1.10, Kristen Browne and Heidi Schlehlein, [doi:10.48539/HBM833.WZWN.425](https://doi.org/10.48539/HBM833.WZWN.425) | CC-BY-4.0 | `scripts/build_sensory_hra.py` | `2mQMWRddzptBNb3c4xGVAdzruoKw4xOInk6DcWLA2Qk=` |
| `body` | BodyParts3D, The Database Center for Life Science | CC-BY-4.0 | `scripts/build_sensory_thorax.py` | `+BP6eOM0BkXipWC2eWbnwmv3WO+yOxCz5qxTy5rsj88=` |
| `thorax` | BodyParts3D, The Database Center for Life Science | CC-BY-4.0 | `scripts/build_sensory_thorax.py` | `XpabKG5MVLAMwV4VhCVyZA84N+tVxeRSYxKakPraCTs=` |
| `head` | BodyParts3D, The Database Center for Life Science | CC-BY-4.0 | `scripts/build_sensory_thorax.py` | `TcgNBoe4lFyQnh7F9eD6AoqbVqKq2wk09gNBlB8N26k=` |
| `peripheral` | BodyParts3D 4.3 art_file export, The Database Center for Life Science | CC-BY-4.0 | `scripts/build_sensory_peripheral.py` | `x9rU7uhwx5+geUIdrPrMiXD83pBimfx1bTchME28bQg=` |
| `limbs` | BodyParts3D, The Database Center for Life Science | CC-BY-4.0 | `scripts/build_sensory_limbs.py` | `UrDKg//MtTf09Oe/6+5vqWzauLglTLplET3M9h+3HsE=` |
| `nerves` | [BodyParts3D](https://dbarchive.biosciencedbc.jp/en/bodyparts3d/lic.html), The Database Center for Life Science, and [Z-Anatomy](https://github.com/Z-Anatomy/Models-of-human-anatomy) (Kousaku Okubo, Gauthier Kervyn, Marcin Zielinski, Lluis Vinent), itself derived from BodyParts3D | CC-BY-SA-4.0 | `scripts/build_sensory_nerves.py` | `JpcyOmiD2bzFG/JHuPwz22PbjxrJ/4k4LISYkx2tm+M=` |

`fluctara.sensory_atlas.reference_pack` checks the SHA-256 of the metadata and geometry
together before caching a successful read. Subsequent requests can reuse those bytes.
If a file is missing, malformed or has the wrong digest, the endpoint returns HTTP 503
with `Cache-Control: no-store`. A later request can retry. The builders check the source
archives against their pinned digests. Both repositories keep the archives out of Git.

## Processing

The builders select structures, group them into layers, simplify surfaces, quantise
coordinates to 16-bit integers and assign display colours. The HuBMAP packs also change
orientation. The first line of each API response includes the pack's credits.

### Peripheral nerves

The older `limbs` pack mirrors the arm and neck, fits layers to the skin and uses
illustrative centre lines for the legs. The current `nerves` builder keeps its first
eight fitted BodyParts3D layers for the left arm, neck and trunk. It tessellates
selected curves from the original Z-Anatomy project and fits six right arm layers
and six leg layers to the BodyParts3D surface. The source pairs are symmetric.
These references cannot establish an individual's left–right differences.

**Body outline** draws the reference skin behind the selected nerves for orientation.
It adds no layer to the selection. **Inspect depth** hides the outline and samples
only the enabled structures. The arrows on the map show how signals flow through a
feedback loop. They do not describe nerve trajectories.

### Atlas overview

`scripts/build_sensory_sections.py` cuts 39 structures from the original HuBMAP
models at 10 mm intervals, simplifies each outline within 1 mm and rounds it to whole
millimetres. `scripts/build_atlas_figure.py` draws both bodies at the same scale and
aligns them at the feet. It computes shading from the frontmost intersection with the
skin in each column of each section. The shading is a visual aid. The original
vector outlines link to the structure cards even when the browser cannot decode
the lighting data. Each model's label links to its source record.

## Intended use

- Showing where a sensor or an output device sits on the body, and which pathway a closed
  loop follows, in the sensory body map, the atlas and the app.
- Teaching gross anatomy at the level of reference organ sets.

## Not intended for, and limits

- No diagnosis, treatment planning, surgical guidance or measurement of a person. The packs
  are reference bodies, not any user's anatomy; simplification removes detail and
  quantisation rounds every coordinate, so surfaces are approximate.
- The female and male packs are single adult reference specimens; they do not represent
  variation in age, size, sex characteristics or anatomy.
- Illustrative elements, such as the leg guides, are drawn for orientation and are not
  measured anatomy.

## Licence obligations

Redistribution must keep the attribution lines shipped with each pack. The `nerves` pack is
licensed CC-BY-SA-4.0: adaptations of that pack must be shared under the same licence. The
licences are recorded per file in `REUSE.toml` and their texts are in `LICENSES/`.
