"""Port of the meaningful stages in 3DGeodaten2Minecraft.fmw.

The source workspace samples 3-D surfaces and a DTM, applies TLM-dependent
materials, draws vegetation and exports block clouds. Here raster windows and
chunk-local blocks replace its point-cloud intermediates. External data are never
substituted by demo data. Unsupported formats and incomplete DEM coverage fail.
"""
from __future__ import annotations

import json
import math
import re
import shutil
import sqlite3
import sys
import time
import unicodedata
import uuid
import zipfile
from collections import Counter
from pathlib import Path

from .minecraft import (
    AIR, BEDROCK, BRICKS, COARSE_DIRT, COBBLE, DIRT, DIRT_PATH, GLASS, GRASS,
    ICE, OAK_LEAVES, OAK_LOG, PALETTE, SPRUCE_LEAVES, SPRUCE_LOG,
    SPRUCE_PLANKS, STONE, STONE_BRICKS, WATER, VoxelExtras, MIN_Y,
    BIRCH_LEAVES, BIRCH_LOG, GLOWSTONE,
    BOOKSHELF, SEA_LANTERN, RAIL_EW,
)

LAYER_WORDS = {
    "landcover": ("bodenbedeckung", "landcover", "land_cover"),
    "roads": ("strasse", "road"),
    "railways": ("eisenbahn", "bahnareal", "verkehrsareal", "railway", "rail"),
    "water": ("fliessgewaesser", "gewaesser", "water", "river", "lake"),
    "trees": ("einzelbaum", "gebuesch", "tree"),
    "structures": ("staubaute", "sportbaute", "verkehrsbaute", "structure"),
    "buildings": ("building", "gebaeude", "roof", "dach", "wall", "facade", "solid"),
}
ROAD_HALF_WIDTHS = {"1m weg": .75, "2m weg": 1, "3m strasse": 1.5,
                    "4m strasse": 2, "6m strasse": 3, "8m strasse": 4,
                    "10m strasse": 5, "autobahn": 10}
# swisstopo swissTLM3D 2.4 Objektkatalog, February 2026, pp. 48–49.
# Modern GPKG/FileGDB domains are numeric; the 2023 FMW used decoded SHP labels.
TLM_ENUMS = {
    "landcover": {1: "Fels", 2: "Fels locker", 3: "Felsbloecke", 4: "Felsbloecke locker",
        5: "Fliessgewaesser", 6: "Gebueschwald", 7: "Lockergestein", 8: "Lockergestein locker",
        9: "Gletscher", 10: "Stehende Gewaesser", 11: "Feuchtgebiet", 12: "Wald",
        13: "Wald offen", 14: "Gehoelzflaeche", 15: "Schneefeld Toteis"},
    "roads": {0: "Ausfahrt", 1: "Einfahrt", 2: "Autobahn", 3: "Raststaette", 4: "Verbindung",
        5: "Zufahrt", 6: "Dienstzufahrt", 8: "10m Strasse", 9: "6m Strasse", 10: "4m Strasse",
        11: "3m Strasse", 12: "Platz", 13: "Autozug", 14: "Faehre", 15: "2m Weg",
        16: "1m Weg", 17: "1m Wegfragment", 18: "2m Wegfragment", 19: "Markierte Spur",
        20: "8m Strasse", 21: "Autostrasse", 22: "Klettersteig", 23: "Provisorium"},
    "trees": {1: "Einzelbaum"},
}


def _normal(value) -> str:
    value = str(value).lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    return "".join(c for c in unicodedata.normalize("NFKD", value) if not unicodedata.combining(c))


def _matches_layer(name, category):
    value = _normal(name)
    if category == "semantics":
        from .semantics import layer_name
        return layer_name(name) is not None
    if "tlm_" in value:
        if category == "roads":
            return bool(re.search(r"(?:^|_)strasse(?:_|$)", value))
        if category == "water":
            return any(w in value for w in ("fliessgewaesser", "stehendesgewaesser", "stehendes_gewaesser", "stehende_gewaesser"))
    return any(word in value for word in LAYER_WORDS[category])


def _check(cancelled):
    if cancelled and cancelled():
        raise InterruptedError("Verarbeitung abgebrochen.")


def _warn(warnings, message):
    if message not in warnings and len(warnings) < 100:
        warnings.append(message)


def _property(attrs, *names, default=None):
    mapping = {str(k).lower(): v for k, v in attrs.items()}
    for key in names:
        value = mapping.get(key.lower())
        if value is not None and str(value) not in ("nan", "None", "<NA>", ""):
            return value
    return default


def _number(attrs, *names, default=None):
    try:
        value = float(_property(attrs, *names, default=default))
        return value if math.isfinite(value) else default
    except (ValueError, TypeError):
        return default


def _class_name(feature, warnings, category=None):
    props = feature["properties"]
    value = _property(props, "OBJEKTART_TXT", "OBJEKTART_T", "OBJECTTYPE_TXT", "OBJEKTART",
                      "OBJECTART", "OBJECT_TYPE", "type", "class", default="")
    if str(value).replace(".", "", 1).isdigit():
        code = int(float(value))
        layer = _normal(feature["layer"])
        # OBJEKTART domains are specific to a source layer. The number 5 in a
        # different TLM layer, for example a power-plant area, is not a river.
        known_domain = ((category == "landcover" and "bodenbedeckung" in layer)
                        or (category == "roads" and bool(re.search(r"(?:^|_)strasse(?:_|$)", layer)))
                        or (category == "trees" and "einzelbaum" in layer))
        domain = TLM_ENUMS.get(category, {}) if known_domain else {}
        if category == "railways" and "verkehrsareal" in layer:
            domain = {3: "Gleisareal"}
        if code in domain:
            value = domain[code]
        elif category in ("landcover", "roads"):
            _warn(warnings, f"Unbekannte numerische Objektart {code} in {feature['layer']}: "
                            "Standardmaterial; Klassenzuordnung bitte mit dem Objektkatalog prüfen.")
    return _normal(value)


def _gpkg_domains(path: Path, layer: str) -> dict:
    if path.suffix.lower() != ".gpkg":
        return {}
    try:
        with sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True) as connection:
            rows = connection.execute(
                "SELECT column_name,constraint_name FROM gpkg_data_columns WHERE table_name=?", (layer,)).fetchall()
            result = {}
            for column, constraint in rows:
                if constraint:
                    result[column] = {str(k): v for k, v in connection.execute(
                        "SELECT value,description FROM gpkg_data_column_constraints "
                        "WHERE constraint_name=? AND constraint_type='enum'", (constraint,)) if v}
            return result
    except sqlite3.Error:
        return {}


def _gdb_layer_order(names, category, overview):
    """Use the complete body once and its measured roof overhang from swissBUILDINGS3D."""
    indices = {name.casefold(): i for i, name in enumerate(names)}
    if category != "buildings":
        return list(range(len(names)))
    if "building_solid" in indices:
        layers = [indices["building_solid"]]
        # Roof has the surveyed upper surface. Roof_solid duplicates this surface
        # with a 20 cm extrusion. Neither represents another house or cellar.
        roof = indices.get("roof", indices.get("roof_solid"))
        if not overview and roof is not None:
            layers.append(roof)
        return layers
    solids = [i for i, name in enumerate(names) if "solid" in name.casefold()]
    return solids or list(range(len(names)))


def _roof_layer(name):
    return name.casefold() in {"roof", "roof_solid", "dach", "dach_solid"}


def _gdb_features(path, category, bounds, cancelled, generic=False, overview=False, footprints_only=False):
    """Read FileGDB TIN Z without pyogrio's unsupported-geometry conversion.

    Conda installs GDAL's Python bindings. The pip-only fallback uses the same
    documented C API through the GDAL binary already loaded by pyogrio.
    """
    try:
        from osgeo import ogr
    except ImportError:
        yield from _gdb_features_capi(path, category, bounds, cancelled, generic, overview, footprints_only)
        return
    from pyproj import CRS, Transformer
    from shapely.geometry import box
    from shapely import from_wkb
    from shapely.ops import transform as geometry_transform
    dataset = ogr.Open(str(path), 0)
    if dataset is None:
        raise ValueError(f"FileGDB kann nicht geöffnet werden: {path.name}")
    try:
        available_names = [dataset.GetLayerByIndex(i).GetName() for i in range(dataset.GetLayerCount())]
        for index in _gdb_layer_order(available_names, category, overview or footprints_only):
            layer = dataset.GetLayerByIndex(index)
            name = available_names[index]
            if layer.GetGeomType() == ogr.wkbNone:
                continue
            if not _matches_layer(name, category) and (generic or category != "buildings"):
                continue
            srs = layer.GetSpatialRef()
            if srs is None:
                raise ValueError(f"FileGDB-Layer {name} hat kein Koordinatensystem.")
            crs = srs.ExportToWkt()
            to_source = Transformer.from_crs(2056, crs, always_xy=True)
            to_target = None if CRS.from_user_input(crs).to_2d().to_epsg() == 2056 else Transformer.from_crs(crs, 2056, always_xy=True)
            layer.SetSpatialFilterRect(*to_source.transform_bounds(*bounds))
            definition = layer.GetLayerDefn()
            fields, domains = [], {}
            for i in range(definition.GetFieldCount()):
                field = definition.GetFieldDefn(i)
                fields.append(field.GetName())
                domain_name = field.GetDomainName()
                if domain_name:
                    domain = dataset.GetFieldDomain(domain_name)
                    if domain is not None and hasattr(domain, "GetEnumeration"):
                        domains[i] = domain.GetEnumeration() or {}
            for feature in layer:
                _check(cancelled)
                geom = feature.GetGeometryRef()
                if geom is None:
                    continue
                if overview:
                    west, east, south, north = geom.GetEnvelope()
                    extent = (west, south, east, north)
                    if to_target:
                        extent = to_target.transform_bounds(*extent)
                    yield {"geometry": box(*extent), "properties": {"_darstellung": "Gebäudehülle (Rechteck)"}, "layer": name}
                    continue
                clone = geom.Clone()
                flat = ogr.GT_Flatten(clone.GetGeometryType())
                if flat in (15, 16, 17):  # polyhedral surface, TIN, triangle
                    clone = ogr.ForceToMultiPolygon(clone)
                shape = from_wkb(bytes(clone.ExportToIsoWkb()))
                if to_target is not None:
                    shape = geometry_transform(to_target.transform, shape)
                attrs = {}
                for i, field in enumerate(fields):
                    value = feature.GetField(i)
                    attrs[field] = domains.get(i, {}).get(str(value), value)
                yield {"geometry": shape, "properties": attrs, "layer": name,
                       "surface_3d": flat in (15, 16, 17) or "solid" in _normal(name)}
    finally:
        dataset = None


def _gdb_features_capi(path, category, bounds, cancelled, generic=False, overview=False, footprints_only=False, dll=None):
    import ctypes as C
    import ctypes.util
    import os
    import sys
    from pyproj import CRS, Transformer
    from shapely.geometry import box
    from shapely import from_wkb
    from shapely.ops import transform as geometry_transform

    if dll is None:
        import pyogrio
        roots = [Path(pyogrio.__file__).parent.parent / "pyogrio.libs", Path(sys.prefix) / "Library" / "bin",
                 Path(sys.prefix) / "lib"]
        candidates = [p for root in roots if root.is_dir() for pattern in ("*gdal*.dll", "libgdal*.so*", "libgdal*.dylib")
                      for p in root.glob(pattern)]
        found = C.util.find_library("gdal")
        if found:
            candidates.append(found)
        for candidate in candidates:
            try:
                dll = C.CDLL(str(candidate))
                break
            except OSError:
                pass
    if dll is None:
        raise ValueError("GDAL-Bibliothek für 3D-FileGDB fehlt. Conda-Installation mit dem Paket gdal verwenden.")

    def api(name, restype, *argtypes):
        function = getattr(dll, name)
        function.restype, function.argtypes = restype, argtypes
        return function

    P, I, S, D = C.c_void_p, C.c_int, C.c_char_p, C.c_double
    register = api("GDALAllRegister", None)
    open_ds = api("GDALOpenEx", P, S, C.c_uint, P, P, P)
    close_ds = api("GDALClose", None, P)
    layer_count = api("GDALDatasetGetLayerCount", I, P)
    get_layer = api("GDALDatasetGetLayer", P, P, I)
    layer_name = api("OGR_L_GetName", S, P)
    layer_geometry_type = api("OGR_L_GetGeomType", I, P)
    spatial_ref = api("OGR_L_GetSpatialRef", P, P)
    export_wkt = api("OSRExportToWkt", I, P, C.POINTER(S))
    free_mem = api("VSIFree", None, P)
    set_filter = api("OGR_L_SetSpatialFilterRect", None, P, D, D, D, D)
    reset_layer = api("OGR_L_ResetReading", None, P)
    next_feature = api("OGR_L_GetNextFeature", P, P)
    destroy_feature = api("OGR_F_Destroy", None, P)
    get_geometry = api("OGR_F_GetGeometryRef", P, P)
    envelope = api("OGR_G_GetEnvelope", None, P, C.POINTER(D))
    clone_geometry = api("OGR_G_Clone", P, P)
    geometry_type = api("OGR_G_GetGeometryType", I, P)
    multipolygon = api("OGR_G_ForceToMultiPolygon", P, P)
    wkb_size = api("OGR_G_WkbSize", I, P)
    export_wkb = api("OGR_G_ExportToIsoWkb", I, P, I, P)
    destroy_geometry = api("OGR_G_DestroyGeometry", None, P)
    count_fields = api("OGR_F_GetFieldCount", I, P)
    field_definition = api("OGR_F_GetFieldDefnRef", P, P, I)
    field_name = api("OGR_Fld_GetNameRef", S, P)
    field_value = api("OGR_F_GetFieldAsString", S, P, I)
    field_domain_name = api("OGR_Fld_GetDomainName", S, P)
    get_domain = api("GDALDatasetGetFieldDomain", P, P, S)
    domain_type = api("OGR_FldDomain_GetDomainType", I, P)

    class CodeValue(C.Structure):
        _fields_ = [("code", S), ("value", S)]
    get_enumeration = api("OGR_CodedFldDomain_GetEnumeration", C.POINTER(CodeValue), P)
    register()
    dataset = open_ds(os.fsencode(path), 4, None, None, None)
    if not dataset:
        raise ValueError(f"FileGDB kann nicht geöffnet werden: {path.name}")
    try:
        available_names = [layer_name(get_layer(dataset, i)).decode("utf-8") for i in range(layer_count(dataset))]
        for index in _gdb_layer_order(available_names, category, overview or footprints_only):
            layer = get_layer(dataset, index)
            name = available_names[index]
            if layer_geometry_type(layer) == 100:  # wkbNone: attribute-only tables
                continue
            if not _matches_layer(name, category) and (generic or category != "buildings"):
                continue
            srs = spatial_ref(layer)
            if not srs:
                raise ValueError(f"FileGDB-Layer {name} hat kein Koordinatensystem.")
            wkt = S()
            if export_wkt(srs, C.byref(wkt)):
                raise ValueError(f"Ungültiges Koordinatensystem in {name}.")
            crs = wkt.value.decode("utf-8")
            free_mem(C.cast(wkt, P))
            to_source = Transformer.from_crs(2056, crs, always_xy=True)
            to_target = None if CRS.from_user_input(crs).to_2d().to_epsg() == 2056 else Transformer.from_crs(crs, 2056, always_xy=True)
            set_filter(layer, *to_source.transform_bounds(*bounds))
            reset_layer(layer)
            domain_cache = {}
            while True:
                _check(cancelled)
                feature = next_feature(layer)
                if not feature:
                    break
                try:
                    geometry = get_geometry(feature)
                    if not geometry:
                        continue
                    if overview:
                        env = (D * 4)()
                        envelope(geometry, env)
                        extent = (env[0], env[2], env[1], env[3])
                        if to_target:
                            extent = to_target.transform_bounds(*extent)
                        yield {"geometry": box(*extent), "properties": {"_darstellung": "Gebäudehülle (Rechteck)"}, "layer": name}
                        continue
                    geometry = clone_geometry(geometry)
                    try:
                        flat = (geometry_type(geometry) & 0x7fffffff) % 1000
                        if flat in (15, 16, 17):
                            geometry = multipolygon(geometry)  # consumes the cloned input
                        buffer = C.create_string_buffer(wkb_size(geometry))
                        if export_wkb(geometry, 1, buffer):
                            raise ValueError(f"3D-Geometrie in {name} kann nicht umgewandelt werden.")
                        shape = from_wkb(buffer.raw)
                        if to_target is not None:
                            shape = geometry_transform(to_target.transform, shape)
                    finally:
                        destroy_geometry(geometry)
                    attrs = {}
                    for i in range(count_fields(feature)):
                        field = field_definition(feature, i)
                        key = field_name(field).decode("utf-8")
                        value = field_value(feature, i).decode("utf-8")
                        dname = field_domain_name(field)
                        if dname:
                            if dname not in domain_cache:
                                domain = get_domain(dataset, dname)
                                lookup = {}
                                if domain and domain_type(domain) == 0:  # OFDT_CODED
                                    enumeration = get_enumeration(domain)
                                    j = 0
                                    while enumeration and enumeration[j].code:
                                        item = enumeration[j]
                                        if item.value:
                                            lookup[item.code.decode()] = item.value.decode("utf-8")
                                        j += 1
                                domain_cache[dname] = lookup
                            value = domain_cache[dname].get(value, value)
                        attrs[key] = value
                    yield {"geometry": shape, "properties": attrs, "layer": name,
                           "surface_3d": flat in (15, 16, 17) or "solid" in _normal(name)}
                finally:
                    destroy_feature(feature)
    finally:
        close_ds(dataset)


