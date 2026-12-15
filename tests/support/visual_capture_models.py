# Copyright (C) 2026 FreeCAD Cloth contributors
"""Pydantic schemas used only by screenshot/evidence validation."""

from __future__ import annotations

from pydantic import Field, StrictBool, StrictInt, model_validator

from freecad_cloth.common.ValidationModels import InputModel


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
