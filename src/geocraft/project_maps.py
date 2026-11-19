"""Map the actual project inputs in LV95, with bounded vector/raster output."""
from __future__ import annotations

import io
import json
import math
from pathlib import Path

from .catalog import validate_bbox

RASTERS = {
    "orthophoto": ("SWISSIMAGE · lokale RGB-Daten", "#819b67"),
    "dem": ("Geländehöhe · swissALTI3D", "#b6a487"),
    "vegetation": ("Vegetationshöhe · LFI-CHM", "#218454"),
    "forest_mix": ("Waldmischungsgrad · LFI", "#428b6b"),
    "habitat": ("Lebensraumkarte · WSL / BAFU", "#9aa572"),
    "surface": ("Oberflächenhöhe · DSM", "#9c8a63"),
    "bathymetry": ("Seegrund · swissBATHY3D", "#5f92b3"),
}
VECTORS = {
    "buildings": ("Gebäude · reale Geometrien", "#c47d5b"),
    "landcover": ("Bodenbedeckung · swissTLM3D", "#83a966"),
    "roads": ("Straßen und Wege", "#f2d697"),
    "railways": ("Bahnlinien und Gleisareale", "#687074"),
    "water": ("Gewässer", "#63a5c4"),
    "trees": ("Einzelbäume und Gehölze", "#3f8456"),
    "structures": ("Bauwerke und Nutzungsflächen", "#b7a097"),
    "semantics": ("Zusätzliche thematische Geodaten", "#b28cc1"),
}


def _paths(project, category):
    paths = list(project.get("paths", {}).get(category, []))
    if category in VECTORS and category not in ("buildings", "semantics"):
        paths += project.get("paths", {}).get("tlm", [])
    if category == "semantics":
        data = project.get("semantic_data") or {}
        paths = [data["path"]] if data.get("path") else []
    return list(dict.fromkeys(p for p in paths if Path(p).exists()))


def map_layers(project):
    layers = []
    for category, (title, color) in {**RASTERS, **VECTORS}.items():
        paths = _paths(project, category)
        legend = [{"label": title.split(" · ")[0], "color": color}]
        if category == "vegetation":
            legend = [{"label": label, "color": color} for label, color in (
                ("0–2 m", "#edf3c5"), ("2–10 m", "#a1c864"),
                ("10–25 m", "#4c9a4c"), ("25–45 m", "#17673d"), (">45 m", "#073f2e"))]
        if category == "forest_mix":
            legend = [{"label": "geringer Laubbaumanteil", "color": "#28584c"},
                      {"label": "hoher Laubbaumanteil", "color": "#bed36b"}]
        layers.append({"id": category, "title": title, "type": "raster" if category in RASTERS else "vector",
            "available": bool(paths), "renderable": bool(paths), "path_count": len(paths), "color": color,
            "description": "Darstellung der tatsächlich eingebundenen Dateien im Kartenausschnitt.", "legend": legend})
    semantic = project.get("semantic_data") or {}
    return {"layers": layers, "warnings": semantic.get("warnings", []), "crs": "EPSG:2056"}


def _bounds(value):
    raw = value.split(",") if isinstance(value, str) else value
    try:
        bounds = validate_bbox(raw)
    except (ValueError, TypeError) as exc:
        raise ValueError("Ungültiger LV95-Kartenausschnitt.") from exc
    if max(bounds[2] - bounds[0], bounds[3] - bounds[1]) > 100_000:
        raise ValueError("Für lokale Daten auf höchstens 100 km Kartenbreite hineinzoomen.")
    return bounds


def _safe_properties(properties):
    result = {}
    for key, value in properties.items():
        if hasattr(value, "item"):
            value = value.item()
        if isinstance(value, float) and not math.isfinite(value):
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            result[str(key)] = value[:500] if isinstance(value, str) else value
    return result


def vector_layer(project, category, bounds, size=768, limit=2500):
    from shapely import force_2d, make_valid
    from shapely.geometry import box, mapping, shape
    from .processing import _vector_features, building_footprint
    paths = _paths(project, category)
    warnings, features = [], []
    clipped = box(*bounds)
    truncated = False
    overview = category == "buildings" and max(bounds[2]-bounds[0], bounds[3]-bounds[1]) > 1500
    if category == "buildings":
        limit = min(limit, 600 if overview else 1000)
    if category == "semantics":
        data = json.loads(Path(paths[0]).read_text(encoding="utf-8")) if paths else {}
        iterator = ({"geometry": shape(f["geometry"]), "properties": f.get("properties", {}),
                     "layer": f.get("properties", {}).get("_semantic_source", "semantics")}
                    for f in data.get("features", []) if f.get("geometry"))
    else:
        iterator = _vector_features(paths, category, bounds, warnings, lambda: False,
                                    project.get("paths", {}).get("tlm", []), overview=overview,
                                    footprints_only=category == "buildings")
    tolerance = max(bounds[2] - bounds[0], bounds[3] - bounds[1]) / size * .35
    for source in iterator:
        geometry = source["geometry"]
        if overview:
            geom = geometry.envelope
        elif category == "buildings" and source.get("surface_3d"):
            geom = building_footprint(geometry)
        else:
            geom = force_2d(geometry)
        if not geom.is_valid:
            geom = make_valid(geom)
        if geom.is_empty or not geom.intersects(clipped):
            continue
        geom = geom.intersection(clipped).simplify(tolerance, preserve_topology=True)
        if geom.is_empty:
            continue
        if len(features) >= limit:
            truncated = True
            break
        props = _safe_properties(source["properties"])
        props.update(_layer=source["layer"], _map_category=category)
        features.append({"type": "Feature", "geometry": mapping(geom), "properties": props})
    if truncated:
        warnings.append(f"Kartenvorschau auf {limit} Objekte begrenzt. Für weitere Details hineinzoomen.")
    return {"type": "FeatureCollection", "crs": {"type": "name", "properties": {"name": "EPSG:2056"}},
            "bbox": bounds, "features": features, "feature_count": len(features),
            "truncated": truncated, "representation": "envelopes" if overview else "geometry", "warnings": warnings}


