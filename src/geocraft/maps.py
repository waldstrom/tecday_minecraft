"""Small, bounded geo.admin.ch WMS previews for choosing a Swiss work area.

This endpoint is a map viewer. Export geometry and colors come from downloaded
source data, never from a screenshot or a WMS classification pixel.
"""
from __future__ import annotations

import io
import threading
import time
from collections import OrderedDict

from PIL import Image, UnidentifiedImageError

from .catalog import CatalogError, _request, validate_bbox

WMS_URL = "https://wms.geo.admin.ch/"
BASE_LAYERS = {
    "orthophoto": "ch.swisstopo.swissimage",
    "map": "ch.swisstopo.pixelkarte-farbe",
    "relief": "ch.swisstopo.swissalti3d-reliefschattierung",
}
MAX_IMAGE_BYTES = 12 * 1024 * 1024
CACHE_LIMIT = 24
CACHE_TTL = 600
_cache: OrderedDict = OrderedDict()
_cache_lock = threading.Lock()


def _layer_name(value: str) -> str:
    if value in BASE_LAYERS:
        return BASE_LAYERS[value]
    from .sources import get_source_catalog
    known = {source.get("map_layer") for source in get_source_catalog()["sources"]}
    if value not in known or not value:
        raise ValueError("Unbekannte Kartenebene. Bitte eine Ebene aus dem Datenkatalog wählen.")
    return value


def map_preview(bbox: str, layer: str = "orthophoto", size: int = 768) -> bytes:
    """Return a validated PNG for an allowlisted layer and LV95 bounding box."""
    try:
        bounds = validate_bbox(bbox.split(","))
    except (CatalogError, AttributeError) as exc:
        raise ValueError(str(exc)) from exc
    if not 256 <= size <= 1024:
        raise ValueError("Kartenvorschau muss 256 bis 1024 Pixel breit sein.")
    name = _layer_name(layer)
    width = size
    height = max(64, min(1024, round(size * (bounds[3] - bounds[1]) / (bounds[2] - bounds[0]))))
    key = (tuple(round(v, 3) for v in bounds), name, width, height)
    with _cache_lock:
        entry = _cache.get(key)
        if entry and time.monotonic() - entry[0] < CACHE_TTL:
            _cache.move_to_end(key)
            return entry[1]
    # Context layers are drawn over the national map so a railway, boundary or
    # inventory selection still has recognizable streets and place names.
    layers = [name] if name in BASE_LAYERS.values() else [BASE_LAYERS["map"], name]
    params = {
        "SERVICE": "WMS", "REQUEST": "GetMap", "VERSION": "1.3.0",
        "LAYERS": ",".join(layers), "STYLES": ",".join("default" for _ in layers), "CRS": "EPSG:2056",
        "BBOX": ",".join(str(v) for v in bounds), "WIDTH": width,
        "HEIGHT": height, "FORMAT": "image/png", "TRANSPARENT": "FALSE",
    }
    chunks = []
    total = 0
    with _request("GET", WMS_URL, params=params, stream=True, timeout=(6, 18)) as response:
        content_type = response.headers.get("Content-Type", "").split(";")[0].lower()
        if content_type not in ("image/png", "image/jpeg"):
            raise CatalogError("Der Kartendienst hat kein Kartenbild geliefert. Andere Ebene wählen oder später erneut versuchen.")
        for chunk in response.iter_content(chunk_size=64 * 1024):
            total += len(chunk)
            if total > MAX_IMAGE_BYTES:
                raise CatalogError("Die Antwort des Kartendienstes ist zu groß.")
            chunks.append(chunk)
    try:
        with Image.open(io.BytesIO(b"".join(chunks))) as source:
            if source.size != (width, height):
                raise CatalogError("Der Kartendienst lieferte eine unerwartete Bildgröße.")
            source.load()
            result = io.BytesIO()
            source.convert("RGB").save(result, format="PNG")
            content = result.getvalue()
    except (UnidentifiedImageError, OSError) as exc:
        raise CatalogError("Die Kartenvorschau konnte nicht gelesen werden.") from exc
    with _cache_lock:
        _cache[key] = (time.monotonic(), content)
        _cache.move_to_end(key)
        while len(_cache) > CACHE_LIMIT:
            _cache.popitem(last=False)
    return content