def _vector_features(paths, category, bounds, warnings, cancelled, generic_paths=(), overview=False, footprints_only=False):
    """Spatially filter before reading a national GPKG; preserve 3-D geometry."""
    import sys
    if sys.platform == "emscripten":
        from .browser_vectors import read_features
        yield from read_features(paths, category, bounds, warnings, cancelled, generic_paths, overview, footprints_only)
        return
    import pyogrio
    from pyproj import CRS, Transformer
    from shapely.geometry import box

    generic_set = {str(Path(p).resolve()) for p in generic_paths}
    seen = set()
    aoi = box(*bounds)
    for raw in paths:
        _check(cancelled)
        path = Path(raw).expanduser().resolve()
        if str(path) in seen:
            continue
        seen.add(str(path))
        if not path.exists():
            raise ValueError(f"Eingabedatei fehlt: {path}")
        if path.suffix.lower() == ".gdb":
            yield from _gdb_features(path, category, bounds, cancelled, str(path) in generic_set, overview, footprints_only)
            continue
        if category == "buildings" and path.suffix.lower() in (".dxf", ".gml", ".xml", ".citygml"):
            yield from _building_file_features(path, bounds, warnings, cancelled)
            continue
        if path.suffix.lower() == ".dwg":
            raise ValueError("DWG benötigt einen proprietären Leser. Bitte den automatischen "
                             "swissBUILDINGS3D-Download als FileGDB oder eine DXF mit 3D-Flächen verwenden.")
        try:
            layers = [(str(n), str(g or "")) for n, g in pyogrio.list_layers(path)]
        except Exception as exc:
            raise ValueError(f"Vektordatei kann nicht gelesen werden: {path.name}: {exc}") from exc
        is_generic = str(path) in generic_set
        matches = [(name, geom) for name, geom in layers if geom and _matches_layer(name, category)]
        if not matches:
            # A single explicitly assigned layer can have an arbitrary user name.
            if len(layers) == 1 and not is_generic:
                matches = layers
            elif category == "buildings" and not is_generic:
                matches = [(n, g) for n, g in layers if g]
            else:
                continue
        for layer, _ in matches:
            _check(cancelled)
            try:
                info = pyogrio.read_info(path, layer=layer)
                source_crs = info.get("crs")
                if not source_crs:
                    raise ValueError(f"Layer {layer} hat kein Koordinatensystem; bitte EPSG:2056 im Datensatz definieren.")
                crs = CRS.from_user_input(source_crs)
                read_bounds = bounds if crs == CRS.from_epsg(2056) else Transformer.from_crs(
                    2056, crs, always_xy=True).transform_bounds(*bounds)
                frame = pyogrio.read_dataframe(path, layer=layer, bbox=tuple(read_bounds), force_2d=False)
                if frame.empty:
                    continue
                frame = frame.to_crs(2056)
                domains = _gpkg_domains(path, layer)
                for field, lookup in domains.items():
                    if field in frame:
                        frame[field] = frame[field].map(lambda v: lookup.get(str(v), lookup.get(str(int(v))
                            if isinstance(v, (float, int)) and math.isfinite(v) else str(v), v)))
                for index, row in enumerate(frame.itertuples(index=False, name=None)):
                    if index % 200 == 0:
                        _check(cancelled)
                    attrs = dict(zip(frame.columns, row))
                    geom = attrs.pop(frame.geometry.name, None)
                    if geom is None or geom.is_empty or not geom.intersects(aoi):
                        continue
                    yield {"geometry": geom, "properties": attrs, "layer": layer}
            except InterruptedError:
                raise
            except Exception as exc:
                raise ValueError(f"Fehler beim Lesen von {path.name}, Layer {layer}: {exc}") from exc


def _building_file_features(path, bounds, warnings, cancelled):
    """Open 3D faces from DXF or streamed CityGML; ACIS solids are explicit errors."""
    from shapely.geometry import Polygon, box
    aoi = box(*bounds)
    count = 0
    unsupported = 0
    if path.suffix.lower() == ".dxf":
        import ezdxf
        document = ezdxf.readfile(path)

        def entities(items, depth=0):
            if depth > 8:
                raise ValueError("Zu tief verschachtelte DXF-Blockreferenzen.")
            for entity in items:
                _check(cancelled)
                if entity.dxftype() == "INSERT":
                    yield from entities(entity.virtual_entities(), depth + 1)
                else:
                    yield entity

        for entity in entities(document.modelspace()):
            kind = entity.dxftype()
            polygons = []
            if kind == "3DFACE":
                polygons = [[tuple(v) for v in entity.wcs_vertices(close=False)]]
            elif kind == "MESH":
                vertices = list(entity.vertices)
                polygons = [[tuple(vertices[i]) for i in face] for face in entity.faces]
            elif kind == "POLYLINE" and entity.is_poly_face_mesh:
                _, faces = entity.indexed_faces()
                polygons = [[tuple(p) for p in face.points()] for face in faces]
            elif kind in ("3DSOLID", "BODY", "REGION"):
                unsupported += 1
            for coords in polygons:
                if len(coords) < 3:
                    continue
                g = Polygon(coords)
                # Vertical faces have zero planar area, but their bounds still matter.
                if bounds[0] <= g.bounds[2] and bounds[2] >= g.bounds[0] and bounds[1] <= g.bounds[3] and bounds[3] >= g.bounds[1]:
                    count += 1
                    yield {"geometry": g, "properties": {}, "layer": entity.dxf.layer, "surface_3d": True}
        if unsupported:
            raise ValueError(f"DXF enthält {unsupported} nicht unterstützte ACIS-Volumenkörper. "
                             "Bitte FileGDB verwenden oder vorab in 3DFACE/MESH umwandeln.")
    else:
        from xml.etree.ElementTree import iterparse
        from pyproj import Transformer
        transformer = None
        source_srs = None
        for event, element in iterparse(path, events=("start", "end")):
            if event == "start":
                srs = element.attrib.get("srsName")
                if srs and source_srs is None:
                    source_srs = srs
                    match = re.search(r"(\d+)\s*$", srs)
                    if not match:
                        raise ValueError(f"Unbekanntes CityGML-Koordinatensystem: {srs}")
                    epsg = int(match.group(1))
                    if epsg != 2056:
                        transformer = Transformer.from_crs(epsg, 2056, always_xy=True)
                continue
            if element.tag.split("}")[-1] != "Polygon":
                if element.tag.split("}")[-1] == "cityObjectMember":
                    element.clear()
                continue
            _check(cancelled)
            rings = []
            for ring in element.findall(".//{*}LinearRing"):
                coords = []
                positions = ring.findall("{*}posList")
                for pos in positions:
                    values = [float(v) for v in (pos.text or "").split()]
                    dimension = int(pos.attrib.get("srsDimension", 3))
                    if dimension != 3 or len(values) % 3:
                        raise ValueError("CityGML benötigt dreidimensionale posList-Koordinaten.")
                    coords.extend([tuple(values[i:i + 3]) for i in range(0, len(values), 3)])
                if not positions:
                    for pos in ring.findall("{*}pos"):
                        xyz = tuple(float(v) for v in (pos.text or "").split())
                        if len(xyz) != 3:
                            raise ValueError("CityGML benötigt 3D-Koordinaten.")
                        coords.append(xyz)
                if transformer:
                    coords = [transformer.transform(*p) for p in coords]
                if len(coords) >= 3:
                    rings.append(coords)
            if rings:
                g = Polygon(rings[0], rings[1:])
                if bounds[0] <= g.bounds[2] and bounds[2] >= g.bounds[0] and bounds[1] <= g.bounds[3] and bounds[3] >= g.bounds[1]:
                    count += 1
                    yield {"geometry": g, "properties": {}, "layer": "CityGML", "surface_3d": True}
            element.clear()
        if source_srs is None:
            raise ValueError("CityGML enthält kein srsName. Bitte das Quell-Koordinatensystem eintragen.")
    if count == 0:
        _warn(warnings, f"Keine lesbaren 3D-Gebäudeflächen im Ausschnitt: {path.name}.")


