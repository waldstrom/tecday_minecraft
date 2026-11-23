"""Bounded, georeferenced RGB sampling and perceptual block-color matching.

The output grid is north-up EPSG:2056, exactly like the terrain grid. A fourth
NIR band is never used as alpha unless the raster explicitly labels it alpha.
No contrast stretch or seasonal inference is applied to the source imagery.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import sys

from .minecraft import PALETTE, PHOTO_PALETTES


def _warn(warnings, message):
    if message not in warnings and len(warnings) < 100:
        warnings.append(message)


def _check(cancelled):
    if cancelled and cancelled():
        raise InterruptedError("Verarbeitung abgebrochen.")


def read_receipts(manifest_path=None) -> dict:
    """Read provenance only; never download or infer metadata from map pixels."""
    records = {}
    if manifest_path:
        try:
            path = Path(manifest_path)
            if path.stat().st_size <= 16 * 1024 * 1024:
                manifest = json.loads(path.read_text(encoding="utf-8"))
                for item in manifest.get("files", []):
                    if isinstance(item, dict) and item.get("local_path"):
                        records[str(Path(item["local_path"]).resolve())] = item
                        usable = item.get("usable_paths", {})
                        if isinstance(usable, dict):
                            for values in usable.values():
                                for value in values if isinstance(values, list) else []:
                                    records[str(Path(value).resolve())] = item
        except (OSError, ValueError, TypeError):
            pass
    return records


def source_record(path: Path, receipts=None) -> dict:
    path = path.expanduser().resolve()
    receipt = (receipts or {}).get(str(path), {})
    if not receipt:
        try:
            sidecar = path.with_name(path.name + ".asset.json")
            if sidecar.stat().st_size < 1024 * 1024:
                loaded = json.loads(sidecar.read_text(encoding="utf-8"))
                receipt = loaded if isinstance(loaded, dict) else {}
        except (OSError, ValueError):
            pass
    date = receipt.get("acquisition_datetime") or receipt.get("datetime")
    year = receipt.get("acquisition_year")
    year_match = re.search(r"swissimage[^/]*?[_-]((?:19|20)\d{2})[_-]", path.name.lower())
    if year is None and year_match:
        year = int(year_match.group(1))
    if year is None and date and re.match(r"^(?:19|20)\d{2}(?:-|$)", str(date)):
        year = int(str(date)[:4])
    try:
        year = int(year) if year is not None else None
    except (ValueError, TypeError):
        year = None
    return {
        "local_path": str(path), "filename": path.name,
        "url": receipt.get("url"), "collection": receipt.get("collection"),
        "item_id": receipt.get("item_id"), "source_datetime": date,
        "acquisition_year": year,
        "date_basis": "catalog" if date else "official_filename" if year_match else "unknown",
        "season": "not_verified", "attribution": receipt.get("attribution"),
        "sha256": receipt.get("sha256"), "source_url": receipt.get("source_url"),
        "license_url": receipt.get("license_url"),
    }


@dataclass
class OrthophotoGrid:
    rgb: object
    valid: object
    source_index: object
    sources: list[dict]
    excluded_sources: list[dict]

    def metadata(self) -> dict:
        import numpy as np
        used = []
        for i, source in enumerate(self.sources):
            count = int(np.count_nonzero(self.source_index == i))
            used.append({**source, "contributing_pixels": count})
        return {
            "coverage_fraction": float(self.valid.mean()),
            "covered_columns": int(self.valid.sum()),
            "missing_columns": int((~self.valid).sum()),
            "sources": used, "excluded_by_year": self.excluded_sources,
            "acquisition_years": sorted({s["acquisition_year"] for s in used
                                         if s["contributing_pixels"] and s["acquisition_year"] is not None}),
            "season": "not_verified",
            "resampling": "average, valid RGB pixels only; no histogram stretch",
            "overlap_rule": "newer source dates overwrite older valid pixels; unknown dates first",
        }


def read_orthophoto(paths, bounds, resolution, shape, warnings, cancelled=None,
                   manifest_path=None, year_cutoff=None, progress=None) -> OrthophotoGrid:
    """Sample AOI pixels through GDAL's bounded warp, including masks/alpha.

    Source tiles are ordered by their recorded date, independent of path order.
    Unknown-date local rasters are allowed but never presented as a verified year.
    Invalid pixels in a newer image do not erase older valid coverage.
    """
    import numpy as np
    import rasterio
    from rasterio.enums import ColorInterp, Resampling
    from rasterio.transform import from_origin
    from rasterio.vrt import WarpedVRT

    receipts = read_receipts(manifest_path)
    sources = [source_record(Path(p), receipts) for p in dict.fromkeys(map(str, paths))]
    excluded = [s for s in sources if year_cutoff is not None
                and s["acquisition_year"] is not None and s["acquisition_year"] > int(year_cutoff)]
    sources = [s for s in sources if s not in excluded]
    sources.sort(key=lambda s: (s["acquisition_year"] or 0, str(s["source_datetime"] or ""), s["filename"], s["local_path"]))
    if excluded:
        _warn(warnings, f"{len(excluded)} Luftbildquelle(n) nach dem gewählten Aufnahmejahr {year_cutoff} ausgelassen.")
    if year_cutoff is not None and any(s["acquisition_year"] is None for s in sources):
        _warn(warnings, "Lokale Luftbilder ohne bekanntes Aufnahmejahr können nicht anhand des Jahrfilters geprüft werden.")
    rgb = np.zeros((*shape, 3), dtype=np.uint8)
    valid = np.zeros(shape, dtype=bool)
    source_index = np.full(shape, -1, dtype=np.int16)
    transform = from_origin(bounds[0], bounds[3], resolution, resolution)
    for i, source in enumerate(sources):
        _check(cancelled)
        if progress:
            progress(i, len(sources))
        path = Path(source["local_path"])
        if not path.is_file():
            raise ValueError(f"Orthofoto fehlt: {path}")
        if sys.platform == "emscripten":
            from .browser_raster import open_raster
            source_context = open_raster(path, bounds)
        else:
            source_context = rasterio.open(path)
        with source_context as src:
            if not src.crs:
                raise ValueError(f"Orthofoto hat kein Koordinatensystem: {path.name}")
            if src.count < 3:
                raise ValueError(f"Orthofoto benötigt mindestens drei RGB-Bänder: {path.name}")
            interpretations = list(src.colorinterp)
            if all(color in interpretations for color in (ColorInterp.red, ColorInterp.green, ColorInterp.blue)):
                indexes = [interpretations.index(color) + 1 for color in
                           (ColorInterp.red, ColorInterp.green, ColorInterp.blue)]
            else:
                indexes = [1, 2, 3]
            source["rgb_bands"] = indexes
            source["band_count"] = src.count
            source["source_crs"] = src.crs.to_string()
            source["alpha_used"] = ColorInterp.alpha in interpretations
            source["ignored_bands"] = [b for b in range(1, src.count + 1) if b not in indexes
                                       and interpretations[b - 1] != ColorInterp.alpha]
            # Generated alpha preserves coverage and internal dataset masks without
            # treating a valid black RGB pixel as transparent/no-data.
            from .raster_windows import source_window
            window = source_window(src, src.crs, transform, shape)
            if window is None:
                continue
            section = window.toslices()
            with WarpedVRT(src, crs="EPSG:2056", transform=transform,
                           width=shape[1], height=shape[0], dtype="float32",
                           resampling=Resampling.average, warp_mem_limit=128,
                           add_alpha=ColorInterp.alpha not in interpretations) as vrt:
                tile = vrt.read(indexes=indexes, window=window, masked=True)
                mask = np.ma.getmaskarray(tile).any(axis=0)
                values = np.asarray(tile.data, dtype=np.float32)
                tile_valid = ~mask & np.isfinite(values).all(axis=0)
                # GDAL exposes float alpha as an ordinary band, so masked=True
                # alone is insufficient after a float warp (all_valid masks).
                alpha_index = list(vrt.colorinterp).index(ColorInterp.alpha) + 1
                alpha = vrt.read(alpha_index, window=window)
                tile_valid &= np.isfinite(alpha) & (alpha > 0)
            if np.any(tile_valid):
                selected = values[:, tile_valid]
                if selected.min() < 0 or selected.max() > 255.001:
                    raise ValueError(f"RGB-Werte außerhalb 0–255 in {path.name}. "
                                     "Bitte ein RGB-Orthofoto mit 8-Bit-Farbwerten verwenden; "
                                     "automatische Kontraststreckung würde die Originalfarben verändern.")
                rgb[section][tile_valid] = np.rint(selected.T).clip(0, 255).astype(np.uint8)
                valid[section][tile_valid] = True
                source_index[section][tile_valid] = i
    if not np.any(valid):
        _warn(warnings, "Keine gültige Orthofoto-Abdeckung im Ausschnitt; die Welt verwendet die semantischen Standardmaterialien.")
    elif not np.all(valid):
        _warn(warnings, f"Orthofotos decken {float(valid.mean()):.1%} der Blockspalten ab. "
                        "Bereiche ohne gültige Bilddaten behalten ihre semantischen Standardmaterialien.")
    return OrthophotoGrid(rgb, valid, source_index, sources, excluded)


def rgb_to_lab(rgb):
    """sRGB (0..255) to CIE L*a*b*, D65 white, without gamut modification."""
    import numpy as np
    values = np.asarray(rgb, dtype=np.float64) / 255.
    linear = np.where(values <= .04045, values / 12.92, ((values + .055) / 1.055) ** 2.4)
    xyz = linear @ np.asarray([[.4124564, .3575761, .1804375],
                               [.2126729, .7151522, .0721750],
                               [.0193339, .1191920, .9503041]]).T
    xyz /= np.asarray([.95047, 1., 1.08883])
    delta = 6. / 29.
    f = np.where(xyz > delta ** 3, np.cbrt(xyz), xyz / (3 * delta ** 2) + 4. / 29.)
    return np.stack((116 * f[..., 1] - 16,
                     500 * (f[..., 0] - f[..., 1]),
                     200 * (f[..., 1] - f[..., 2])), axis=-1)


@lru_cache(maxsize=2)
def _palette_tree(mode):
    import numpy as np
    from scipy.spatial import cKDTree
    if mode not in PHOTO_PALETTES:
        raise ValueError("Materialpalette muss 'balanced' oder 'natural' sein.")
    indexes = np.asarray(PHOTO_PALETTES[mode], dtype=np.uint8)
    colors = np.asarray([PALETTE[int(i)][2] for i in indexes], dtype=np.uint8)
    return cKDTree(rgb_to_lab(colors)), indexes


def match_materials(rgb, valid=None, palette="balanced", cancelled=None, candidate_ids=None):
    """Match average block-footprint colors with ΔE76; bounded batches in Lab."""
    import numpy as np
    rgb = np.asarray(rgb)
    if rgb.ndim != 3 or rgb.shape[2] != 3:
        raise ValueError("Farbraster muss die Form [Zeilen, Spalten, RGB] haben.")
    if valid is None:
        valid = np.ones(rgb.shape[:2], dtype=bool)
    valid = np.asarray(valid, dtype=bool)
    if valid.shape != rgb.shape[:2]:
        raise ValueError("Farbmaske und Farbraster haben verschiedene Größen.")
    if candidate_ids is None:
        tree, candidates = _palette_tree(palette)
    else:
        from scipy.spatial import cKDTree
        candidates = np.asarray(candidate_ids, dtype=np.uint8)
        if not len(candidates):
            raise ValueError("Semantische Materialfamilie ist leer.")
        tree = cKDTree(rgb_to_lab(np.asarray([PALETTE[int(i)][2] for i in candidates], dtype=np.uint8)))
    materials = np.zeros(valid.shape, dtype=np.uint8)
    error = np.full(valid.shape, np.nan, dtype=np.float32)
    pixels = rgb.reshape(-1, 3)
    mask, output, delta = valid.ravel(), materials.ravel(), error.ravel()
    # All 24-bit sRGB colors fit into a direct table. On large aerial images
    # neighbouring blocks repeat colors even across batches and source tiles.
    memoize = rgb.dtype == np.uint8 and np.count_nonzero(mask) >= 1024 * 1024
    if memoize:
        color_material = np.full(1 << 24, 255, np.uint8)
        color_delta = np.empty(1 << 24, np.float32)
    for start in range(0, len(mask), 32768):
        _check(cancelled)
        rows = np.flatnonzero(mask[start:start + 32768]) + start
        if not len(rows):
            continue
        colors = pixels[rows]
        if memoize:
            keys = colors[:, 0].astype(np.uint32) << 16
            keys |= colors[:, 1].astype(np.uint32) << 8
            keys |= colors[:, 2]
            missing = color_material[keys] == 255
            if missing.any():
                unseen, first = np.unique(keys[missing], return_index=True)
                distance, index = tree.query(rgb_to_lab(colors[missing][first]), workers=1)
                color_material[unseen], color_delta[unseen] = candidates[index], distance
            output[rows], delta[rows] = color_material[keys], color_delta[keys]
        else:
            distance, index = tree.query(rgb_to_lab(colors), workers=1)
            output[rows], delta[rows] = candidates[index], distance
    return materials, error


def save_comparison_images(directory: Path, photo: OrthophotoGrid, surfaces):
    """Native grid images; missing imagery stays transparent, never black fill."""
    import numpy as np
    from PIL import Image
    rgba = np.dstack((photo.rgb, np.asarray(photo.valid, dtype=np.uint8) * 255))
    Image.fromarray(rgba).save(directory / "orthophoto.png")
    colors = np.asarray([p[2] for p in PALETTE], dtype=np.uint8)
    Image.fromarray(colors[surfaces]).save(directory / "materials.png")


def large_uniform_areas(materials, eligible, minimum_cells, cancelled=None):
    """Find four-connected components of the same block, excluding functional geometry."""
    import numpy as np
    from scipy.ndimage import label

    selected = np.zeros_like(eligible, dtype=bool)
    counts = np.bincount(materials[eligible])
    for block in np.flatnonzero(counts >= minimum_cells):
        if cancelled and cancelled():
            raise InterruptedError("Flächenerkennung abgebrochen.")
        labels, _ = label(eligible & (materials == block))
        large = np.bincount(labels.ravel()) >= minimum_cells
        large[0] = False
        selected |= large[labels]
    return selected
