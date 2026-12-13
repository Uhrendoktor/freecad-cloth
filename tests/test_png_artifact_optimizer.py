# Copyright (C) 2026 FreeCAD Cloth contributors
"""Tests for lossless PNG artifact optimization."""

from pathlib import Path

from PIL import Image, ImageDraw

from tools.ci.optimize_png_artifacts import optimize_png_artifacts


def test_png_optimizer_reduces_size_without_changing_pixels(tmp_path: Path) -> None:
    """Compress a generated screenshot losslessly before artifact upload."""
    image_path = tmp_path / "blanket.png"
    image = Image.new("RGB", (640, 480), "white")
    draw = ImageDraw.Draw(image)
    for index in range(0, 640, 16):
        draw.rectangle(
            (index, 0, index + 7, 479),
            fill=(index % 256, (index * 3) % 256, (index * 7) % 256),
        )
    for index in range(0, 480, 24):
        draw.rectangle(
            (0, index, 639, index + 11),
            fill=((index * 5) % 256, index % 256, (index * 11) % 256),
        )
    image.save(image_path, format="PNG", optimize=False, compress_level=6)
    expected_pixels = image.convert("RGBA").tobytes()
    original_size = image_path.stat().st_size

    optimized_files, saved_bytes = optimize_png_artifacts(tmp_path)

    assert optimized_files == 1
    assert 0 < saved_bytes < original_size
    assert image_path.stat().st_size == original_size - saved_bytes
    with Image.open(image_path) as optimized:
        optimized.load()
        assert optimized.convert("RGBA").tobytes() == expected_pixels


def test_png_optimizer_leaves_non_png_files_unchanged(tmp_path: Path) -> None:
    """Ignore logs and other evidence that are not PNG images."""
    text_file = tmp_path / "evidence.log"
    text_file.write_text("acceptance passed\n", encoding="utf-8")

    assert optimize_png_artifacts(tmp_path) == (0, 0)
    assert text_file.read_text(encoding="utf-8") == "acceptance passed\n"