def _read_height_grid(paths, bounds, resolution, shape, warnings, cancelled, receipts=None, resampling="bilinear"):
    """Read scalar elevations without filling gaps or changing terrain priority."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin
    from rasterio.warp import Resampling, reproject
    result = np.full(shape, np.nan, dtype="float32")
    transform = from_origin(bounds[0], bounds[3], resolution, resolution)
    for raw in dict.fromkeys(map(str, paths)):
        _check(cancelled)
        path = Path(raw)
        if not path.exists():
            raise ValueError(f"Höhenmodell fehlt: {path}")
        if sys.platform == "emscripten":
            from .browser_raster import open_raster
            receipt = (receipts or {}).get(str(path.resolve()), {})
            receipt_crs = "EPSG:2056" if (receipt.get("proj:epsg", receipt.get("epsg")) == 2056
                                         and receipt.get("collection") == "ch.swisstopo.swissbathy3d") else None
            source_context = open_raster(path, bounds, source_crs=receipt_crs)
        else:
            source_context = rasterio.open(path)
        with source_context as src:
            crs = src.crs
            if not crs:
                receipt = (receipts or {}).get(str(path.resolve()), {})
                epsg = receipt.get("proj:epsg", receipt.get("epsg"))
                if epsg == 2056 and receipt.get("collection") == "ch.swisstopo.swissbathy3d":
                    crs = "EPSG:2056"
                    _warn(warnings, f"{path.name}: fehlendes Raster-Koordinatensystem aus dem "
                                    "offiziellen Downloadnachweis als EPSG:2056 übernommen.")
                else:
                    raise ValueError(f"Höhenraster hat kein Koordinatensystem: {path.name}. "
                                     "Bei ASCII-Rastern die zugehörige .prj-Datei mitkopieren.")
            from rasterio.windows import transform as window_transform
            from .raster_windows import source_window
            window = source_window(src, crs, transform, shape)
            if window is None:
                continue
            tile = np.full((window.height, window.width), np.nan, dtype="float32")
            reproject(source=rasterio.band(src, 1), destination=tile,
                      src_transform=src.transform, src_crs=crs, src_nodata=src.nodata,
                      dst_transform=window_transform(window, transform), dst_crs="EPSG:2056", dst_nodata=np.nan,
                      resampling=getattr(Resampling, resampling), num_threads=1 if sys.platform == "emscripten" else 2)
            valid = np.isfinite(tile)
            np.copyto(result[window.toslices()], tile, where=valid)
    return result


def _read_dem(paths, bounds, resolution, shape, warnings, cancelled,
              bathymetry_paths=(), receipts=None, diagnostics=None):
    import numpy as np
    if not paths:
        raise ValueError("Kein Höhenmodell ausgewählt. Zuerst swissALTI3D herunterladen oder GeoTIFF-Pfade eintragen.")
    result = _read_height_grid(paths, bounds, resolution, shape, warnings, cancelled, receipts)
    missing = ~np.isfinite(result)
    if diagnostics is not None:
        diagnostics["dtm_columns"] = int((~missing).sum())
        diagnostics["bathymetry_infill_columns"] = 0
    if bathymetry_paths and missing.any():
        bathy = _read_height_grid(bathymetry_paths, bounds, resolution, shape, warnings, cancelled, receipts)
        infill = missing & np.isfinite(bathy)
        result[infill] = bathy[infill]
        if diagnostics is not None:
            diagnostics["bathymetry_infill_columns"] = int(infill.sum())
        if infill.any():
            _warn(warnings, f"swissBATHY3D ergänzt {int(infill.sum())} fehlende Geländespalten. "
                            "Vorhandene DTM-Höhen haben Vorrang; Wasserstände werden nicht rekonstruiert.")
    missing = ~np.isfinite(result)
    fraction = float(missing.mean())
    if fraction > .005:
        raise ValueError(f"Höhenmodell deckt den Ausschnitt nicht vollständig ab ({fraction:.1%} ohne Daten). "
                         "Bitte fehlende Kacheln laden oder den Ausschnitt verkleinern.")
    if fraction:
        from scipy.ndimage import distance_transform_edt
        nearest = distance_transform_edt(missing, return_distances=False, return_indices=True)
        result[missing] = result[tuple(nearest[:, missing])]
        _warn(warnings, f"{int(missing.sum())} kleine NoData-Lücken im Höhenmodell mit nächstem gültigen Wert gefüllt.")
    return result


def _mask(geometry, bounds, resolution, shape):
    """Return a tight rasterization window and mask, never a full AOI per feature."""
    import numpy as np
    from rasterio.features import rasterize
    from rasterio.transform import from_origin
    if geometry.is_empty:
        return None
    gx0, gy0, gx1, gy1 = geometry.bounds
    ny, nx = shape
    c0 = max(0, int(math.floor((gx0 - bounds[0]) / resolution)))
    c1 = min(nx, int(math.ceil((gx1 - bounds[0]) / resolution)))
    r0 = max(0, int(math.floor((bounds[3] - gy1) / resolution)))
    r1 = min(ny, int(math.ceil((bounds[3] - gy0) / resolution)))
    if c0 >= c1 or r0 >= r1:
        return None
    transform = from_origin(bounds[0] + c0 * resolution, bounds[3] - r0 * resolution, resolution, resolution)
    array = rasterize([(geometry, 1)], out_shape=(r1 - r0, c1 - c0), transform=transform,
                      fill=0, dtype="uint8", all_touched=False).astype(bool)
    if not np.any(array):
        return None
    return slice(r0, r1), slice(c0, c1), array


def _tree(extras, ix, iz, ground, resolution, vertical_scale, spruce=False, height_m=None,
          seed=7139, classic=False):
    from .worldgen import hash2

    h = max(3, min(38, int(round((height_m if height_m is not None else 7)
                                 / resolution * vertical_scale))))
    # Never silently clip the upper crown at Minecraft's world height.
    h = min(h, 315 - int(ground))
    if h < 3:
        return
    x, z = extras.x0 + int(ix), extras.z0 + int(iz)
    variation = hash2(x, z, seed)
    if spruce:
        log, leaf = SPRUCE_LOG, SPRUCE_LEAVES
    elif not classic and (variation >> 11) % 4 == 0:
        log, leaf = BIRCH_LOG, BIRCH_LEAVES
    else:
        log, leaf = OAK_LOG, OAK_LEAVES
    for dy in range(1, h + 1):
        extras.set(x, int(ground) + dy, z, log)
    if classic:
        radius = min(8, max(1, round(1.5 / resolution)))
        for dz in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                if dx * dx + dz * dz <= radius * radius + 1:
                    for dy in range(max(2, h - 2), h + 2):
                        if (dx, dz) != (0, 0) or dy > h:
                            extras.set(x + dx, int(ground) + dy, z + dz, leaf)
        return
    radius = min(6, max(2, round(h * (.13 if spruce else .19))))
    if spruce:
        # Irregular tapering whorls, rather than identical cubic crowns.
        for dy in range(max(2, h // 3), h + 2):
            r = max(0, round(radius * (h + 1 - dy) / max(1, h * .7)))
            if dy % 3 == 0:
                r = max(0, r - 1)
            for dz in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    if dx * dx + dz * dz > r * r + (variation >> 18) % 2:
                        continue
                    if dx or dz:
                        if hash2(x + dx, z + dz, seed + dy) % 9 == 0:
                            continue
                    extras.set(x + dx, int(ground) + dy, z + dz, leaf)
    else:
        # Multilobed, offset ellipsoids form a crown with openings and branches.
        branches = ((0, 0, 0), (radius // 2, -(radius // 2), -2),
                    (-(radius // 2), radius // 2, -2))
        for branch, (ox, oz, drop) in enumerate(branches):
            if branch and h >= 9:
                for n in range(1, abs(ox) + abs(oz) + 1):
                    xx = x + round(ox * n / max(1, abs(ox) + abs(oz)))
                    zz = z + round(oz * n / max(1, abs(ox) + abs(oz)))
                    extras.set(xx, int(ground) + h - 3, zz, log)
            rr = radius if branch == 0 else max(2, radius - 1)
            shift = ((variation >> (branch * 5)) & 3) - 1
            for dy in range(max(3, h - 4 + drop), h + 2 + drop):
                taper = max(0, abs(dy - (h - 2 + drop)) - 1)
                r = max(1, rr - taper)
                for dz in range(-r, r + 1):
                    for dx in range(-r, r + 1):
                        if dx * dx + dz * dz > r * r + 1:
                            continue
                        if hash2(x + ox + dx, z + oz + dz, seed + dy) % 17 == 0:
                            continue
                        if dx == dz == ox == oz == 0 and dy <= h:
                            continue
                        extras.set(x + ox + dx + shift, int(ground) + dy,
                                   z + oz + dz, leaf)


def _extrude_symbolic_wall(extras, heights, rs, cs, selected, rule, resolution,
                           vertical_scale, block, cancelled):
    """Raise selected wall cells above ground without inventing measured 3-D Z."""
    import numpy as np
    height_blocks = max(1, int(round(rule.height_m / resolution * vertical_scale)))
    for n, (r, c) in enumerate(zip(*np.nonzero(selected))):
        if n % 256 == 0:
            _check(cancelled)
        ix, iz = cs.start + int(c), rs.start + int(r)
        ground = int(heights[iz, ix])
        for dy in range(1, height_blocks + 1):
            extras.set(extras.x0 + ix, ground + dy, extras.z0 + iz, block)


def _semantic_elevated(geometry, rule, extras, bounds, resolution, zref, base_y,
                       vertical_scale, block, cancelled):
    """Retain measured bridge/structure Z coordinates above water and terrain."""
    import numpy as np
    from shapely.geometry import box
    geometry = geometry.intersection(box(*bounds))
    parts = list(geometry.geoms) if hasattr(geometry, "geoms") else [geometry]
    for part in parts:
        _check(cancelled)
        if part.geom_type == "Polygon":
            for triangle in _triangles(part):
                _voxel_triangle(triangle, extras, bounds, resolution, zref, base_y,
                                vertical_scale, block, cancelled)
        elif part.geom_type == "LineString":
            coords = list(part.coords)
            radius = max(0, int(round(rule.buffer_m / resolution)))
            for a, b in zip(coords, coords[1:]):
                if len(a) < 3 or len(b) < 3 or not np.isfinite([*a[:3], *b[:3]]).all():
                    continue
                length = math.hypot(b[0] - a[0], b[1] - a[1])
                for t in np.linspace(0, 1, max(2, int(math.ceil(length / resolution * 2)) + 1)):
                    e, n, h = [a[i] + t * (b[i] - a[i]) for i in range(3)]
                    ix, iz = int((e - bounds[0]) / resolution), int((bounds[3] - n) / resolution)
                    y = int(math.floor(base_y + (h - zref) / resolution * vertical_scale))
                    for dz in range(-radius, radius + 1):
                        for dx in range(-radius, radius + 1):
                            extras.set(extras.x0 + ix + dx, y, extras.z0 + iz + dz, block)


def _add_bridge(feature, rule, extras, heights, surfaces, bounds, resolution,
                zref, base_y, vertical_scale, cancelled, water_piers=None, detail=1):
    """Create a traversable deck with approach steps, parapets and supports.

    swissTLM3D often provides 2-D bridge linework, not reliable bridge vertex Z.
    In that case the crossing is suspended above its water/terrain, *without*
    replacing the original water surface under the deck.
    """
    import numpy as np

    geometry = feature["geometry"]
    lines = list(geometry.geoms) if geometry.geom_type.startswith("Multi") else [geometry]
    made = 0
    for line in lines:
        if line.geom_type != "LineString" or line.length <= 0:
            continue
        nsteps = max(1, math.ceil(line.length / resolution * 1.25))
        nsteps = min(nsteps, 30000)
        radius = max(1, min(5, round(rule.buffer_m / resolution)))
        samples = []
        for i in range(nsteps + 1):
            if i % 1024 == 0:
                _check(cancelled)
            point = line.interpolate(i / nsteps, normalized=True)
            ix = int((point.x - bounds[0]) / resolution)
            iz = int((bounds[3] - point.y) / resolution)
            if 0 <= ix < heights.shape[1] and 0 <= iz < heights.shape[0]:
                elevation = int(heights[iz, ix])
                measured = None
                if point.has_z and np.isfinite(point.z):
                    measured = int(round(base_y + (point.z - zref) /
                                         resolution * vertical_scale))
                samples.append((i, ix, iz, elevation, measured, int(surfaces[iz, ix]) == WATER))
        if len(samples) < 2:
            continue
        clearance = max(3, round(4 / resolution))
        first, last = samples[0][3], samples[-1][3]
        highest_water = max((p[3] for p in samples if p[5]), default=min(first, last))
        deck = max(first, last, highest_water + clearance)
        # Explicit measured bridge Z may be higher than the inferred bank span.
        deck = max(deck, max((p[4] for p in samples if p[4] is not None), default=deck))
        deck_columns = {}
        rail_cells = {}
        piers = []
        for ordinal, (i, ix, iz, terrain_y, measured, wet) in enumerate(samples):
            # One block rise per step at approaches prevents a suspended deck
            # with unwalkable vertical walls at both abutments.
            approach = min(deck, first + ordinal, last + len(samples) - 1 - ordinal)
            y = max(terrain_y + 1 if not wet else terrain_y + clearance,
                    min(deck, approach))
            if measured is not None:
                y = max(y, measured)
            x, z = extras.x0 + ix, extras.z0 + iz
            travel = (samples[min(ordinal + 1, len(samples) - 1)][1] -
                      samples[max(ordinal - 1, 0)][1],
                      samples[min(ordinal + 1, len(samples) - 1)][2] -
                      samples[max(ordinal - 1, 0)][2])
            for dz in range(-radius, radius + 1):
                for dx in range(-radius, radius + 1):
                    if dx * dx + dz * dz > (radius + .2) ** 2:
                        continue
                    # Do not put a wall across the centre of a one-block path.
                    perimeter = radius > 1 and dx * dx + dz * dz >= (radius - .55) ** 2
                    cell = (x + dx, z + dz)
                    old = deck_columns.get(cell)
                    if old is None or y > old[0]:
                        deck_columns[cell] = (y, perimeter)
                    elif y == old[0]:
                        deck_columns[cell] = (y, old[1] and perimeter)
            if rule.category == "railways":
                rail_cells[(x, z)] = (y, RAIL_EW if abs(travel[0]) > abs(travel[1]) else 20)
            if ordinal % 12 == 0 and y - terrain_y >= 3:
                piers.append((x, z, terrain_y - (6 if wet and water_piers is None else 0), y))
                if wet and water_piers is not None:
                    water_piers.add((iz, ix))
            made += 1
        along_x = abs(samples[-1][1] - samples[0][1]) >= abs(samples[-1][2] - samples[0][2])
        # Stage all deck/air blocks before any rail or parapet. Otherwise a
        # neighbouring sample would erase the previously written track.
        for (x, z), (y, perimeter) in deck_columns.items():
            extras.set(x, y - 1, z, STONE_BRICKS)
            extras.set(x, y, z, SPRUCE_PLANKS if rule.material.endswith("planks") else COBBLE)
            for dy in (1, 2, 3):
                extras.set(x, y + dy, z, AIR)
        for x, z, foundation, y in piers:
            for yy in range(foundation, y):
                extras.set(x, yy, z, STONE_BRICKS)
        for (x, z), (y, perimeter) in deck_columns.items():
            if perimeter and detail > 0 and (detail >= 2 or (x + z) % 2 == 0):
                extras.set(x, y + 1, z, STONE_BRICKS)
            if detail >= 2 and (perimeter or radius == 1):
                along = x if along_x else z
                interval = {2: 14, 3: 9, 4: 5}[detail]
                if detail >= 3:
                    extras.set(x, y - 1, z, BRICKS if along % 4 else GLOWSTONE)
                if along % interval == 0:
                    # Narrow footbridges receive flush lights to preserve headroom.
                    extras.set(x, y + 2 if perimeter else y, z, SEA_LANTERN)
        for (x, z), (y, rail) in rail_cells.items():
            if (x, z) in deck_columns:
                extras.set(x, deck_columns[(x, z)][0] + 1, z, rail)
    return made


def _triangles(polygon):
    """Triangulate a planar 3-D polygon in its most stable projection, with holes."""
    import numpy as np
    if sys.platform == "emscripten":
        from .browser_geometry import constrained_delaunay_triangles
    else:
        from shapely import constrained_delaunay_triangles
    from shapely.geometry import Polygon
    coords = np.asarray(polygon.exterior.coords, dtype=float)
    if coords.shape[1] < 3:
        return
    coords = coords[:-1]  # A Shapely LinearRing repeats its first vertex.
    if len(coords) < 3:
        return
    if len(coords) == 3 and not polygon.interiors:
        yield coords
        return
    # Newell normal supports walls whose XY projection has zero area.
    nxt = np.roll(coords, -1, axis=0)
    normal = np.cross(coords - coords[0], nxt - coords[0]).sum(axis=0)
    drop = int(np.argmax(np.abs(normal)))
    if abs(normal[drop]) < 1e-10:
        return
    keep = [i for i in range(3) if i != drop]
    shell = coords[:, keep]
    holes = [np.asarray(r.coords)[:, keep] for r in polygon.interiors]
    planar = Polygon(shell, holes)
    if not planar.is_valid:
        planar = planar.buffer(0)
    if planar.is_empty:
        return
    for triangle in constrained_delaunay_triangles(planar).geoms:
        points = np.zeros((3, 3), dtype=float)
        points[:, keep] = np.asarray(triangle.exterior.coords)[:3]
        points[:, drop] = coords[0, drop] - (
            (points[:, keep] - coords[0, keep]) @ normal[keep]) / normal[drop]
        yield points


def _triangle_normal(a, b, c):
    # Avoid allocating NumPy's general cross-product machinery per mesh face.
    ux, uy, uz = (b - a).tolist()
    vx, vy, vz = (c - a).tolist()
    return uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx


def _voxel_triangle(triangle, extras, bounds, resolution, zref, base_y, vertical_scale, block, cancelled,
                    color_materials=None, color_valid=None):
    import numpy as np
    set_block = extras.set
    if color_materials is not None and color_valid is not None and block != GLASS:
        def set_block(x, y, z, material):
            ix, iz = int(x) - extras.x0, int(z) - extras.z0
            if 0 <= ix < extras.width and 0 <= iz < extras.height and color_valid[iz, ix]:
                material = int(color_materials[iz, ix])
            extras.set(x, y, z, material)
    p = np.asarray(triangle, dtype=float).copy()
    p[:, 0] = (p[:, 0] - bounds[0]) / resolution + extras.x0
    p[:, 2], p[:, 1] = ((bounds[3] - p[:, 1]) / resolution + extras.z0,
                        base_y + (p[:, 2] - zref) / resolution * vertical_scale)
    a, b, c = p
    normal = _triangle_normal(a, b, c)
    drop = max(range(3), key=lambda axis: abs(normal[axis]))
    if abs(normal[drop]) < 1e-9:
        return
    keep = [i for i in range(3) if i != drop]
    q = p[:, keep]
    limits = [(extras.x0, extras.x0 + extras.width), (-64, 320), (extras.z0, extras.z0 + extras.height)]
    u0 = max(limits[keep[0]][0], int(math.floor(q[:, 0].min())))
    u1 = min(limits[keep[0]][1] - 1, int(math.ceil(q[:, 0].max())))
    v0 = max(limits[keep[1]][0], int(math.floor(q[:, 1].min())))
    v1 = min(limits[keep[1]][1] - 1, int(math.ceil(q[:, 1].max())))
    den = (q[1, 1] - q[2, 1]) * (q[0, 0] - q[2, 0]) + (q[2, 0] - q[1, 0]) * (q[0, 1] - q[2, 1])
    if not den:
        return
    for vstart in range(v0, v1 + 1, 32):
        _check(cancelled)
        uu, vv = np.meshgrid(np.arange(u0, u1 + 1) + .5, np.arange(vstart, min(v1 + 1, vstart + 32)) + .5)
        w1 = ((q[1, 1] - q[2, 1]) * (uu - q[2, 0]) + (q[2, 0] - q[1, 0]) * (vv - q[2, 1])) / den
        w2 = ((q[2, 1] - q[0, 1]) * (uu - q[2, 0]) + (q[0, 0] - q[2, 0]) * (vv - q[2, 1])) / den
        inside = (w1 >= -1e-7) & (w2 >= -1e-7) & (w1 + w2 <= 1.0000001)
        missing_coord = a[drop] - ((uu - a[keep[0]]) * normal[keep[0]] +
                                  (vv - a[keep[1]]) * normal[keep[1]]) / normal[drop]
        for u, v, d in zip(uu[inside], vv[inside], missing_coord[inside]):
            value = [0, 0, 0]
            value[keep[0]], value[keep[1]], value[drop] = math.floor(u), math.floor(v), math.floor(d)
            set_block(*value, block)
    # Explicit edges close cracks along vertical corners and thin triangles.
    for start, end in ((a, b), (b, c), (c, a)):
        delta = end - start
        length = max(abs(v) for v in delta.tolist())
        n = min(20000, max(1, math.ceil(length * 2)))
        if n <= 64:
            # Most surveyed edges are short. Match linspace's step and exact
            # endpoint without creating three arrays just to remove repeats.
            x, y, z = start.tolist()
            dx, dy, dz = (delta / n).tolist()
            previous = None
            for i in range(n):
                cell = math.floor(x + i * dx), math.floor(y + i * dy), math.floor(z + i * dz)
                if cell != previous:
                    set_block(*cell, block)
                    previous = cell
            cell = tuple(map(math.floor, end))
            if cell != previous:
                set_block(*cell, block)
            continue
        edge = np.floor(np.linspace(start, end, n + 1)).astype(np.int64)
        distinct = np.ones(len(edge), dtype=bool)
        distinct[1:] = np.any(edge[1:] != edge[:-1], axis=1)
        for x, y, z in edge[distinct].tolist():
            set_block(x, y, z, block)


def _building_material(name, roof=False):
    name = _normal(name)
    if "treibhaus" in name or "greenhouse" in name:
        return GLASS
    if roof or "roof" in name or "dach" in name:
        return BRICKS
    if "hochhaus" in name:
        return 25  # polished andesite; original blockName field was ambiguous
    if any(w in name for w in ("sakral", "kapelle", "church")):
        return 24  # granite
    if "mauer" in name:
        return STONE_BRICKS
    if "gedeckt" in name and "bruecke" in name:
        return SPRUCE_PLANKS
    return STONE


def building_footprint(geometry):
    """Union projected faces independently. Overlapping roofs/floors are normal in a solid."""
    from shapely import force_2d, make_valid, union_all
    from shapely.geometry import Polygon

    parts = geometry.geoms if geometry.geom_type in ("MultiPolygon", "GeometryCollection") else (geometry,)
    faces = []
    for face in parts:
        if face.geom_type != "Polygon":
            continue
        flat = force_2d(face)
        if flat.area:
            faces.append(flat if flat.is_valid else make_valid(flat))
    return union_all(faces) if faces else Polygon()


_UNRASTERIZED = object()


def _add_building(feature, extras, elevation, bounds, resolution, zref, base_y, vertical_scale, warnings, cancelled,
                  color_materials=None, color_valid=None, *, facade_details=False,
                  interior_details=True, seed=7139, decorations=None, terrain_depth=0, footprint_geom=None, mapped_layout=(),
                  footprint_window=_UNRASTERIZED, options=None, link_grids=None):
    import numpy as np
    from shapely.geometry import Polygon
    from .architecture import infer_building, decorate_footprint, decorate_vertical_wall
    geometry = feature["geometry"]
    attrs = feature["properties"]
    name = str(_property(attrs, "OBJEKTART", "type", default="")) + " " + feature["layer"]
    polygons = list(geometry.geoms) if geometry.geom_type in ("MultiPolygon", "GeometryCollection") else [geometry]
    count = 0
    if _roof_layer(feature["layer"]) and geometry.has_z:
        roof_material = _building_material(name, True)
        for face in polygons:
            if face.geom_type == "Polygon" and face.has_z and not face.is_empty:
                _check(cancelled)
                for triangle in _triangles(face):
                    _voxel_triangle(triangle, extras, bounds, resolution, zref, base_y, vertical_scale,
                                    roof_material, cancelled, color_materials, color_valid)
                    count += 1
        return count
    explicit_height = _number(attrs, "height", "hoehe", "gebaeudehoehe", "HEIGHT_ROOF")
    solid = bool(feature.get("surface_3d") and len(polygons) > 1)
    def decorate(window, ground_y, roof_y, grammar, ceilings=None):
        return decorate_footprint(extras, window, ground_y, roof_y, grammar,
                                  interiors=interior_details, seed=seed, terrain_depth=terrain_depth,
                                  mapped_layout=mapped_layout, bounds=bounds, resolution=resolution,
                                  options=options, link_grids=link_grids, ceilings=ceilings)

    shared_grammar = None
    if solid and facade_details:
        if footprint_geom is None:
            footprint_geom = building_footprint(geometry)
        elevations = [np.asarray(p.exterior.coords)[:, 2] for p in polygons
                      if p.geom_type == "Polygon" and p.has_z and not p.is_empty]
        if elevations:
            mesh_low = min(float(z.min()) for z in elevations)
            mesh_high = max(float(z.max()) for z in elevations)
            shared_grammar = infer_building(footprint_geom.area, mesh_high - mesh_low, name)
    for polygon in polygons:
        _check(cancelled)
        if polygon.geom_type != "Polygon":
            continue
        coords = np.asarray(polygon.exterior.coords)
        span = max(float(np.ptp(coords[:, 0])), float(np.ptp(coords[:, 1])))
        z_span = float(np.ptp(coords[:, 2])) if coords.shape[1] >= 3 else 0
        likely_height = explicit_height or (z_span if z_span > 2 else 8.)
        footprint = float(polygon.area) if polygon.area > 1 else span * min(18, max(5, span / 3))
        grammar = shared_grammar or infer_building(footprint, likely_height, name)
        surface_3d = coords.shape[1] >= 3 and (
            feature.get("surface_3d", False) or explicit_height is None or
            any(word in _normal(feature["layer"]) for word in ("roof", "dach", "wall", "fassade", "solid")) or
            float(np.ptp(coords[:, 2])) > 1e-6)
        if surface_3d:
            for triangle in _triangles(polygon):
                normal = _triangle_normal(*triangle)
                roof = abs(normal[2]) > math.sqrt(normal[0] ** 2 + normal[1] ** 2) * .35
                _voxel_triangle(triangle, extras, bounds, resolution, zref, base_y,
                                vertical_scale, (_building_material(name, True) if roof else
                                                 grammar.cladding if facade_details else _building_material(name)),
                                cancelled,
                                color_materials if roof else None, color_valid if roof else None)
                count += 1
            if facade_details:
                if z_span / resolution * vertical_scale >= 4 and polygon.area < resolution ** 2:
                    panes = decorate_vertical_wall(extras, polygon, bounds, resolution, zref, base_y,
                                                   vertical_scale, grammar, seed)
                    if decorations is not None:
                        decorations["facade_panes"] += panes
                elif not solid and polygon.area >= 7 * resolution ** 2:
                    footprint_mask = _mask(polygon, bounds, resolution, elevation.shape)
                    if footprint_mask is not None:
                        rs, cs, mask = footprint_mask
                        terrain_m = float(np.median(elevation[rs, cs][mask]))
                        terrain_y = round(base_y + (terrain_m - zref) / resolution * vertical_scale)
                        roof_y = round(base_y + (float(coords[:, 2].max()) - zref) /
                                       resolution * vertical_scale)
                        stats = decorate(footprint_mask, terrain_y, roof_y, grammar)
                        if decorations is not None:
                            decorations.update(stats)
        else:
            # Documented 2.5D fallback for footprints, never labelled as a LoD2 roof.
            mask_result = _mask(polygon, bounds, resolution, elevation.shape)
            if mask_result is None:
                continue
            rs, cs, mask = mask_result
            ground = float(np.median(elevation[rs, cs][mask]))
            height = explicit_height if explicit_height is not None else 8.
            if height is None or height <= 0 or height > 300:
                height = 8.
            if explicit_height is None:
                _warn(warnings, "2D-Gebäudegrundrisse ohne Höhenattribut werden mit 8 m Höhe extrudiert.")
            else:
                _warn(warnings, "2D-Gebäudegrundrisse werden mit ihrem Höhenattribut als Flachdachkörper extrudiert.")
            rings = [list(polygon.exterior.coords)] + [list(r.coords) for r in polygon.interiors]
            roof = Polygon([(p[0], p[1], ground + height) for p in rings[0]],
                           [[(p[0], p[1], ground + height) for p in ring] for ring in rings[1:]])
            for triangle in _triangles(roof):
                _voxel_triangle(triangle, extras, bounds, resolution, zref, base_y,
                                vertical_scale, _building_material(name, True), cancelled,
                                color_materials, color_valid)
                count += 1
            for ring in rings:
                for a, b in zip(ring[:-1], ring[1:]):
                    wall = Polygon([(a[0], a[1], ground), (b[0], b[1], ground),
                                    (b[0], b[1], ground + height), (a[0], a[1], ground + height)])
                    for triangle in _triangles(wall):
                        _voxel_triangle(triangle, extras, bounds, resolution, zref, base_y,
                                        vertical_scale, grammar.cladding if facade_details else _building_material(name),
                                        cancelled)
                        count += 1
            if facade_details:
                ground_y = round(base_y + (ground - zref) / resolution * vertical_scale)
                roof_y = round(base_y + (ground + height - zref) / resolution * vertical_scale)
                stats = decorate(mask_result, ground_y, roof_y, grammar)
                if decorations is not None:
                    decorations.update(stats)
    if shared_grammar is not None:
        mask_result = (_mask(footprint_geom, bounds, resolution, elevation.shape)
                       if footprint_window is _UNRASTERIZED else footprint_window)
        if mask_result is not None:
            rs, cs, mask = mask_result
            ground = float(np.median(elevation[rs, cs][mask]))
            # Restrict common floors to the lowest roof face above ground.
            eaves = [float(np.min(np.asarray(face.exterior.coords)[:, 2])) for face in polygons
                     if face.geom_type == "Polygon" and face.has_z and face.area > 0]
            roof = min((z for z in eaves if z > ground + 2), default=mesh_high)
            ground_y = round(base_y + (ground - zref) * vertical_scale / resolution)
            roof_y = round(base_y + (roof - zref) * vertical_scale / resolution)
            ceilings = None
            if interior_details and options and options.custom_storeys:
                # A low annex previously capped every floor of the main tower.
                # Burn conservative eave heights inside the separate roof faces,
                # higher faces last; retain the common limit for unsampled cells.
                from rasterio.features import rasterize
                from rasterio.transform import from_origin
                faces = []
                for face in polygons:
                    if face.geom_type == "Polygon" and face.has_z and face.area > 0:
                        low = min(p[2] for p in face.exterior.coords)
                        y = math.floor(base_y + (low - zref) * vertical_scale / resolution)
                        if y > ground_y + 2:
                            faces.append((face, min(320, y)))
                if faces:
                    transform = from_origin(bounds[0] + cs.start * resolution,
                                            bounds[3] - rs.start * resolution, resolution, resolution)
                    ceilings = rasterize(sorted(faces, key=lambda item: item[1]), out_shape=mask.shape,
                                         transform=transform, fill=max(MIN_Y, min(320, roof_y)), dtype="int16")
            stats = decorate(mask_result, ground_y, roof_y, shared_grammar, ceilings)
            if decorations is not None:
                decorations.update(stats)
    return count


def _top_surface(surfaces, extras, heights):
    import numpy as np
    top = surfaces.copy()
    zbuf = heights.copy()
    for (cx, cz), chunk in extras.chunks.items():
        keys, values = chunk.arrays()
        rows = cz * 16 + ((keys >> 4) & 15) - extras.z0
        cols = cx * 16 + (keys & 15) - extras.x0
        y = (keys >> 8) + MIN_Y
        solid = values != AIR
        np.maximum.at(zbuf, (rows[solid], cols[solid]), y[solid])
        visible = solid & (y == zbuf[rows, cols])
        top[rows[visible], cols[visible]] = values[visible]
    return top, zbuf


def _preview(path, elevation, top, demo):
    import numpy as np
    from PIL import Image, ImageDraw
    colors = np.asarray([p[2] for p in PALETTE], dtype="float32")
    # Shade only the displayed samples, retaining neighbouring source pixels for slopes.
    stride = max(1, math.ceil(max(top.shape) / 1100))
    top = top[::stride, ::stride]
    sampled = elevation[::stride, ::stride]
    dy, dx = np.gradient(sampled, stride) if min(sampled.shape) >= 2 else (0., 0.)

    shade = np.clip(.88 - dx * .045 - dy * .035, .52, 1.16)
    rgb = np.clip(colors[top] * np.asarray(shade)[..., None], 0, 255).astype("uint8")
    im = Image.fromarray(rgb)
    ratio = min(3., 1100 / max(im.size))
    im = im.resize((max(1, int(im.width * ratio)), max(1, int(im.height * ratio))), Image.Resampling.NEAREST)
    draw = ImageDraw.Draw(im)
    label = "DEMO: synthetische Landschaft" if demo else "EPSG:2056 | Norden oben"
    draw.rectangle((8, 8, 8 + len(label) * 7, 30), fill=(19, 42, 39))
    draw.text((14, 14), label, fill=(240, 246, 233))
    im.save(path)
    return im


def _preview_font(size):
    """Keep German preview labels legible without operating-system fonts."""
    from PIL import ImageFont
    bundled = Path(__file__).with_name("fonts") / "DejaVuSans-Latin.ttf"
    for name in (str(bundled), "DejaVuSans.ttf", "Arial.ttf",
                 "C:/Windows/Fonts/arial.ttf",
                 "/System/Library/Fonts/Supplemental/Arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _isometric_preview(path, top, zbuf, floors, demo, cancelled=None):
    """Deterministic surface preview; resolution is bounded independently of AOI.

    This is a simplified column rendering, not a screenshot of Minecraft. Every
    displayed color comes from an exported material. No external art is used.
    """
    import numpy as np
    from PIL import Image, ImageDraw
    stride = max(1, math.ceil(max(top.shape) / 144))
    rows, cols = math.ceil(top.shape[0] / stride), math.ceil(top.shape[1] / stride)
    reduced_h = np.zeros((rows, cols), dtype=float)
    reduced_b = np.zeros((rows, cols), dtype=np.uint8)
    reduced_floor = np.empty((rows, cols), dtype=float)
    for r in range(rows):
        for c in range(cols):
            hs = zbuf[r * stride:(r + 1) * stride, c * stride:(c + 1) * stride]
            bs = top[r * stride:(r + 1) * stride, c * stride:(c + 1) * stride]
            at = np.unravel_index(int(hs.argmax()), hs.shape)
            reduced_h[r, c], reduced_b[r, c] = hs[at], bs[at]
            reduced_floor[r, c] = floors[r * stride + at[0], c * stride + at[1]]
    # Look up the slope from the lower edges. Keep each sampled column's own underside.
    row_step = -1 if reduced_h[-1].mean() > reduced_h[0].mean() else 1
    col_step = -1 if reduced_h[:, -1].mean() > reduced_h[:, 0].mean() else 1
    reduced_h = reduced_h[::row_step, ::col_step]
    reduced_b = reduced_b[::row_step, ::col_step]
    reduced_floor = reduced_floor[::row_step, ::col_step]
    floor = reduced_floor.min()
    reduced_floor = (reduced_floor - floor) / stride
    reduced_h = (reduced_h - floor) / stride
    max_h = float(reduced_h.max())
    image = Image.new("RGB", (1200, 820), (237, 242, 236))
    draw = ImageDraw.Draw(image)
    # Soft fixed backdrop and a restrained ground shadow keep small AOIs legible.
    draw.ellipse((150, 540, 1050, 748), fill=(218, 227, 215))
    scale = min(1050 / (rows + cols), 610 / ((rows + cols) * .5 + max_h))
    left = (1200 - (rows + cols) * scale) / 2 + rows * scale
    upper = 78 + max_h * scale

    def point(x, z, h):
        return (left + (x - z) * scale, upper + ((x + z) * .5 - h) * scale)

    colors = np.asarray([p[2] for p in PALETTE], dtype=float)
    for diagonal in range(rows + cols - 1):
        _check(cancelled)
        for r in range(max(0, diagonal - cols + 1), min(rows - 1, diagonal) + 1):
            c = diagonal - r
            h = reduced_h[r, c]
            rgb = colors[reduced_b[r, c]]
            p00, p10 = point(c, r, h), point(c + 1, r, h)
            p11, p01 = point(c + 1, r + 1, h), point(c, r + 1, h)
            bottom = reduced_floor[r, c]
            next_x = max(bottom, reduced_h[r, c + 1]) if c + 1 < cols else bottom
            next_z = max(bottom, reduced_h[r + 1, c]) if r + 1 < rows else bottom
            if h > next_x:
                draw.polygon([p10, p11, point(c + 1, r + 1, next_x), point(c + 1, r, next_x)],
                             fill=tuple(np.clip(rgb * .62, 0, 255).astype(int)))
            if h > next_z:
                draw.polygon([p01, p11, point(c + 1, r + 1, next_z), point(c, r + 1, next_z)],
                             fill=tuple(np.clip(rgb * .79, 0, 255).astype(int)))
            draw.polygon([p00, p10, p11, p01], fill=tuple(rgb.astype(int)))
    title_font, note_font = _preview_font(24), _preview_font(16)
    draw.text((36, 24), "GEOCRAFT / DEINE WELT IN BLÖCKEN", font=title_font, fill=(31, 61, 46))
    label = "Synthetische Offline-Demo" if demo else "Aus deinen Geodaten und exportierten Blockmaterialien"
    draw.text((36, 756), label, font=note_font, fill=(31, 61, 46))
    draw.text((36, 782), "Vereinfachte Oberflächenansicht; kein Minecraft-Screenshot", font=note_font, fill=(91, 111, 96))
    image.save(path)


def _source_provenance(paths, receipts, photo, elevation_sources):
    """Filter download receipts to active inputs and retain exact attribution."""
    from .catalog import SOURCES, IMAGE_ATTRIBUTION
    products = {
        "swissalti3d": ("swissALTI3D", "dem"),
        "swissbuildings3d": ("swissBUILDINGS3D", "buildings"),
        "swisstlm3d": ("swissTLM3D", "tlm"),
        "swissimage": ("swissIMAGE", "orthophoto"),
        "swisssurface3d": ("swissSURFACE3D Raster", "surface"),
        "swissbathy3d": ("swissBATHY3D", "bathymetry"),
    }
    active_photo_paths = {source["local_path"] for i, source in enumerate(photo.sources)
                          if (photo.source_index == i).any()} if photo is not None else set()
    active_paths = set()
    for category, values in paths.items():
        if category == "orthophoto":
            active_paths.update(active_photo_paths)
        elif category != "bathymetry" or elevation_sources.get("bathymetry_infill_columns", 0):
            active_paths.update(str(Path(p).expanduser().resolve()) for p in values)
    sources, downloads, seen_products, seen_receipts = [], [], set(), set()
    for path in sorted(active_paths):
        receipt = receipts.get(path, {})
        identity = (str(receipt.get("collection", "")) + " " + Path(path).name).lower()
        product = next((value for marker, value in products.items() if marker in identity), None)
        if receipt:
            key = receipt.get("url") or receipt.get("local_path") or path
            if key not in seen_receipts:
                seen_receipts.add(key)
                selected = {k: receipt.get(k) for k in (
                    "dataset", "collection", "item_id", "url", "filename", "local_path",
                    "datetime", "acquisition_year", "sha256", "source_url", "license_url", "attribution")}
                selected["used_input_paths"] = [p for p in sorted(active_paths) if receipts.get(p) is receipt]
                downloads.append(selected)
        if product and product[0] not in seen_products:
            seen_products.add(product[0])
            name, category = product
            sources.append({"dataset": name,
                "provider": receipt.get("provider") or "Bundesamt für Landestopografie swisstopo",
                "attribution": (IMAGE_ATTRIBUTION if category == "orthophoto" else
                    receipt.get("attribution") or "Quelle: Bundesamt für Landestopografie swisstopo"),
                "url": receipt.get("source_url") or SOURCES[category],
                "license_url": receipt.get("license_url") or SOURCES.get("license", SOURCES["terms"])})
        elif receipt and not product:
            name = str(receipt.get("collection") or receipt.get("dataset") or "Lokaler Datensatz")
            if name not in seen_products:
                seen_products.add(name)
                sources.append({"dataset": name, "provider": receipt.get("provider") or "Lokale Quelle",
                    "attribution": receipt.get("attribution") or "Quellenangabe durch den Nutzer",
                    "url": receipt.get("source_url") or receipt.get("url") or "",
                    "license_url": receipt.get("license_url")})
    return sources, downloads


def _headroom(project):
    paths = project.get("paths") or {}
    layers = ("vegetation", "surface", "trees", "landcover", "habitat", "buildings", "tlm")
    return 40 if project.get("demo") or any(paths.get(k) for k in layers) else 8


def preview_relief(project):
    """Measure the saved project's full DEM at export resolution without reading imagery or vectors."""
    from .orthophoto import read_receipts
    from .models import ProjectSettings
    cfg = ProjectSettings(**project)
    west, south, east, north = cfg.bbox_lv95
    nx = math.ceil((east - west) / cfg.resolution)
    ny = math.ceil((north - south) / cfg.resolution)
    bounds = (west, north - ny * cfg.resolution, west + nx * cfg.resolution, north)
    if cfg.demo:
        from .demo import demo_scene
        elevation, _ = demo_scene(bounds, cfg.resolution)
    else:
        paths = project.get("paths", {})
        elevation = _read_dem(paths.get("dem", []), bounds, cfg.resolution, (ny, nx), [], None,
                              paths.get("bathymetry", []), read_receipts(project.get("download_manifest")))
    low, base, scale = relief_transform(elevation, cfg.resolution, cfg.vertical_scale, cfg.base_y,
        cfg.terrain_depth, cfg.max_height, cfg.relief_mode, headroom=_headroom(project))
    relief = float(elevation.max()) - low
    peak = math.floor(base + relief * (scale / cfg.resolution))
    return {"base_y": base, "surface_max_y": peak, "effective_vertical_scale": scale,
            "height_range_m": relief, "message": f"{relief:.1f} m Höhenunterschied · Gelände Y={base}…{peak} "
            f"· Höhenfaktor {scale:.4g}. Hohe Einzelbauwerke werden beim Export berücksichtigt."}


