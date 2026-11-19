"""Discover official Swiss download assets through the public STAC v1 API.

The service is file/tile based. A spatial query does not clip a national
swissTLM3D archive. This distinction is carried through the plan and UI.
"""
from __future__ import annotations

import hashlib
import html
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import quote, urljoin, urlparse

import requests

STAC_BASE = "https://data.geo.admin.ch/api/stac/v1"
SEARCH_URL = "https://api3.geo.admin.ch/rest/services/api/SearchServer"
USER_AGENT = "GeoCraft-Studio/1.1 (local Swiss geodata classroom application)"
TIMEOUT = (12, 45)
MAX_ITEMS = 6000
MAX_ASSETS = 256
SOURCES = {
    "stac": "https://docs.geo.admin.ch/download-data/stac-api/overview.html",
    "stac_spec": "https://data.geo.admin.ch/api/stac/static/spec/v1/api.html",
    "terms": "https://www.geo.admin.ch/en/terms-of-use",
    "dem": "https://www.swisstopo.admin.ch/de/hoehenmodell-swissalti3d",
    "buildings": "https://www.swisstopo.admin.ch/de/landschaftmodell-swissbuildings3d-3-0-beta",
    "tlm": "https://www.swisstopo.admin.ch/de/landschaftsmodell-swisstlm3d",
    "orthophoto": "https://www.swisstopo.admin.ch/en/orthoimage-swissimage-10",
    "surface": "https://www.swisstopo.admin.ch/en/height-model-swisssurface3d-raster",
    "bathymetry": "https://www.swisstopo.admin.ch/en/height-model-swissbathy3d",
    "vegetation": "https://www.envidat.ch/metadata/vegetation-height-model-nfi",
    "forest_mix": "https://www.envidat.ch/metadata/forest-type-nfi",
    "habitat": "https://www.envidat.ch/metadata/the-habitat-map-of-switzerland-v1_2-2025",
    "license": "https://www.swisstopo.admin.ch/en/terms-of-use-free-geodata-and-geoservices",
}
COLLECTIONS = {
    "dem": "ch.swisstopo.swissalti3d",
    "buildings": "ch.swisstopo.swissbuildings3d_3_0",
    "tlm": "ch.swisstopo.swisstlm3d",
    "orthophoto": "ch.swisstopo.swissimage-dop10",
    "surface": "ch.swisstopo.swisssurface3d-raster",
    "bathymetry": "ch.swisstopo.swissbathy3d",
    "vegetation": "ch.bafu.landesforstinventar-vegetationshoehenmodell",
    "forest_mix": "ch.bafu.landesforstinventar-waldmischungsgrad",
    "habitat": "ch.bafu.lebensraumkarte-schweiz",
}
DATASET_NAMES = {
    "dem": "swissALTI3D", "orthophoto": "SWISSIMAGE", "buildings": "swissBUILDINGS3D",
    "tlm": "swissTLM3D", "surface": "swissSURFACE3D Raster", "bathymetry": "swissBATHY3D",
    "vegetation": "LFI-Vegetationshöhenmodell",
    "forest_mix": "LFI-Waldmischungsgrad",
    "habitat": "Lebensraumkarte Schweiz",
}
IMAGERY_NOTE = (
    "SWISSIMAGE verwendet pro Kachel das neueste verfügbare Bildjahr. Das Mosaik wird "
    "regional erneuert und kann Frühlings- oder Sommeraufnahmen verschiedener Jahre enthalten. "
    "Ein Sommerdatum ist aus dem STAC-Bildjahr nicht nachweisbar; das Publikationsdatum ist "
    "kein Aufnahmedatum. Das Bildjahr gilt für mindestens 70 % der jeweiligen Kachel, nicht "
    "für jeden Bildpunkt. Seeflächen können ergänzende RapidEye-Bilder von 2016–2018 enthalten. "
    "Standard-Minecraft-Blöcke nähern die Luftbildfarben mit ihrer Palette an."
)
IMAGE_ATTRIBUTION = (
    "Quelle: Bundesamt für Landestopografie swisstopo. "
    "Includes material © (2016-2018) Planet. All rights reserved"
)


