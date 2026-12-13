# Copyright (C) 2026 FreeCAD Cloth contributors
"""Losslessly optimize PNG files before they are stored as CI evidence."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from PIL import Image


def optimize_png(path: Path) -> int:
    """Rewrite one PNG only when a smaller encoding preserves every pixel.

    Args:
        path: PNG artifact to optimize.

    Returns:
        Number of bytes saved, or zero when the source is already optimal.
    """
    original_size = path.stat().st_size
    temporary_path: Path | None = None

    try:
        with Image.open(path) as original:
            original.load()
            original_size_pixels = original.size
            original_pixels = original.convert("RGBA").tobytes()
            metadata = {
                key: original.info[key]
                for key in ("icc_profile", "dpi", "transparency")
                if key in original.info
            }
            with NamedTemporaryFile(
                dir=path.parent,
                prefix=f".{path.stem}.",
                suffix=".png",
                delete=False,
            ) as temporary:
                optimized_path = Path(temporary.name)
            temporary_path = optimized_path

            original.save(
                optimized_path,
                format="PNG",
                optimize=True,
                compress_level=9,
                **metadata,
            )

        with Image.open(optimized_path) as optimized:
            optimized.load()
            if (
                optimized.size != original_size_pixels
                or optimized.convert("RGBA").tobytes() != original_pixels
            ):
                msg = f"Lossless PNG optimization changed pixels: {path}"
                raise RuntimeError(msg)

        optimized_size = optimized_path.stat().st_size
        if optimized_size >= original_size:
            return 0

        os.replace(optimized_path, path)
        temporary_path = None
        return original_size - optimized_size
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def optimize_png_artifacts(directory: Path) -> tuple[int, int]:
    """Optimize all PNG files below a directory without changing their pixels.

    Args:
        directory: Root containing generated PNG artifact files.

    Returns:
        Number of files reduced and total bytes saved.
    """
    optimized_files = 0
    saved_bytes = 0
    for path in sorted(directory.rglob("*.png")):
        saved = optimize_png(path)
        if saved:
            optimized_files += 1
            saved_bytes += saved
    return optimized_files, saved_bytes


def main() -> int:
    """Optimize generated documentation PNGs and print the measured size reduction."""
    if len(sys.argv) != 2:
        sys.stderr.write("Usage: optimize_png_artifacts.py DIRECTORY\n")
        return 2

    directory = Path(sys.argv[1])
    if not directory.is_dir():
        sys.stderr.write(f"PNG artifact directory does not exist: {directory}\n")
        return 2

    optimized_files, saved_bytes = optimize_png_artifacts(directory)
    sys.stdout.write(
        f"png-optimization=lossless files={optimized_files} bytes_saved={saved_bytes}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
