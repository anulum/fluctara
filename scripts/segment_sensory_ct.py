# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline CT research masks
"""Produce a candidate NIfTI label map for register_sensory_scan.py.

Requires TotalSegmentator 2.18.0, a local Dataset297 ZIP and a process
without Internet sockets. Example with an already installed environment:

systemd-run --user --wait --pipe --same-dir -p RestrictAddressFamilies=AF_UNIX
  /absolute/path/to/python scripts/segment_sensory_ct.py
  --ct-hu scan.nii.gz --weights Dataset297_TotalSegmentator_total_3mm_1559subj.zip
  --output candidate.nii.gz

Use a short, private TMPDIR with room for the model's local worker sockets.
Supply a CT volume in Hounsfield units only. Do not use MRI, labels or
windowed display images. Review each mask in the source grid before
passing --labels candidate.nii.gz and the matching --organ options to
register_sensory_scan.py. Keep both inputs and outputs private.
Research use only. This does not determine sensor or stimulation sites.
"""

from __future__ import annotations

import argparse
import errno
import hashlib
import os
import socket
import tempfile
import warnings
import zipfile
from collections.abc import Callable
from contextlib import redirect_stderr, redirect_stdout
from importlib import import_module
from importlib.metadata import version
from multiprocessing.connection import Listener
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

if TYPE_CHECKING or __package__:
    from scripts.register_sensory_scan import nifti_grid
else:  # run as a file from scripts/
    from register_sensory_scan import nifti_grid

MODEL = "Dataset297_TotalSegmentator_total_3mm_1559subj"
TRAINER = "nnUNetTrainer_4000epochs_NoMirroring__nnUNetPlans__3d_fullres"
ARCHIVE_SHA256 = "0baa2c8de2975600eb31801dd5c1825cd2b356f794498659cf3348714c073394"
ORGANS = {
    "Heart": 51,
    "Liver": 5,
    "LeftKidney": 3,
    "RightKidney": 2,
    "Spleen": 1,
    "Bladder": 21,
    "Brain": 90,
}


def require_offline() -> None:
    """Check socket restrictions without connecting to any external endpoint."""
    for family in (socket.AF_INET, socket.AF_INET6):
        try:
            with socket.socket(family, socket.SOCK_STREAM):
                raise RuntimeError("Run with Internet sockets disabled. See --help.")
        except OSError as exc:
            if exc.errno not in {errno.EAFNOSUPPORT, errno.EPERM, errno.EACCES}:
                raise


def prepare_model(archive: Path, folder: Path) -> None:
    """Verify pinned bytes before making the trusted checkpoint available to PyTorch."""
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != ARCHIVE_SHA256:
            raise ValueError("Expected the official TotalSegmentator Dataset297 archive")
        with zipfile.ZipFile(stream) as bundle:
            for member in ("plans.json", "dataset.json", "fold_0/checkpoint_final.pth"):
                bundle.extract(f"{MODEL}/{TRAINER}/{member}", folder)


def read_ct(path: Path, *, assume_mm: bool) -> tuple[np.ndarray, np.ndarray]:
    """Validate the source grid and the representation consumed by the CPU model."""
    with warnings.catch_warnings(), np.errstate(over="raise", invalid="raise"):
        warnings.simplefilter("error", UserWarning)
        warnings.simplefilter("error", RuntimeWarning)
        volume, affine = nifti_grid(path, assume_mm=assume_mm, labels=False)
        # Finite float64 voxels may still overflow the float32 model input.
        return volume.astype(np.float32, copy=False), affine


def infer(volume: np.ndarray, affine: np.ndarray, folder: Path) -> np.ndarray:
    """Run the CPU model with a private configuration and check the returned grid."""
    import nibabel as nib

    os.environ["TOTALSEG_HOME_DIR"] = str(folder)
    os.environ["TOTALSEG_WEIGHTS_PATH"] = str(folder / "models")
    (folder / "config.json").write_text(
        '{"send_usage_stats":false,"prediction_counter":0,"totalseg_id":"offline"}'
    )
    totalsegmentator = import_module("totalsegmentator.python_api").totalsegmentator

    make_image: Callable[[np.ndarray, np.ndarray], nib.Nifti1Image] = nib.Nifti1Image
    image = make_image(volume.astype(np.float32, copy=False), affine)
    # Version 2.18.0 takes output path, multilabel mode and the two worker
    # counts after the image. Keep resampling and export to one worker each.
    result = totalsegmentator(
        image, None, True, 1, 1, task="total", fast=True, device="cpu", skip_saving=True
    )
    return candidate_labels(result, volume.shape, affine)


