<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Registration data contracts
-->

# Local registration and motion data

The standalone JSON Schemas use Draft 2020-12. Open the local files
directly. Each identifier is stable and all references resolve inside the
same document. The scripts and schemas live in the source checkout.
Neither the scripts nor the viewers upload scans or fetch schema definitions.

## Data flow

| Input contract | Producer | Output contract | Local consumer |
| --- | --- | --- | --- |
| Whole body reference or local OBJ | Sensory or Devices, Save calibration | [Sensor placements](fluctara.sensory-calibration.v1.schema.json) | Load calibration on the same surface |
| [Rigid pairs](fluctara.registration.pairs.v1.schema.json) | `register_sensory_scan.py --pairs … --stability-json` | [Omission sensitivity](fluctara.registration.stability.v1.schema.json) | Review the aggregate alongside the exported OBJ |
| Paired CT label maps on one NIfTI grid | `compare_sensory_masks.py` | [Organ metrics](fluctara.sensory-mask-comparison.v1.schema.json) | Local JSON review |
| Same pair with selected organs | `compare_sensory_masks.py --surface-map NEW.html` | [Embedded surface map](fluctara.sensory-surface-map.v1.schema.json) | Atlas CT surface review |
| [Motion series](fluctara.motion.series.v1.schema.json) | `register_sensory_scan.py --motion-series …` | [Surface and optional volume](fluctara.motion.surface.v1.schema.json) | Atlas motion viewer for the series, interior viewer for reports with `interior` |
| [Motion series](fluctara.motion.series.v1.schema.json) and independent masks | `validate_sensory_motion.py` | [Mask comparison](fluctara.motion.validation.v1.schema.json) | Atlas phase mask comparison |
| [Cohort pairs](fluctara.motion.pairs.v1.schema.json) | `validate_sensory_cohort.py` | [Cohort report](fluctara.motion.cohort.v1.schema.json) | Atlas scan comparison with reference-based selection |
| [Declared pairs](fluctara.motion.pairs.v2.schema.json) | `validate_sensory_cohort.py` | [Declared report](fluctara.motion.cohort.v2.schema.json) | Atlas scan comparison with preselected fit landmarks |

The website and the Devices atlas use the same viewer filenames under
`human-holonomic-atlas/`. Open `motion.html`, `interior.html`,
`validation.html` or `cohort.html` as appropriate. Use a local report
from the matching producer. A viewer checks the data it displays.
Use UTF-8 for local imports. The five file viewers and sensor calibration
reader reject malformed UTF-8, JSON nesting deeper than 32 containers and
duplicate keys within an object, including equivalent Unicode escapes.
The same field can occur in different records. Rejection clears the report
or restores the synthetic example in the motion viewer. A refused calibration
leaves existing placements intact. For full structural validation use the
corresponding schema.

## CT mask review

Run the comparison locally with independently matched labels. Both
files must use the same grid and label convention. Repeat `--organ`
to include more than one organ. Use a new output filename.

```sh
python scripts/compare_sensory_masks.py reference.nii.gz candidate.nii.gz \
  --organ Liver --organ Heart --surface-map review-local.html
```

Supply separate files. Two paths to the same file, including hard links,
are rejected. For separate files the command warns on standard error if
the selected voxels of an organ match exactly. Other organs, storage
types and compression may differ. A perfect match can be genuine.
Confirm how both masks were obtained before interpreting the scores.
Add `--require-distinct-masks` to reject such matches for any selected
organ before writing either output. Distinct masks alone cannot
establish independent annotation.

Validate standard output against the organ metrics schema. For the map,
validate the JSON inside the HTML script element with ID `data`. The
two v1 contracts describe existing unversioned payloads. Select the
schema by output channel. Keep the HTML private because it contains
surface geometry even though the grid origin and intensities are absent.

The CT comparison scores centres of six-connected boundary voxels.
It takes the larger of two linearly interpolated 95th percentiles.
The motion comparison scores face midpoints and uses nearest ranks.
Keep these measurements separate even when both are in millimetres.

Each Base64 surface decodes to one through one million ten-byte records.
Read three unsigned 16-bit voxel indices followed by an unsigned 32-bit
zero-based index into the opposite surface, all little-endian. Multiply
the difference of the voxel index vectors by `basis` to recover the
physical displacement. The schema checks structure and encoding.
Check links and geometry after decoding. The atlas viewer checks the
linked distances against HD95 and Hausdorff values. It cannot prove
the links are optimal or recover full-volume Dice from boundary points.

