<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Scan registration
-->

# Fixed (2026-12-26 — Scan registration)

- The standalone registration command withholds measurements until export
  succeeds and stops on user or runtime warnings. Diagnostics omit private
  paths and malformed DICOM identifiers from these errors.
- Registered OBJ files appear at their final path only after a complete
  write. Use a private directory on a filesystem with hard links. On POSIX
  the new file grants access only to its owner.
- NIfTI imports reject invalid original transform codes and malformed
  spacing or handedness in coded quaternion transforms.
- Offline CT mask comparisons report absent organs and invalid surface
  map templates without printing tracebacks or incomplete results.
- The shared `.nii.gz` reader checks the gzip checksum and size before
  releasing a volume. It accepts a single volume split across gzip members
  and rejects extra decompressed bytes after the last voxel.
- Offline CT segmentation validates the input before unpacking weights.
  Failures identify the processing stage without printing exception traces
  or participant paths. Organ options appear only after a verified export.
- Before reading the scan, the CT command checks whether a local model
  worker can create its Unix socket. If the temporary path is too long,
  choose a shorter private directory with `TMPDIR`.
- Registration now derives skin bounds from visible triangles and checks
  them again at OBJ precision. Unused vertices and collapsed faces cannot
  extend the frame used to accept an organ or a motion fit.
- Add `--check-viewer-frame` to check Sensory dimensions and coverage
  before exporting a registered OBJ for the browser.
