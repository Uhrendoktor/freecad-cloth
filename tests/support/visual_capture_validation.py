# Copyright (C) 2026 FreeCAD Cloth contributors
"""Pillow- and Pydantic-backed validation for FreeCAD screenshot captures."""

from __future__ import annotations

import warnings
from typing import TYPE_CHECKING

import numpy as np
from PIL import Image
from pydantic import Field, StrictBool, StrictInt, model_validator

from freecad_cloth.common.ValidationModels import InputModel

if TYPE_CHECKING:
    from pathlib import Path


class PngCaptureOptions(InputModel):
    """Validate screenshot dimensions and the pixel-content acceptance policy."""

    expected_width: StrictInt | None = Field(default=None, ge=1)
    expected_height: StrictInt | None = Field(default=None, ge=1)
    minimum_pixels: StrictInt = Field(default=64, ge=0)
    min_opaque_pixels: StrictInt = Field(default=64, ge=0)
    min_distinct_rgb: StrictInt = Field(default=8, ge=0)
    pixel_threshold: StrictInt = Field(default=250, ge=0, le=256)
    require_all_channels_below: StrictBool = False


class PngCaptureMetrics(InputModel):
    """Pydantic-validated statistics extracted from a decoded PNG capture."""

    width: StrictInt = Field(ge=1)
    height: StrictInt = Field(ge=1)
    opaque_pixels: StrictInt = Field(ge=0)
    nonwhite_pixels: StrictInt = Field(ge=0)
    distinct_rgb: StrictInt = Field(ge=0)

    @model_validator(mode="after")
    def pixel_counts_are_consistent(self) -> PngCaptureMetrics:
        """Reject impossible image metrics before acceptance checks consume them.

        Returns:
            The same PNG metric model after pixel counts are checked for consistency.

        Raises:
            ValueError: If any pixel count exceeds the dimensions or other counts.
        """
        total_pixels = self.width * self.height
        if self.opaque_pixels > total_pixels:
            msg = "opaque pixel count exceeds image dimensions"
            raise ValueError(msg)
        if self.nonwhite_pixels > self.opaque_pixels:
            msg = "visible pixel count exceeds opaque pixel count"
            raise ValueError(msg)
        if self.distinct_rgb > self.opaque_pixels:
            msg = "distinct color count exceeds opaque pixel count"
            raise ValueError(msg)
        return self


def _capture_metrics(
    path: Path | str,
    options: PngCaptureOptions,
    *,
    track_colors: bool = True,
) -> PngCaptureMetrics:
    """Decode a PNG and measure its visible pixel statistics.

    Args:
        path: PNG filename or path-like value to decode.
        options: Validated dimensions and pixel thresholds for the capture.
        track_colors: Whether to count distinct opaque RGB colours.

    Returns:
        Validated pixel metrics for the decoded image.

    Raises:
        ValueError: If image decoding fails or the PNG format or dimensions are invalid.
    """
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            with Image.open(path) as probe:
                if probe.format != "PNG":
                    msg = "invalid PNG signature"
                    raise ValueError(msg)
                width, height = probe.size
                if (
                    options.expected_width is not None
                    and options.expected_height is not None
                    and (width, height) != (options.expected_width, options.expected_height)
                ):
                    raise ValueError(
                        "PNG dimensions are %dx%d, expected %dx%d"
                        % (width, height, options.expected_width, options.expected_height)
                    )
                if options.expected_width is not None and width != options.expected_width:
                    msg = f"PNG width is {width}, expected {options.expected_width}"
                    raise ValueError(msg)
                if options.expected_height is not None and height != options.expected_height:
                    msg = f"PNG height is {height}, expected {options.expected_height}"
                    raise ValueError(msg)
                probe.verify()

            # Pillow must reopen the image after verify(); load() detects truncated pixel data.
            with Image.open(path) as image:
                if image.format != "PNG":
                    msg = "invalid PNG signature"
                    raise ValueError(msg)
                image.load()
                pixels = np.array(image.convert("RGBA"), dtype=np.uint8, copy=True)
        except (
            Image.DecompressionBombError,
            Image.DecompressionBombWarning,
            OSError,
            SyntaxError,
        ) as exc:
            msg = "invalid or unreadable PNG capture"
            raise ValueError(msg) from exc

    rgb = pixels[..., :3]
    opaque = pixels[..., 3] > 8
    if options.require_all_channels_below:
        visible = np.all(rgb < options.pixel_threshold, axis=2)
    else:
        visible = np.any(rgb < options.pixel_threshold, axis=2)

    opaque_pixels = int(np.count_nonzero(opaque))
    nonwhite_pixels = int(np.count_nonzero(opaque & visible))
    distinct_rgb = 0
    if track_colors and opaque_pixels:
        opaque_colors = rgb[opaque].reshape((-1, 3))
        distinct_rgb = int(np.unique(opaque_colors, axis=0).shape[0])

    return PngCaptureMetrics(
        width=int(pixels.shape[1]),
        height=int(pixels.shape[0]),
        opaque_pixels=opaque_pixels,
        nonwhite_pixels=nonwhite_pixels,
        distinct_rgb=distinct_rgb,
    )


