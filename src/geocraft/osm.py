"""Bounded OpenStreetMap hydrography and structure snapshots, in Swiss LV95."""

from __future__ import annotations

import math
from collections import Counter

import requests
from pyproj import Transformer
from shapely import make_valid, transform, union_all
from shapely.errors import GEOSException
from shapely.geometry import LineString, Point, Polygon, box, mapping
from shapely.ops import polygonize_full

SOURCE = "osm_waterways"
ENDPOINTS = ("https://overpass.osm.ch/api/interpreter", "https://overpass-api.de/api/interpreter")
LICENSE = "https://www.openstreetmap.org/copyright"
LIMIT_BYTES = 24 * 1024 * 1024
TO_LV95 = Transformer.from_crs(4326, 2056, always_xy=True)
TO_WGS = Transformer.from_crs(2056, 4326, always_xy=True)


def _query(bounds):
    west, south, east, north = TO_WGS.transform_bounds(*bounds, densify_pts=21)
    bbox = f"({south:.7f},{west:.7f},{north:.7f},{east:.7f})"
    center = f"{(south + north) / 2:.7f},{(west + east) / 2:.7f}"
    selectors = (
        'wr["natural"="water"]',
        'wr["waterway"="riverbank"]',
        'wr["landuse"="reservoir"]',
        'way["bridge"]["highway"]',
        'way["bridge"]["railway"]',
        'way["tunnel"]["highway"]',
        'way["tunnel"]["railway"]',
        'way["tunnel"="culvert"]["waterway"]',
        'wr["indoor"~"^(room|corridor|wall)$"]',
        'node["door"]["level"]',
    )
    regional = "".join(s + bbox + ";" for s in selectors)
    # A tile entirely inside a large lake may have no shoreline nodes in its bbox.
    return (
        f"[out:json][timeout:50];is_in({center})->.here;"
        'area.here["natural"="water"]->.wet;(' + regional + "rel(pivot.wet);way(pivot.wet););out geom;"
    )


def _request_tile(bounds, cancelled):
    errors = []
    for endpoint in ENDPOINTS:
        if cancelled():
            raise InterruptedError("OSM-Abfrage abgebrochen.")
        try:
            with requests.get(
                endpoint,
                params={"data": _query(bounds)},
                stream=True,
                timeout=(8, 65),
                headers={
                    "User-Agent": "GeoCraft-Studio/1.3 (+https://github.com/waldstrom/tecday_minecraft)"
                },
            ) as response:
                response.raise_for_status()
                data = bytearray()
                for chunk in response.iter_content(65536):
                    if cancelled():
                        raise InterruptedError("OSM-Abfrage abgebrochen.")
                    data.extend(chunk)
                    if len(data) > LIMIT_BYTES:
                        raise ValueError("OSM-Antwort überschreitet 24 MiB")
            import json

            result = json.loads(data)
            if result.get("remark") or not isinstance(result.get("elements"), list):
                raise ValueError(result.get("remark") or "Unvollständige OSM-Antwort")
            return result, endpoint
        except InterruptedError:
            raise
        except (requests.RequestException, ValueError) as exc:
            errors.append(f"{endpoint}: {exc}")
    raise ValueError(" / ".join(errors))


def _kind(tags):
    indoor = tags.get("indoor")
    if indoor in ("room", "corridor", "wall"):
        return "indoor_" + indoor
    if tags.get("door") not in (None, "no") and "level" in tags:
        return "indoor_door"
    if tags.get("tunnel") not in (None, "no"):
        if tags.get("waterway") and tags["tunnel"] == "culvert":
            return "culvert"
        if tags.get("railway") or tags.get("highway"):
            return "rail_tunnel" if tags.get("railway") else "road_tunnel"
    if tags.get("bridge") not in (None, "no") and (tags.get("highway") or tags.get("railway")):
        return "rail_bridge" if tags.get("railway") else "road_bridge"
    if tags.get("intermittent") != "yes" and (
        tags.get("natural") == "water"
        or tags.get("waterway") == "riverbank"
        or tags.get("landuse") == "reservoir"
    ):
        return "surface_water"
    return None


def _coords(raw):
    return [(p["lon"], p["lat"]) for p in raw]


def _rings(lines):
    if not lines:
        return []
    polygons, cuts, dangles, invalid = polygonize_full(lines)
    if not all(x.is_empty for x in (cuts, dangles, invalid)):
        raise ValueError("offener Multipolygonring")
    return list(polygons.geoms)


