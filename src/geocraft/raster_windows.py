"""Bounded, pixel-aligned windows for optional Swiss AOI raster sources.

Provider limits apply to each window, not the complete user-selected area.
The exported GeoTIFF always retains one shared LV95 grid and resolution.
"""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from pathlib import Path

MAX_TILE_CELLS = 1024
MAX_OUTPUT_SIDE = 16_384
MAX_OUTPUT_CELLS = 64_000_000


@dataclass(frozen=True)
class GridTile:
    col: int
    row: int
    width: int
    height: int

    @property
    def key(self) -> str:
        return f"r{self.row}-c{self.col}-h{self.height}-w{self.width}"


def output_grid(bbox, resolution, source_name: str):
    from .catalog import validate_bbox

    bounds = validate_bbox(bbox)
    try:
        resolution = float(resolution)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{source_name}: ungültige Rasterauflösung.") from exc
    if not math.isfinite(resolution) or not 0.5 <= resolution <= 20:
        raise ValueError(f"{source_name}: Auflösung muss zwischen 0,5 und 20 Metern liegen.")
    width = math.ceil((bounds[2] - bounds[0]) / resolution)
    height = math.ceil((bounds[3] - bounds[1]) / resolution)
    if (max(width, height) > MAX_OUTPUT_SIDE or width * height > MAX_OUTPUT_CELLS):
        raise ValueError(
            f"{source_name}: Ausgaberaster überschreitet das Sicherheitsbudget von "
            f"{MAX_OUTPUT_SIDE} Zellen pro Seite und {MAX_OUTPUT_CELLS:,} Zellen insgesamt. "
            "Meter pro Block erhöhen oder einen kleineren Ausschnitt wählen."
        )
    return bounds, resolution, width, height


def grid_tiles(bounds, resolution, width, height, *, max_cells=MAX_TILE_CELLS, max_metres=None):
    """Yield aligned top-down tiles, optionally respecting a provider's metre limit."""
    pixels = int(max_cells)
    if max_metres is not None:
        pixels = min(pixels, math.floor(float(max_metres) / resolution))
    if pixels < 1:
        raise ValueError("Abfragelimit ist kleiner als eine Rasterzelle.")
    for row in range(0, height, pixels):
        for col in range(0, width, pixels):
            yield GridTile(col, row, min(pixels, width - col), min(pixels, height - row))


def tile_bounds(bounds, resolution, tile: GridTile):
    x0 = bounds[0] + tile.col * resolution
    y1 = bounds[3] - tile.row * resolution
    return [x0, y1 - tile.height * resolution, x0 + tile.width * resolution, y1]


def split_tile(tile: GridTile):
    """Split at pixel boundaries so recursive polygon queries cannot leave seams."""
    if tile.width == 1 and tile.height == 1:
        return []
    widths = [tile.width // 2, tile.width - tile.width // 2] if tile.width > 1 else [1]
    heights = [tile.height // 2, tile.height - tile.height // 2] if tile.height > 1 else [1]
    result = []
    row = tile.row
    for height in heights:
        col = tile.col
        for width in widths:
            result.append(GridTile(col, row, width, height))
            col += width
        row += height
    return result


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def source_window(source, crs, transform, shape):
    """Intersection in destination pixels, conservatively rounded at tile seams."""
    from rasterio.crs import CRS
    from rasterio.warp import transform_bounds
    from rasterio.windows import Window, from_bounds

    extent = source.bounds
    if CRS.from_user_input(crs) != CRS.from_epsg(2056):
        extent = transform_bounds(crs, "EPSG:2056", *extent, densify_pts=41)
    win = from_bounds(*extent, transform=transform)
    # One guard pixel covers floating point edges; GDAL decides actual validity.
    c0 = max(0, math.floor(win.col_off) - 1)
    r0 = max(0, math.floor(win.row_off) - 1)
    c1 = min(shape[1], math.ceil(win.col_off + win.width) + 1)
    r1 = min(shape[0], math.ceil(win.row_off + win.height) + 1)
    if c0 < c1 and r0 < r1:
        return Window(c0, r0, c1 - c0, r1 - r0)