Open `human-holonomic-atlas/review.html` to import the complete HTML
file. The viewer accepts up to 48 MiB, requires absolute basis entries
below 10,000 and absolute determinant above 1e-12, and limits Hausdorff
distance to 10,000 mm. These import limits are separate from the export
schema. Use the following command to check those limits before creating
the private map.

```sh
python scripts/compare_sensory_masks.py reference.nii.gz candidate.nii.gz \
  --organ Heart --organ Liver --surface-map review.html --check-viewer-limits
```

The 48 MiB budget covers the complete UTF-8 file, including the viewer
and all selected organs. If the check fails, the command exits with
status 2 without creating the requested map or printing metrics. For a
large file, select fewer organs per comparison. Omit the flag for a
standalone export outside these import limits. This check cannot verify
anatomical orientation or establish that both scans belong to one person.

## Check a registered scan before opening Sensory

Add `--check-viewer-frame` to a registration command to test the exported
surface against the Sensory viewer's scale and coverage rules. A failure
stops export before writing the OBJ or printing the measurement report.
For both OBJ files, positive X points left, Y towards the head and Z forwards.
Measure coordinates in millimetres. Use `--aligned` only for sources already in the same frame.

| Registered frame | Width (mm) | Height (mm) | Depth (mm) |
| --- | --- | --- | --- |
| Whole body | 200 to body height | 900 to 2500 | 100 to 650 |
| Regional or predicted phase | 100 to 1000 | 100 to 2500 | 100 to 650 |

Limits are inclusive. The viewer divides the height into 12 equal bands.
Each must contain a vertex of a nonzero-area skin triangle after decimal
rounding. A vertex on a boundary belongs to the higher band, with the top
endpoint included in the last band. Unused points do not count.

This optional check leaves small research exports available for separate
analysis. Passing it does not establish surface completeness, anatomical
accuracy or fitness for sensor placement. Regional views keep placement
disabled. Keep an existing calibration with its original scan file.

## Coordinates and independent checks

- Keep every original scan, landmark and derived file private. Verify subject
  identity, side, acquisition phase, physical spacing, units and point order
  before fitting. None can be inferred reliably from array shape.
- Rigid pairs contain a source and destination XYZ triple in millimetres.
  The source is the organ frame and the destination is the optical surface
  frame. Keep check pairs out of the fit. A separate omission analysis
  needs 5–64 fit pairs. The fit and check errors must meet the specified
  tolerance even if the omission analysis is disabled.
- Motion series use common OBJ axes (left, superior, anterior) in millimetres.
  Each two-digit phase key maps to the same landmarks in the same order.
  Reserve one-based check indices and leave at least four fit points.
  The reference phase must exist and differ from the target. Combined runs
  embed the earlier rigid summary in `reference_registration`. Only runs with
  `--stability-json` include full omission statistics there.
- Motion mask comparison uses a shared NIfTI grid. Each scored face is a visible
  label transition. The two directional means receive equal weight and
  HD95 takes the larger directional nearest-rank percentile. An image edge
  can truncate the observation. Report the excluded margin alongside results.
- Cohort input uses ordered rows within each pair. Fit 32 landmarks selected
  by geometry in the reference image and score the remainder in the target.
  `pose` retains a failed rigid fit with both metrics null. `bound` retains
  only rigid scores when the field could fold. Only `ok` contributes to the
  paired comparison. Reversing direction changes the selection and possibly
  the accepted cases. Record coverage and direction with every comparison.

## Bounding the continuous motion field

The motion exporter, mask comparison and landmark cohort share one fit.
They keep the 60 mm Gaussian width, ridge coefficient 0.05 and original
weights. The residual must have a global Lipschitz upper bound below one.
A rigid rotation preserves distance, so adding this residual cannot bring
two distinct points together. This test covers the continuous prediction.
It does not certify the rounded mesh, landmark correspondence or anatomy.

The first bound B is the square root of the largest eigenvalue of WᵀKW
divided by the Gaussian width. When B is inconclusive, the second check
uses coordinates and residuals scaled by that width. Outside the landmark
box padded by six widths, each term contributes at most its scaled weight
norm times 6 exp(−18) to the derivative norm.