def png_has_visible_content(
    path: Path | str,
    *,
    minimum_pixels: int = 64,
    expected_width: int | None = None,
    expected_height: int | None = None,
    pixel_threshold: int = 250,
    require_all_channels_below: bool = False,
) -> bool:
    """Return whether a valid PNG contains enough non-background opaque pixels.

    Unsupported, truncated, or incorrectly sized captures return False so GUI retry
    loops can reject the frame without duplicating image decoding code. Invalid options
    raise Pydantic ValidationError instead of being mistaken for a bad captured frame.

    Args:
        path: PNG capture path or path-like value to inspect.
        minimum_pixels: Smallest permitted count of visible, non-background pixels.
        expected_width: Required image width, when the capture contract specifies one.
        expected_height: Required image height, when the capture contract specifies one.
        pixel_threshold: Channel threshold used to distinguish foreground from background.
        require_all_channels_below: Whether every colour channel must be below the threshold.

    Returns:
        Whether at least the configured number of visible pixels passes the threshold.
    """
    options = PngCaptureOptions(
        expected_width=expected_width,
        expected_height=expected_height,
        minimum_pixels=minimum_pixels,
        pixel_threshold=pixel_threshold,
        require_all_channels_below=require_all_channels_below,
    )
    try:
        metrics = _capture_metrics(path, options, track_colors=False)
    except (OSError, ValueError, OverflowError):
        return False
    return metrics.nonwhite_pixels >= options.minimum_pixels


def validate_png_capture(
    path: Path | str,
    *,
    expected_width: int,
    expected_height: int,
    min_nonwhite_pixels: int = 64,
    min_distinct_rgb: int = 8,
    min_opaque_pixels: int = 64,
) -> dict[str, int]:
    """Validate readability, opacity, foreground content, and colour variation.

    Args:
        path: PNG filename or path-like value to validate.
        expected_width: Required image width in pixels.
        expected_height: Required image height in pixels.
        min_nonwhite_pixels: Minimum count of visible foreground pixels.
        min_distinct_rgb: Minimum number of distinct opaque RGB colours.
        min_opaque_pixels: Minimum count of sufficiently opaque pixels.

    Returns:
        Pixel metrics as a dictionary with integer values.

    Raises:
        ValueError: If the image is unreadable, blank, transparent, uniform, or mis-sized.
    """
    options = PngCaptureOptions(
        expected_width=expected_width,
        expected_height=expected_height,
        minimum_pixels=min_nonwhite_pixels,
        min_opaque_pixels=min_opaque_pixels,
        min_distinct_rgb=min_distinct_rgb,
    )
    metrics = _capture_metrics(path, options)
    if metrics.opaque_pixels < options.min_opaque_pixels:
        raise ValueError(
            "PNG content is effectively transparent: opaque_pixels=%d minimum=%d"
            % (metrics.opaque_pixels, options.min_opaque_pixels)
        )
    if metrics.nonwhite_pixels < options.minimum_pixels:
        raise ValueError(
            "PNG content is effectively blank: nonwhite_pixels=%d minimum=%d"
            % (metrics.nonwhite_pixels, options.minimum_pixels)
        )
    if metrics.distinct_rgb < options.min_distinct_rgb:
        raise ValueError(
            "PNG content is effectively uniform: distinct_rgb=%d minimum=%d"
            % (metrics.distinct_rgb, options.min_distinct_rgb)
        )
    return metrics.model_dump()