class CatalogError(RuntimeError):
    """An actionable discovery error for presentation in the dashboard."""


def validate_official_url(url: str) -> str:
    """Accept only HTTPS URLs on the official data/service domains.

    Validate every redirect as well, rather than trusting only the initial URL.
    """
    p = urlparse(str(url))
    host = (p.hostname or "").lower().rstrip(".")
    if (p.scheme != "https" or p.username or p.password
            or p.port not in (None, 443)
            or not any(host == d or host.endswith("." + d)
                       for d in ("geo.admin.ch", "swisstopo.admin.ch"))):
        raise CatalogError("Nur HTTPS-Adressen von geo.admin.ch oder swisstopo.admin.ch sind erlaubt.")
    return url


def _request(method: str, url: str, *, params=None, headers=None, stream=False,
             timeout=TIMEOUT, session=None, check_cancel=lambda: None):
    """Bounded retry and redirect handling shared by metadata/download clients."""
    requester = session or requests
    merged_headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "identity"}
    merged_headers.update(headers or {})
    for attempt in range(4):
        check_cancel()
        target = validate_official_url(url)
        query = params
        try:
            for redirect in range(6):
                check_cancel()
                response = requester.request(method, target, params=query,
                    headers=merged_headers, timeout=timeout, stream=stream,
                    allow_redirects=False)
                if response.status_code in (301, 302, 303, 307, 308):
                    new_url = urljoin(response.url or target, response.headers.get("Location", ""))
                    response.close()
                    target = validate_official_url(new_url)
                    query = None
                    continue
                break
            else:
                raise CatalogError("Zu viele Weiterleitungen beim offiziellen Downloadserver.")
            if response.status_code == 403:
                response.close()
                raise CatalogError("Der Datenserver verweigert die Anfrage (HTTP 403). Bitte später erneut versuchen.")
            if response.status_code in (429, 500, 502, 503, 504) and attempt < 3:
                retry = response.headers.get("Retry-After", "")
                delay = min(15.0, float(retry)) if retry.isdigit() else min(8.0, 2.0 ** attempt)
                response.close()
                for _ in range(int(delay * 4)):
                    check_cancel()
                    time.sleep(0.25)
                continue
            response.raise_for_status()
            return response
        except (requests.ConnectionError, requests.Timeout) as exc:
            if attempt == 3:
                raise CatalogError(f"Der Datenserver ist nicht erreichbar: {exc}") from exc
            for _ in range(int(min(8.0, 2.0 ** attempt) * 4)):
                check_cancel()
                time.sleep(0.25)
        except requests.HTTPError as exc:
            status = exc.response.status_code
            exc.response.close()
            raise CatalogError(f"Datenserver meldet HTTP {status}: {target}") from exc
    raise CatalogError("Anfrage konnte nicht abgeschlossen werden.")


def _get_json(url: str, params=None) -> dict:
    with _request("GET", url, params=params) as response:
        try:
            result = response.json()
        except ValueError as exc:
            raise CatalogError("Die Datenquelle hat keine gültige JSON-Antwort geliefert.") from exc
    if not isinstance(result, dict):
        raise CatalogError("Unerwartete Antwort der Datenquelle.")
    return result


def validate_bbox(bbox_lv95) -> list[float]:
    try:
        values = [float(v) for v in bbox_lv95]
    except (TypeError, ValueError) as exc:
        raise CatalogError("Das Gebiet benötigt vier LV95-Koordinaten.") from exc
    if len(values) != 4 or not all(math.isfinite(v) for v in values):
        raise CatalogError("Das Gebiet benötigt vier endliche LV95-Koordinaten.")
    x0, y0, x1, y1 = values
    if not (x0 < x1 and y0 < y1):
        raise CatalogError("Minimale Gebietskoordinaten müssen kleiner als maximale sein.")
    if not (2_350_000 <= x0 <= x1 <= 2_900_000 and 1_050_000 <= y0 <= y1 <= 1_400_000):
        raise CatalogError("Bitte ein Gebiet in Schweizer LV95-Koordinaten (EPSG:2056) wählen.")
    if x1 - x0 > 20_000 or y1 - y0 > 20_000:
        raise CatalogError("Bitte ein Gebiet mit höchstens 20 km Kantenlänge wählen.")
    return values


