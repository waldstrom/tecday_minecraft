"""Read a bounded window of the official NFI vegetation-height mosaic.

The EnviDat national COG is a multi-year mosaic. GeoAdmin's yearly STAC assets
are acquisition swaths and cannot substitute for the complete current mosaic.
No code path downloads the national raster as an ordinary file.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import time
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse
import xml.etree.ElementTree as ET

import requests

from .raster_windows import MAX_TILE_CELLS, grid_tiles, output_grid, sha256_file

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
    return output_grid(bbox, resolution, "LFI-Ausschnitt")


def discover_vegetation_asset(bbox_lv95, resolution=2):
    """Discover the latest complete mosaic from the publisher's EnviDat record."""
    bounds, resolution, width, height = _grid(bbox_lv95, resolution)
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
        "output_cells": [width, height], "chunk_count_estimate": math.ceil(width / MAX_TILE_CELLS) * math.ceil(height / MAX_TILE_CELLS),
        "max_chunk_cells": MAX_TILE_CELLS,
        "scope": "aoi", "requires_confirmation": False, "epsg": 2056, "proj:epsg": 2056,
        "height_reference": "above_ground", "provider": "WSL / Schweizerisches Landesforstinventar LFI / BAFU",
        "attribution": ATTRIBUTION, "license_url": record.get("license_url") or LICENSE_URL,
        "license": record.get("license_title") or "ODbL with Database Contents License (DbCL)",
        "source_url": PRODUCT_URL, "doi": DOI,
    }


def discover_forest_mix_asset(bbox_lv95, resolution=2):
    """Official broadleaf probability COG; probabilities are not tree identities."""
    from .catalog import _fetch_items, lv95_to_wgs84_bbox
    bounds, resolution, width, height = _grid(bbox_lv95, resolution)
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
        "output_cells": [width, height], "chunk_count_estimate": math.ceil(width / MAX_TILE_CELLS) * math.ceil(height / MAX_TILE_CELLS),
        "max_chunk_cells": MAX_TILE_CELLS,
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
                and receipt.get("sha256") == sha256_file(destination)):
            return {"path": str(destination), "receipt": receipt, "reused": True}
    except (OSError, ValueError):
        pass
    return None


def _chunk_cache(destination, asset):
    """Only windows from this precise source, AOI and resolution may be reused."""
    key = hashlib.sha256(json.dumps({"url": asset["url"], "dataset": asset["dataset"],
        "bbox": asset["bbox_lv95"], "resolution": asset["resolution_m"], "schema": 2},
        sort_keys=True).encode()).hexdigest()[:16]
    return destination.with_name(destination.name + f".chunks-{key}")


def _cached_chunk(directory, tile):
    """Reject torn or modified cache entries before mosaicking them."""
    import numpy as np
    path = directory / (tile.key + ".npy")
    digest = path.with_suffix(".npy.sha256")
    if not path.is_file() or not digest.is_file():
        return None
    try:
        if sha256_file(path) != digest.read_text(encoding="ascii").strip():
            return None
        array = np.load(path, mmap_mode="r", allow_pickle=False)
        if array.shape != (tile.height, tile.width) or array.dtype != np.float32:
            return None
        return path
    except (OSError, ValueError):
        return None


def _store_chunk(directory, tile, data):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (tile.key + ".npy")
    part = path.with_suffix(".npy.part")
    marker = path.with_suffix(".npy.sha256")
    marker_part = marker.with_suffix(".tmp")
    try:
        with part.open("wb") as output:
            import numpy as np
            np.save(output, data, allow_pickle=False)
            output.flush()
            os.fsync(output.fileno())
        os.replace(part, path)
        marker_part.write_text(sha256_file(path), encoding="ascii")
        os.replace(marker_part, marker)
    finally:
        part.unlink(missing_ok=True)
        marker_part.unlink(missing_ok=True)