def candidate_labels(result: Any, shape: tuple[int, ...], affine: np.ndarray) -> np.ndarray:
    """Reject unverifiable grids and invalid class values before narrowing to uint8."""
    if result.shape != shape or not np.allclose(result.affine, affine, rtol=0, atol=1e-5):
        raise ValueError("Candidate segmentation changed the source grid")
    labels = np.asarray(result.dataobj)
    if labels.dtype.kind not in "iu" or labels.min() < 0 or labels.max() > 117:
        raise ValueError("Unexpected TotalSegmentator class values")
    if not any((labels == number).any() for number in ORGANS.values()):
        raise ValueError("No supported organs in candidate mask")
    return labels.astype(np.uint8, copy=False)


def write_candidate(labels: np.ndarray, affine: np.ndarray, folder: Path, output: Path) -> None:
    """Publish a private, metadata-free mask only after re-reading its geometry."""
    import nibabel as nib

    make_mask: Callable[[np.ndarray, np.ndarray], nib.Nifti1Image] = nib.Nifti1Image
    mask = make_mask(labels, affine)
    set_units: Callable[[str], None] = mask.header.set_xyzt_units
    set_units("mm")
    temporary = folder / "candidate.nii.gz"
    nib.save(mask, temporary)
    temporary.chmod(0o600)
    restored, grid = nifti_grid(temporary, assume_mm=False, labels=True)
    if not np.array_equal(restored, labels) or not np.allclose(grid, affine, rtol=0, atol=1e-5):
        raise ValueError("Candidate did not survive NIfTI round trip")
    os.link(temporary, output)
    temporary.unlink()


def main() -> None:
    """Write one candidate for review without overwriting existing data."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--ct-hu", type=Path, required=True, help="NIfTI CT in Hounsfield units")
    parser.add_argument(
        "--weights", type=Path, required=True, help="Unmodified Dataset297 release ZIP"
    )
    parser.add_argument("--output", type=Path, required=True, help="New .nii.gz file")
    parser.add_argument(
        "--assume-mm", action="store_true", help="Confirm missing units independently"
    )
    args = parser.parse_args()
    output = args.output
    # Keep decoder, filesystem and model exceptions out of terminal logs.
    # Only report the failed stage, never a participant path or header value.
    failure = "Expected a new .nii.gz output in an existing directory"
    try:
        if (
            not output.name.endswith(".nii.gz")
            or output.exists()
            or output.is_symlink()
            or not output.parent.is_dir()
        ):
            parser.error(failure)
        failure = "Run with Internet sockets disabled. See --help."
        require_offline()
        # Exercise the same temporary Unix socket naming as the model's
        # multiprocessing manager. Directory writability alone is insufficient.
        failure = "Cannot create local worker socket. Set TMPDIR to a short private directory"
        with Listener(family="AF_UNIX"):
            pass
        failure = "Cannot read CT. Check NIfTI data, units and geometry"
        volume, affine = read_ct(args.ct_hu, assume_mm=args.assume_mm)
        failure = "Expected TotalSegmentator 2.18.0"
        if version("TotalSegmentator") != "2.18.0":
            parser.error(failure)
        failure = "Cannot create private working directory next to output"
        with tempfile.TemporaryDirectory(dir=output.parent.resolve()) as directory:
            folder = Path(directory)
            failure = "Cannot prepare model. Check the official Dataset297 archive and free space"
            prepare_model(args.weights, folder / "models")
            failure = "CT segmentation failed. Check model dependencies and scan data"
            # Discard Python progress output without buffering it in memory.
            with open(os.devnull, "w") as sink, redirect_stdout(sink), redirect_stderr(sink):
                try:
                    labels = infer(volume, affine, folder)
                except SystemExit:
                    # A library exit cannot signal a successful export.
                    raise RuntimeError(failure) from None
            failure = "Cannot verify or save candidate. Check free space and hard link support"
            write_candidate(labels, affine, folder, output)
            failure = "Candidate saved but private working directory cleanup failed"
    except Exception:
        # Optional image and model packages use separate exception hierarchies.
        parser.error(failure)
    print("Review candidate masks against the CT before registration.")
    for name, number in ORGANS.items():
        if (labels == number).any():
            print(f"--organ {name}={number}")


if __name__ == "__main__":
    main()
