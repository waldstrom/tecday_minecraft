"""Bounded, current WSL Habitat Map AOI import with published TypoCH codes.

The current v1.2 product is vector data, not a national Cloud Optimized GeoTIFF.
One official identify request is clipped and rasterized at block centres. A hit
on the service's 200-feature limit is always reported as potentially incomplete;
missing cells remain NoData. No pagination, spatial subdivision or national
archive download is hidden behind this small-area import.

Code meanings come from the publisher's v1.2 CSV (see _habitat_codes.py).
Minecraft materials and symbolic tree kinds are explicit rendering choices.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path

from ._habitat_codes import HABITAT_CODES, SOURCE_SHA256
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


def _check(cancelled):
    if cancelled and cancelled():
        raise InterruptedError("Lebensraumkarten-Download abgebrochen.")


def _grid(bbox, resolution):
    from .catalog import validate_bbox
    bounds = validate_bbox(bbox)
    resolution = float(resolution)
    if not math.isfinite(resolution) or not .5 <= resolution <= 20:
        raise ValueError("Lebensraum-Auflösung muss zwischen 0,5 und 20 Metern liegen.")
    width = math.ceil((bounds[2] - bounds[0]) / resolution)
    height = math.ceil((bounds[3] - bounds[1]) / resolution)
    if max(width, height) > 1024 or max(bounds[2] - bounds[0], bounds[3] - bounds[1]) > MAX_AOI_METRES:
        raise ValueError("Lebensraum-Abfrage ist auf 4096 m und 1024 × 1024 Ausgabezellen begrenzt.")
    return bounds, resolution, width, height


def discover_habitat_asset(bbox_lv95, resolution=2):
    """Describe a bounded feature snapshot; availability is checked on download."""
    bounds, resolution, _, _ = _grid(bbox_lv95, resolution)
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
        "scope": "aoi", "requires_confirmation": False, "epsg": 2056, "proj:epsg": 2056,
        "provider": "WSL / Bundesamt für Umwelt BAFU", "attribution": ATTRIBUTION,
        "license": "Creative Commons Attribution (CC BY 4.0)", "license_url": LICENSE_URL,
        "source_url": PRODUCT_URL, "doi": DOI, "codebook_url": CODEBOOK_URL,
        "codebook_sha256": SOURCE_SHA256, "query_limit": MAX_FEATURES,
        "availability_note": "Eine Gebietsabfrage mit höchstens 200 Polygonen; bei Limit oder Lücken als unvollständig ausgewiesen.",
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


def download_habitat_window(asset, destination: Path, *, progress=None, cancelled=None):
    """Save an exact AOI classification TIFF, clipped GeoJSON and source receipt."""
    import numpy as np
    import rasterio
    from rasterio.features import rasterize
    from rasterio.transform import from_origin
    from shapely import force_2d, make_valid
    from shapely.errors import GEOSException
    from shapely.geometry import box, mapping, shape
    from shapely.ops import unary_union

    _check(cancelled)
    if (asset.get("dataset") != "habitat" or asset.get("collection") != COLLECTION
            or asset.get("url") != IDENTIFY_URL or asset.get("download_mode") != "feature_window"):
        raise ValueError("Nur der verifizierte öffentliche Lebensraumdienst ist für diesen Import erlaubt.")
    bounds, resolution, width, height = _grid(asset["bbox_lv95"], asset["resolution_m"])
    if progress:
        progress(5, "WSL-Lebensraumpolygone im Gebiet lesen")
    records, response_sha = _fetch_features(bounds, cancelled)
    _check(cancelled)
    warnings, features, entries, seen = [], [], [], set()
    rejected, unknown = 0, 0
    truncated = len(records) >= MAX_FEATURES
    if truncated:
        warnings.append(f"WSL-Lebensraumkarte: Abfragelimit von {MAX_FEATURES} Polygonen erreicht; der Ausschnitt ist möglicherweise unvollständig. Gebiet verkleinern oder kantonale Originaldaten lokal importieren.")
    aoi = box(*bounds)
    for record in records[:MAX_FEATURES]:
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
            polygons = list(_polygons(geometry.intersection(aoi)))
            if not polygons:
                rejected += 1
                continue
            geometry = unary_union(polygons)
        except (ValueError, TypeError, GEOSException):
            rejected += 1
            continue
        if geometry.is_empty or not math.isfinite(geometry.area) or geometry.area <= 0:
            rejected += 1
            continue
        props.update({"_habitat_code": code, "_habitat_source": COLLECTION, "_source_feature_id": identity})
        features.append({"type": "Feature", "id": identity, "properties": props, "geometry": mapping(geometry)})
        semantic = habitat_rule(code)
        entries.append((semantic.priority if semantic else 0, -geometry.area, identity, geometry, code))
    if unknown:
        warnings.append(f"WSL-Lebensraumkarte: {unknown} unbekannte TypoCH-Klassen bleiben ohne Materialzuordnung; keine Klassen geraten.")
    if rejected:
        warnings.append(f"WSL-Lebensraumkarte: {rejected} ungeeignete oder außerhalb liegende Geometrien verworfen.")
    if not entries:
        raise ValueError("Die WSL-Lebensraumkarte liefert im Ausschnitt keine nutzbaren, bekannten Polygonklassen.")
    entries.sort(key=lambda entry: entry[:3])
    transform = from_origin(bounds[0], bounds[3], resolution, resolution)
    data = rasterize([(entry[3], entry[4]) for entry in entries], out_shape=(height, width), transform=transform,
                     fill=0, dtype="uint16", all_touched=False)
    valid = data != 0
    if not valid.any():
        raise ValueError("Die Lebensraumpolygone decken keine Ausgabezelle im gewählten Ausschnitt ab.")
    fraction = float(valid.mean())
    if fraction < .999:
        warnings.append(f"WSL-Lebensraumkarte deckt {fraction:.1%} der Ausgabezellen ab; nicht erfasste Flächen bleiben NoData und nutzen andere Quellen.")
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".part.tif")
    geojson = destination.with_suffix(".geojson")
    geojson_part = geojson.with_name(geojson.name + ".part")
    fetched_at = datetime.now(timezone.utc).isoformat()
    feature_collection = {"type": "FeatureCollection", "features": features, "bbox": bounds,
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::2056"}},
        "source": {"collection": COLLECTION, "source_url": PRODUCT_URL, "attribution": ATTRIBUTION,
                   "license_url": LICENSE_URL, "fetched_at": fetched_at, "possibly_truncated": truncated}}
    try:
        if progress:
            progress(75, "TypoCH-Polygone auf das Minecraft-Raster abbilden")
        with rasterio.open(temporary, "w", driver="GTiff", width=width, height=height, count=1,
                           crs="EPSG:2056", transform=transform, dtype="uint16", nodata=0,
                           compress="deflate", predictor=2) as output:
            output.write(data, 1)
            output.update_tags(classification="TypoCH_NUM", source=PRODUCT_URL, source_version="1.2",
                               codebook=CODEBOOK_URL, reference_year="2025", fetched_at=fetched_at,
                               rasterization="polygon_cell_center", possibly_truncated=str(truncated).lower())
        geojson_part.write_text(json.dumps(feature_collection, ensure_ascii=False), encoding="utf-8")
        _check(cancelled)
        geojson_part.replace(geojson)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
        geojson_part.unlink(missing_ok=True)
    values, counts = np.unique(data[valid], return_counts=True)
    class_counts = {str(int(code)): {"label": HABITAT_CODES[int(code)][2], "columns": int(count),
                    "material": habitat_rule(int(code)).material if habitat_rule(int(code)) else None}
                    for code, count in zip(values, counts)}
    receipt = dict(asset)
    receipt.update({"local_path": str(destination), "usable_paths": [str(destination)],
        "size_bytes": destination.stat().st_size, "sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
        "extracted_bbox_lv95": [bounds[0], bounds[3] - height * resolution, bounds[0] + width * resolution, bounds[3]],
        "rasterization": "polygon_cell_center", "resampling": "nearest", "valid_fraction": fraction,
        "feature_count": len(features), "returned_count": len(records), "unknown_class_count": unknown,
        "rejected_geometry_count": rejected, "class_counts": class_counts, "fetched_at": fetched_at,
        "source_features_path": str(geojson), "response_sha256": response_sha, "warnings": warnings,
        "status": "possibly_truncated" if truncated else "partial_coverage" if fraction < .999 else "available"})
    destination.with_suffix(destination.suffix + ".asset.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    if progress:
        progress(100, "WSL-Lebensraum-Ausschnitt gespeichert")
    return {"path": str(destination), "receipt": receipt}