Inside the box, start with cubes of side h = 0.5. Trilinear interpolation
is a convex combination of the eight corner Jacobians. Bound its spectral
norm by the largest corner norm. For the unit Gaussian feature map, the
squared norm of the derivative along i, i and a unit vector u is the
Gaussian sixth moment E[Xᵢ⁴ (X·u)²] = 3 + 12 uᵢ² ≤ 15 for X standard
normal. Thus the second derivative of the residual Jacobian along axis i
has operator norm at most √15 B. Successive linear interpolation costs
at most h²/8 times this bound per axis. Add 3√15 B h²/8 and a numerical
margin of 10⁻⁹ to the largest corner norm. The tail includes the same
margin. Floating point arithmetic is used throughout.

Subdivide unresolved cubes into eight children. An inconclusive tail,
a corner norm at least one or exhaustion of the 131072 vertex evaluation
budget leaves the fit rejected. No held-out observations select the grid,
the weights or the acceptance threshold. The surface report gives the
accepted bound. Comparisons should record the software revision because
newly resolved cases can change the set of paired scores.

## Repeating a phase mask comparison

Use a [private run receipt](fluctara.motion.validation-receipt.v1.schema.json)
to check an exact replay of the evaluated inputs and the phase report.
Run the first command with the measured masks already available. Retain
the receipt separately with the software revision and numerical environment.
Use a new output file for each command and check its exit status.

```sh
umask 077
set -C
: "${STUDY:?Set STUDY to a private directory outside the repository}"
set -- "$STUDY/series.json" --label 2 --hold-out 9 10 --margin-mm 3 \
  --reference "10=$STUDY/ref.nii" --target "50=$STUDY/target.nii"
python scripts/validate_sensory_motion.py "$@" --record-run > "$STUDY/run.json"
python scripts/validate_sensory_motion.py "$@" --verify-run "$STUDY/run.json" > "$STUDY/report.json"
```

Only the second command emits a viewer report. A mismatch or malformed
receipt stops output. Redirection can still create an empty file. Receipts
are UTF-8 JSON up to 1024 bytes. Keep them private because matching digests
can link repeated observations. This check does not establish study timing,
subject identity, independence of masks or prior selection of landmarks.
Use the separate cohort plan below for reference-only landmark planning.

Both SHA-256 values cover compact ASCII JSON with sorted object keys,
no extra whitespace, finite numbers and Python float rendering. The
report digest covers the standard validation object. The input digest
covers `reference`, `label`, `margin_mm`, `held_out` in supplied order,
`require_distinct_masks`, `masks` and `landmarks`. Each phase in `masks`
maps to its shape, decoded affine and lowercase SHA-256 of selected-label
voxels as a three-item array. Hash one byte per voxel (0 or 1), first
axis fastest. Each target in `landmarks` maps to the fit and held-out
arrays of reference/target XYZ pairs in source row order. Paths, compression,
other label values and unrequested phases are excluded. Different numerical
libraries may change the last digits of a score and prevent an exact replay.

## Participant separation and held-out landmarks

Use v2 for a study with one acquisition pair per declared participant.
Use one reference and target modality combination per report. Both fields
accept `optical`, `ct` or `mri`. An optical to MRI comparison requires
corresponding landmarks visible in both acquisitions. This command reads
paired XYZ measurements in millimetres. It cannot locate landmarks in raw
images or establish internal alignment from surface agreement.

1. Verify consent, identity, laterality, physical frames and correspondence
   locally. Record posture, respiratory phase and landmark uncertainty.
   Use separate batches when these conditions or modalities differ.
2. Set `schema` to `fluctara.motion.pairs.v2`, `unit` to `mm` and supply
   `reference_modality`, `target_modality` and 1–100 entries in `cases`.
   Each entry has `reference`, `target` and `fit_indices`. Each scan has
   an integer `subject` (1–100), an integer `acquisition` (1–200) and
   `points` (33–10000 distinct XYZ triples in corresponding row order).
   Use temporary batch codes. Keep the identity mapping outside the file.
3. Before inspecting target errors, freeze exactly 32 distinct zero-based
   row indices per pair. Fit both methods on those rows. Score all remaining
   rows, including extrapolations. Keep an independent record of the split.
4. Validate the input schema, then run the command. The command additionally
   checks matching subjects within pairs, uniqueness across pairs, unique
   acquisitions in either role, equal row counts and in-range indices.
   It rejects even a single repeated cloud, including identical stationary
   observations. Inspect these separately. A changed coordinate or a fresh
   code can evade duplicate detection. These checks cannot verify identity,
   selection timing, independence across files or independence from training.