def raster_layer(project, category, bounds, size=768):
    import numpy as np
    import rasterio
    from PIL import Image
    from rasterio.enums import ColorInterp, Resampling
    from rasterio.transform import from_bounds
    from rasterio.vrt import WarpedVRT
    paths = _paths(project, category)
    rgba = np.zeros((size, size, 4), dtype=np.uint8)
    values = np.full((size, size), np.nan, dtype=np.float32)
    transform = from_bounds(*bounds, size, size)
    for path in paths:
        with rasterio.open(path) as source:
            if not source.crs:
                # The processor may have verified ASCII grid CRS in a receipt.
                # Keep the preview explicit instead of guessing a source CRS.
                raise ValueError(f"Für die Karte fehlt das CRS in {Path(path).name}.")
            with WarpedVRT(source, crs="EPSG:2056", transform=transform, width=size, height=size,
                           dtype="float32",
                           resampling=Resampling.nearest if category == "habitat" else Resampling.average,
                           warp_mem_limit=64,
                           add_alpha=ColorInterp.alpha not in source.colorinterp) as vrt:
                if category == "orthophoto":
                    if source.count < 3:
                        raise ValueError("Ein Luftbild benötigt drei RGB-Bänder.")
                    colors = list(source.colorinterp)
                    indexes = ([colors.index(c) + 1 for c in (ColorInterp.red, ColorInterp.green, ColorInterp.blue)]
                        if all(c in colors for c in (ColorInterp.red, ColorInterp.green, ColorInterp.blue)) else [1, 2, 3])
                    pixels = vrt.read(indexes, masked=True)
                    mask = ~np.ma.getmaskarray(pixels).any(axis=0) & np.isfinite(pixels.data).all(axis=0)
                    alpha_index = list(vrt.colorinterp).index(ColorInterp.alpha) + 1
                    mask &= vrt.read(alpha_index) > 0
                    rgba[mask, :3] = np.clip(np.moveaxis(pixels.data, 0, 2)[mask], 0, 255).astype(np.uint8)
                    rgba[mask, 3] = 220
                else:
                    pixels = vrt.read(1, masked=True)
                    mask = ~np.ma.getmaskarray(pixels) & np.isfinite(pixels.data)
                    alpha_index = list(vrt.colorinterp).index(ColorInterp.alpha) + 1
                    mask &= vrt.read(alpha_index) > 0
                    values[mask] = pixels.data[mask]
    if category != "orthophoto":
        valid = np.isfinite(values)
        if valid.any():
            if category == "habitat":
                from .habitat import habitat_rule
                from .minecraft import PALETTE
                colors = {"minecraft:" + p[0]: p[2] for p in PALETTE}
                for code in np.unique(values[valid]):
                    rule = habitat_rule(int(code))
                    if rule:
                        rgba[valid & (values == code), :3] = colors.get(rule.material, (145, 152, 132))
            elif category == "forest_mix":
                fraction = np.clip(values / 100, 0, 1)
                colors = np.array([40, 88, 76]) + fraction[..., None] * np.array([150, 123, -31])
                rgba[valid, :3] = np.clip(colors[valid], 0, 255).astype(np.uint8)
            elif category == "vegetation":
                colors = np.asarray([(237, 243, 197), (161, 200, 100), (76, 154, 76), (23, 103, 61), (7, 63, 46)], dtype=np.uint8)
                index = np.digitize(values, [2, 10, 25, 45])
                rgba[valid, :3] = colors[index[valid]]
            else:
                low, high = np.percentile(values[valid], [2, 98])
                fraction = np.clip((values - low) / max(1.0, high - low), 0, 1)
                low_color, high_color = (np.array([65, 104, 90]), np.array([241, 222, 178]))
                if category == "bathymetry":
                    low_color, high_color = np.array([29, 68, 116]), np.array([157, 210, 229])
                rgb = low_color + fraction[..., None] * (high_color - low_color)
                rgba[valid, :3] = np.clip(rgb[valid], 0, 255).astype(np.uint8)
            rgba[valid, 3] = 205
    buffer = io.BytesIO()
    Image.fromarray(rgba).save(buffer, format="PNG")
    return buffer.getvalue()


def project_map_data(project, category, bbox, size=768):
    if category not in RASTERS and category not in VECTORS:
        raise ValueError("Unbekannte lokale Kartenebene.")
    if not 256 <= size <= 1024:
        raise ValueError("Kartengröße muss zwischen 256 und 1024 Pixeln liegen.")
    bounds = _bounds(bbox)
    if not _paths(project, category):
        raise FileNotFoundError("Für diese Ebene sind noch keine lokalen Daten eingebunden.")
    if category in RASTERS:
        return raster_layer(project, category, bounds, size), "image/png"
    return vector_layer(project, category, bounds, size), "application/geo+json"
