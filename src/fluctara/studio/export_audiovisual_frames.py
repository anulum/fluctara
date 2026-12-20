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
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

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

# Bit-exact float32 Rec. 709 luma tables and saturated-red channel bounds over uint8 RGB.
_UINT8_NORM = np.arange(256, dtype=np.float32) / np.float32(255)
_LUMA_R = np.float32(0.2126) * _UINT8_NORM
_LUMA_G = np.float32(0.7152) * _UINT8_NORM
_LUMA_B = np.float32(0.0722) * _UINT8_NORM
_RED_MIN = 204
_RED_MAX_GB = np.array(
    [
        int(np.nonzero(_UINT8_NORM[red] >= _UINT8_NORM * np.float32(1.5))[0][-1])
        if red >= _RED_MIN
        else -1
        for red in range(256)
    ],
    dtype=np.int16,
)
_FIGURE_THRESHOLD = tuple(base + 16 for base in BACKGROUND)


@dataclass(frozen=True)
class _LossyBuffers:
    """Reusable per-frame arrays for exact uint8/uint16 lossy error checks."""

    diff: npt.NDArray[np.uint8]
    minimum: npt.NDArray[np.uint8]
    pixel_error: npt.NDArray[np.uint16]
    figure_mask: npt.NDArray[np.bool_]
    figure_tmp: npt.NDArray[np.bool_]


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

        Notes
        -----
        ``ValueError`` — A cue or audio clock is outside the supported frozen plan.
        """
        self._settings = StudioVideoSettings.model_validate_json(settings.model_dump_json())
        self._audio_frames = audio_frame_count
        self._sample_rate = sample_rate_hz
        self.frame_count = self._settings.video_frame_count(audio_frame_count, sample_rate_hz)
        self._fields: dict[str, FieldPair] = {}
        self._frames: dict[int, RgbFrame] = {}
        frame_bytes = self._settings.width * self._settings.height * 3
        self._retain_frames = self.frame_count * frame_bytes <= 64 * 2**20

    def _frame_readonly(self, index: int) -> RgbFrame:
        """Render or retrieve one immutable internal RGB frame without an extra copy."""
        cue, angle = self._settings.scene_position(index, self._audio_frames, self._sample_rate)
        retained = self._frames.get(index)
        if retained is not None:
            return retained
        if cue.figure not in self._fields:
            self._fields[cue.figure] = visual_field(
                cue.figure, self._settings.width, self._settings.height
            )
        rendered = render_programme_frame(self._fields[cue.figure], cue.figure, angle)
        if self._retain_frames:
            rendered.setflags(write=False)
            self._frames[index] = rendered
        return rendered

    def frame(self, index: int) -> RgbFrame:
        """Render the same RGB image for an index regardless of previous seeks.

        Parameters
        ----------
        index : int
            Zero-based progressive frame index within the frozen original plan.

        Returns
        -------
        RgbFrame
            Fresh caller-owned height-by-width-by-three uint8 RGB frame.

        Notes
        -----
        Short plans whose entire RGB sequence fits 64 MiB retain private frame copies
        for repeated full decoder comparisons. Longer plans retain no frame cache.
        Every decoded frame still undergoes the original exact or compressed pixel
        checks and digital screening; callers cannot mutate retained references.

        ``ValueError`` — The index, figure or field dimensions are unsupported.
        """
        rendered = self._frame_readonly(index)
        return rendered.copy() if self._retain_frames else rendered

    def chunks(self, checkpoint: Callable[[], None]) -> Iterator[bytes]:
        """Yield actual RGB frames in plan order while honouring the worker's cancellation.

        Parameters
        ----------
        checkpoint : Callable[[], None]
            Raises on cancellation or elapsed original job budget.

        Yields
        ------
        bytes
            One complete RGB frame; no evolving random or render-count state.
        """
        for index in range(self.frame_count):
            checkpoint()
            yield self._frame_readonly(index).tobytes()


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
        width : int
            Exact declared RGB dimensions, at least 64 pixels on each axis.
        height : int
            Exact declared RGB dimensions, at least 64 pixels on each axis.
        compare_exact : bool
            True for the lossless master. Compressed derivatives must meet the
            explicit digital pixel-error bounds, without claiming original pixels.
        frame_count : int | None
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
        self._expected_count = expected.frame_count if frame_count is None else frame_count
        if (
            type(self._expected_count) is not int
            or not 1 <= self._expected_count <= expected.frame_count
        ):
            raise ValueError("Invalid audiovisual decoder frame count")
        self._shape = (height, width, 3)
        self._pixel_count = height * width
        self._frame_bytes = self._pixel_count * 3
        self._frame_buffer = bytearray(self._frame_bytes)
        self._filled = 0
        self._decoded = np.frombuffer(self._frame_buffer, dtype=np.uint8).reshape(self._shape)
        self._luma = np.empty((height, width), dtype=np.float32)
        self._luma_tmp = np.empty((height, width), dtype=np.float32)
        self._lossy = (
            None
            if compare_exact
            else _LossyBuffers(
                diff=np.empty(self._shape, dtype=np.uint8),
                minimum=np.empty(self._shape, dtype=np.uint8),
                pixel_error=np.empty((height, width), dtype=np.uint16),
                figure_mask=np.empty((height, width), dtype=np.bool_),
                figure_tmp=np.empty((height, width), dtype=np.bool_),
            )
        )
        self._count = 0
        self._digest = hashlib.sha256()
        self._previous: tuple[float, float] | None = None
        self._maximum_luma_step = 0.0
        self._maximum_bright_step = 0.0
        self._maximum_red_share = 0.0

    def _verify_frame(self) -> None:
        """Compare one assembled RGB frame against the frozen plan and update screening."""
        if self._count >= self._expected_count:
            raise StudioExportRenderError("Audiovisual decoder emitted extra frames")
        self._filled = 0
        reference = self._expected._frame_readonly(self._count)
        decoded = self._decoded
        if self._lossy is None:
            if not np.array_equal(decoded, reference):
                raise StudioExportRenderError("Decoded video differs from its frozen scene")
        else:
            diff = self._lossy.diff
            minimum = self._lossy.minimum
            pixel_error = self._lossy.pixel_error
            figure_mask = self._lossy.figure_mask
            figure_tmp = self._lossy.figure_tmp
            np.maximum(decoded, reference, out=diff)
            np.minimum(decoded, reference, out=minimum)
            diff -= minimum
            np.add(diff[:, :, 0], diff[:, :, 1], out=pixel_error, dtype=np.uint16)
            pixel_error += diff[:, :, 2]
            mean_error = int(pixel_error.sum()) / self._frame_bytes
            np.greater(reference[:, :, 0], _FIGURE_THRESHOLD[0], out=figure_mask)
            np.greater(reference[:, :, 1], _FIGURE_THRESHOLD[1], out=figure_tmp)
            figure_mask |= figure_tmp
            np.greater(reference[:, :, 2], _FIGURE_THRESHOLD[2], out=figure_tmp)
            figure_mask |= figure_tmp
            figure_count = int(np.count_nonzero(figure_mask))
            if mean_error > 8 or (
                figure_count > 0
                and int(pixel_error.sum(where=figure_mask)) / (figure_count * 3) > 20
            ):
                raise StudioExportRenderError("Compressed video changed its declared pattern")
        self._digest.update(self._frame_buffer)
        red_channel = decoded[:, :, 0]
        green_channel = decoded[:, :, 1]
        blue_channel = decoded[:, :, 2]
        np.take(_LUMA_R, red_channel, out=self._luma)
        np.take(_LUMA_G, green_channel, out=self._luma_tmp)
        self._luma += self._luma_tmp
        np.take(_LUMA_B, blue_channel, out=self._luma_tmp)
        self._luma += self._luma_tmp
        mean = float(self._luma.mean())
        bright = int(np.count_nonzero(self._luma >= np.float32(0.80))) / self._pixel_count
        if int(red_channel.max()) < _RED_MIN:
            red = 0.0
        else:
            limit = _RED_MAX_GB[red_channel]
            red = (
                int(np.count_nonzero((green_channel <= limit) & (blue_channel <= limit)))
                / self._pixel_count
            )
        if self._previous is not None:
            self._maximum_luma_step = max(self._maximum_luma_step, abs(mean - self._previous[0]))
            self._maximum_bright_step = max(
                self._maximum_bright_step, abs(bright - self._previous[1])
            )
        self._previous = (mean, bright)
        self._maximum_red_share = max(self._maximum_red_share, red)
        self._count += 1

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
        chunk_length = len(chunk)
        if chunk_length > 65536:
            raise StudioExportRenderError("Audiovisual decoder chunk exceeds its bound")
        view = memoryview(chunk)
        offset = 0
        while offset < chunk_length:
            take = min(chunk_length - offset, self._frame_bytes - self._filled)
            self._frame_buffer[self._filled : self._filled + take] = view[offset : offset + take]
            self._filled += take
            offset += take
            if self._filled == self._frame_bytes:
                self._verify_frame()

    def finish(self) -> tuple[VisualEnvelope, str]:
        """Require the entire decoded master and return measured screening and RGB digest.

        Returns
        -------
        VisualEnvelope
            Measurements across the decoded master.
        str
            SHA-256 digest over every decoded RGB frame.

        Raises
        ------
        StudioExportRenderError
            Video is partial, has missing frames or fails the existing screening limits.

        Notes
        -----
        These are full-resolution digital frame observations, not a display or
        physical safety qualification. The existing film limits are unchanged.
        """
        if self._filled or self._count != self._expected_count:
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
