"""Tiled WSL Habitat Map AOI import with published TypoCH codes.

The v1.2 product is vector data, not a national Cloud Optimized GeoTIFF.
Each official identify request is bounded to 1024 cells and 4096 metres; when
200 results indicate possible truncation, subdivide by pixel boundaries until
the answer is unambiguous. Only the requested local AOI is rasterized.

Code meanings come from the publisher's v1.2 CSV (see _habitat_codes.py).
Minecraft materials and symbolic tree kinds are explicit rendering choices.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from ._habitat_codes import HABITAT_CODES, SOURCE_SHA256
from .raster_windows import (MAX_TILE_CELLS, grid_tiles, output_grid, sha256_file, split_tile,
                             tile_bounds)
from .semantics import SemanticRule

COLLECTION = "ch.bafu.lebensraumkarte-schweiz"
IDENTIFY_URL = "https://api3.geo.admin.ch/rest/services/ech/MapServer/identify"
PRODUCT_URL = "https://www.envidat.ch/metadata/the-habitat-map-of-switzerland-v1_2-2025"
DOI = "https://doi.org/10.16904/envidat.723"
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
CODEBOOK_URL = ("https://www.envidat.ch/dataset/d6182107-2086-49c0-97dd-f3a77056157c/"
                "resource/28aace15-eb00-4ec2-98ef-b55acc18286f/download/typoch_num_lookuptable_26112025.csv")
ATTRIBUTION = ("Price, B., Kolecka, N., Ginzler, C., Rüetschi, M., Allemann, R., Bubula, E., "
               "Joseph, C. (2025). The Habitat Map of Switzerland v1.2. WSL / BAFU. "
               "https://doi.org/10.16904/envidat.723. CC BY 4.0.")
MAX_FEATURES = 200
MAX_BYTES = 12_000_000
MAX_AOI_METRES = 4096
MAX_QUERIES = 4096


def _check(cancelled):
    if cancelled and cancelled():
        raise InterruptedError("Lebensraumkarten-Download abgebrochen.")


def _grid(bbox, resolution):
    return output_grid(bbox, resolution, "Lebensraumkarte")


def discover_habitat_asset(bbox_lv95, resolution=2):
    """Describe a bounded feature snapshot; availability is checked on download."""
    bounds, resolution, width, height = _grid(bbox_lv95, resolution)
    identifier = hashlib.sha256(json.dumps([COLLECTION, bounds, resolution]).encode()).hexdigest()[:20]
    return {
        "id": identifier, "dataset": "habitat", "title": "WSL-Lebensraumkarte v1.2 – Gebietsausschnitt",
        "url": IDENTIFY_URL, "filename": f"habitat-v1_2-{identifier}.tif", "format": "GeoTIFF (AOI aus Polygonen)",
        "download_mode": "feature_window", "size_bytes": None, "checksum_sha256": None,
        "collection": COLLECTION, "item_id": f"habitat-v1_2-{identifier}", "datetime": None,
        "reference_year": 2025, "acquisition_year": None, "acquisition_datetime": None,
        "date_kind": "classified_multi_year_map", "season_verified": False, "source_version": "1.2",
        "date_note": "Lebensraumkarte v1.2 2025; Klassifikation aus mehreren Quelldatensätzen, kein Bildaufnahmedatum.",
        "bbox_lv95": bounds, "resolution_m": resolution, "resolution": resolution,
        "output_cells": [width, height],
        "chunk_count_estimate": sum(1 for _ in grid_tiles(bounds, resolution, width, height,
                                        max_cells=MAX_TILE_CELLS, max_metres=MAX_AOI_METRES)),
        "max_chunk_cells": MAX_TILE_CELLS, "max_chunk_metres": MAX_AOI_METRES,
        "scope": "aoi", "requires_confirmation": False, "epsg": 2056, "proj:epsg": 2056,
        "provider": "WSL / Bundesamt für Umwelt BAFU", "attribution": ATTRIBUTION,
        "license": "Creative Commons Attribution (CC BY 4.0)", "license_url": LICENSE_URL,
        "source_url": PRODUCT_URL, "doi": DOI, "codebook_url": CODEBOOK_URL,
        "codebook_sha256": SOURCE_SHA256, "query_limit": MAX_FEATURES,
        "availability_note": "Hintergrunddownload in begrenzten 1024-Zellen/4096-m-Kacheln; bei 200 Polygonen automatisch feinere Teilabfragen, Wiederaufnahme nach Abbruch.",
    }


def _integer_code(value):
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
        if math.isfinite(number) and number.is_integer() and int(number) in HABITAT_CODES:
            return int(number)
    except (TypeError, ValueError, OverflowError):
        pass
    return None


def habitat_code(properties):
    """Read an explicit numeric field or the official label's TypoCH prefix.

    The live identify service exposes labels such as ``8.2.3 Hackfruchtacker``;
    it does not expose the original numeric field. Removing dots is accepted
    only if the result occurs in the verified publisher codebook.
    """
    values = {str(key).casefold(): value for key, value in properties.items()}
    for key in ("typoch_num", "typoch_number", "_habitat_code"):
        if key in values:
            code = _integer_code(values[key])
            if code is not None:
                return code
    for key in ("typoch", "typoch_de", "typoch_fr", "typoch_it"):
        value = values.get(key)
        if value is None:
            continue
        # Do not accept a class hidden in arbitrary text, or 6.3a as 6.3.
        match = re.match(r"^(?:STR)?([0-9]+(?:\.[0-9]+)*)(?=\s|$)", str(value).strip())
        if match:
            code = _integer_code(match[1].replace(".", ""))
            if code is not None:
                return code
    return None


def habitat_rule(code) -> SemanticRule | None:
    """Return coarse, honest rendering rules for a published numeric habitat.

    Precise TLM roads, rails, buildings and water are applied later with higher
    priorities. Forest genus is a visual approximation (oak/spruce), not a claim
    that an individual measured tree belongs to that Minecraft species.
    """
    code = _integer_code(code)
    if code is None:
        return None
    major, group, _ = HABITAT_CODES[code]

    def rule(name, material, priority=12, **kwargs):
        return SemanticRule(name, "minecraft:" + material, priority, **kwargs)

    if major == 1:
        if group == 14:
            return rule("underground_water", "stone", 0, skip=True)
        if group == 13:
            return rule("spring", "moss_block", 18)
        return rule("river" if group == 12 else "water_body", "water", 70, category="water")
    if major == 2:
        if group == 20 and code != 201:
            return rule("artificial_bank", "cobblestone", 28)
        if group in (23, 25):
            return rule("wet_meadow", "grass_block", 18, photo_family="vegetation")
        return rule("wetland", "mud", 22)
    if major == 3:
        if group == 35:
            return rule("cave", "stone", 0, skip=True)
        if group == 31:
            return rule("glacier", "ice", 65)
        if group in (32, 33):
            return rule("alluvium" if group == 32 else "scree", "gravel", 30)
        return rule("rock", "stone", 30)
    if major == 4:
        if group == 41:
            return rule("rock_pioneer_vegetation", "mossy_cobblestone", 16, photo_family="vegetation")
        name = {40: "managed_lawn", 42: "dry_grassland", 43: "alpine_grassland", 44: "snowbed_vegetation",
                45: "meadow_pasture", 46: "fallow_grassland"}.get(group, "grassland")
        return rule(name, "grass_block", 12, photo_family="vegetation")
    if major == 5:
        if group == 53:
            return rule("scrub", "coarse_dirt", 20, tree_kind="shrub", photo_family="vegetation", height_m=2)
        if group == 54:
            return rule("heath", "moss_block", 17, photo_family="vegetation")
        return rule("forest_clearing" if group == 52 else "tall_herbs", "grass_block", 14,
                    photo_family="vegetation")
    if major == 6:
        kind = "oak" if group in (61, 62, 63) or code == 601 else "spruce" if group in (64, 66) or code == 602 else "mixed"
        return rule("woodland" if group == 60 else "forest", "podzol", 20,
                    tree_kind=kind, photo_family="vegetation")
    if major == 7:
        return rule("ruderal_ground", "coarse_dirt", 15, photo_family="vegetation")
    if major == 8:
        if code == 816:
            return rule("vineyard", "coarse_dirt", 24, tree_kind="vineyard", photo_family="vegetation")
        if code in (811, 812, 813, 814, 815):
            return rule("orchard", "grass_block", 23, tree_kind="orchard", photo_family="vegetation")
        return rule("cropland" if group == 82 else "planted_area", "dirt", 16, photo_family="vegetation")
    if major == 9:
        if code == 934:
            return rule("railway", "gravel", 75, category="railways")
        if group == 93:
            return rule("path" if str(code).startswith("933") else "road",
                        "dirt_path" if str(code).startswith("933") else "gray_concrete", 72, category="roads")
        if code == 901 or group == 91:
            return rule("bare_ground", "coarse_dirt", 20)
        # Building footprints remain ground colour only. Height comes from
        # swissBUILDINGS3D/TLM geometry, never the habitat class.
        return rule("building_footprint" if group == 92 else "sealed_surface", "light_gray_concrete", 25,
                    photo_family="built")
    return None


def _fetch_features(bounds, cancelled):
    from .catalog import _request
    params = {"geometryType": "esriGeometryEnvelope", "geometry": ",".join(map(str, bounds)),
              "geometryFormat": "geojson", "layers": "all:" + COLLECTION, "tolerance": 0,
              "returnGeometry": "true", "sr": 2056, "limit": MAX_FEATURES, "lang": "de"}
    chunks, size = [], 0
    with _request("GET", IDENTIFY_URL, params=params, stream=True,
                  check_cancel=lambda: _check(cancelled)) as response:
        for chunk in response.iter_content(65536):
            _check(cancelled)
            size += len(chunk)
            if size > MAX_BYTES:
                raise ValueError("Die Lebensraumantwort überschreitet 12 MB. Bitte das Gebiet verkleinern.")
            chunks.append(chunk)
    raw = b"".join(chunks)
    payload = json.loads(raw)
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise ValueError("Der Lebensraumdienst liefert keine gültige Feature-Liste.")
    return payload["results"], hashlib.sha256(raw).hexdigest()


def _polygons(geometry):
    if geometry.geom_type == "Polygon":
        yield geometry
    elif hasattr(geometry, "geoms"):
        for part in geometry.geoms:
            yield from _polygons(part)


def _query_cache(destination, asset):
    token = hashlib.sha256(json.dumps({"source": COLLECTION, "url": asset["url"],
        "bbox": asset["bbox_lv95"], "resolution": asset["resolution_m"], "schema": 2},
        sort_keys=True).encode()).hexdigest()[:16]
    return destination.with_name(destination.name + f".chunks-{token}")


def _features_for_tile(directory, tile, bounds, cancelled):
    """Store one verified response, so restart never needs to refetch completed tiles."""
    from .downloads import _atomic_json

    path = directory / (tile.key + ".json")
    if path.is_file():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            records = cached["records"]
            payload = json.dumps(records, sort_keys=True, ensure_ascii=False).encode()
            if (cached.get("collection") == COLLECTION and cached.get("bbox_lv95") == bounds
                    and isinstance(records, list)
                    and cached.get("checksum") == hashlib.sha256(payload).hexdigest()):
                return records, cached["response_sha256"], True
        except (OSError, ValueError, KeyError, TypeError):
            pass
    _check(cancelled)
    records, response_sha = _fetch_features(bounds, cancelled)
    _check(cancelled)
    payload = json.dumps(records, sort_keys=True, ensure_ascii=False).encode()
    _atomic_json(path, {"collection": COLLECTION, "bbox_lv95": bounds, "records": records,
        "response_sha256": response_sha, "checksum": hashlib.sha256(payload).hexdigest()})
    return records, response_sha, False


def download_habitat_window(asset, destination: Path, *, progress=None, cancelled=None):
    """Query adaptively subdivided cells, then mosaic one seamless class TIFF."""
    import numpy as np
    import rasterio
    from rasterio.features import rasterize
    from rasterio.transform import from_origin
    from rasterio.windows import Window
    from shapely import force_2d, make_valid
    from shapely.errors import GEOSException
    from shapely.geometry import box, mapping, shape
    from shapely.ops import unary_union

    _check(cancelled)
    if (asset.get("dataset") != "habitat" or asset.get("collection") != COLLECTION
            or asset.get("url") != IDENTIFY_URL or asset.get("download_mode") != "feature_window"):
        raise ValueError("Nur der verifizierte öffentliche Lebensraumdienst ist für diesen Import erlaubt.")
    bounds, resolution, width, height = _grid(asset["bbox_lv95"], asset["resolution_m"])
    destination = Path(destination)
    from .vegetation import _cached_window
    cached = _cached_window(asset, destination)
    if cached and Path(cached["receipt"].get("source_features_path", "")).is_file():
        return cached

    tiles = list(grid_tiles(bounds, resolution, width, height, max_metres=MAX_AOI_METRES))
    pending = list(reversed(tiles))
    directory = _query_cache(destination, asset)
    leaves = []
    request_count = network_count = subdivision_count = 0
    complete_cells = 0
    if progress:
        progress(5, f"WSL-Lebensraumkarte: {len(tiles)} Startkacheln im Hintergrund abrufen")
    # Query only the AOI. A 200-hit response might be truncated even when its
    # polygons happen to cover all cells, so it must *never* be used as final.
    from .parallel import io_map

    def query(tile):
        _check(cancelled)
        try:
            records, _, reused = _features_for_tile(directory, tile, tile_bounds(bounds, resolution, tile), cancelled)
            return len(records) >= MAX_FEATURES, reused
        except ValueError as exc:
            if "überschreitet 12 MB" not in str(exc):
                raise
            return True, False

    workers = 3 if len(tiles) >= 16 else 1
    with io_map(workers) as map_items:
        while pending:
            _check(cancelled)
            remaining = MAX_QUERIES - request_count
            if remaining <= 0:
                raise ValueError(f"Lebensraumkarte: mehr als {MAX_QUERIES} Teilabfragen nötig; "
                                 "Ausschnitt verkleinern oder die Auflösung reduzieren. Zwischengespeicherte Kacheln bleiben erhalten.")
            batch = [pending.pop() for _ in range(min(workers, remaining, len(pending)))]
            # Read in tile order for deterministic mosaics even when responses arrive out of order.
            for tile, (split, reused) in zip(batch, map_items(query, batch)):
                _check(cancelled)
                request_count += 1
                network_count += not reused
                if split:
                    children = split_tile(tile)
                    if not children:
                        raise ValueError("Lebensraumdienst meldet mindestens 200 Polygone oder zu viele Daten in einer einzelnen Rasterzelle. "
                                         "Vollständigkeit nicht belegbar; Raster nicht als vollständig gespeichert.")
                    pending.extend(reversed(children))
                    subdivision_count += 1
                else:
                    leaves.append(tile)
                    complete_cells += tile.width * tile.height
                if progress and (request_count % 4 == 0 or not pending):
                    percent = 5 + 62 * complete_cells / (width * height)
                    progress(percent, f"Lebensraum-Abfragen {request_count} · fertige Kacheln {len(leaves)} · "
                                      f"{100 * complete_cells / (width * height):.0f} % der Fläche")
    _check(cancelled)
    warnings, features_by_id = [], {}
    rejected = unknown = segment_count = returned_count = valid_count = 0
    class_totals = {}
    response_hashes = []
    aoi = box(*bounds)
    transform = from_origin(bounds[0], bounds[3], resolution, resolution)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".part.tif")
    geojson = destination.with_suffix(".geojson")
    geojson_part = geojson.with_name(geojson.name + ".part")
    fetched_at = datetime.now(timezone.utc).isoformat()
    try:
        with rasterio.open(temporary, "w", driver="GTiff", width=width, height=height, count=1,
                           crs="EPSG:2056", transform=transform, dtype="uint16", nodata=0,
                           tiled=True, blockxsize=256, blockysize=256,
                           compress="lzw" if sys.platform == "emscripten" else "deflate", predictor=2) as output:
            for index, tile in enumerate(leaves, 1):
                _check(cancelled)
                query_bounds = tile_bounds(bounds, resolution, tile)
                records, response_sha, _ = _features_for_tile(directory, tile, query_bounds, cancelled)
                returned_count += len(records)
                response_hashes.append((tile.key, response_sha))
                tile_extent = box(*query_bounds).intersection(aoi)
                entries, seen = [], set()
                for record in records:
                    _check(cancelled)
                    if not isinstance(record, dict) or record.get("layerBodId") != COLLECTION or not record.get("geometry"):
                        rejected += 1
                        continue
                    if not isinstance(record.get("properties"), dict):
                        rejected += 1
                        continue
                    props = dict(record["properties"])
                    code = habitat_code(props)
                    if code is None:
                        unknown += 1
                        continue
                    raw_identity = record.get("featureId", record.get("id"))
                    identity = str(raw_identity) if raw_identity is not None else ""
                    if identity and identity in seen:
                        continue
                    if identity:
                        seen.add(identity)
                    try:
                        geometry = force_2d(shape(record["geometry"]))
                        if not geometry.is_valid:
                            geometry = make_valid(geometry)
                        polygons = list(_polygons(geometry.intersection(tile_extent)))
                        if not polygons:
                            rejected += 1
                            continue
                        geometry = polygons[0] if len(polygons) == 1 else unary_union(polygons)
                    except (ValueError, TypeError, GEOSException):
                        rejected += 1
                        continue
                    if geometry.is_empty or not math.isfinite(geometry.area) or geometry.area <= 0:
                        rejected += 1
                        continue
                    props.update({"_habitat_code": code, "_habitat_source": COLLECTION,
                                  "_source_feature_id": identity})
                    if not identity:
                        identity = "no-id-" + hashlib.sha256(json.dumps(
                            [code, mapping(geometry)], sort_keys=True).encode()).hexdigest()[:20]
                    if identity in features_by_id:
                        previous = features_by_id[identity]
                        previous["parts"].append(geometry)
                    else:
                        features_by_id[identity] = {"type": "Feature", "id": identity,
                            "properties": props, "parts": [geometry]}
                    semantic = habitat_rule(code)
                    entries.append((semantic.priority if semantic else 0, -geometry.area, identity, geometry, code))
                    segment_count += 1
                entries.sort(key=lambda entry: entry[:3])
                local_transform = from_origin(query_bounds[0], query_bounds[3], resolution, resolution)
                data = rasterize([(entry[3], entry[4]) for entry in entries],
                    out_shape=(tile.height, tile.width), transform=local_transform,
                    fill=0, dtype="uint16", all_touched=False)
                valid_count += int(np.count_nonzero(data))
                values, counts = np.unique(data[data != 0], return_counts=True)
                for code, count in zip(values, counts):
                    class_totals[int(code)] = class_totals.get(int(code), 0) + int(count)
                output.write(data, 1, window=Window(tile.col, tile.row, tile.width, tile.height))
                if progress and (index % 4 == 0 or index == len(leaves)):
                    progress(68 + 26 * index / len(leaves), f"TypoCH-Klassifikation {index}/{len(leaves)} Kacheln mosaikiert")
            output.update_tags(classification="TypoCH_NUM", source=PRODUCT_URL, source_version="1.2",
                               codebook=CODEBOOK_URL, reference_year="2025", fetched_at=fetched_at,
                               rasterization="polygon_cell_center", possibly_truncated="false")
        if not features_by_id:
            raise ValueError("Die WSL-Lebensraumkarte liefert im Ausschnitt keine nutzbaren, bekannten Polygonklassen.")
        if not valid_count:
            raise ValueError("Die Lebensraumpolygone decken keine Ausgabezelle im gewählten Ausschnitt ab.")
        fraction = valid_count / (width * height)
        if unknown:
            warnings.append(f"WSL-Lebensraumkarte: {unknown} unbekannte TypoCH-Klassen bleiben ohne Materialzuordnung; keine Klassen geraten.")
        if rejected:
            warnings.append(f"WSL-Lebensraumkarte: {rejected} ungeeignete oder außerhalb liegende Geometrien verworfen.")
        if fraction < .999:
            warnings.append(f"WSL-Lebensraumkarte deckt {fraction:.1%} der Ausgabezellen ab; nicht erfasste Flächen bleiben NoData und nutzen andere Quellen.")
        features = list(features_by_id.values())
        for feature in features:
            _check(cancelled)
            parts = feature.pop("parts")
            feature["geometry"] = mapping(parts[0] if len(parts) == 1 else unary_union(parts))
        feature_collection = {"type": "FeatureCollection", "features": features, "bbox": bounds,
            "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::2056"}},
            "source": {"collection": COLLECTION, "source_url": PRODUCT_URL, "attribution": ATTRIBUTION,
                       "license_url": LICENSE_URL, "fetched_at": fetched_at, "possibly_truncated": False,
                       "query_count": request_count, "subdivided_queries": subdivision_count}}
        geojson_part.write_text(json.dumps(feature_collection, ensure_ascii=False), encoding="utf-8")
        _check(cancelled)
        geojson_part.replace(geojson)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
        geojson_part.unlink(missing_ok=True)
    class_counts = {str(code): {"label": HABITAT_CODES[code][2], "columns": count,
                    "material": habitat_rule(code).material if habitat_rule(code) else None}
                    for code, count in sorted(class_totals.items())}
    response_sha = (response_hashes[0][1] if len(response_hashes) == 1 else
                    hashlib.sha256(json.dumps(sorted(response_hashes)).encode()).hexdigest())
    receipt = dict(asset)
    receipt.update({"local_path": str(destination), "usable_paths": [str(destination)],
        "size_bytes": destination.stat().st_size, "sha256": sha256_file(destination),
        "extracted_bbox_lv95": [bounds[0], bounds[3] - height * resolution, bounds[0] + width * resolution, bounds[3]],
        "rasterization": "polygon_cell_center", "resampling": "nearest", "valid_fraction": fraction,
        "feature_count": len(features_by_id), "segment_count": segment_count,
        "returned_count": returned_count, "unknown_class_count": unknown,
        "rejected_geometry_count": rejected, "class_counts": class_counts, "fetched_at": fetched_at,
        "source_features_path": str(geojson), "response_sha256": response_sha, "warnings": warnings,
        "status": "partial_coverage" if fraction < .999 else "available",
        "chunk_count": len(leaves), "query_count": request_count, "network_query_count": network_count,
        "subdivided_queries": subdivision_count, "chunked_download": True})
    destination.with_suffix(destination.suffix + ".asset.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    shutil.rmtree(directory, ignore_errors=True)  # Completed query cache; partial jobs retain it.
    if progress:
        progress(100, f"WSL-Lebensraumkarte: {len(leaves)} Kacheln zusammengefügt")
    return {"path": str(destination), "receipt": receipt}