The report includes modality direction, ordered counts, fit status and
error summaries. It omits codes, coordinates and indices. Keep reports
private because row order can still link them to source records.
For a v2 report use `fluctara.motion.cohort.v2.schema.json` in the
reproduction command below. The viewer accepts both versions.

### Record a split before collecting target landmarks

The optional [plan](fluctara.motion.plan.v1.schema.json) and
[receipt](fluctara.motion.plan-receipt.v1.schema.json) let a second operator
check for changes between planning and evaluation. Keep both private.
The receipt can link records across runs. It is neither a signature nor a
timestamp. Retain a separately controlled copy with the study protocol,
the software revision and a dated record of when the target was released.
Anyone able to replace both files can create a new matching pair.

1. Before accessing target coordinates, prepare `plan.json` with schema
   `fluctara.motion.plan.v1`. Follow the v2 pair rules above. Include the
   full ordered reference landmarks, both modality labels and the chosen
   fit indices. The target object must contain only `subject` and
   `acquisition`. A target point array, even an empty one, is invalid.
2. Use fresh private output paths. Store the resulting
   receipt separately before unblinding the target. Check the exit status.
   The receipt contains only the schema tag and one batch digest.
3. For evaluation use `fluctara.motion.pairs.v2` in `pairs.json` and add
   `points` to each target in matching row order. Supply the retained
   receipt with the second command. Only use the report on success.

```sh
umask 077
set -C
: "${STUDY:?Set STUDY to a private directory outside the repository}"
python scripts/validate_sensory_cohort.py --freeze-plan "$STUDY/plan.json" > "$STUDY/receipt.json"
# After independent retention and acquisition of the target landmarks
python scripts/validate_sensory_cohort.py --require-plan "$STUDY/receipt.json" \
  "$STUDY/pairs.json" > "$STUDY/cohort.json"
```

The commands assume the repository root as the working directory. Use
absolute paths in a private workspace for study files. Shell redirection
can leave an empty file on failure. Plan and pairs inputs are limited to
64 MiB each and receipts to 1024 bytes. Neither mode accepts legacy pairs.
Any mismatch stops the entire batch before fitting. The standard v2
report contains no receipt or verification flag. Record the invocation
and its successful exit separately. The reader cannot verify physical
identity, correctness of target row matching, independence between studies,
or the absence of earlier access to target observations.

For interoperability, hash the following stream with SHA-256. Use the
ASCII strings `fluctara.motion.plan.v1`, `mm`, reference modality and target
modality in that order, each terminated by a zero byte. Append each case
in file order. Write the reference subject, reference acquisition and
target acquisition as one unsigned byte each. The target subject must
equal the reference subject. Write the row count as an unsigned 16-bit
little-endian integer, then each reference XYZ triple in order as three
little-endian IEEE 754 binary64 values. Convert both signed zeros to
positive zero for hashing. Append one byte per row, 1 for fit and 0 for
held out. Changing the order of the fit index list alone has no effect.
Encode the digest in lowercase hexadecimal. The fixed interoperability
example is in `tests/unit/test_sensory_cohort.py`.

### Reproduce a completed study

The frozen plan intentionally leaves target measurements open. Once those
measurements are complete, retain a separate [run receipt](fluctara.motion.cohort-receipt.v1.schema.json)
for the exact pairs file and the resulting report. Both commands require
the original plan receipt. Keep the receipts, inputs and reports private.
Use the same private directory and shell settings as above.

```sh
python scripts/validate_sensory_cohort.py --require-plan "$STUDY/receipt.json" \
  --record-run "$STUDY/pairs.json" > "$STUDY/run.json"
# Retain run.json independently before reproducing the study.
python scripts/validate_sensory_cohort.py --require-plan "$STUDY/receipt.json" \
  --verify-run "$STUDY/run.json" "$STUDY/pairs.json" > "$STUDY/replayed.json"
```

Only open `replayed.json` in the cohort viewer after a successful exit.
A failed verification emits no report. The run receipt is limited to 1024
bytes. It contains two lowercase hexadecimal SHA-256 digests.

- `inputs_sha256` covers the exact pairs file bytes read for evaluation,
  including held-out targets and cases with rejected fits. A whitespace
  change or reordered fit index list requires a new run receipt even when
  the plan still matches.
- `report_sha256` covers the ASCII JSON report in the producer's field
  order, with Python's default JSON separators and no final newline.
  Retain the software revision and numerical environment. Rounding
  differences can change the digest.

A matching replay cannot prove who collected the measurements, when they
were collected or whether the two scans came from the same participant.
Replacing both the files and the receipts defeats the comparison.