def lv95_to_wgs84_bbox(bbox_lv95) -> list[float]:
    from pyproj import Transformer
    bounds = validate_bbox(bbox_lv95)
    transformer = Transformer.from_crs(2056, 4326, always_xy=True)
    return list(transformer.transform_bounds(*bounds, densify_pts=21))


def search_place(query: str) -> list[dict]:
    """Return normalized LV95 easting/northing, despite SearchServer x/y order."""
    query = str(query).strip()
    if len(query) < 2:
        return []
    if len(query) > 160:
        raise CatalogError("Der Suchtext darf höchstens 160 Zeichen lang sein.")
    data = _get_json(SEARCH_URL, {"searchText": query, "type": "locations",
        "sr": 2056, "limit": 8, "origins": "gg25,gazetteer,address"})
    from pyproj import Transformer
    transform = Transformer.from_crs(4326, 2056, always_xy=True)
    results = []
    for item in data.get("results", []):
        attrs = item.get("attrs", {})
        try:
            lon, lat = float(attrs["lon"]), float(attrs["lat"])
            if not (5.0 <= lon <= 11.5 and 45.0 <= lat <= 48.5):
                continue
            x, y = transform.transform(lon, lat)
        except (KeyError, TypeError, ValueError):
            continue
        label = html.unescape(re.sub(r"<[^>]*>", "", str(attrs.get("label", query))))
        results.append({"label": label, "lon": lon, "lat": lat,
                        "x": round(x, 3), "y": round(y, 3),
                        "origin": attrs.get("origin", "")})
    return results


def _fetch_items(collection: str, bbox: list[float]) -> list[dict]:
    url = f"{STAC_BASE}/collections/{quote(collection, safe='')}/items"
    params = {"bbox": ",".join(f"{v:.8f}" for v in bbox), "limit": 100,
              "sortby": "-properties.datetime"}
    items: list[dict] = []
    seen_urls: set[str] = set()
    while url:
        if url in seen_urls:
            raise CatalogError("Die STAC-Datenquelle enthält eine wiederholte Folgeseite.")
        seen_urls.add(url)
        data = _get_json(url, params=params)
        page = data.get("features", [])
        if not isinstance(page, list):
            raise CatalogError("STAC-Antwort enthält keine gültige Feature-Liste.")
        items.extend(page)
        if len(items) > MAX_ITEMS:
            raise CatalogError("Zu viele Datenkacheln. Bitte den Gebietsausschnitt verkleinern.")
        next_link = next((l.get("href") for l in data.get("links", []) if l.get("rel") == "next"), None)
        url = validate_official_url(urljoin(url, next_link)) if next_link else None
        params = None
    return items


def _checksum(value: Any) -> str | None:
    text = str(value or "").lower()
    if len(text) == 68 and text.startswith("1220"):
        text = text[4:]  # STAC file extension multihash: sha2-256, 32 bytes
    if re.fullmatch(r"[0-9a-f]{64}", text):
        return text
    return None


def _date(item: dict) -> str:
    properties = item.get("properties", {})
    return str(properties.get("datetime") or properties.get("start_datetime") or item.get("id", ""))


def _tile_key(item: dict, dataset: str) -> str:
    if dataset == "tlm":
        return "national"
    identity = str(item.get("id", ""))
    if dataset == "bathymetry":
        # This product is distributed per lake, not on the kilometre tile grid.
        return identity
    match = re.search(r"_(\d{4}-\d{2,4})(?:_|$)", identity)
    if match:
        return match.group(1)
    bbox = item.get("bbox", [])
    if bbox:
        return ",".join(f"{float(v):.5f}" for v in bbox)
    return identity