def relief_transform(elevation, resolution, requested_scale, requested_base, depth,
                     maximum, mode, low_extra=0., high_extra=0., headroom=8):
    """Preserve horizontal resolution. Translate first, then uniformly scale if necessary."""
    import numpy as np
    low, high = float(elevation.min()), float(elevation.max())
    if not math.isfinite(low) or not math.isfinite(high):
        raise ValueError("Ungültige Höhen im Eingabedatensatz.")
    span = (high - low) / resolution
    base, scale = requested_base, requested_scale
    if mode == "auto":
        # Leave a foundation at the lowest point and headroom for trees and roofs.
        low_limit = MIN_Y + min(depth, 8)
        ceiling = maximum - headroom
        extent = span + high_extra + low_extra
        if extent > 0:
            scale = min(scale, (ceiling - low_limit) / extent)
        base = max(math.ceil(low_limit + low_extra * scale),
                   min(base, math.floor(ceiling - (span + high_extra) * scale + 1e-8)))
    elif mode != "fixed":
        raise ValueError("Unbekannte Reliefanpassung.")
    surface_max = math.floor(base + (high - low) * (scale / resolution))
    if surface_max > maximum - 8:
        raise ValueError(f"Das Relief benötigt bis Y={surface_max}, verfügbar bis {maximum - 8}. "
                         "Automatische Reliefanpassung wählen oder Höhenfaktor verringern.")
    return low, base, scale