### Large residuals

The per-axis limit of ±10000 mm applies to each coordinate before fitting.
The centroid-aligned rigid error is at most twice the cube diameter,
D = 40000 √3 mm. Both the source and target can be far from their
respective fit centroids. The Gaussian field can add another displacement.
For 32 fit rows its training residual matrix has Frobenius norm at most
√32 D. The Gaussian feature vector has norm one. With ridge 0.05 the
maximum singular gain is bounded by the maximum of s/(s² + 0.05), or
1/(2 √0.05). Thus the total error is below D (1 + √32 / (2 √0.05)),
which is below 1000000 mm. The cohort viewer uses this conservative ceiling
for all four distance statistics. It flags maxima above 40000 mm for review
without excluding them from the comparison. This is a data quality warning,
not a clinical threshold. Revisit the ceiling if fit size, kernel, coordinate
range or ridge changes.

## Repeated observations

The cohort reader rejects a repeated pair of landmark clouds anywhere in
one input, including pairs with reversed direction, reordered rows or a
different matching of the same two clouds. The JSON schema detects exact
duplicate cases. The command also checks both sets of coordinates after
numeric conversion in millimetres, without changing row order during fitting.
For a direction sensitivity check, run two separate reports and keep the
same case order. Do not pool those reports as independent participants.
In v1, cases sharing only one cloud remain possible, for example when comparing
several follow-up scans with one reference.

For phase comparisons, the command checks the selected label on the shared
grid against every earlier phase. Identical voxel membership produces a
warning on standard error even when file compression, data type or other
labels differ. A stationary mask may be genuine. Review acquisition records
before interpreting a zero distance. Use `--require-distinct-masks` to stop
without a JSON report on the first match when distinct masks are required.
Using the same file for two phases is always an error.

These checks use exact equality. Small edits, resampling or shared subjects
with different coordinates can escape detection. Verify subject grouping
and acquisition provenance independently. Local comparison digests never
enter the reports.

## Compatibility and reproducibility

Existing v1 documents keep their field names. Use finite JSON numbers.
The Python readers reject duplicate member names before decoding a point
array. Remove obsolete extra fields in rigid pair files and explicitly
convert verified units before import. Numeric strings and booleans are
invalid coordinates. A schema alone cannot detect repeated JSON keys once
a parser has discarded them, mismatched reference and target row counts,
repeated anatomical correspondences, degenerate fits or inconsistent
derived statistics. The commands perform the geometry checks.

From the repository root with the test dependencies and imaging extras
installed, run the following checks on generated data without personal files.

```sh
python -m pytest -q tests/unit/test_sensory_registration.py \
  tests/unit/test_sensory_motion.py tests/unit/test_sensory_motion_validation.py \
  tests/unit/test_sensory_cohort.py
```

To reproduce the cohort flow with local data, choose a fresh private output
directory. Keep a local record of the input hashes, software revision,
numeric library versions, acquisition geometry, point selection and direction.

```sh
python scripts/validate_sensory_cohort.py pairs.json > cohort.json
python - <<'PYTHON'
import json
from pathlib import Path
from jsonschema import Draft202012Validator

schema = json.loads(Path("schemas/fluctara.motion.cohort.v1.schema.json").read_bytes())
Draft202012Validator.check_schema(schema)
Draft202012Validator(schema).validate(json.loads(Path("cohort.json").read_bytes()))
PYTHON
```

Load the successful report in `cohort.html`. Check paired counts against
the status of every row. Model errors describe the supplied correspondences.
They do not validate individual nerve positions, stimulation parameters
or clinical sensor placement.

For an exact replay, preserve the Python and NumPy versions, BLAS backend,
thread count, input order and command arguments. Compare the output bytes
in that environment. Across environments, compare keys, row order, counts
and refusal states exactly before comparing individual distances. Record
the largest absolute difference in millimetres. For regression testing on
the same cohort, use an absolute tolerance of 1e-9 mm with zero relative
tolerance. This threshold measures numerical reproducibility only. Never
use it to override a rejected fit or infer anatomical accuracy.

## Reconstruct the whole-body sections

The sections lie in `scripts/atlas/body-sections.json`. This command checks
the file against its recorded digest, reads every outline and needs only
Python 3.12 or newer:

```bash
python scripts/atlas_sections.py
```

