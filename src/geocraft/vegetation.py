"""Read a bounded window of the official NFI vegetation-height mosaic.

The EnviDat national COG is a multi-year mosaic. GeoAdmin's yearly STAC assets
are acquisition swaths and cannot substitute for the complete current mosaic.
No code path downloads the national raster as an ordinary file.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse
import xml.etree.ElementTree as ET

import requests

ENVIdAT_API = "https://www.envidat.ch/api/3/action/package_show"
PRODUCT_URL = "https://www.envidat.ch/metadata/vegetation-height-model-nfi"
BUCKET = "https://zhc-c.s3.cloud.switch.ch/envidat-doi/"
PREFIX = "10.16904_1000001.1/data/"
COLLECTION = "ch.bafu.landesforstinventar-vegetationshoehenmodell"
DOI = "https://doi.org/10.16904/1000001.1"
LICENSE_URL = "https://opendefinition.org/licenses/odc-odbl/"
ATTRIBUTION = "Ginzler, C. (2021). Vegetation Height Model NFI. National Forest Inventory (NFI). https://doi.org/10.16904/1000001.1. WSL / BAFU; Luftbilder und swissALTI3D: swisstopo."
FOREST_COLLECTION = "ch.bafu.landesforstinventar-waldmischungsgrad"
FOREST_PRODUCT_URL = "https://www.envidat.ch/metadata/forest-type-nfi"
FOREST_ATTRIBUTION = "Waser, L., Ginzler, C., Psomas, A., Rüetschi, M., Rehush, N. (2025). Forest Type NFI. National Forest Inventory (NFI). https://doi.org/10.16904/1000001.7. WSL / BAFU."
USER_AGENT = "GeoCraft-Studio/1.1 (local Swiss geodata classroom application)"


def _check(cancelled):
    if cancelled and cancelled():
        raise InterruptedError("Vegetationshöhen-Download abgebrochen.")


def _bounded_get(url, *, params=None, limit=2_000_000):
    """Small metadata documents only; fixed caller-owned URLs, no redirects."""
    for attempt in range(3):
        try:
            with requests.get(url, params=params, headers={"User-Agent": USER_AGENT},
                              timeout=(12, 30), stream=True, allow_redirects=False) as response:
                if response.status_code in (429, 502, 503, 504) and attempt < 2:
                    time.sleep(.5 * (attempt + 1))
                    continue
                response.raise_for_status()
                if response.is_redirect:
                    raise ValueError("Unerwartete Weiterleitung beim LFI-Datenkatalog.")
                chunks, size = [], 0
                for chunk in response.iter_content(65536):
                    size += len(chunk)
                    if size > limit:
                        raise ValueError("LFI-Metadaten überschreiten das Größenlimit.")
                    chunks.append(chunk)
            return b"".join(chunks)
        except (requests.Timeout, requests.ConnectionError):
            if attempt == 2:
                raise
            time.sleep(.5 * (attempt + 1))


def _grid(bbox, resolution):
    from .catalog import validate_bbox
    bounds = validate_bbox(bbox)
    resolution = float(resolution)
    if not math.isfinite(resolution) or not .5 <= resolution <= 20:
        raise ValueError("LFI-Auflösung muss zwischen 0,5 und 20 Metern liegen.")
    width = math.ceil((bounds[2] - bounds[0]) / resolution)
    height = math.ceil((bounds[3] - bounds[1]) / resolution)
    if width > 1024 or height > 1024:
        raise ValueError("LFI-Ausschnitt ist auf 1024 × 1024 Ausgabezellen begrenzt.")
    return bounds, resolution, width, height


def discover_vegetation_asset(bbox_lv95, resolution=2):
    """Discover the latest complete mosaic from the publisher's EnviDat record."""
    bounds, resolution, _, _ = _grid(bbox_lv95, resolution)
    payload = json.loads(_bounded_get(ENVIdAT_API, params={"id": "vegetation-height-model-nfi"}))
    if not payload.get("success"):
        raise ValueError("EnviDat liefert keinen gültigen LFI-Datensatz.")
    record = payload["result"]
    choices = []
    for resource in record.get("resources", []):
        link = urlparse(resource.get("url", ""))
        if link.scheme != "https" or link.hostname != "envicloud.wsl.ch":
            continue
        query = parse_qs(link.fragment.partition("?")[2])
        bucket, prefix = query.get("bucket", [""])[0], query.get("prefix", [""])[0]
        match = re.fullmatch(re.escape(PREFIX) + r"(20\d{2})/?", prefix)
        if bucket == BUCKET and match:
            choices.append((int(match[1]), prefix, resource))
    if not choices:
        raise ValueError("Kein öffentliches nationales LFI-Vegetationshöhenmosaik gefunden.")
    year, prefix, resource = max(choices, key=lambda choice: choice[0])
    listing = ET.fromstring(_bounded_get(BUCKET, params={"list-type": "2", "prefix": prefix, "max-keys": 30}))
    candidates = []
    for content in listing.findall(".//{*}Contents"):
        key = content.findtext("{*}Key", "")
        if key.startswith(prefix + "/") and key.endswith("_2056.tif") and "vegetationshoehenmodell" in key:
            candidates.append((key, int(content.findtext("{*}Size", "0"))))
    if len(candidates) != 1:
        raise ValueError("Der LFI-Katalog enthält keinen eindeutigen LV95-COG für das aktuelle Mosaik.")
    key, source_size = candidates[0]
    url = BUCKET + key
    identifier = hashlib.sha256((url + repr(bounds) + str(resolution)).encode()).hexdigest()[:20]
    return {
        "id": identifier, "dataset": "vegetation", "title": f"LFI-Vegetationshöhen {year} – Gebietsausschnitt",
        "url": url, "filename": f"lfi-vhm-{year}-{identifier}.tif", "format": "GeoTIFF (AOI)",
        "download_mode": "cog_window", "size_bytes": None, "source_size_bytes": source_size,
        "checksum_sha256": None, "collection": COLLECTION, "item_id": f"nfi-mosaic-{year}",
        "datetime": None, "reference_year": year, "acquisition_year": None,
        "acquisition_datetime": None, "date_kind": "multi_year_mosaic", "season_verified": False,
        "date_note": resource.get("name", ""), "bbox_lv95": list(bounds), "resolution_m": resolution, "resolution": resolution,
        "scope": "aoi", "requires_confirmation": False, "epsg": 2056, "proj:epsg": 2056,
        "height_reference": "above_ground", "provider": "WSL / Schweizerisches Landesforstinventar LFI / BAFU",
        "attribution": ATTRIBUTION, "license_url": record.get("license_url") or LICENSE_URL,
        "license": record.get("license_title") or "ODbL with Database Contents License (DbCL)",
        "source_url": PRODUCT_URL, "doi": DOI,
    }