class _DetailExtent(Exception):
    """Extra height needed beyond the measured terrain, in horizontal block units."""
    def __init__(self, below, above):
        self.below, self.above = below, above


def process_project(project: dict, data_dir: Path, output_dir: Path,
                    progress=None, cancelled=None) -> dict:
    try:
        return _process_project(project, data_dir, output_dir, progress, cancelled)
    except _DetailExtent as extent:
        # A surveyed structure can exceed the initial tree/roof allowance. Repeat
        # from the local inputs with its actual extent before writing either world.
        below, above = extent.below, extent.above
    _check(cancelled)
    if progress:
        progress(2, "Höhenbereich an die gemessenen Bauwerkshöhen anpassen")
    return _process_project(project, data_dir, output_dir, progress, cancelled, (below, above))


def _process_project(project: dict, data_dir: Path, output_dir: Path,
                    progress=None, cancelled=None, detail_extent=None) -> dict:
    """Create matching Bedrock and Java worlds in one atomic run folder."""
    import numpy as np
    from shapely import force_2d, make_valid
    from shapely.geometry import box

    progress = progress or (lambda value, message: None)
    cancelled = cancelled or (lambda: False)
    started = time.time()
    warnings = list(dict.fromkeys(project.get("download_warnings", []) +
        (project.get("plan") or {}).get("warnings", []) + (project.get("plan") or {}).get("workflow_warnings", [])))[:100]
    bounds = tuple(map(float, project["bbox_lv95"]))
    resolution = float(project.get("resolution", 1))
    vertical_scale = float(project.get("vertical_scale", 1))
    base_y = int(project.get("base_y", 16))
    depth = int(project.get("terrain_depth", 10))
    max_height = min(319, int(project.get("max_height", 319)))
    if len(bounds) != 4 or not all(math.isfinite(v) for v in bounds) or bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
        raise ValueError("Ungültiger LV95-Ausschnitt.")
    if not math.isfinite(resolution) or not .5 <= resolution <= 32 or not .1 <= vertical_scale <= 10:
        raise ValueError("Blockgröße muss 0,5–32 m betragen; Höhenfaktor 0,1–10.")
    nx, ny = math.ceil((bounds[2] - bounds[0]) / resolution), math.ceil((bounds[3] - bounds[1]) / resolution)
    if nx < 2 or ny < 2 or nx * ny > 4096 * 4096 or max(nx, ny) > 4096:
        raise ValueError("Ausschnitt muss mindestens 2 × 2 und höchstens 4096 × 4096 Blöcke umfassen.")
    detail_mode = project.get("detail_mode", "adventure")
    if detail_mode not in ("classic", "lush", "adventure"):
        raise ValueError("Unbekannter Procedural-Detailmodus.")
    from .models import ProceduralOptions
    options = ProceduralOptions.model_validate(project)
    forest_density = options.forest_density
    galleries = options.full_depth and detail_mode == "adventure" and options.cave_density > 0
    world_seed = int(project.get("world_seed", 7139))
    if not 0 <= world_seed <= 2147483647:
        raise ValueError("Der Welt-Seed muss zwischen 0 und 2147483647 liegen.")
    game_mode = project.get("game_mode", "creative")
    if game_mode not in ("creative", "survival"):
        raise ValueError("Spielmodus muss Kreativ oder Survival sein.")
    rtx_export = bool(project.get("rtx_export", False))
    if rtx_export and "bedrock" not in project.get("export_formats", ["bedrock", "java"]):
        raise ValueError("Ein RTX-Export erfordert auch die Bedrock-Welt.")
    bounds = (bounds[0], bounds[3] - ny * resolution, bounds[0] + nx * resolution, bounds[3])
    if not -48 <= base_y <= 200 or not 1 <= depth <= 64 or base_y - depth < -64:
        raise ValueError("Basisniveau oder Untergrundtiefe liegt außerhalb des unterstützten Höhenbereichs.")
    demo = bool(project.get("demo", False))
    paths = project.get("paths", {}) or {}
    generic = list(paths.get("tlm", []))
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex[:8]
    staging = output_dir / (".building-" + token)
    committed = output_dir / (time.strftime("run-%Y%m%d-%H%M%S-") + token)
    staging.mkdir()
    try:
        from .orthophoto import read_receipts, read_orthophoto, match_materials, save_comparison_images
        receipts = read_receipts(project.get("download_manifest"))
        elevation_sources = {"dtm_columns": 0, "bathymetry_infill_columns": 0}
        progress(2, "Höhenmodell vorbereiten")
        if demo:
            from .demo import demo_scene
            elevation, scene = demo_scene(bounds, resolution)
        else:
            scene = None
            elevation = _read_dem(paths.get("dem", []), bounds, resolution, (ny, nx), warnings, cancelled,
                                  paths.get("bathymetry", []), receipts, elevation_sources)
        relief_mode = project.get("relief_mode", "auto")
        requested_base, requested_scale = base_y, vertical_scale
        headroom = _headroom(project)
        zref, base_y, vertical_scale = relief_transform(elevation, resolution, vertical_scale, base_y,
            depth, max_height, relief_mode, *(detail_extent or (0., 0.)), headroom=headroom)
        heights = np.floor(base_y + (elevation.astype("float64") - zref) *
                           (vertical_scale / resolution)).astype("int16")
        relief_note = (f"Relief {float(elevation.max()) - zref:.1f} m · Gelände Y={heights.min()}…{heights.max()} "
                       f"· Höhenfaktor {vertical_scale:.4g} · {resolution:g} m pro Block")
        progress(3, relief_note)
        if base_y != requested_base or vertical_scale != requested_scale:
            _warn(warnings, relief_note)
        canopy_height = None
        chm_tree_mask = np.zeros((ny, nx), dtype=bool)
        vegetation_metadata = {"source": None, "valid_columns": 0, "coverage_fraction": 0., "tree_columns": 0}
        if not demo and paths.get("vegetation"):
            progress(4, "LFI-CHM: reale Vegetationshöhen auswerten")
            canopy_height = _read_height_grid(paths["vegetation"], bounds, resolution, (ny, nx), warnings,
                                              cancelled, receipts, resampling="max")
            valid_chm = np.isfinite(canopy_height) & (canopy_height >= 0) & (canopy_height <= 100)
            canopy_height[~valid_chm] = np.nan
            chm_tree_mask = valid_chm & (canopy_height >= 2)
            vegetation_metadata.update(source="LFI-CHM / lokale Vegetationshöhen über Grund",
                valid_columns=int(valid_chm.sum()), coverage_fraction=float(valid_chm.mean()),
                tree_columns=int((valid_chm & (canopy_height >= 2)).sum()), height_reference="above_ground",
                resampling="max", paths=list(paths["vegetation"]))
            if not valid_chm.all():
                _warn(warnings, f"LFI-Vegetationshöhen decken {float(valid_chm.mean()):.1%} des Ausschnitts ab; "
                                "maskierte Gebäude und fehlende Daten bleiben ohne CHM-Höhe.")
        if not demo and paths.get("surface"):
            progress(5, "Oberflächenmodell für Waldhöhen auswerten")
            surface = _read_height_grid(paths["surface"], bounds, resolution, (ny, nx), warnings, cancelled, receipts)
            derived_canopy = surface - elevation
            valid_canopy = np.isfinite(derived_canopy) & (derived_canopy >= 2) & (derived_canopy <= 65)
            derived_canopy[~valid_canopy] = np.nan
            if canopy_height is None:
                canopy_height = derived_canopy
            else:
                missing = ~np.isfinite(canopy_height)
                canopy_height[missing] = derived_canopy[missing]
            elevation_sources["plausible_canopy_columns"] = int(valid_canopy.sum())
            if not valid_canopy.any():
                _warn(warnings, "Oberflächenmodell liefert keine plausiblen Baumhöhen von 2–65 m; Standardbaumhöhen bleiben erhalten.")

        broadleaf_probability = None
        forest_mix_metadata = None
        if not demo and paths.get("forest_mix"):
            from scipy.ndimage import uniform_filter
            raw_mix = _read_height_grid(paths["forest_mix"], bounds, resolution, (ny, nx), warnings, cancelled, receipts)
            valid_mix = np.isfinite(raw_mix) & (raw_mix >= 0) & (raw_mix <= 100)
            # The publisher cautions against interpreting individual 10-m cells
            # as measured tree species. Average over at least 40 m instead.
            window = max(3, int(math.ceil(40 / resolution)))
            if window % 2 == 0:
                window += 1
            weights = uniform_filter(valid_mix.astype("float32"), size=window, mode="constant")
            total = uniform_filter(np.where(valid_mix, raw_mix, 0).astype("float32"), size=window, mode="constant")
            broadleaf_probability = np.full((ny, nx), np.nan, dtype="float32")
            np.divide(total, weights, out=broadleaf_probability, where=weights > .1)
            forest_mix_metadata = {"coverage_fraction": float(valid_mix.mean()), "smoothing_metres": window * resolution,
                "interpretation": "area-average broadleaf probability guides deterministic tree mixtures; not individual species measurements"}

        requested_mode = project.get("color_mode", "orthophoto" if paths.get("orthophoto") else "semantic")
        palette = project.get("material_palette", "balanced")
        if requested_mode not in ("orthophoto", "semantic"):
            raise ValueError("Farbmodus muss 'orthophoto' oder 'semantic' sein.")
        if palette not in ("balanced", "natural"):
            raise ValueError("Materialpalette muss 'balanced' oder 'natural' sein.")
        photo, photo_materials, color_error = None, None, None
        if requested_mode == "orthophoto" and not demo:
            progress(8, "swissIMAGE-Farben auf das Blockraster abbilden")
            photo = read_orthophoto(paths.get("orthophoto", []), bounds, resolution, (ny, nx), warnings,
                                    cancelled, project.get("download_manifest"), project.get("orthophoto_year"),
                                    progress=lambda i, n: progress(8 + 2 * i / n, f"swissIMAGE: Kachel {i + 1}/{n} lesen"))
            progress(10, "Luftbildfarben den Minecraft-Materialien zuordnen")
            photo_materials, color_error = match_materials(photo.rgb, photo.valid, palette, cancelled)
        from .worldgen import relief_materials
        surfaces = relief_materials(elevation, resolution)
        extras = VoxelExtras(nx, ny)
        aoi = box(*bounds)
        counts = Counter()
        water_piers = set()
        forest_mask = np.zeros((ny, nx), dtype=bool)
        forest_mask |= chm_tree_mask
        tree_kinds = np.zeros((ny, nx), dtype=np.uint8)
        tree_exclusion = np.zeros((ny, nx), dtype=bool)
        photo_families = np.zeros((ny, nx), dtype=np.uint8)
        # 0 = protected line, structure or water, 1 = land polygon, 2 = sports ground.
        photo_areas = np.zeros((ny, nx), np.uint8) if photo is not None else None
        semantic_priority = np.zeros((ny, nx), dtype=np.int16)
        semantic_counts = Counter()
        protected = np.zeros((ny, nx), dtype=bool)
        color_roofs = bool(project.get("color_roofs", True)) and photo is not None and bool(photo.valid.any())

        def tree_height(ix, iz):
            if canopy_height is not None and np.isfinite(canopy_height[iz, ix]):
                counts["trees_with_surface_height"] += 1
                return float(canopy_height[iz, ix])
            return None
        from .semantics import classify_feature
        material_ids = {"minecraft:" + item[0]: i for i, item in enumerate(PALETTE)}
        habitat_metadata = None
        if not demo and paths.get("habitat"):
            from .habitat import habitat_rule
            habitat_grid = _read_height_grid(paths["habitat"], bounds, resolution, (ny, nx), warnings,
                                             cancelled, receipts, resampling="nearest")
            habitat_counts = Counter()
            valid_habitat = np.isfinite(habitat_grid) & (habitat_grid > 0) & (habitat_grid <= 65535)
            codes = np.where(valid_habitat, habitat_grid, 0).astype(np.uint16)
            histogram = np.bincount(codes.ravel())
            # Each TypoCH class is translated once. Apply the tables over bounded row bands.
            material = np.zeros(len(histogram), np.uint8)
            priority = np.zeros(len(histogram), np.int16)
            protect = np.zeros(len(histogram), bool)
            forest = np.zeros(len(histogram), bool)
            family = np.zeros(len(histogram), np.uint8)
            kind = np.zeros(len(histogram), np.uint8)
            area_kind = np.zeros(len(histogram), np.uint8)
            for code in np.flatnonzero(histogram):
                rule = habitat_rule(int(code)) if code else None
                if rule is None or rule.skip:
                    continue
                block = material_ids.get(rule.material)
                if block is None:
                    _warn(warnings, f"Lebensraum-Material nicht verfügbar: {rule.material}.")
                    continue
                if code == 402:
                    area_kind[code] = 2
                elif block not in (WATER, ICE) and rule.class_name not in ("building_footprint", "road", "path", "snowfield"):
                    area_kind[code] = 1
                material[code], priority[code], protect[code] = block, rule.priority, rule.protect_color
                forest[code] = bool(rule.forest or rule.tree_kind)
                family[code] = {"vegetation": 1, "built": 2}.get(rule.photo_family, 0)
                kind[code] = {"oak": 1, "spruce": 2, "shrub": 3, "orchard": 4, "vineyard": 5}.get(rule.tree_kind, 0)
                habitat_counts[rule.class_name] += int(histogram[code])
            for row in range(0, ny, 256):
                _check(cancelled)
                band = slice(row, row + 256)
                values = codes[band]
                if photo_areas is not None:
                    photo_areas[band] = area_kind[values]
                mapped = material[values]
                np.copyto(surfaces[band], mapped, where=mapped != AIR)
                semantic_priority[band] = priority[values]
                protected[band] = protect[values]
                forest_mask[band] |= forest[values]
                tree_kinds[band] = kind[values]
                photo_families[band] = family[values]
                tree_exclusion[band] = protect[values] & ~forest[values]
            habitat_metadata = {"coverage_fraction": float(valid_habitat.mean()), "class_columns": dict(habitat_counts),
                                "resampling": "nearest; categorical TypoCH codes"}
            del habitat_grid, valid_habitat, codes
        semantic_data = project.get("semantic_data") or {}
        for message in semantic_data.get("warnings", []):
            _warn(warnings, message)
        from shapely.geometry import shape
        from .passages import IndoorPlans, distinct_routes, draw_tunnels
        cached_features = []
        if semantic_data.get("path") and Path(semantic_data["path"]).is_file():
            payload = json.loads(Path(semantic_data["path"]).read_text(encoding="utf-8"))
            cached_features = [{"geometry": shape(f["geometry"]), "properties": f.get("properties", {}),
                                "layer": f.get("properties", {}).get("_semantic_layer", "external_semantics")}
                               for f in payload.get("features", []) if f.get("geometry")]
        if "osm_waterways" in project.get("semantic_sources", []) and not (
            semantic_data.get("path") and Path(semantic_data["path"]).is_file() and
            any(s.get("id") == "osm_waterways" and s.get("status") == "available"
                for s in semantic_data.get("sources", []))
        ):
            _warn(warnings, "OSM-Gewässerdaten fehlen für diesen Ausschnitt. Ohne lokale Gewässerpolygone "
                  "können Flüsse und Seen als Land erscheinen. Mit „Daten laden & Welt erzeugen“ die Uferlinien abrufen.")
        layouts = IndoorPlans(cached_features)
        bridge_routes, tunnel_routes = [], []
        water_mask = surfaces == WATER
        hydraulic_works = np.zeros_like(water_mask)
        # Establish bank-to-bank water before processing any crossings or trees.
        osm_water = np.zeros_like(water_mask)
        for feature in cached_features:
            if feature["properties"].get("_osm_kind") == "surface_water":
                window = _mask(feature["geometry"], bounds, resolution, (ny, nx))
                if window:
                    rs, cs, mask = window
                    osm_water[rs, cs] |= mask
        water_mask |= osm_water
        surfaces[water_mask] = WATER
        categories = ["landcover", "water", "structures", "roads", "railways", "semantics", "trees", "buildings"]
        labels = ("Bodenbedeckung", "Gewässer", "Bauwerke", "Straßen", "Bahn",
                  "Landschaftsobjekte", "Einzelbäume", "Gebäude")
        for category_index, category in enumerate(categories):
            _check(cancelled)
            stage = 12 + category_index * 6
            label = labels[category_index]
            progress(stage, f"{label} verarbeiten")
            if category == "semantics" and scene is None:
                import itertools
                from shapely.geometry import shape
                vector_paths = list(dict.fromkeys(generic + [p for key, values in paths.items()
                    if key in ("landcover", "water", "roads", "railways", "structures", "trees") for p in values]))
                local_features = _vector_features(vector_paths, category, bounds, warnings, cancelled, vector_paths)
                features = itertools.chain(local_features, cached_features)
            elif scene is not None:
                features = scene.get(category, [])
            else:
                features = _vector_features(list(paths.get(category, [])) + (generic if category != "buildings" else []),
                                            category, bounds, warnings, cancelled, generic)
            if category == "buildings":
                from .buildings import BuildingGrids, BuildingSettings, build_features
                settings = BuildingSettings(
                    bounds, resolution, zref, base_y, vertical_scale,
                    project.get("facade_details", True) and detail_mode != "classic",
                    detail_mode == "adventure", world_seed, depth, options,
                )
                grids = BuildingGrids(elevation, water_mask, photo_materials if color_roofs else None,
                                      photo.valid if color_roofs else None,
                                      heights if galleries and options.building_cave_links else None)
                build_features(features, settings, grids, layouts, extras, counts, warnings,
                               tree_exclusion, protected, forest_mask, cancelled,
                               lambda fraction, msg: progress(stage + 6 * fraction, msg), photo_areas)
                continue
            for n, feature in enumerate(features):
                if n % 100 == 0:
                    _check(cancelled)
                    if n:
                        progress(stage, f"{label}: {n:,} Geometrien verarbeitet")
                geometry = feature["geometry"]
                name = _class_name(feature, warnings, category)
                attrs = feature["properties"]
                rule = classify_feature(feature["layer"], attrs, geometry.geom_type)
                if category != "semantics" and rule is not None and _matches_layer(feature["layer"], "semantics"):
                    continue
                if category == "semantics":
                    if rule is None:
                        continue
                    if rule.skip:
                        semantic_counts["skipped:" + rule.class_name] += 1
                        continue
                    block = material_ids.get(rule.material)
                    if block is None:
                        _warn(warnings, f"Semantisches Material nicht verfügbar: {rule.material}.")
                        continue
                    semantic_counts[rule.class_name] += 1
                    counts[rule.category] += 1
                    geometry = make_valid(force_2d(geometry)) if not force_2d(geometry).is_valid else force_2d(geometry)
                    if geometry.is_empty or not geometry.intersects(aoi):
                        continue
                    if "Point" in geometry.geom_type:
                        points = list(geometry.geoms) if geometry.geom_type == "MultiPoint" else [geometry]
                        for point in points:
                            ix, iz = int((point.x - bounds[0]) / resolution), int((bounds[3] - point.y) / resolution)
                            if 0 <= ix < nx and 0 <= iz < ny:
                                if rule.tree_kind:
                                    if water_mask[iz, ix]:
                                        continue
                                    h = tree_height(ix, iz)
                                    if h is None or h >= 2:
                                        _tree(extras, ix, iz, heights[iz, ix], resolution, vertical_scale,
                                              spruce=rule.tree_kind == "spruce", height_m=h or rule.height_m)
                                else:
                                    for dy in range(1, max(2, int(round((rule.height_m or 2) / resolution))) + 1):
                                        extras.set(extras.x0 + ix, int(heights[iz, ix]) + dy, extras.z0 + iz, block)
                        continue
                    if "Line" in geometry.geom_type:
                        geometry = geometry.buffer(max(rule.buffer_m, resolution * .55), cap_style=2)
                    if rule.class_name in ("road_bridge", "rail_bridge"):
                        bridge_routes.append((feature, rule))
                        continue
                    if rule.class_name in ("road_tunnel", "rail_tunnel", "culvert"):
                        tunnel_routes.append((feature, rule))
                        continue
                    if rule.preserve_z and feature["geometry"].has_z:
                        _semantic_elevated(feature["geometry"], rule, extras, bounds, resolution, zref,
                                           base_y, vertical_scale, block, cancelled)
                        footprint = _mask(geometry.intersection(aoi), bounds, resolution, (ny, nx))
                        if footprint:
                            rs, cs, mask = footprint
                            tree_exclusion[rs, cs][mask] = True
                        continue
                    result = _mask(geometry.intersection(aoi), bounds, resolution, (ny, nx))
                    if result:
                        rs, cs, mask = result
                        if block == WATER:
                            water_mask[rs, cs] |= mask
                        if rule.class_name in ("weir", "dam_wall", "embankment_dam", "lock"):
                            hydraulic_works[rs, cs] |= mask
                        selected = mask & (rule.priority >= semantic_priority[rs, cs])
                        if rule.class_name in ("wall", "dry_stone_wall") and rule.height_m:
                            _extrude_symbolic_wall(extras, heights, rs, cs, selected, rule,
                                                   resolution, vertical_scale, block, cancelled)
                        if photo_areas is not None:
                            area_kind = 0
                            if rule.class_name in ("sports_area", "sports_pitch"):
                                area_kind = 2
                            elif ("Polygon" in feature["geometry"].geom_type and not rule.preserve_z
                                  and block not in (WATER, ICE) and rule.class_name not in
                                  ("road", "railway", "snowfield", "weir", "dam_wall", "embankment_dam", "lock")):
                                area_kind = 1
                            photo_areas[rs, cs][selected] = area_kind
                        surfaces[rs, cs][selected] = block
                        semantic_priority[rs, cs][selected] = rule.priority
                        protected[rs, cs][selected] = rule.protect_color
                        photo_families[rs, cs][selected] = {"vegetation": 1, "built": 2}.get(rule.photo_family, 0)
                        tree_exclusion[rs, cs][selected] = bool(rule.protect_color and not (rule.forest or rule.tree_kind))
                        if rule.forest or rule.tree_kind:
                            forest_mask[rs, cs][selected] = True
                            tree_kinds[rs, cs][selected] = {"oak": 1, "spruce": 2, "shrub": 3, "orchard": 4, "vineyard": 5}.get(rule.tree_kind, 0)
                        elif rule.protect_color:
                            forest_mask[rs, cs][selected] = False
                    continue
                if (category == "railways" and "verkehrsareal" in _normal(feature["layer"])
                        and name not in ("gleisareal", "railway yard", "railway_yard")):
                    continue
                counts[category] += 1
                geometry = force_2d(geometry)
                if not geometry.is_valid:
                    geometry = make_valid(geometry)
                    counts["repaired_geometries"] += 1
                if category == "trees":
                    points = list(geometry.geoms) if geometry.geom_type == "MultiPoint" else [geometry.representative_point()]
                    for point in points:
                        ix, iz = int((point.x - bounds[0]) / resolution), int((bounds[3] - point.y) / resolution)
                        if 0 <= ix < nx and 0 <= iz < ny and not water_mask[iz, ix]:
                            _tree(extras, ix, iz, heights[iz, ix], resolution, vertical_scale, spruce=True,
                                  height_m=tree_height(ix, iz), seed=world_seed, classic=detail_mode == "classic")
                    continue
                sport = "sport" in (name + " " + _normal(feature["layer"])) and "Polygon" in geometry.geom_type
                block = GRASS
                if category == "roads":
                    if "faehre" in name:
                        continue
                    radius = ROAD_HALF_WIDTHS.get(name, max(.75, _number(attrs, "width", "breite", default=3) / 2))
                    if geometry.geom_type in ("LineString", "MultiLineString"):
                        geometry = geometry.buffer(radius, cap_style=1)
                    block = COBBLE
                elif category == "railways":
                    geometry = geometry.buffer(.75) if "Line" in geometry.geom_type else geometry
                    block = BEDROCK
                elif category == "water":
                    geometry = geometry.buffer(max(1, _number(attrs, "width", "breite", default=2) / 2)) if "Line" in geometry.geom_type else geometry
                    block = WATER
                elif category == "structures":
                    kind = name + " " + _normal(feature["layer"])
                    block = WATER if "staubaute" in kind else GRASS if sport else DIRT_PATH if "sport" in kind else STONE_BRICKS
                    if "Line" in geometry.geom_type:
                        geometry = geometry.buffer(1)
                elif category == "landcover":
                    if any(w in name for w in ("gewaesser", "water", "lake", "river")):
                        block = WATER
                    elif any(w in name for w in ("gletscher", "toteis", "schneefeld", "glacier")):
                        block = ICE
                    elif any(w in name for w in ("fels", "lockergestein", "rock")):
                        block = STONE
                    elif "feuchtgebiet" in name:
                        block = DIRT
                    elif "gehoelz" in name:
                        block = COARSE_DIRT
                    elif any(w in name for w in ("bahnareal", "bahnhofareal", "railway")):
                        block = BEDROCK
                geometry = geometry.intersection(aoi)
                result = _mask(geometry, bounds, resolution, (ny, nx))
                if result:
                    rs, cs, mask = result
                    priority = {"water": 80, "roads": 90, "railways": 95, "structures": 100}.get(category, 40)
                    if block == WATER:
                        water_mask[rs, cs] |= mask
                    mask &= priority >= semantic_priority[rs, cs]
                    if photo_areas is not None:
                        polygon = "Polygon" in feature["geometry"].geom_type
                        eligible = polygon and block not in (WATER, ICE) and category != "water"
                        photo_areas[rs, cs][mask] = 2 if sport else int(eligible)
                    surfaces[rs, cs][mask] = block
                    semantic_priority[rs, cs][mask] = priority
                    photo_families[rs, cs][mask] = 0
                    protected[rs, cs][mask] = category in ("water", "roads", "railways", "structures") or block in (WATER, ICE, BEDROCK)
                    tree_exclusion[rs, cs][mask] = protected[rs, cs][mask]
                    if category == "landcover" and ("wald" in name or "forest" in name):
                        forest_mask[rs, cs][mask] = True
        water_mask &= ~hydraulic_works
        surfaces[water_mask] = WATER
        protected[water_mask] = True
        if photo_areas is not None:
            photo_areas[water_mask | hydraulic_works] = 0
        photo_families[water_mask] = 0
        forest_mask[water_mask] = False
        tree_exclusion[water_mask] = True
        for feature, rule in distinct_routes(bridge_routes, resolution):
            geometry = feature["geometry"].buffer(max(rule.buffer_m, resolution * .55))
            win = _mask(geometry.intersection(aoi), bounds, resolution, (ny, nx))
            if not win:
                continue
            rs, cs, mask = win
            if feature["properties"].get("_semantic_source") == "osm_waterways" and not (water_mask[rs,cs] & mask).any():
                continue
            made = _add_bridge(feature, rule, extras, heights, surfaces, bounds, resolution, zref,
                               base_y, vertical_scale, cancelled, water_piers, options.bridge_detail)
            if made:
                counts["bridge_spans"] += 1
                counts["bridge_deck_samples"] += made
                tree_exclusion[rs, cs][mask] = True
                forest_mask[rs, cs][mask] = False
        from .worldgen import hash2
        # Jitter inside low-discrepancy cells avoids the artificial tree grid;
        # spacing adapts to the output footprint to bound sparse RAM use.
        spacing = max(2, int(round(7 / resolution)))
        if detail_mode != "classic":
            if forest_density > 2:
                spacing = max(2, round(spacing / math.sqrt(forest_density)))
            budget = 40000 * (forest_density if forest_density > 2 else min(1.5, forest_density))
            spacing = max(spacing, math.ceil(math.sqrt(nx * ny / budget)))
        for iz0 in range(0, ny, spacing):
            _check(cancelled)
            if (iz0 // spacing) % 16 == 0:
                progress(60 + 3 * iz0 / ny, f"Wald und Gehölze: Zeile {iz0 + 1}/{ny}")
            for ix0 in range(0, nx, spacing):
                seed_at = hash2(ix0 // spacing, iz0 // spacing, world_seed)
                if detail_mode != "classic" and (seed_at >> 7) % 100 >= min(100, 75 * forest_density):
                    continue
                ix = min(nx - 1, ix0 + ((seed_at >> 8) % spacing)) if detail_mode != "classic" else ix0
                iz = min(ny - 1, iz0 + ((seed_at >> 17) % spacing)) if detail_mode != "classic" else iz0
                kind = int(tree_kinds[iz, ix])
                minimum_height = .5 if kind in (3, 5) else 2
                if not (forest_mask[iz, ix] and not tree_exclusion[iz, ix]
                        and (canopy_height is None or not np.isfinite(canopy_height[iz, ix])
                             or canopy_height[iz, ix] >= minimum_height)):
                    continue
                height_m = tree_height(ix, iz)
                if kind in (3, 5):
                    h = max(1, int(round(min(height_m or 1.5, 3) / resolution * vertical_scale)))
                    for dy in range(1, h + 1):
                        extras.set(extras.x0 + ix, int(heights[iz, ix]) + dy, extras.z0 + iz, OAK_LEAVES)
                else:
                    conifer = kind == 2 or (kind == 0 and (ix * 31 + iz * 17) % 5 < 2)
                    if kind == 0 and broadleaf_probability is not None and np.isfinite(broadleaf_probability[iz, ix]):
                        conifer = (seed_at % 100) >= broadleaf_probability[iz, ix]
                        counts["trees_with_forest_mix"] += 1
                    _tree(extras, ix, iz, heights[iz, ix], resolution, vertical_scale,
                          spruce=conifer, height_m=height_m or (4 if kind == 4 else None),
                          seed=world_seed, classic=detail_mode == "classic")
                counts["forest_trees"] += 1
        photo_columns = np.zeros((ny, nx), dtype=bool)
        progress(63, "Oberflächenmaterialien und Gewässertiefen bestimmen")
        sports_columns = large_area_columns = 0
        if photo is not None:
            # Explicit sports colors and uniform-area recovery use the full chosen
            # palette. Keep the original match until family-constrained colors are final.
            sports = photo_areas == 2
            protected[sports] = True
            photo_families[sports] = 0
            photo_columns = photo.valid & ~protected
            surfaces[photo_columns] = photo_materials[photo_columns]
            full_error = color_error.copy() if options.photo_large_areas else color_error
            families = {
                1: {"grass_block", "moss_block", "dirt", "coarse_dirt", "podzol", "mud", "packed_mud",
                    "green_terracotta", "lime_terracotta", "brown_terracotta", "yellow_terracotta", "terracotta"},
                2: {"stone", "andesite", "diorite", "granite", "cobblestone", "stone_bricks", "bricks",
                    "gray_concrete", "light_gray_concrete", "white_concrete", "black_concrete", "brown_terracotta",
                    "light_gray_terracotta", "gray_terracotta", "smooth_sandstone"},
            }
            for family_id, names in families.items():
                selected = photo.valid & (photo_families == family_id)
                if selected.any():
                    ids = [i for i, item in enumerate(PALETTE) if item[0].split(":", 1)[-1] in names]
                    matched, error = match_materials(photo.rgb, selected, palette, cancelled, candidate_ids=ids)
                    surfaces[selected], color_error[selected] = matched[selected], error[selected]
                    photo_columns |= selected
                    protected[selected] = False
            overrides = sports & photo.valid & options.photo_sports
            sports_columns = int(overrides.sum())
            if options.photo_large_areas:
                from .orthophoto import large_uniform_areas
                minimum = math.ceil(options.photo_area_m2 / resolution ** 2)
                large = large_uniform_areas(surfaces, photo_areas == 1, minimum, cancelled) & photo.valid
                large_area_columns = int(large.sum())
                overrides |= large
            surfaces[overrides] = photo_materials[overrides]
            color_error[overrides] = full_error[overrides]
            photo_columns |= overrides
            protected[overrides] = False
        from .worldgen import DetailSettings, water_depth_grid, add_cave_entrance, terrain_floors
        water_depths = None
        actual_bathymetry = False
        if detail_mode != "classic":
            bathymetry_depths = None
            if paths.get("bathymetry") and (surfaces == WATER).any():
                bathy = _read_height_grid(paths["bathymetry"], bounds, resolution, (ny, nx),
                                          warnings, cancelled, receipts)
                bathymetry_depths = (elevation - bathy) / resolution * vertical_scale
                actual_bathymetry = bool(np.any(np.isfinite(bathymetry_depths) &
                                                (bathymetry_depths >= 1) & (surfaces == WATER)))
                del bathy
            water_depths = water_depth_grid(surfaces, max_depth=32, bathymetry_depths=bathymetry_depths)
        if water_depths is not None:
            np.minimum(water_depths, np.maximum(0, heights - MIN_Y - 2), out=water_depths,
                       casting="unsafe")
        for iz, ix in water_piers:
            if surfaces[iz, ix] == WATER:
                water_depth = int(water_depths[iz, ix]) if water_depths is not None else 3
                top = int(heights[iz, ix])
                for y in range(max(MIN_Y + 1, top - water_depth), top):
                    extras.set(extras.x0 + ix, y, extras.z0 + iz, STONE_BRICKS)
        counts.update(draw_tunnels(tunnel_routes, extras, heights, surfaces, water_depths, bounds,
                                   resolution, zref, base_y, vertical_scale, cancelled))
        floors = terrain_floors(heights, depth, water_depths, full_depth=options.full_depth,
                               cave_density=options.cave_density if detail_mode == "adventure" else 1.)
        # Support explicit cellars and foundations locally, including scanned 3D faces.
        for (cx, cz), chunk in extras.chunks.items():
            keys, _ = chunk.arrays()
            rows = cz * 16 + ((keys >> 4) & 15) - extras.z0
            cols = cx * 16 + (keys & 15) - extras.x0
            np.minimum.at(floors, (rows, cols), np.maximum(MIN_Y, (keys >> 8) + MIN_Y - 1))
        detail = DetailSettings(mode=detail_mode, water_depths=water_depths,
                                forest_mask=forest_mask, exclusion_mask=tree_exclusion | protected,
                                seed=world_seed, floors=floors, full_depth=options.full_depth,
                                cave_density=options.cave_density, water_density=options.water_density,
                                understory_density=options.understory_density)
        cave_entrance = (add_cave_entrance(extras, heights, surfaces, detail.exclusion_mask, depth,
                                          seed=world_seed, floors=floors) if detail_mode == "adventure" and options.cave_density > 0 and not galleries else False)
        if galleries:
            from .galleries import surface_entrance
            cave_entrance = surface_entrance(extras, heights, detail.exclusion_mask | forest_mask,
                                             water_mask, world_seed, options.cave_density)
        highest_detail = max(((chunk.high_key >> 8) + MIN_Y for chunk in extras.chunks.values()), default=base_y)
        if extras.clipped_vertical or highest_detail > max_height:
            highest = max(highest_detail, extras.overflow_high)
            if relief_mode == "auto" and detail_extent is None:
                below = max(0, base_y - extras.overflow_low) / vertical_scale if extras.overflow_low < MIN_Y else 0.
                above = max(0, highest - int(heights.max())) / vertical_scale
                raise _DetailExtent(below, above)
            raise ValueError(f"Bauwerke oder Vegetation überschreiten den Höhenbereich Y={MIN_Y}…{max_height}. "
                             "Bitte Höhenattribute und Bezugssystem der Eingabedaten prüfen.")
        if not demo and "buildings" in project.get("datasets", []) and not counts.get("building_triangles"):
            warnings.insert(0, "Keine 3D-Gebäude im Ausschnitt exportiert. „Daten laden & Welt erzeugen“ "
                            "prüft die Gebäudekacheln für dieses Gebiet. Für einen Offline-Export eine "
                            "swissBUILDINGS3D-Datei mit passender Abdeckung verknüpfen.")
        if not demo and not any(counts.get(k, 0) for k in (*categories, "building_roofs")):
            _warn(warnings, "Nur Gelände erzeugt: keine ergänzenden Vektorobjekte im Ausschnitt vorhanden.")
        progress(65, "Minecraft-Chunks erzeugen")
        export_formats = project.get("export_formats", ["bedrock", "java"])
        bedrock_enabled = "bedrock" in export_formats
        java_enabled = "java" in export_formats
        if not java_enabled and not bedrock_enabled:
            raise ValueError("Mindestens ein Exportformat auswählen.")
        world_slug = re.sub(r"[^a-z0-9_-]+", "-", _normal(project.get("name", "Welt"))).strip("-_")[:64] or "welt"
        world_folder = f"GeoCraft-{world_slug}-{token}"
        world = staging / world_folder
        from .export import export_worlds
        from .bedrock import package_bedrock_world
        bedrock_world = staging / (world_folder + "-Bedrock") if bedrock_enabled else None
        world_info, bedrock_info = export_worlds(world if java_enabled else None, bedrock_world,
            str(project.get("name", "GeoCraft-Welt")), heights, surfaces, extras, depth, detail,
            game_mode, lambda f, m: progress(65 + f * 27, m), cancelled,
            creature_mode=options.creature_mode, creature_density=options.creature_density, seed=world_seed)
        progress(93, "Vorschau und Metadaten erzeugen")
        visible_materials, visible_heights = _top_surface(surfaces, extras, heights)
        im = _preview(staging / "preview.png", elevation, visible_materials, demo)
        _isometric_preview(staging / "isometric.png", visible_materials, visible_heights, floors, demo, cancelled)
        if photo is not None:
            save_comparison_images(staging, photo, visible_materials)
        else:
            from PIL import Image
            Image.fromarray(np.asarray([p[2] for p in PALETTE], dtype=np.uint8)[visible_materials]).save(staging / "materials.png")
        from PIL import Image
        if java_enabled:
            im.resize((64, 64), Image.Resampling.LANCZOS).save(world / "icon.png")
        if bedrock_world is not None:
            im.convert("RGB").resize((256, 256), Image.Resampling.LANCZOS).save(bedrock_world / "world_icon.jpeg", quality=90)
        metadata = {
            "name": str(project.get("name", "GeoCraft-Welt")), "demo": demo,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "bbox_lv95": list(bounds), "crs": "EPSG:2056", "shape": [ny, nx],
            "resolution_m": resolution, "vertical_scale": vertical_scale,
            "elevation_min_m": zref, "elevation_max_m": float(elevation.max()),
            "base_y": base_y, "terrain_depth": depth,
            "relief": {"mode": relief_mode, "requested_base_y": requested_base,
                       "requested_vertical_scale": requested_scale, "effective_vertical_scale": vertical_scale,
                       "base_y": base_y, "surface_min_y": int(heights.min()), "surface_max_y": int(heights.max()),
                       "height_range_m": float(elevation.max()) - zref,
                       "mean_foundation_blocks": round(float((heights - floors).mean()), 2),
                       "max_foundation_blocks": int((heights - floors).max())},
            "game_mode": game_mode,
            "procedural": {
                "mode": detail_mode, "seed": world_seed, **options.model_dump(),
                "linked_galleries": galleries,
                "unmapped_terrain": "Procedural scree, rock and snow by measured slope, aspect and elevation",
                "facade_details": bool(project.get("facade_details", True)),
                "water_columns": int((surfaces == WATER).sum()),
                "osm_water_columns": int(osm_water.sum()),
                "max_underwater_depth_blocks": int(water_depths.max()) if water_depths is not None else 3,
                "bathymetry_used": actual_bathymetry, "cave_entrance": cave_entrance,
                "method": "deterministic chunk-local stratigraphy, mineable ore pockets, caves, aquatic habitats, plants and structures",
                "disclaimer": "Fehlende Tiefen, Tunnelhöhen und Innenräume werden abgeleitet; Rohstoffadern, Höhlen und Fenster sind prozedural.",
            },
            "rtx": {
                "experimental": bool(rtx_export), "rendering": "Bedrock Windows Ray Tracing, RTX GPU required",
                "pack": "GeoCraft-RTX-PBR" if rtx_export else None,
            },
            "coordinate_mapping": {"x": "(E - xmin) / resolution - floor(width / 2)",
                                   "z": "(ymax - N) / resolution - floor(height / 2)",
                                   "y": "base_y + (H - elevation_min_m) / resolution * vertical_scale"},
            "features": dict(counts), "detail_blocks": extras.count, "warnings": warnings,
            "world": world_info if java_enabled else bedrock_info,
            "java": world_info if java_enabled else None,
            "bedrock": bedrock_info, "export_formats": export_formats,
            "source_paths": paths if not demo else {},
            "vegetation": vegetation_metadata,
            "forest_mix": forest_mix_metadata, "habitat": habitat_metadata,
            "semantics": {"classes": dict(semantic_counts), "protected_columns": int(protected.sum()),
                          "sources": semantic_data.get("sources", [])},
            "elevation_sources": elevation_sources,
            "coloring": {
                "requested_mode": requested_mode,
                "mode": "orthophoto" if photo is not None and photo.valid.any() else "semantic",
                "palette": palette, "roofs_enabled": color_roofs,
                "sports_photo_columns": sports_columns, "large_area_photo_columns": large_area_columns,
                "colored_terrain_columns": int(photo_columns.sum()),
                "protected_columns": int(protected.sum()),
                "mean_delta_e76": float(color_error[photo_columns].mean()) if photo_columns.any() else None,
                "matching": "nearest representative sRGB texture color in CIE Lab (Delta E 1976)",
                "functional_priority": ["water", "ice", "roads", "railways", "structures"],
                "color_limit": "Minecraft materials approximate RGB; lighting, texture packs and faces affect the result.",
            },
            "orthophoto": photo.metadata() if photo is not None else None,
            "world_folder": world_folder if java_enabled else None,
            "method": "FME-independent raster and 3-D surface voxelisation; not a bit-identical FME export",
            "limitations": ["Ohne FME-Referenzausgabe keine bestätigte Ergebnisgleichheit.",
                "Fassaden, Fenster und Inneneinrichtung sind regelbasierte Annäherungen, keine erhobenen Gebäudedaten.",
                "Brückendecks nutzen TLM-Strukturklassen; fehlende Höhen werden über Gewässer und Terrain angenähert.",
                "Wasserstände folgen dem DTM; Tiefen ohne bathymetrische Daten sind keine Vermessung.",
                "Unterirdische Höhlen und künstliche Eingänge sind reine Spielweltelemente.",
                "Survival ist nur innerhalb des gewählten Ausschnitts sinnvoll; ausserhalb liegt Leere.",
                "Baumarten und Kronen sind CHM- und Waldmischungs-gesteuerte synthetische Einzelobjekte.",
                "Luftbildfarben werden an verfügbare Blockmaterialien angenähert; Vegetationsdächer und Schatten bleiben im Bild enthalten.",
                "swissIMAGE ist kein garantiert landesweit aktuelles Sommermosaik; Aufnahmejahre werden je Quelle dokumentiert.",
                "Kein direkter DWG-/ACIS-Import. Java 1.20.4 und Bedrock 1.20.50+; Import in der Schulversion zusätzlich prüfen."],
            "elapsed_seconds": round(time.time() - started, 2),
        }
        sources, download_sources = ([], []) if demo else _source_provenance(paths, receipts, photo, elevation_sources)
        for item in semantic_data.get("sources", []):
            sources.append({"dataset": item.get("title", item.get("id", "Thematische Geodaten")),
                "provider": item.get("provider", "Schweizer Geodatenanbieter"),
                "attribution": item.get("attribution", ""), "url": item.get("source_url", item.get("url", "")),
                "license_url": item.get("license_url")})
        metadata["sources"] = sources
        metadata["download_sources"] = download_sources
        metadata["data_provider"] = "GeoCraft: synthetische Demonstrationsdaten" if demo else (
            "Bundesamt für Landestopografie swisstopo; zusätzliche lokale Importe siehe source_paths"
            if sources else "Lokal bereitgestellte Geodaten; Quellenangaben durch den Nutzer")
        source_text = ("GeoCraft Studio – Datenquellen\n\n" + metadata["data_provider"] + "\n\n" +
                       "\n\n".join(s["dataset"] + "\n" + s["attribution"] + "\n" + s["url"] +
                                    ("\nNutzungsbedingungen: " + s["license_url"] if s.get("license_url") else "")
                                    for s in sources) +
                       ("\n\nNutzungsbedingungen: https://www.geo.admin.ch/en/terms-of-use\n" if sources else "") +
                       "\nVerwendete Dateien und Methode: geocraft-metadata.json.\n" +
                       ("Dies ist eine frei erzeugte Demo, keine Vermessung eines realen Ortes.\n" if demo else
                        "Bei Weitergabe der Welt sind zusätzlich die Quellenangaben lokal importierter Dateien zu erhalten.\n"))
        if java_enabled:
            (world / "SOURCES.txt").write_text(source_text, encoding="utf-8")
        (staging / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        if java_enabled:
            (world / "geocraft-metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            (world / "IMPORT.txt").write_text("Minecraft Java Edition 1.20.4 oder eine neuere kompatible Java-Version.\n"
                "Diesen Ordner in %APPDATA%\\.minecraft\\saves kopieren.\n"
                "Vorhandene Welten werden von GeoCraft nicht verändert.\n"
                "Spielmodus: " + game_mode + ".\n"
                "Das Gebiet endet an der gewählten Ausdehnung; außerhalb liegt eine leere Welt.\n", encoding="utf-8")
        if bedrock_world is not None:
            (bedrock_world / "SOURCES.txt").write_text(source_text, encoding="utf-8")
            (bedrock_world / "geocraft-metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            (bedrock_world / "IMPORT.txt").write_text(
                "Diese .mcworld über Spielen > Importieren in Minecraft Education oder durch Öffnen in Bedrock importieren.\n"
                "Formatziel: Bedrock 1.20.50 oder kompatible neuere Education-Version.\n"
                "Die normale Welt enthält keine Mods, Behavior Packs oder experimentellen Funktionen.\n"
                "Spielmodus: " + game_mode + ".\n"
                + f"Kreaturenprofil: {options.creature_mode}.\n"
                + "Ausserhalb des gewählten Gebiets liegt eine leere Welt.\n"
                "Vor der Unterrichtsstunde den Import auf einem Schulgerät mit der tatsächlich eingesetzten Version prüfen.\n",
                encoding="utf-8")
        progress(97, "Welt als ZIP verpacken")
        if java_enabled:
            with zipfile.ZipFile(staging / "world.zip", "w", compression=zipfile.ZIP_DEFLATED, compresslevel=4) as archive:
                for path in sorted(world.rglob("*")):
                    _check(cancelled)
                    if path.is_file():
                        archive.write(path, Path(world_folder) / path.relative_to(world))
        if bedrock_world is not None:
            progress(98, "Unterrichtswelt als .mcworld verpacken")
            package_bedrock_world(bedrock_world, staging / "world.mcworld", cancelled=cancelled)
            if rtx_export:
                from .rtx import build_rtx_pack, package_mcpack
                progress(99, "Experimentelle RTX-Variante mit eigenem PBR-Paket erstellen")
                pack = build_rtx_pack(bedrock_world, world_seed)
                package_bedrock_world(bedrock_world, staging / "world-rtx.mcworld", cancelled=cancelled)
                package_mcpack(Path(pack["pack_path"]), staging / "geocraft-rtx.mcpack")
        _check(cancelled)
        staging.rename(committed)
        result = {"world_dir": str(committed / world_folder) if java_enabled else None,
                  "world_zip": str(committed / "world.zip") if java_enabled else None,
                  "world_mcworld": str(committed / "world.mcworld") if bedrock_world is not None else None,
                  "world_rtx_mcworld": str(committed / "world-rtx.mcworld") if rtx_export else None,
                  "rtx_mcpack": str(committed / "geocraft-rtx.mcpack") if rtx_export else None,
                  "bedrock_world": str(committed / bedrock_world.name) if bedrock_world is not None else None,
                  "preview": str(committed / "preview.png"), "metadata_path": str(committed / "metadata.json"),
                  "isometric": str(committed / "isometric.png"),
                  "metadata": metadata, "warnings": warnings, "features": dict(counts),
                  "demo": demo, "elapsed_seconds": round(time.time() - started, 2)}
        progress(100, "Welt erfolgreich erstellt")
        return result
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