def _asset_candidates(item: dict, dataset: str, resolution: float) -> list[tuple]:
    if dataset == "buildings" and item.get("properties", {}).get("geoadmin:variant") == "fullcoverage":
        return []
    candidates = []
    for key, source in item.get("assets", {}).items():
        href = str(source.get("href", ""))
        name = PurePosixPath(urlparse(href).path).name.lower()
        if source.get("proj:epsg") not in (None, 2056):
            continue
        if "_21781" in name or "_4326" in name:
            continue
        if dataset in ("dem", "orthophoto", "surface", "bathymetry"):
            if dataset == "bathymetry" and name.endswith(".esriasciigrid.zip"):
                # Official lake grids may be offered only as ESRI ASCII grids.
                try:
                    validate_official_url(href)
                except CatalogError:
                    continue
                candidates.append((1.0, str(key), source, "ESRI ASCII Grid ZIP"))
                continue
            if not name.endswith((".tif", ".tiff")):
                continue
            gsd = source.get("gsd")
            if gsd is None:
                match = re.search(r"_(\d+(?:\.\d+)?)_2056(?:_|\.|$)", name)
                gsd = float(match.group(1)) if match else None
            # 2 m is enough when output cells are >=2 m; fine data for smaller cells.
            target = (0.1 if dataset == "orthophoto" else 0.5) if resolution < 2 else 2.0
            if dataset == "surface":
                target = 0.5
            try:
                if gsd is not None and (not math.isfinite(float(gsd)) or float(gsd) <= 0):
                    continue
                score = abs(float(gsd) - target) if gsd is not None else 10.0
            except (TypeError, ValueError):
                continue
            if dataset == "bathymetry":
                score = 0.0  # Prefer GeoTIFF, when offered, over an ASCII ZIP.
            fmt = "GeoTIFF"
        elif dataset == "buildings":
            # FileGDB provides the actual 3D building geometry in the current 3.0 product.
            if name.endswith(".gdb.zip"):
                score, fmt = 0, "FileGDB ZIP"
            elif name.endswith(".dxf.zip"):
                score, fmt = 1, "DXF ZIP"
            elif name.endswith(".gpkg.zip"):
                score, fmt = 2, "GeoPackage ZIP"
            else:
                continue
            if source.get("geoadmin:variant") not in (None, "tiled"):
                continue
        else:
            if not name.endswith(".gpkg.zip"):
                continue
            score, fmt = 0, "GeoPackage ZIP"
        try:
            validate_official_url(href)
        except CatalogError:
            continue
        candidates.append((score, str(key), source, fmt))
    return sorted(candidates, key=lambda c: (c[0], c[1]))


def _orthophoto_year(item: dict) -> int | None:
    """Extract the image year, never the catalog publication/update year.

    SWISSIMAGE's January 1 STAC timestamp is a year label, not an exact flight
    date. The provider's tile ID is the most explicit source of that year.
    """
    match = re.search(r"swissimage-dop10_(\d{4})(?:_|$)", str(item.get("id", "")))
    if not match:
        match = re.match(r"(\d{4})-", str(item.get("properties", {}).get("datetime") or ""))
    return int(match.group(1)) if match else None