To cut the sections again, save the two HuBMAP v1.10 models under
`models/female.glb` and `models/male.glb`. `scripts/hubmap_models.py` holds
their addresses and digests, and the builder refuses any other file. It
needs NumPy, 616 MB for the models and no private scan. The builder writes
one file and prints its digest:

```bash
python -m scripts.build_sensory_sections models --output rebuilt.json
```

The first plane lies 10 mm below the top of the head, and the next ones
follow every 10 mm: 165 planes in the female and 182 in the male reference.
Every structure meets at least one plane. A plane cuts each triangle of the
original model, and the cuts of one structure join to outlines. An outline
closes where the surface is closed, and stays open where the model ends.
Points within 1 mm of the straight line between their neighbours are left
out, the outermost point on each side is kept, and all points are rounded to
whole millimetres. Outlines below 1 mm disappear. The two references are
independent. A gap between sections does not establish that tissue is absent.

The [v3 section schema](fluctara.sensory-sections.v3.schema.json) describes
the file. All distances are whole millimetres. `end` is the last height, in
tenths of a millimetre, that a section address may name. `atlasOnly` lists
the structures that the 3D body does not show. The binary stream is
base64-encoded gzip. It holds unsigned 16-bit words: the first half of the
stream is the low byte of every word, the second half is the high byte of
every word in the same order. Read the words in layer order, then plane
order:

1. The number of outlines in this plane. Zero is a valid number.
2. For each outline, twice the number of its points, plus one when the
   outline is closed.
3. For each point, the distance to the point before it: across the body
   first, then from back to front. The first point counts from the first
   point of the outline before it, and the very first one from zero. A
   distance `d` is stored as `2d`, or as `-2d - 1` when it is negative.

Copies saved before 24 December 2026 follow the
[v2 schema](fluctara.sensory-sections.v2.schema.json) and copies saved
before 23 December 2026 the [v1 schema](fluctara.sensory-sections.v1.schema.json).
Both store cells of a 4.5 mm grid with 253 columns and 120 rows in
centimetres, with 112 female and 123 male planes. Version 1 has no `version`,
and its stream holds the words in little-endian order. Each saved copy
contains the reader for its own stream.

The schema checks the outer structure, the numbers of planes, the
reference-specific layer order and canonical base64 syntax, including the
zero padding bits in the last quartet. It cannot decompress the stream or
prove anatomical correspondence. The unit tests additionally check the exact
end of the stream and compare the position of the 18 structures that both
have with the 3D body.

The website and the application load the sections as a script of their own
beside the page. The copy that a reader saves, and the offline archive,
carry them inside the page.

The page also accepts an address such as `body.html#structure/male/kidneys`.
It selects the structure in that reference and shows its card. The card
computes position, width and depth from the sections. Its texts about
measured values are part of the page and name the study, the licence and
the uncertainty. An unknown structure shows the heart.

The two bodies on the overview are drawn from the same sections by
`scripts/build_atlas_figure.py`. The synchronisation below writes them, and
its `--check` mode refuses an overview that differs from the sections.

The four research tools open with a synthetic example until the reader
opens a report. `scripts/build_atlas_examples.py` makes the examples of
three of them: it runs the exporters described here on two ellipsoids and
48 invented landmarks and writes the reports into the page sources. Run it
after a change of an exporter, then `python scripts/build_sensory_review.py`
and the synchronisation below. Its `--check` mode refuses a stale example.

After an intentional reference update, review both model digests and the
outlines, and record the new digest in `scripts/atlas_sections.py`. Run
`python scripts/sync_sensory_atlas.py --app ../fluctara-app` and then
`python -m tools.public_atlas_site` to refresh the two clients.

## Build and verify the offline atlas

Run from a trusted source checkout with Python 3.12 or newer. In a paired
checkout, pass the Devices atlas directory so the builder checks all eight
pages before writing the ZIP. To check the production export instead, use
the matching directory under `out/` in place of `public/`.

```sh
python scripts/build_sensory_atlas.py atlas.zip \
  --app-atlas ../fluctara-app/public/human-holonomic-atlas
python -m zipfile -t atlas.zip
```

Omit `--app-atlas` for a website-only build. This skips the cross-repository
comparison. The builder refuses to replace an existing file. Record the
printed SHA-256 digest with both revisions and the Python and zlib versions.
Unpack into an empty directory, keep the files together and open
`index.html`. The CT surface review opens directly from the index. Motion
links to the interior and mask tools, and the mask tool links to the CT pair
comparison. External citations still require internet access.