def discover_forest_mix_asset(bbox_lv95, resolution=2):
    """Official broadleaf probability COG; probabilities are not tree identities."""
    from .catalog import _fetch_items, lv95_to_wgs84_bbox
    bounds, resolution, _, _ = _grid(bbox_lv95, resolution)
    items = _fetch_items(FOREST_COLLECTION, lv95_to_wgs84_bbox(bounds))
    choices = [(item, value) for item in items for value in item.get("assets", {}).values()
               if value.get("href", "").endswith("_2056.tif")]
    if not choices:
        raise ValueError("Kein unterstützter LFI-Waldmischungsgrad-COG gefunden.")
    item, source = max(choices, key=lambda pair: pair[0].get("properties", {}).get("datetime", ""))
    url = source["href"]
    identifier = hashlib.sha256((url + repr(bounds) + str(resolution)).encode()).hexdigest()[:20]
    return {"id": identifier, "dataset": "forest_mix", "title": "LFI-Waldmischungsgrad – Gebietsausschnitt",
        "url": url, "filename": f"lfi-forest-mix-{identifier}.tif", "format": "GeoTIFF (AOI)",
        "download_mode": "cog_window", "size_bytes": None, "source_size_bytes": source.get("file:size"),
        "checksum_sha256": None, "collection": FOREST_COLLECTION, "item_id": item["id"],
        "datetime": item.get("properties", {}).get("datetime"), "acquisition_year": None,
        "date_kind": "multi_year_classification", "bbox_lv95": list(bounds),
        "resolution_m": resolution, "resolution": resolution, "native_resolution_m": 10,
        "scope": "aoi", "requires_confirmation": False, "epsg": 2056, "proj:epsg": 2056,
        "value_kind": "broadleaf_probability_percent", "provider": "WSL / BAFU / Schweizerisches Landesforstinventar LFI",
        "attribution": FOREST_ATTRIBUTION, "license_url": FOREST_PRODUCT_URL,
        "source_url": FOREST_PRODUCT_URL, "doi": "https://doi.org/10.16904/1000001.7",
        "interpretation_note": "10-m-Wahrscheinlichkeit für Laubbaumklasse; räumlich über mindestens 30 m mitteln. Keine gemessene Artzuordnung einzelner Baumkronen."}


def _cached_window(asset, destination):
    sidecar = destination.with_suffix(destination.suffix + ".asset.json")
    if not destination.is_file() or not sidecar.is_file():
        return None
    try:
        receipt = json.loads(sidecar.read_text(encoding="utf-8"))
        if (receipt.get("url") == asset.get("url") and receipt.get("dataset") == asset.get("dataset")
                and receipt.get("bbox_lv95") == asset.get("bbox_lv95")
                and receipt.get("resolution_m") == asset.get("resolution_m")
                and receipt.get("sha256") == hashlib.sha256(destination.read_bytes()).hexdigest()):
            return {"path": str(destination), "receipt": receipt, "reused": True}
    except (OSError, ValueError):
        pass
    return None