def _select_assets(items: list[dict], dataset: str, resolution: float,
                   orthophoto_year: int | None = None) -> list[dict]:
    latest: dict[str, tuple[dict, tuple]] = {}
    for item in items:
        if dataset == "orthophoto" and orthophoto_year is not None:
            year = _orthophoto_year(item)
            if year is None or year > orthophoto_year:
                continue
        candidates = _asset_candidates(item, dataset, resolution)
        if not candidates:
            continue
        tile = _tile_key(item, dataset)
        if tile not in latest or _date(item) > _date(latest[tile][0]):
            latest[tile] = item, candidates[0]
    assets = []
    for tile, (item, (_, key, source, fmt)) in sorted(latest.items()):
        url = source["href"]
        validate_official_url(url)
        properties = item.get("properties", {})
        image_year = _orthophoto_year(item) if dataset == "orthophoto" else None
        size = source.get("file:size", source.get("size"))
        if not isinstance(size, int) or size < 0:
            size = None
        assets.append({
            "id": hashlib.sha256(url.encode()).hexdigest()[:20],
            "dataset": dataset, "title": str(item.get("id", key)),
            "url": url, "filename": PurePosixPath(urlparse(url).path).name,
            "size_bytes": size, "format": fmt,
            "collection": str(item.get("collection", COLLECTIONS[dataset])),
            "item_id": str(item.get("id", "")), "datetime": _date(item),
            "acquisition_year": image_year,
            "acquisition_datetime": None,
            "publication_datetime": source.get("created") or properties.get("created"),
            "metadata_updated_at": source.get("updated") or properties.get("updated"),
            "date_kind": "acquisition_year" if dataset == "orthophoto" else "dataset_reference_date",
            "acquisition_date_precision": "year" if image_year is not None else "unknown",
            "season_verified": False,
            "checksum_sha256": _checksum(source.get("file:checksum")),
            "bbox_wgs84": item.get("bbox"), "tile": tile,
            "scope": "national" if dataset == "tlm" else "lake" if dataset == "bathymetry" else "tile",
            "requires_confirmation": dataset == "tlm",
            "provider": "Bundesamt für Landestopografie swisstopo",
            "attribution": IMAGE_ATTRIBUTION if dataset == "orthophoto" else "Quelle: Bundesamt für Landestopografie swisstopo",
            "license_url": SOURCES["license"], "source_url": SOURCES[dataset],
            "gsd": source.get("gsd"),
            "epsg": source.get("proj:epsg") or properties.get("proj:epsg"),
            "proj:epsg": source.get("proj:epsg") or properties.get("proj:epsg"),
        })
    return assets


def _enrich_size(asset: dict) -> dict:
    if asset.get("download_mode") in ("cog_window", "feature_window"):
        return asset  # The national source size is not the AOI download size.
    if asset["size_bytes"] is not None:
        return asset
    try:
        with _request("HEAD", asset["url"], timeout=(8, 12)) as response:
            length = response.headers.get("Content-Length")
            if length and length.isdigit():
                asset["size_bytes"] = int(length)
            asset["etag"] = response.headers.get("ETag")
    except (CatalogError, requests.RequestException):
        pass  # Unknown sizes remain explicitly unknown; no invented estimates.
    return asset