The builder inlines the stylesheet and script from the website, verifies
the content security policy hashes and checks navigation paths in both
directions. It packages only the listed HTML pages. It excludes scan data,
personal reports, calibration settings and the application backend.
Treat the archive as executable content and verify its digest against a
trusted build before opening it.

## Left and right surface consistency

For paired kidneys or lungs, supply each side independently. Do not mirror
an unobserved side. Positive X points to the person's anatomical left in
both OBJ frames. Measure the X centre of each surface by weighting each
triangle centroid by its area. Unreferenced vertices and zero-area faces
contribute no area. Both sides must have a usable surface. The left centre
must exceed the right centre by more than one five-decimal OBJ step
(0.00001 mm) plus a floating-point margin of 1e-9 mm. The margin avoids
rounding a one-step separation up to a passing result when the coordinate
origin changes. This is a numerical consistency check only.

The exporter checks source geometry, the registered reference frame and
the coordinates as written, including any predicted motion. The website
and Devices viewer repeat the check on import. If an import fails, the
current view remains available. Confirm orientation, phase and label
mapping against the original scan before trying another export. Do not
swap labels automatically. Cropping, incomplete masks and unusual anatomy
can make this check inconclusive. A single labelled side has no opposite
surface for comparison. Passing does not prove that labels are correct
or establish the location of an individual nerve.

Run the bilateral export checks from the repository root with the imaging
test dependencies installed.

```sh
python -m pytest -q tests/unit/test_sensory_registration.py \
  -k 'bilateral or swapped_pair or nifti_registration'
python -m pytest -q tests/e2e/test_public_sensory_page.py::test_registered_organ_surface
```

## Open a reference section from Sensory

The web and Devices viewers open `body.html#hra1/<reference>/<height>` in
a separate tab with opener access and referrer transmission disabled.
Only the HuBMAP female and male references support this action. The height
is an unsigned decimal integer in tenths of a millimetre from the top of
the selected reference skin. It comes from the original illustrative
landmark projected onto that reference mesh. Never substitute a personal
placement or an imported scan. Treat the fragment as visible to anyone
with access to the URL or browser history.

Validate the literal fragment, including the leading `#`, against the
[v1 link schema](fluctara.sensory-section-link.v1.schema.json). Do not decode,
trim or coerce it before validation. Only ASCII decimal digits are allowed.
Zero is written as `0`. The largest accepted integer is the last sampled
height in centimetres plus one 1.5 cm sampling interval, multiplied by 100
and rounded down. Female links accept 0 through 16664 and male links
accept 0 through 18314. These are navigation bounds. A valid fragment
does not prove that a sensor exists at that height or that the height
came from the stock mesh. Producers must always derive it from that mesh.

For example, `#hra1/female/4252` identifies a height of 425.2 mm. The
closest available section is 30 at 421.41 mm, displayed as 3.8 mm above
the original height. The strip cannot extend beyond its last sample.

The Atlas chooses the closest sampled plane by physical distance. In a tie
the earlier plane wins. The readout gives both heights and their separation.
Pink pointers on the projection edges and at the bottom of the section
strip mark the original height on the matching reference. The amber line
moves independently with the current plane. Heights outside the sampled
range are shown at the nearest end of the strip. The pointers disappear
for a different reference or an invalid link. They describe height only,
without inferring the side, depth or tissue of a measurement.
Invalid links fall back to the ordinary starting view. Changing the organ
or model in the Atlas does not change the originating tab. Return to
reference section restores the linked plane. This is a spatial reference
only and establishes no relationship between a sensor and an internal organ.

## Portable sensor calibration

Choose a whole body model, select a site and use Inspect depth and Place
on skin. Save calibration exports the adjusted markers as a local JSON file.
Use Load calibration on the same surface in Sensory or Devices. Keep this
file private. The identity can link two exports of the same scan. It does
not verify who the subject is. Regional scans have no inferred sites.

The [v1 calibration schema](fluctara.sensory-calibration.v1.schema.json)
uses the public anatomical IDs, including when the application uses a
different control name. Positions are XYZ triples in centimetres in the
viewer frame. Positive X points to anatomical left, positive Y down and
positive Z anterior. The viewer converts OBJ units and orientation before
placement. Do not apply these triples directly to source voxels or vertices.

Built-in identities are `bp3d-v1`, `female-v1` and `male-v1`. For a local
OBJ, hash the exact file bytes with SHA-256 and join the 32 unsigned decimal
bytes with dots. Use no prefix for Y up and +Z front. Use `back-` for Y up
and −Z front, `z-` for Z up and −Y front, `zy-` for Z up and +Y front or
`down-` for Y down and +Z front. Re-exporting a mesh can change its identity.

