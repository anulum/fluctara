# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Explicit local export execution bounds
"""Validate operator-selected durable storage without assuming a hosted deployment."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fluctara.contracts.studio_export import StudioExportManifest


class StudioExportRuntimeUnavailable(RuntimeError):
    """The selected maintained renderer or codec cannot execute on this host."""


class StudioExportRuntime(BaseModel):
    """Immutable process configuration; admission can stop while retained reads remain.

    Paths must be absolute and reside on ext2/3/4, XFS, Btrfs, F2FS or ZFS,
    outside the system root filesystem. RAM and kernel pseudo filesystems refuse.
    The billing database retains encrypted assets; the export root retains named
    working files, including failed partials. Neither location is guessed or cleaned.
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    billing_path: str = Field(min_length=1, max_length=4096)
    export_root: str = Field(min_length=1, max_length=4096)
    admission_enabled: bool = False
    max_duration_s: int = Field(default=300, ge=1, le=21600)
    max_master_bytes: int = Field(default=128 * 2**20, ge=44, le=2**32 - 1)
    job_seconds: int = Field(default=120, ge=1, le=21600)
    ffmpeg: str = "ffmpeg"
    timeout_command: str = "timeout"

    @model_validator(mode="after")
    def durable_paths(self) -> Self:
        """Refuse volatile, relative, symlink-leaf or system-root working custody."""
        with Path("/proc/self/mountinfo").open(encoding="utf-8") as mounts:
            mountinfo = mounts.read(262145)
        if len(mountinfo) > 262144:
            raise OSError("Studio export storage mount information exceeds its verification bound")
        durable_devices = {
            fields[2]
            for line in mountinfo.splitlines()
            if (fields := line.split())[-3]
            in {"ext2", "ext3", "ext4", "xfs", "btrfs", "f2fs", "zfs"}
        }
        for value in (self.billing_path, self.export_root):
            path = Path(value)
            if not path.is_absolute() or path.is_symlink():
                raise ValueError("Studio exports require absolute private storage paths")
            existing = path
            while not existing.exists():
                existing = existing.parent
            device = existing.stat().st_dev
            if (
                device == Path("/").stat().st_dev
                or f"{os.major(device)}:{os.minor(device)}" not in durable_devices
            ):
                raise ValueError(
                    "Studio export storage requires a persistent non-system filesystem"
                )
        return self

    @classmethod
    def from_environment(cls, billing_path: str) -> StudioExportRuntime:
        """Read explicit operator storage and finite bounds, refusing malformed settings.

        Missing export storage refuses even when admission is disabled. Callers that
        only enumerate retained jobs need no runtime or export-root initialization.
        """
        enabled = os.environ.get("FLUCTARA_STUDIO_EXPORTS_ENABLED", "false")
        if enabled not in {"true", "false"}:
            raise ValueError("Studio export admission must be true or false")
        return cls(
            billing_path=billing_path,
            export_root=os.environ.get("FLUCTARA_STUDIO_EXPORT_ROOT", ""),
            admission_enabled=enabled == "true",
            max_duration_s=int(os.environ.get("FLUCTARA_STUDIO_EXPORT_DURATION_SECONDS", "300")),
            max_master_bytes=int(
                os.environ.get("FLUCTARA_STUDIO_EXPORT_MASTER_BYTES", str(128 * 2**20))
            ),
            job_seconds=int(os.environ.get("FLUCTARA_STUDIO_EXPORT_JOB_SECONDS", "120")),
            ffmpeg=os.environ.get("FLUCTARA_STUDIO_EXPORT_FFMPEG", "ffmpeg"),
            timeout_command=os.environ.get("FLUCTARA_STUDIO_EXPORT_TIMEOUT", "timeout"),
        )

    def prepare_storage(self) -> None:
        """Create only configured private roots; existing files and partials survive."""
        root = Path(self.export_root)
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not root.is_dir() or root.stat().st_mode & 0o077:
            raise OSError("Studio export working storage must be a private directory")

    def check_input(self, manifest: StudioExportManifest) -> None:
        """Check frozen bounds and actual filesystem space before admission or rendering.

        Space checks are advisory; actual filesystem and ciphertext-budget failures
        still refuse publication without overwriting prior assets. Compressed output
        retains its PCM master and needs a second bounded file. Encrypted publication
        uses a spool beside the billing database, so both filesystems are checked.
        """
        size = 44 + manifest.frame_count * 2 * (manifest.settings.bit_depth // 8)
        if (
            manifest.frame_count > manifest.sample_rate_hz * self.max_duration_s
            or size > self.max_master_bytes
        ):
            raise ValueError("Frozen Studio export exceeds the configured execution bound")
        self.prepare_storage()
        for location in (Path(self.export_root), Path(self.billing_path).parent):
            if shutil.disk_usage(location).free < size * 3 + 2**20:
                raise OSError("Studio export working storage has insufficient space")

    def codec_paths(self, format_name: str) -> tuple[str, str]:
        """Require actual encoder capability before reserving compressed export work.

        Resolve both executables and inspect FFmpeg's installed encoder catalogue
        with a finite deadline. A missing binary, unavailable codec or failed
        capability probe is an execution refusal, rather than invalid user input.
        PCM output does not depend on either executable.
        """
        if format_name == "wav":
            return self.ffmpeg, self.timeout_command
        if format_name not in {"flac", "mp3"}:
            raise ValueError("Unsupported Studio export format")
        encoder = shutil.which(self.ffmpeg)
        deadline = shutil.which(self.timeout_command)
        if encoder is None or deadline is None or shutil.which("prlimit") is None:
            raise StudioExportRuntimeUnavailable("Studio export codec execution is unavailable")
        try:
            catalogue = subprocess.run(
                [encoder, "-hide_banner", "-encoders"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                check=True,
                timeout=5,
            )
        except (OSError, subprocess.SubprocessError):
            raise StudioExportRuntimeUnavailable(
                "Studio export codec capability could not be verified"
            ) from None
        required = "flac" if format_name == "flac" else "libmp3lame"
        available = {
            fields[1]
            for line in catalogue.stdout.decode("utf-8", errors="replace").splitlines()
            if len(fields := line.split()) >= 2 and fields[0].startswith("A")
        }
        if required not in available:
            raise StudioExportRuntimeUnavailable("Studio export codec is not installed")
        return encoder, deadline
