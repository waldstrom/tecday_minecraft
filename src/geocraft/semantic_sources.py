"""Clip and cache OSM water/structure data and official Swiss thematic layers.

The official identify service uses a single limited query per source. OSM uses
bounded Overpass tiles and deduplicates complete elements before clipping.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from .catalog import _request, validate_bbox

IDENTIFY_URL = "https://api3.geo.admin.ch/rest/services/ech/MapServer/identify"
API_DOCUMENTATION = "https://docs.geo.admin.ch/access-data/identify-features.html"
MAX_FEATURES = 200
MAX_BYTES = 12_000_000
MAX_AOI_METRES = 4096
SEMANTIC_SOURCES = {
    "osm_waterways": {
        "title": "OSM-Gewässer und Bauwerke", "layer": "OSM", "provider": "OpenStreetMap contributors",
        "product_url": "https://www.openstreetmap.org", "license_url": "https://www.openstreetmap.org/copyright",
    },
    "wetlands": {
        "title": "Flachmoore von nationaler Bedeutung", "layer": "ch.bafu.bundesinventare-flachmoore",
        "provider": "Bundesamt für Umwelt BAFU", "class_name": "wetland", "category": "landcover",
        "material": "minecraft:mud", "priority": 35,
        "description": "Inventarisierte Moorflächen erhalten feuchte Bodenmaterialien; keine erfundenen Wasserflächen.",
        "product_url": "https://data.geo.admin.ch/ch.bafu.bundesinventare-flachmoore/",
        "license_url": "https://opendata.swiss/de/terms-of-use/#terms_by",
    },
    "dry_grasslands": {
        "title": "Trockenwiesen und -weiden", "layer": "ch.bafu.bundesinventare-trockenwiesen_trockenweiden",
        "provider": "Bundesamt für Umwelt BAFU", "class_name": "dry_grassland", "category": "landcover",
        "material": "minecraft:grass_block", "priority": 25,
        "description": "Inventarisierte trockene Graslandlebensräume erhalten Gras-/Bodenmaterialien.",
        "product_url": "https://data.geo.admin.ch/ch.bafu.bundesinventare-trockenwiesen_trockenweiden/",
        "license_url": "https://opendata.swiss/de/terms-of-use/#terms_by",
    },
    "public_transport": {
        "title": "ÖV-Haltestellen", "layer": "ch.bav.haltestellen-oev",
        "provider": "Bundesamt für Verkehr BAV", "class_name": "transport_stop", "category": "points",
        "material": "minecraft:light_gray_concrete", "priority": 85,
        "description": "Echte Haltestellenpunkte als kleine Orientierungselemente; keine erfundenen Bahnhofsgebäude.",
        "product_url": "https://data.geo.admin.ch/ch.bav.haltestellen-oev/",
        "license_url": "https://opendata.swiss/de/terms-of-use/#terms_by",
    },
}


def _check(cancelled):
    if cancelled and cancelled():
        raise InterruptedError("Abfrage zusätzlicher Geodaten abgebrochen.")


def _fetch_layer(layer, bounds, cancelled):
    params = {"geometryType": "esriGeometryEnvelope", "geometry": ",".join(map(str, bounds)),
              "geometryFormat": "geojson", "layers": "all:" + layer, "tolerance": 0,
              "returnGeometry": "true", "sr": 2056, "limit": MAX_FEATURES, "lang": "de"}
    chunks, size = [], 0
    with _request("GET", IDENTIFY_URL, params=params, stream=True,
                  check_cancel=lambda: _check(cancelled)) as response:
        for chunk in response.iter_content(65536):
            _check(cancelled)
            size += len(chunk)
            if size > MAX_BYTES:
                raise ValueError("Die Geodatenantwort überschreitet 12 MB; bitte das Gebiet verkleinern.")
            chunks.append(chunk)
    payload = json.loads(b"".join(chunks))
    if not isinstance(payload.get("results"), list):
        raise ValueError("Der offizielle Dienst liefert keine gültige Feature-Liste.")
    return payload["results"]


def fetch_semantic_features(bbox_lv95, selections, *, cancelled=None):
    """Return {features: LV95 FeatureCollection, sources: provenance, warnings}.

    Call this in the data-preparation job and persist the result. Processing the
    Minecraft world must read that saved snapshot, not refetch live services.
    """
    from shapely import force_2d, make_valid
    from shapely.geometry import box, mapping, shape

    bounds = validate_bbox(bbox_lv95)
    selected = list(dict.fromkeys(selections))
    if any(source not in SEMANTIC_SOURCES for source in selected):
        raise ValueError("Unbekannte zusätzliche Geodatenquelle.")
    if any(s != "osm_waterways" for s in selected) and max(bounds[2] - bounds[0], bounds[3] - bounds[1]) > MAX_AOI_METRES:
        raise ValueError("Zusätzliche Vektorabfragen sind auf 4096 m Kantenlänge begrenzt; keine nationale Rasterabfrage.")
    aoi = box(*bounds)
    features, sources, warnings = [], [], []
    for identifier in selected:
        _check(cancelled)
        spec = SEMANTIC_SOURCES[identifier]
        provenance = {"id": identifier, "dataset": identifier, "title": spec["title"],
            "provider": spec["provider"], "attribution": "Quelle: " + spec["provider"],
            "source_url": spec["product_url"], "license_url": spec["license_url"],
            "endpoint": IDENTIFY_URL, "layer": spec["layer"], "crs": "EPSG:2056",
            "bbox_lv95": list(bounds), "fetched_at": datetime.now(timezone.utc).isoformat(),
            "query_limit": MAX_FEATURES, "feature_count": 0, "status": "available"}
        try:
            if identifier == "osm_waterways":
                from . import osm
                provenance.update(attribution="© OpenStreetMap contributors, ODbL", endpoint=list(osm.ENDPOINTS))
                provenance.pop("query_limit")
                osm_features, details, messages = osm.fetch(bounds, cancelled or (lambda: False))
                features.extend(osm_features)
                provenance.update(details)
                warnings.extend(messages)
                sources.append(provenance)
                continue
            records = _fetch_layer(spec["layer"], bounds, cancelled)
            provenance["returned_count"] = len(records)
            if len(records) >= MAX_FEATURES:
                provenance["status"] = "possibly_truncated"
                warnings.append(f"{spec['title']}: Abfragelimit von {MAX_FEATURES} Objekten erreicht; möglicherweise unvollständig. Gebiet verkleinern oder Originaldatensatz lokal importieren.")
            seen = set()
            for feature in records[:MAX_FEATURES]:
                _check(cancelled)
                if feature.get("layerBodId") != spec["layer"] or not feature.get("geometry"):
                    continue
                props = dict(feature.get("properties") or {})
                if identifier == "public_transport":
                    # The BAV layer also contains non-passenger operational
                    # points (track ends, junctions). Do not invent stops there.
                    kind = str(props.get("betriebspunkttyp_de", "")).casefold()
                    if not any(word in kind for word in ("haltestelle", "bahnhof", "station")):
                        continue
                identity = str(feature.get("featureId", feature.get("id", "")))
                if identity and identity in seen:
                    continue
                seen.add(identity)
                try:
                    geometry = force_2d(shape(feature["geometry"]))
                    if not geometry.is_valid:
                        geometry = make_valid(geometry)
                    geometry = geometry.intersection(aoi)
                except (ValueError, TypeError):
                    continue
                if geometry.is_empty:
                    continue
                if identifier == "public_transport" and geometry.geom_type not in ("Point", "MultiPoint"):
                    continue
                if identifier != "public_transport" and geometry.geom_type not in ("Polygon", "MultiPolygon"):
                    continue
                props.update({"_semantic_source": identifier, "_semantic_class": spec["class_name"],
                    "_semantic_layer": spec["layer"], "_semantic_category": spec["category"],
                    "_semantic_material": spec["material"], "_semantic_priority": spec["priority"],
                    "_source_feature_id": identity})
                features.append({"type": "Feature", "id": f"{identifier}:{identity}",
                                 "properties": props, "geometry": mapping(geometry)})
                provenance["feature_count"] += 1
        except InterruptedError:
            raise
        except Exception as exc:
            provenance.update(status="unavailable", error=str(exc))
            warnings.append(f"{spec['title']} nicht verfügbar: {exc}. Andere Quellen bleiben nutzbar.")
        sources.append(provenance)
    return {"features": {"type": "FeatureCollection", "features": features,
                         "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::2056"}},
                         "bbox": list(bounds)}, "sources": sources, "warnings": warnings}