The browser limits the file to 16,384 bytes. It checks identity, requires
finite coordinates and tests each point against the active mesh. The code
permits at most 5.00001 cm from the original projected marker and 0.001 cm
from the skin. These are software acceptance tolerances. They do not measure
anatomical accuracy. A successful import replaces all adjustments on that
surface together. An invalid file leaves the previous set intact. Selecting
another file, placing or resetting a site or leaving the surface cancels a
pending import. No profile data is added to the section link.

### Check portability across viewers

The shared [reference profiles](../tests/fixtures/sensory/calibration-v1.json)
contain three separate v1 objects. Choose the matching reference skin
and load only the object under its profile key. The viewer rejects the
enclosing collection.

| Profile key | Viewer identity | Current sites | Sites before surface EMG |
| --- | --- | ---: | ---: |
| `bp3d` | `bp3d-v1` | 20 | 19 |
| `female` | `female-v1` | 20 | 19 |
| `male` | `male-v1` | 20 | 19 |
| All profiles | | 60 | 57 |

To check backward compatibility, remove `surface-emg` from the `sites`
object in a copy of one profile. Import it and check the restored count
against the last column. Load the full profile on the same skin and
check the current count. A personal calibration may contain fewer sites.

The test positions come from the probe on each simplified reference
skin in Sensory. They are software test inputs only. See the
[attribution](../tests/fixtures/sensory/calibration-v1.json.license) for
the BodyParts3D and HuBMAP sources.

Run `python scripts/sync_sensory_atlas.py --check --app ../fluctara-app`
to compare the viewer pages, calibration profiles and attribution byte for
byte. Omitting `--check` copies the canonical fixtures into the sibling
checkout under `tests/fixtures/sensory`. The fixtures stay outside the
public export. Use only built-in reference models when refreshing them.
Never commit an individual scan or calibration.

Run the following checks in the backend and application checkouts
respectively. The application test uses its built static export.

```sh
python -m pytest tests/e2e/test_public_sensory_page.py::test_calibration_interoperability
pnpm exec playwright test sensory-volume.spec.ts --grep "round-trip every"
```

Both checks visit each site, reject a mismatched reference and compare
the entire downloaded profile with its input. Investigate differences in
site names, coordinate frames and mesh versions before replacing a profile.

### Check surface geometry

The Sensory page and the Devices view use the same code to place a marker
and to inspect depth. Edit `docs/site/js/sensory-surface.js` in this
repository. The synchronisation command above also checks that module and
the scan reader against their copies under `src/components/devices`.

The viewer projects a landmark onto the closest point of a triangle,
including its edges and corners. It starts within 1 mm and searches the
whole surface if that first pass finds no point. The search radius does
not change the calibration tolerances. A depth probe reports the nearest
visible intersection for each enabled layer. A marker needs only the
first face that blocks it. Rotating the view leaves the section plane in
the coordinate frame of the model.

The viewer can reuse a projection while its landmark stays in use.
Keeping a skin open does not require keeping coordinates from a replaced
or rejected import. To check this in Chromium, run the following test
from this repository. It uses the public reference file, loads a smaller
profile, rejects an invalid one and checks the saved coordinates.

```sh
python -m pytest tests/e2e/test_public_sensory_page.py::test_replaced_and_rejected_calibration_points
```

In the application checkout, check marker placement and depth with
`pnpm exec vitest run --project jsdom src/components/devices/SensorySurface.test.ts`.

### Reuse a reference during navigation

A reference contains one or more mesh packs. For example, opening the
thorax and then the whole BodyParts3D reference reuses the thorax.
Two links into the same model can also share a download and the work
of decoding it. Each link keeps its own selection. Leaving a link
before it loads cannot move the camera back to that link.

The viewer stores the pending read under the pack name. It removes a
failed read so that the next selection can try again. Clearing the
view releases its entries. A late result cannot restore an entry or
remove a newer one. This applies only to the open view. The application
can still keep verified public reference files in browser storage for
offline use. Personal scan files never enter the reference pack cache.

Run the two checks in the server and application checkouts respectively.

```sh
python -m pytest tests/e2e/test_public_sensory_page.py::test_concurrent_atlas_reads
pnpm exec vitest run --project jsdom src/components/devices/SensoryPacks.test.ts
```
