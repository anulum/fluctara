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

Fluctara ships eight packs of 3D reference anatomy. The public sensory body map and the
Human Holonomic Atlas draw them, and `GET /api/v1/catalogue/anatomy/{pack}` serves the same
packs to the app. This card states where each pack comes from, what was done to it, what it
may be used for and what it cannot show.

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
| `nerves` | Z-Anatomy (Kousaku Okubo, Gauthier Kervyn, Marcin Zielinski, Lluis Vinent), itself derived from BodyParts3D | CC-BY-SA-4.0 | `scripts/build_sensory_nerves.py` | `JpcyOmiD2bzFG/JHuPwz22PbjxrJ/4k4LISYkx2tm+M=` |

The served digest is checked on every read by `fluctara.sensory_atlas.reference_pack`, which
returns 503 rather than a changed pack. Each builder refuses a source file whose SHA-256
differs from the digest it pins, so a pack can only be rebuilt from the exact release named
above. The source archives are not stored in either repository.

## Processing

Each builder selects the structures the atlas shows, regroups them into display layers,
simplifies the meshes, quantises coordinates to 16-bit integers and assigns display colours.
The HuBMAP packs are also reoriented; the limb pack mirrors the arm and neck from one side,
fits layers to the skin and draws the leg guides as illustrative centre lines. The nerve pack
takes only selected peripheral curves from the Z-Anatomy release and quantises them like the
other packs; the builder does not change the source project. The transverse sections in the atlas come from the two original HuBMAP models, not from the
simplified meshes. `scripts/build_sensory_sections.py` cuts 39 structures every 10 mm,
simplifies each outline within 1 mm and rounds it to whole millimetres.
`scripts/build_atlas_figure.py` draws the two bodies on the atlas overview from those sections. Every pack carries its attribution lines, which the
served payload repeats in its metadata line.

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