def download_vegetation_window(asset, destination: Path, *, progress=None, cancelled=None):
    """Resume bounded COG-range reads, then join tiles into one LV95 GeoTIFF."""
    import numpy as np
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.transform import from_origin
    from rasterio.vrt import WarpedVRT
    from rasterio.windows import Window

    _check(cancelled)
    destination = Path(destination)
    cached = _cached_window(asset, destination)
    if cached:
        return cached
    if asset.get("dataset") not in ("vegetation", "forest_mix") or asset.get("download_mode", "cog_window") != "cog_window":
        raise ValueError("Unbekannter LFI-Ausschnittdownload.")
    forest_mix = asset["dataset"] == "forest_mix"
    url = str(asset.get("url", ""))
    parsed = urlparse(url)
    allowed_prefix = f"https://data.geo.admin.ch/{FOREST_COLLECTION}/" if forest_mix else BUCKET + PREFIX
    if (not url.startswith(allowed_prefix) or parsed.scheme != "https" or parsed.username
            or parsed.password or parsed.port not in (None, 443) or parsed.query or parsed.fragment
            or not parsed.path.endswith("_2056.tif") or ".." in parsed.path):
        raise ValueError("Nur der verifizierte öffentliche LFI-COG ist für diesen Ausschnittdownload erlaubt.")
    bounds, resolution, width, height = _grid(asset["bbox_lv95"], asset["resolution_m"])
    tiles = list(grid_tiles(bounds, resolution, width, height))
    directory = _chunk_cache(destination, asset)
    cached_tiles = {tile.key: _cached_chunk(directory, tile) for tile in tiles}
    pending = [tile for tile in tiles if cached_tiles[tile.key] is None]
    transform = from_origin(bounds[0], bounds[3], resolution, resolution)
    if progress:
        progress(5, f"LFI: {len(tiles)} Rasterkacheln, {len(tiles) - len(pending)} aus Zwischenspeicher")
    if pending:
        # A misconfigured proxy could otherwise return an entire ~62 GB COG.
        # Close a 200 response *without reading any body*; allow only byte ranges.
        if sys.platform != "emscripten":
            with requests.get(url, headers={"Range": "bytes=0-15", "User-Agent": USER_AGENT,
                              "Accept-Encoding": "identity"}, stream=True, allow_redirects=False,
                              timeout=(10, 30)) as probe:
                if probe.status_code != 206 or not probe.headers.get("Content-Range", "").startswith("bytes 0-15/"):
                    raise ValueError("Der LFI-Server unterstützt momentan keine sicheren Bereichsabrufe; kein nationaler Voll-Download wird gestartet.")
        _check(cancelled)
        done = len(tiles) - len(pending)
        with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
                          GDAL_HTTP_CONNECTTIMEOUT="10", GDAL_HTTP_TIMEOUT="40", GDAL_HTTP_MAX_RETRY="2",
                          GDAL_HTTP_RETRY_DELAY="1", GDAL_HTTP_USERAGENT=USER_AGENT):
            if sys.platform == "emscripten":
                from .browser_cog import open_cog
                source_context = open_cog(url, asset.get("source_size_bytes"), bounds)
            else:
                source_context = rasterio.open("/vsicurl/" + url)
            with source_context as source:
                if source.crs is None or source.crs.to_epsg() != 2056 or source.count != 1:
                    raise ValueError("LFI-Quelle ist kein einkanaliges LV95-Höhenraster.")
                with WarpedVRT(source, crs="EPSG:2056", transform=transform, width=width, height=height,
                               nodata=-9999., dtype="float32",
                               resampling=Resampling.average if forest_mix else Resampling.max) as vrt:
                    for index, tile in enumerate(tiles):
                        _check(cancelled)
                        if cached_tiles[tile.key] is not None:
                            continue
                        for attempt in range(3):
                            _check(cancelled)
                            try:
                                grid = vrt.read(1, window=Window(tile.col, tile.row, tile.width, tile.height), masked=True)
                                break
                            except (rasterio.errors.RasterioIOError, OSError):
                                if attempt == 2:
                                    raise
                                time.sleep(.5 * (attempt + 1))
                        data = np.asarray(grid.filled(np.nan), dtype=np.float32) * source.scales[0] + source.offsets[0]
                        valid = np.isfinite(data) & (data >= 0) & (data <= (100 if forest_mix else 150))
                        data[~valid] = -9999
                        _store_chunk(directory, tile, data)
                        done += 1
                        if progress:
                            progress(5 + 78 * done / len(tiles), f"LFI-Kacheln {done}/{len(tiles)} · {tile.key}")
    _check(cancelled)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".part.tif")
    valid_count = 0
    try:
        with rasterio.open(temporary, "w", driver="GTiff", width=width, height=height, count=1,
                           crs="EPSG:2056", transform=transform, dtype="float32", nodata=-9999,
                           tiled=True, blockxsize=256, blockysize=256,
                           compress="lzw" if sys.platform == "emscripten" else "deflate", predictor=3) as output:
            for index, tile in enumerate(tiles, 1):
                _check(cancelled)
                # Each tile is at most 4 MiB. A live memory map prevents Windows from
                # removing the verified cache after the last tile has been written.
                chunk = np.load(directory / (tile.key + ".npy"), allow_pickle=False)
                valid_count += int(np.count_nonzero(chunk != -9999))
                output.write(chunk, 1, window=Window(tile.col, tile.row, tile.width, tile.height))
                if progress and (index % 4 == 0 or index == len(tiles)):
                    progress(83 + 15 * index / len(tiles), f"LFI-Rastermosaik {index}/{len(tiles)}")
            output.update_tags(height_reference="not_applicable" if forest_mix else "above_ground",
                               units="percent" if forest_mix else "metres", source=url,
                               reference_year=str(asset.get("reference_year", "")),
                               resampling="average" if forest_mix else "max")
        _check(cancelled)
        if not valid_count:
            raise ValueError("Das LFI-Raster hat im gewählten Ausschnitt keine gültige Deckung.")
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    receipt = dict(asset)
    receipt.update({"local_path": str(destination), "usable_paths": [str(destination)],
        "size_bytes": destination.stat().st_size,
        "sha256": sha256_file(destination),
        "extracted_bbox_lv95": [bounds[0], bounds[3] - height * resolution, bounds[0] + width * resolution, bounds[3]],
        "height_reference": "not_applicable" if forest_mix else "above_ground",
        "resampling": "average" if forest_mix else "max", "valid_fraction": valid_count / (width * height),
        "chunk_count": len(tiles), "reused_chunk_count": len(tiles) - len(pending),
        "chunked_download": True})
    destination.with_suffix(destination.suffix + ".asset.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    shutil.rmtree(directory, ignore_errors=True)  # Only temporary, verified tile cache.
    if progress:
        progress(100, "LFI-Gebietsausschnitt gespeichert")
    return {"path": str(destination), "receipt": receipt}


def download_forest_mix_window(asset, destination: Path, *, progress=None, cancelled=None):
    if asset.get("dataset") != "forest_mix":
        raise ValueError("Waldmischungsgrad-Download benötigt dataset='forest_mix'.")
    return download_vegetation_window(asset, destination, progress=progress, cancelled=cancelled)
