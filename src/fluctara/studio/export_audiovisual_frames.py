# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Deterministic saved-revision video frames and screening
"""Reuse actual programme fields and measure complete rendered transitions."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterator

import numpy as np

from fluctara.audiovisual.film_manifest import VisualEnvelope
from fluctara.audiovisual.film_media import (
    MAXIMUM_BRIGHT_AREA_STEP,
    MAXIMUM_MEAN_LUMA_STEP,
    MAXIMUM_SATURATED_RED_SHARE,
)
from fluctara.audiovisual.programme_video_visuals import (
    BACKGROUND,
    RgbFrame,
    render_programme_frame,
    visual_field,
)
from fluctara.contracts.studio_audiovisual import StudioVideoSettings
from fluctara.cymatics.fields import FieldPair
from fluctara.studio.export_codec import StudioExportRenderError


class StudioVideoFrames:
    """Seek-reconstructable server frames sharing one original audio clock and palette."""

    def __init__(
        self, settings: StudioVideoSettings, audio_frame_count: int, sample_rate_hz: int
    ) -> None:
        """Validate an immutable video plan without allocating its field arrays.

        Parameters
        ----------
        settings : StudioVideoSettings
            Validated exact dimensions, rational clock and ordered deliverable cues.
        audio_frame_count : int
            Original stereo PCM frame count from the frozen export manifest.
        sample_rate_hz : int
            Original PCM sample rate in Hz, without implicit resampling.

        Raises
        ------
        ValueError
            A cue or audio clock is outside the supported frozen plan.
        """
        self._settings = StudioVideoSettings.model_validate_json(settings.model_dump_json())
        self._audio_frames = audio_frame_count
        self._sample_rate = sample_rate_hz
        self.frame_count = self._settings.video_frame_count(audio_frame_count, sample_rate_hz)
        self._fields: dict[str, FieldPair] = {}
        self._frames: dict[int, RgbFrame] = {}
        frame_bytes = self._settings.width * self._settings.height * 3
        self._retain_frames = self.frame_count * frame_bytes <= 64 * 2**20

    def frame(self, index: int) -> RgbFrame:
        """Render the same RGB image for an index regardless of previous seeks.

        Parameters
        ----------
        index : int
            Zero-based progressive frame index within the frozen original plan.

        Returns
        -------
        numpy.ndarray
            Fresh caller-owned height-by-width-by-three uint8 RGB frame.

        Notes
        -----
        Short plans whose entire RGB sequence fits 64 MiB retain private frame copies
        for repeated full decoder comparisons. Longer plans retain no frame cache.
        Every decoded frame still undergoes the original exact or compressed pixel
        checks and digital screening; callers cannot mutate retained references.

        Raises
        ------
        ValueError
            The index, figure or field dimensions are unsupported.
        """
        cue, angle = self._settings.scene_position(index, self._audio_frames, self._sample_rate)
        retained = self._frames.get(index)
        if retained is not None:
            return retained.copy()
        if cue.figure not in self._fields:
            self._fields[cue.figure] = visual_field(
                cue.figure, self._settings.width, self._settings.height
            )
        rendered = render_programme_frame(self._fields[cue.figure], cue.figure, angle)
        if self._retain_frames:
            self._frames[index] = rendered.copy()
        return rendered

    def chunks(self, checkpoint: Callable[[], None]) -> Iterator[bytes]:
        """Yield actual RGB frames in plan order while honouring the worker's cancellation.

        Parameters
        ----------
        checkpoint : callable
            Raises on cancellation or elapsed original job budget.

        Yields
        ------
        bytes
            One complete RGB frame; no evolving random or render-count state.
        """
        for index in range(self.frame_count):
            checkpoint()
            yield self.frame(index).tobytes()


class DecodedVideoFrames:
    """Count and screen every decoded frame; verify exact pixels for the lossless master."""

    def __init__(
        self,
        expected: StudioVideoFrames,
        width: int,
        height: int,
        *,
        compare_exact: bool = True,
        frame_count: int | None = None,
    ) -> None:
        """Set exact decoder dimensions and initialise an empty bounded frame accumulator.

        Parameters
        ----------
        expected : StudioVideoFrames
            Production renderer for the same immutable original input.
        width, height : int
            Exact declared RGB dimensions, at least 64 pixels on each axis.
        compare_exact : bool
            True for the lossless master. Compressed derivatives must meet the
            explicit digital pixel-error bounds, without claiming original pixels.
        frame_count : int or None
            Exact prefix length for a short preview, otherwise the whole plan.

        Raises
        ------
        ValueError
            Dimensions are not bounded even codec dimensions.
        """
        if (
            type(width) is not int
            or type(height) is not int
            or not 64 <= width <= 1920
            or not 64 <= height <= 1080
            or width % 2
            or height % 2
        ):
            raise ValueError("Invalid audiovisual decoder dimensions")
        self._expected = expected
        self._compare_exact = compare_exact
        self._expected_count = expected.frame_count if frame_count is None else frame_count
        if (
            type(self._expected_count) is not int
            or not 1 <= self._expected_count <= expected.frame_count
        ):
            raise ValueError("Invalid audiovisual decoder frame count")
        self._shape = (height, width, 3)
        self._frame_bytes = height * width * 3
        self._pending = bytearray()
        self._count = 0
        self._digest = hashlib.sha256()
        self._previous: tuple[float, float] | None = None
        self._maximum_luma_step = 0.0
        self._maximum_bright_step = 0.0
        self._maximum_red_share = 0.0

    def consume(self, chunk: bytes) -> None:
        """Consume bounded real decoder bytes, refusing extra or changed RGB frames.

        Parameters
        ----------
        chunk : bytes
            At most 65536 bytes emitted by the owned incremental codec transport.

        Raises
        ------
        StudioExportRenderError
            Decoded bytes exceed their chunk/count bound or differ from the renderer.
        """
        if len(chunk) > 65536:
            raise StudioExportRenderError("Audiovisual decoder chunk exceeds its bound")
        self._pending.extend(chunk)
        while len(self._pending) >= self._frame_bytes:
            if self._count >= self._expected_count:
                raise StudioExportRenderError("Audiovisual decoder emitted extra frames")
            raw = bytes(self._pending[: self._frame_bytes])
            del self._pending[: self._frame_bytes]
            reference = self._expected.frame(self._count)
            decoded = np.frombuffer(raw, dtype=np.uint8).reshape(self._shape)
            if self._compare_exact:
                if raw != reference.tobytes():
                    raise StudioExportRenderError("Decoded video differs from its frozen scene")
            else:
                error = np.abs(decoded.astype(np.int16) - reference.astype(np.int16))
                figure_pixels = np.any(reference.astype(np.int16) - BACKGROUND > 16, axis=2)
                if float(np.mean(error)) > 8 or (
                    np.any(figure_pixels) and float(np.mean(error[figure_pixels])) > 20
                ):
                    raise StudioExportRenderError("Compressed video changed its declared pattern")
            self._digest.update(raw)
            rgb = decoded.astype(np.float32) / 255
            luma = 0.2126 * rgb[:, :, 0] + 0.7152 * rgb[:, :, 1] + 0.0722 * rgb[:, :, 2]
            mean = float(np.mean(luma))
            bright = float(np.mean(luma >= 0.80))
            red = float(
                np.mean(
                    (rgb[:, :, 0] >= 0.80)
                    & (rgb[:, :, 0] >= rgb[:, :, 1] * 1.5)
                    & (rgb[:, :, 0] >= rgb[:, :, 2] * 1.5)
                )
            )
            if self._previous is not None:
                self._maximum_luma_step = max(
                    self._maximum_luma_step, abs(mean - self._previous[0])
                )
                self._maximum_bright_step = max(
                    self._maximum_bright_step, abs(bright - self._previous[1])
                )
            self._previous = (mean, bright)
            self._maximum_red_share = max(self._maximum_red_share, red)
            self._count += 1

    def finish(self) -> tuple[VisualEnvelope, str]:
        """Require the entire decoded master and return measured screening and RGB digest.

        Returns
        -------
        tuple of VisualEnvelope and str
            Whole decoded-frame measurements and SHA-256 over all actual RGB frames.

        Raises
        ------
        StudioExportRenderError
            Video is partial, has missing frames or fails the existing screening limits.

        Notes
        -----
        These are full-resolution digital frame observations, not a display or
        physical safety qualification. The existing film limits are unchanged.
        """
        if self._pending or self._count != self._expected_count:
            raise StudioExportRenderError("Audiovisual decoder returned an incomplete video")
        passed = (
            self._maximum_luma_step <= MAXIMUM_MEAN_LUMA_STEP
            and self._maximum_bright_step <= MAXIMUM_BRIGHT_AREA_STEP
            and self._maximum_red_share <= MAXIMUM_SATURATED_RED_SHARE
        )
        if not passed:
            raise StudioExportRenderError("Rendered video exceeds the existing visual envelope")
        return (
            VisualEnvelope(
                frames_scanned=self._count,
                maximum_mean_luma_step=self._maximum_luma_step,
                maximum_bright_area_step=self._maximum_bright_step,
                maximum_saturated_red_share=self._maximum_red_share,
                passed=True,
            ),
            self._digest.hexdigest(),
        )