def _geometry(item, kind):
    if item["type"] == "node":
        return Point(item["lon"], item["lat"])
    if item["type"] == "relation":
        if item.get("tags", {}).get("type") != "multipolygon":
            return None
        rings = {"outer": [], "inner": []}
        for member in item.get("members", []):
            role = member.get("role") or "outer"
            if member.get("type") == "way" and role in rings:
                rings[role].append(LineString(_coords(member["geometry"])))
        outers, inners = _rings(rings["outer"]), _rings(rings["inner"])
        # Attach each hole to its smallest enclosing shell. Islands in holes
        # remain separate outer shells when the filled polygons are united.
        shells = [Polygon(p.exterior) for p in outers]
        holes = [[] for _ in shells]
        for p in inners:
            hole = Polygon(p.exterior)
            parents = [i for i, shell in enumerate(shells) if shell.covers(hole)]
            if not parents:
                raise ValueError("Innenring ohne umgebende Fläche")
            holes[min(parents, key=lambda i: shells[i].area)].append(hole.exterior.coords)
        return union_all([make_valid(Polygon(s.exterior, h)) for s, h in zip(shells, holes)])
    coords = _coords(item.get("geometry", []))
    if len(coords) < 2:
        return None
    if kind in ("surface_water", "indoor_room") or (kind == "indoor_corridor" and coords[0] == coords[-1]):
        return Polygon(coords) if len(coords) >= 4 and coords[0] == coords[-1] else None
    return LineString(coords)


def _parts(geom):
    if geom.geom_type.startswith("Multi") or geom.geom_type == "GeometryCollection":
        for child in geom.geoms:
            yield from _parts(child)
    elif not geom.is_empty:
        yield geom


def features_from_elements(items, bounds, cancelled=lambda: False):
    aoi, features, skipped = box(*bounds), [], Counter()
    for item in items:
        if cancelled():
            raise InterruptedError("OSM-Import abgebrochen.")
        tags = item.get("tags", {})
        kind = _kind(tags)
        if not kind:
            continue
        try:
            g = _geometry(item, kind)
            if g is None:
                skipped[kind] += 1
                continue
            clipped = make_valid(
                transform(make_valid(g), TO_LV95.transform, interleaved=False)
            ).intersection(aoi)
        except (KeyError, ValueError, TypeError, GEOSException):
            skipped[kind] += 1
            continue
        identity = f"{item['type']}/{item['id']}"
        for i, part in enumerate(_parts(clipped)):
            if kind in ("surface_water", "indoor_room") and part.geom_type != "Polygon":
                continue
            if (
                kind
                in ("culvert", "road_bridge", "rail_bridge", "road_tunnel", "rail_tunnel", "indoor_wall")
                and part.geom_type != "LineString"
            ):
                continue
            properties = {
                k: tags[k]
                for k in (
                    "name",
                    "width",
                    "lanes",
                    "highway",
                    "railway",
                    "level",
                    "layer",
                    "water",
                    "door",
                    "tunnel",
                )
                if k in tags
            }
            properties.update(
                _semantic_source=SOURCE, _semantic_layer="OSM", _osm_kind=kind, _source_feature_id=identity
            )
            features.append(
                dict(
                    type="Feature", id=f"osm:{identity}:{i}", geometry=mapping(part), properties=properties
                )
            )
    return features, skipped


def fetch(bounds, cancelled):
    x0, y0, x1, y1 = bounds
    nx, ny = math.ceil((x1 - x0) / 8192), math.ceil((y1 - y0) / 8192)
    elements, endpoints, stamps = {}, set(), set()
    for i in range(nx):
        for j in range(ny):
            tile = (
                x0 + i * 8192,
                y0 + j * 8192,
                min(x1, x0 + (i + 1) * 8192),
                min(y1, y0 + (j + 1) * 8192),
            )
            payload, url = _request_tile(tile, cancelled)
            endpoints.add(url)
            stamps.add(str(payload.get("osm3s", {}).get("timestamp_osm_base", "")))
            for obj in payload["elements"]:
                elements[(obj["type"], obj["id"])] = obj
    features, skipped = features_from_elements(elements.values(), bounds, cancelled)
    warnings = (
        [f"OSM: {sum(skipped.values())} unvollständige Geometrien ausgelassen ({dict(skipped)})."]
        if skipped
        else []
    )
    return (
        features,
        {
            "endpoint": sorted(endpoints),
            "snapshot": sorted(stamps),
            "queries": nx * ny,
            "feature_count": len(features),
            "skipped_geometries": dict(skipped),
        },
        warnings,
    )