def build_download_plan(bbox_lv95, datasets: list[str], resolution: float = 2,
                        orthophoto_year: int | None = None) -> dict:
    bounds = validate_bbox(bbox_lv95)
    wgs84 = lv95_to_wgs84_bbox(bounds)
    if not math.isfinite(float(resolution)) or not 0.5 <= float(resolution) <= 20:
        raise CatalogError("Die Auflösung muss zwischen 0,5 und 20 m liegen.")
    if orthophoto_year is not None and (isinstance(orthophoto_year, bool)
            or not isinstance(orthophoto_year, int)
            or not 1900 <= orthophoto_year <= datetime.now(timezone.utc).year):
        raise CatalogError("Das gewünschte Bildjahr muss zwischen 1900 und dem aktuellen Jahr liegen.")
    selected = list(dict.fromkeys(datasets))
    if not selected or any(v not in COLLECTIONS for v in selected):
        raise CatalogError("Bitte gültige Datensätze wählen: " + ", ".join(COLLECTIONS) + ".")
    assets = []
    warnings = []
    dataset_status = {}
    for dataset in selected:
        try:
            if dataset in ("vegetation", "forest_mix"):
                from .vegetation import discover_vegetation_asset, discover_forest_mix_asset
                try:
                    discover = discover_vegetation_asset if dataset == "vegetation" else discover_forest_mix_asset
                    found = [discover(bounds, float(resolution))]
                except (ValueError, KeyError) as exc:
                    raise CatalogError(str(exc)) from exc
            elif dataset == "habitat":
                from .habitat import discover_habitat_asset
                try:
                    found = [discover_habitat_asset(bounds, float(resolution))]
                except (ValueError, KeyError) as exc:
                    raise CatalogError(str(exc)) from exc
            else:
                found = _select_assets(_fetch_items(COLLECTIONS[dataset], wgs84), dataset,
                                       float(resolution), orthophoto_year=orthophoto_year)
        except (CatalogError, requests.RequestException) as exc:
            if dataset == "dem":
                raise CatalogError(f"Geländemodell swissALTI3D konnte nicht abgefragt werden: {exc}") from exc
            message = f"{DATASET_NAMES[dataset]} ist derzeit nicht verfügbar: {exc}"
            warnings.append(message + " Andere Datenquellen bleiben nutzbar.")
            dataset_status[dataset] = {"status": "unavailable", "asset_count": 0, "error": str(exc)}
            continue
        dataset_status[dataset] = {"status": "available" if found else "empty", "asset_count": len(found)}
        if not found:
            suffix = f" bis zum Bildjahr {orthophoto_year}" if dataset == "orthophoto" and orthophoto_year else ""
            warnings.append(f"Für {DATASET_NAMES[dataset]} wurden im gewählten Gebiet{suffix} keine unterstützten Daten gefunden.")
            if dataset == "dem":
                warnings.append("Ohne Geländemodell ist kein realer Weltexport möglich. Bitte ein lokales DEM hinzufügen oder das Gebiet ändern.")
        assets.extend(found)
    if len(assets) > MAX_ASSETS:
        raise CatalogError(f"Der Ausschnitt benötigt {len(assets)} Dateien. Bitte ein kleineres Gebiet wählen.")
    with ThreadPoolExecutor(max_workers=4) as pool:
        assets = list(pool.map(_enrich_size, assets))
    if any(a["dataset"] == "tlm" for a in assets):
        warnings.append("swissTLM3D wird als gesamtschweizerisches GeoPackage-Archiv bereitgestellt. "
                        "Der Gebietsausschnitt reduziert die Downloadgröße nicht. Der Zuschnitt erfolgt lokal; "
                        "Download nur nach ausdrücklicher Auswahl des nationalen Archivs.")
    if "buildings" in selected:
        warnings.append("Gebäude werden aus swissBUILDINGS3D 3.0 als FileGDB geladen. "
                        "Die ursprüngliche DWG-Datei wird dafür nicht benötigt.")
    if "orthophoto" in selected:
        warnings.append(IMAGERY_NOTE)
        if orthophoto_year is not None:
            warnings.append(f"Bildjahr bis {orthophoto_year}: Pro Kachel wird das jüngste verfügbare Jahr bis zu dieser Grenze verwendet; ältere Kacheln sind möglich.")
    if "surface" in selected:
        warnings.append("swissSURFACE3D Raster enthält auch Gebäude und Vegetation. Es ergänzt das Geländemodell; Höhenunterschiede können durch verschiedene Erfassungsjahre entstehen.")
    if "vegetation" in selected:
        warnings.append("LFI-Vegetationshöhen sind Höhen über Grund, kein Geländemodell. Nur der Gebietsausschnitt des nationalen COG wird per HTTP-Bereichsabruf gespeichert. Das Mosaik enthält Aufnahmen verschiedener Jahre; ODbL/DbCL und LFI-Quellenangabe beachten.")
    if "bathymetry" in selected:
        warnings.append("swissBATHY3D ist eine optionale Ergänzung für ausgewählte Seen. Die Dateien können den ganzen See abdecken und beschreiben den Seegrund, nicht den Wasserspiegel.")
    unknown = sum(a["size_bytes"] is None and a.get("download_mode") not in ("cog_window", "feature_window")
                  for a in assets)
    if unknown:
        warnings.append(f"Für {unknown} Datei(en) liefert der Server keine Downloadgröße.")
    return {"assets": assets, "warnings": warnings,
            "known_size_bytes": sum(a["size_bytes"] or 0 for a in assets),
            "unknown_size_count": unknown, "bbox_lv95": bounds, "bbox_wgs84": wgs84,
            "created_at": datetime.now(timezone.utc).isoformat(), "stac_api": STAC_BASE,
            "datasets": selected, "dataset_status": dataset_status,
            "orthophoto_year": orthophoto_year,
            "imagery_note": IMAGERY_NOTE if "orthophoto" in selected else None,
            "acquisition_years": sorted({a["acquisition_year"] for a in assets if a["acquisition_year"] is not None}),
            "attribution": IMAGE_ATTRIBUTION if "orthophoto" in selected else "Quelle: Bundesamt für Landestopografie swisstopo"}