def download_vegetation_window(asset, destination: Path, *, progress=None, cancelled=None):
    """Write an AOI GeoTIFF using byte ranges; return path plus a full receipt."""
    import numpy as np
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.transform import from_origin
    from rasterio.vrt import WarpedVRT

    _check(cancelled)
    destination = Path(destination)
    cached = _cached_window(asset, destination)
    if cached:
        return cached
    forest_mix = asset.get("dataset") == "forest_mix"
    url = str(asset.get("url", ""))
    parsed = urlparse(url)
    allowed_prefix = f"https://data.geo.admin.ch/{FOREST_COLLECTION}/" if forest_mix else BUCKET + PREFIX
    if (not url.startswith(allowed_prefix) or parsed.scheme != "https" or parsed.username
            or parsed.password or parsed.port not in (None, 443) or parsed.query or parsed.fragment
            or not parsed.path.endswith("_2056.tif") or ".." in parsed.path):
        raise ValueError("Nur der verifizierte öffentliche LFI-COG ist für diesen Ausschnittdownload erlaubt.")
    bounds, resolution, width, height = _grid(asset["bbox_lv95"], asset["resolution_m"])
    # Close a full-body HTTP 200 immediately. Never download 60+ GB on servers
    # or proxies that ignore Range. Redirects are also not followed.
    with requests.get(url, headers={"Range": "bytes=0-15", "User-Agent": USER_AGENT,
                      "Accept-Encoding": "identity"}, stream=True, allow_redirects=False,
                      timeout=(10, 30)) as probe:
        if probe.status_code != 206 or not probe.headers.get("Content-Range", "").startswith("bytes 0-15/"):
            raise ValueError("Der LFI-Server unterstützt momentan keine sicheren Bereichsabrufe; kein nationaler Voll-Download wird gestartet.")
    _check(cancelled)
    transform = from_origin(bounds[0], bounds[3], resolution, resolution)
    if progress:
        progress(5, "LFI-Vegetationshöhen im Gebiet lesen")
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
                      GDAL_HTTP_CONNECTTIMEOUT="10", GDAL_HTTP_TIMEOUT="40", GDAL_HTTP_MAX_RETRY="2",
                      GDAL_HTTP_RETRY_DELAY="1", GDAL_HTTP_USERAGENT=USER_AGENT):
        with rasterio.open("/vsicurl/" + url) as source:
            if source.crs is None or source.crs.to_epsg() != 2056 or source.count != 1:
                raise ValueError("LFI-Quelle ist kein einkanaliges LV95-Höhenraster.")
            with WarpedVRT(source, crs="EPSG:2056", transform=transform, width=width, height=height,
                           nodata=-9999., dtype="float32",
                           resampling=Resampling.average if forest_mix else Resampling.max) as vrt:
                grid = vrt.read(1, masked=True)
            data = np.asarray(grid.filled(np.nan), dtype=np.float32) * source.scales[0] + source.offsets[0]
    _check(cancelled)
    valid = np.isfinite(data) & (data >= 0) & (data <= (100 if forest_mix else 150))
    if not valid.any():
        raise ValueError("Das LFI-Vegetationshöhenmodell hat im gewählten Ausschnitt keine gültige Deckung.")
    data[~valid] = -9999
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".part.tif")
    try:
        with rasterio.open(temporary, "w", driver="GTiff", width=width, height=height, count=1,
                           crs="EPSG:2056", transform=transform, dtype="float32", nodata=-9999,
                           compress="deflate", predictor=3) as output:
            output.write(data, 1)
            output.update_tags(height_reference="not_applicable" if forest_mix else "above_ground",
                               units="percent" if forest_mix else "metres", source=url,
                               reference_year=str(asset.get("reference_year", "")),
                               resampling="average" if forest_mix else "max")
        _check(cancelled)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    receipt = dict(asset)
    receipt.update({"local_path": str(destination), "usable_paths": [str(destination)],
        "size_bytes": destination.stat().st_size,
        "sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
        "extracted_bbox_lv95": [bounds[0], bounds[3] - height * resolution, bounds[0] + width * resolution, bounds[3]],
        "height_reference": "not_applicable" if forest_mix else "above_ground",
        "resampling": "average" if forest_mix else "max", "valid_fraction": float(valid.mean())})
    destination.with_suffix(destination.suffix + ".asset.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    if progress:
        progress(100, "LFI-Gebietsausschnitt gespeichert")
    return {"path": str(destination), "receipt": receipt}


def download_forest_mix_window(asset, destination: Path, *, progress=None, cancelled=None):
    if asset.get("dataset") != "forest_mix":
        raise ValueError("Waldmischungsgrad-Download benötigt dataset='forest_mix'.")
    return download_vegetation_window(asset, destination, progress=progress, cancelled=cancelled)
