<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Sensory body map contracts
-->

# Sensory body map

The Sensory page reads `window.FLUCTARA_BODY_MAP` from
[`sensory-data.js`](../docs/site/js/sensory-data.js). Its value is the JSON
object inside the `Object.freeze` call. The [body map schema](fluctara.body-map.v1.schema.json)
covers the catalogue projection, device guide, body sites, placements,
feedback loops and illustrative scenarios. It references five other Draft
2020-12 schemas. Keep all six files from the same checkout together.

| Property | Contract | Contents |
| --- | --- | --- |
| `loop_choreography` | [Feedback routes](fluctara.loop-choreography.v1.schema.json) | Paths to and from each decision node, timing and captions |
| `layers` | [Anatomical layers](fluctara.sensory-layers.v1.schema.json) | Front and back geometry for each figure and system |
| `insets` | [Regional views](fluctara.sensory-insets.v1.schema.json) | Detail plates, labels and planned regional sites |
| `ecosystem` | [Hardware reference](fluctara.sensory-ecosystem.v1.schema.json) | Manufacturers, access tiers and supported or proposed modalities |
| `lab` | [Sensory laboratory](fluctara.sensory-lab.v1.schema.json) | Simulator, cranial views, device evidence, rig rules and limits |

## Reading a route

Resolve `from` and any `secondary_from` by interface ID. Each source has
direction `measures`. Resolve `to` and any `secondary_to` the same way with
direction `acts`. A missing secondary endpoint means the loop has no such
branch. A null slot or latency is an explicit controller value. The diagram
has three labelled steps. Stage 0 segments lead to the decision node and
stage 2 segments travel to the outputs.

Use the figure, proportion and available view to select a path. Marker
positions use the map's SVG coordinates. The interface's `pos` is the
fallback when `pos_by_figure` is absent. The two coordinates `x2` and
`y2` describe a second marker together. The diagrams show reference
placements. Personal placement files use the separate
[calibration contract](fluctara.sensory-calibration.v1.schema.json).

Measurement segments come first. Read them in the order of the loop's
`from` and, when visible, `secondary_from` sites. Each starts at the nearest
grid point to its marker and ends at the nearest grid point to the port.
Grid spacing is four SVG units. On narrow screens the paths approach the
controller at separate ports. The anatomical endpoints stay in place.

For Breath Pacer, the belt and acoustic detector are alternative inputs.
The map draws both paths and highlights the selected one. Each illustrated
beat starts on a single path. A secondary output, such as the audio
branch of the heart-rate loop, still accompanies the primary output.

## Reading a rig plan

The configurator accepts up to six components. A catalogue item's
`site_ids` place it on the map. Only its `loop_site_ids` can complete a
pathway, and an empty list deliberately enables no pathway. Runtime
components use their own `site_ids`. Planned entries remain visible in
the selection and file preview. Only implemented entries count towards
the route.

In `lab.rig_builder.loop_rules`, either source can satisfy the input.
The plan must include every listed target. For example, the RSA path
requires both the tactile output and wired audio. Selecting Bluetooth
alone cannot satisfy the wired requirement. The somatic screen remains
a separate check in the app even when the components match.

The microphone option represents local breath phase. The preview lists
an illustrative phase file and never requests microphone access. The
page neither creates recordings nor starts a session.

## Reading a qualification entry

A `works_today` label on a catalogue device indicates an implemented
adapter. Check the qualification entry separately for hardware evidence.
The laboratory dossier is a public summary. Its `schema` field identifies
the measure qualification contract it refers to. The summary cannot
substitute for a [qualification record](fluctara.measure-qualification.v1.schema.json).

For a physical adapter, read the stage and the dossier together.

| Stage | Bench state | What the page can show |
| --- | --- | --- |
| 1 | `awaiting_physical_unit` | Adapter available |
| 2 | `unit_received` | Receipt date |
| 3 | `record_published` | Published record awaiting qualification |
| 4 | `verified` | Record link, digest and reported bench values |

A saved import stays at stage 1 or 2. Simulated signals, disabled connections
and planned adapters remain at stage 0. Only a verified dossier can carry
measured values. A missing metric is distinct from zero. Compare any supplied
values with the limits for the device category. The receipt date and the
record URL come from the guide entry with the same device identifier.

The publisher uses one record mapping for the guide, the laboratory and the
page notice. Use the same `records` argument for `build` and `check` when
rendering a separate catalogue. The default is the project's published
record registry. Validation checks the local metadata and the format of
the evidence digest. It does not fetch or authenticate an external report.

The scenarios and pulse timings illustrate the display. They contain no
live measurements or device commands.

## Offline validation

The schema identifiers are stable reference keys. Register the local
documents before validating so the resolver needs no network access.
The following example runs from the repository root with the Python
development dependencies.

```python
import json
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

names = (
    "body-map",
    "loop-choreography",
    "sensory-layers",
    "sensory-insets",
    "sensory-ecosystem",
    "sensory-lab",
)
schemas = [
    json.loads(Path(f"schemas/fluctara.{name}.v1.schema.json").read_bytes()) for name in names
]
for schema in schemas:
    Draft202012Validator.check_schema(schema)
registry = Registry().with_resources(
    (schema["$id"], Resource.from_contents(schema)) for schema in schemas
)
source = Path("docs/site/js/sensory-data.js").read_text(encoding="utf-8")
_, marker, tail = source.partition("window.FLUCTARA_BODY_MAP = Object.freeze(")
assert marker
payload, end = json.JSONDecoder().raw_decode(tail)
assert tail[end:].startswith(");")
Draft202012Validator(schemas[0], registry=registry).validate(payload)
```

JSON Schema checks document structure and local constraints. The generator
also checks relationships to the catalogue, controller bindings and
placement geometry. To compare the shipped map with the generator and
exercise the rejection cases, run the following tests.

```bash
python -m pytest -q tests/unit/test_sensory_body_map_schema.py \
    tests/unit/test_public_sensory_site.py tests/unit/test_public_sensory_lab.py
```
