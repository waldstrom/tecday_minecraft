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
import time
import unicodedata
import uuid
import zipfile
from collections import Counter
from pathlib import Path

from .minecraft import (
    AIR, BEDROCK, BRICKS, COARSE_DIRT, COBBLE, DIRT, DIRT_PATH, GLASS, GRASS,
    ICE, OAK_LEAVES, OAK_LOG, PALETTE, SPRUCE_LEAVES, SPRUCE_LOG,
    SPRUCE_PLANKS, STONE, STONE_BRICKS, WATER, VoxelExtras, write_world,
)

LAYER_WORDS = {
    "landcover": ("bodenbedeckung", "landcover", "land_cover"),
    "roads": ("strasse", "road"),
    "railways": ("eisenbahn", "railway", "rail"),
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
        if code in TLM_ENUMS.get(category, {}):
            value = TLM_ENUMS[category][code]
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


def _gdb_features(path, category, bounds, cancelled, generic=False):
    """Read FileGDB TIN Z without pyogrio's unsupported-geometry conversion.

    Conda installs GDAL's Python bindings. The pip-only fallback uses the same
    documented C API through the GDAL binary already loaded by pyogrio.
    """
    try:
        from osgeo import ogr, osr
    except ImportError:
        yield from _gdb_features_capi(path, category, bounds, cancelled, generic)
        return
    from pyproj import Transformer
    from shapely import from_wkb
    from shapely.ops import transform as geometry_transform
    dataset = ogr.Open(str(path), 0)
    if dataset is None:
        raise ValueError(f"FileGDB kann nicht geöffnet werden: {path.name}")
    try:
        available_names = [dataset.GetLayerByIndex(i).GetName() for i in range(dataset.GetLayerCount())]
        solids_present = category == "buildings" and any("solid" in _normal(n) for n in available_names)
        for layer in dataset:
            name = layer.GetName()
            if solids_present and "solid" not in _normal(name):
                continue
            if layer.GetGeomType() == ogr.wkbNone:
                continue
            if not _matches_layer(name, category) and (generic or category != "buildings"):
                continue
            srs = layer.GetSpatialRef()
            if srs is None:
                raise ValueError(f"FileGDB-Layer {name} hat kein Koordinatensystem.")
            crs = srs.ExportToWkt()
            to_source = Transformer.from_crs(2056, crs, always_xy=True)
            to_target = Transformer.from_crs(crs, 2056, always_xy=True)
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
                clone = geom.Clone()
                flat = ogr.GT_Flatten(clone.GetGeometryType())
                if flat in (15, 16, 17):  # polyhedral surface, TIN, triangle
                    clone = ogr.ForceToMultiPolygon(clone)
                shape = from_wkb(bytes(clone.ExportToIsoWkb()))
                shape = geometry_transform(to_target.transform, shape)
                attrs = {}
                for i, field in enumerate(fields):
                    value = feature.GetField(i)
                    attrs[field] = domains.get(i, {}).get(str(value), value)
                yield {"geometry": shape, "properties": attrs, "layer": name,
                       "surface_3d": flat in (15, 16, 17) or "solid" in _normal(name)}
    finally:
        dataset = None


def _gdb_features_capi(path, category, bounds, cancelled, generic=False):
    import ctypes as C
    import ctypes.util
    import os
    import sys
    import pyogrio
    from pyproj import Transformer
    from shapely import from_wkb
    from shapely.ops import transform as geometry_transform

    roots = [Path(pyogrio.__file__).parent.parent / "pyogrio.libs", Path(sys.prefix) / "Library" / "bin",
             Path(sys.prefix) / "lib"]
    candidates = [p for root in roots if root.is_dir() for pattern in ("*gdal*.dll", "libgdal*.so*", "libgdal*.dylib")
                  for p in root.glob(pattern)]
    found = C.util.find_library("gdal")
    if found:
        candidates.append(found)
    dll = None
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
        solids_present = category == "buildings" and any("solid" in _normal(n) for n in available_names)
        for layer_index in range(layer_count(dataset)):
            layer = get_layer(dataset, layer_index)
            name = layer_name(layer).decode("utf-8")
            if solids_present and "solid" not in _normal(name):
                continue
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
            to_target = Transformer.from_crs(crs, 2056, always_xy=True)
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
                    geometry = clone_geometry(geometry)
                    try:
                        flat = (geometry_type(geometry) & 0x7fffffff) % 1000
                        if flat in (15, 16, 17):
                            geometry = multipolygon(geometry)  # consumes the cloned input
                        buffer = C.create_string_buffer(wkb_size(geometry))
                        if export_wkb(geometry, 1, buffer):
                            raise ValueError(f"3D-Geometrie in {name} kann nicht umgewandelt werden.")
                        shape = geometry_transform(to_target.transform, from_wkb(buffer.raw))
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


def _vector_features(paths, category, bounds, warnings, cancelled, generic_paths=()):
    """Spatially filter before reading a national GPKG; preserve 3-D geometry."""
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
            yield from _gdb_features(path, category, bounds, cancelled, str(path) in generic_set)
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
                frame = pyogrio.read_dataframe(path, layer=layer, bbox=read_bounds, force_2d=False)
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


def _read_dem(paths, bounds, resolution, shape, warnings, cancelled):
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin
    from rasterio.warp import Resampling, reproject
    result = np.full(shape, np.nan, dtype="float32")
    transform = from_origin(bounds[0], bounds[3], resolution, resolution)
    if not paths:
        raise ValueError("Kein Höhenmodell ausgewählt. Zuerst swissALTI3D herunterladen oder GeoTIFF-Pfade eintragen.")
    for raw in dict.fromkeys(map(str, paths)):
        _check(cancelled)
        path = Path(raw)
        if not path.exists():
            raise ValueError(f"Höhenmodell fehlt: {path}")
        with rasterio.open(path) as src:
            if not src.crs:
                raise ValueError(f"GeoTIFF hat kein Koordinatensystem: {path.name}")
            tile = np.full(shape, np.nan, dtype="float32")
            reproject(source=rasterio.band(src, 1), destination=tile,
                      src_transform=src.transform, src_crs=src.crs, src_nodata=src.nodata,
                      dst_transform=transform, dst_crs="EPSG:2056", dst_nodata=np.nan,
                      resampling=Resampling.bilinear, num_threads=2)
            valid = np.isfinite(tile)
            result[valid] = tile[valid]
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


def _tree(extras, ix, iz, ground, resolution, vertical_scale, spruce=False):
    import numpy as np
    h = max(3, int(round(5 / resolution * vertical_scale)))
    radius = max(1, int(round(1.5 / resolution)))
    radius = min(radius, 8)
    x, z = extras.x0 + int(ix), extras.z0 + int(iz)
    log, leaf = (SPRUCE_LOG, SPRUCE_LEAVES) if spruce else (OAK_LOG, OAK_LEAVES)
    for dy in range(1, h + 1):
        extras.set(x, int(ground) + dy, z, log)
    for dz in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            if dx * dx + dz * dz > radius * radius + 1:
                continue
            for dy in range(max(2, h - 2), h + 2):
                if dx == 0 and dz == 0 and dy <= h:
                    continue
                extras.set(x + dx, int(ground) + dy, z + dz, leaf)


def _triangles(polygon):
    """Triangulate a planar 3-D polygon in its most stable projection, with holes."""
    import numpy as np
    from shapely import constrained_delaunay_triangles
    from shapely.geometry import Polygon
    coords = np.asarray(polygon.exterior.coords, dtype=float)
    if coords.shape[1] < 3:
        return
    coords = coords[:-1] if np.allclose(coords[0], coords[-1]) else coords
    if len(coords) < 3:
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


def _voxel_triangle(triangle, extras, bounds, resolution, zref, base_y, vertical_scale, block, cancelled):
    import numpy as np
    p = np.asarray(triangle, dtype=float).copy()
    p[:, 0] = (p[:, 0] - bounds[0]) / resolution + extras.x0
    p[:, 2], p[:, 1] = ((bounds[3] - p[:, 1]) / resolution + extras.z0,
                        base_y + (p[:, 2] - zref) / resolution * vertical_scale)
    a, b, c = p
    normal = np.cross(b - a, c - a)
    drop = int(np.argmax(np.abs(normal)))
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
            extras.set(*value, block)
    # Explicit edges close cracks along vertical corners and thin triangles.
    for start, end in ((a, b), (b, c), (c, a)):
        length = float(np.max(np.abs(end - start)))
        n = min(20000, max(1, int(math.ceil(length * 2))))
        for xyz in np.linspace(start, end, n + 1):
            extras.set(*(int(math.floor(v)) for v in xyz), block)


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


def _add_building(feature, extras, elevation, bounds, resolution, zref, base_y, vertical_scale, warnings, cancelled):
    import numpy as np
    from shapely.geometry import Polygon
    geometry = feature["geometry"]
    attrs = feature["properties"]
    name = str(_property(attrs, "OBJEKTART", "type", default="")) + " " + feature["layer"]
    polygons = list(geometry.geoms) if geometry.geom_type in ("MultiPolygon", "GeometryCollection") else [geometry]
    count = 0
    explicit_height = _number(attrs, "height", "hoehe", "gebaeudehoehe", "HEIGHT_ROOF")
    for polygon in polygons:
        _check(cancelled)
        if polygon.geom_type != "Polygon":
            continue
        coords = np.asarray(polygon.exterior.coords)
        surface_3d = coords.shape[1] >= 3 and (
            feature.get("surface_3d", False) or explicit_height is None or
            any(word in _normal(feature["layer"]) for word in ("roof", "dach", "wall", "fassade", "solid")) or
            float(np.ptp(coords[:, 2])) > 1e-6)
        if surface_3d:
            for triangle in _triangles(polygon):
                normal = np.cross(triangle[1] - triangle[0], triangle[2] - triangle[0])
                roof = abs(normal[2]) > np.linalg.norm(normal[:2]) * .35
                _voxel_triangle(triangle, extras, bounds, resolution, zref, base_y,
                                vertical_scale, _building_material(name, roof), cancelled)
                count += 1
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
                                vertical_scale, _building_material(name, True), cancelled)
                count += 1
            for ring in rings:
                for a, b in zip(ring[:-1], ring[1:]):
                    wall = Polygon([(a[0], a[1], ground), (b[0], b[1], ground),
                                    (b[0], b[1], ground + height), (a[0], a[1], ground + height)])
                    for triangle in _triangles(wall):
                        _voxel_triangle(triangle, extras, bounds, resolution, zref, base_y,
                                        vertical_scale, _building_material(name), cancelled)
                        count += 1
    return count


def _preview(path, elevation, surfaces, extras, heights, demo):
    import numpy as np
    from PIL import Image, ImageDraw
    colors = np.asarray([p[2] for p in PALETTE], dtype="float32")
    top = surfaces.copy()
    zbuf = heights.copy()
    for (cx, cz), chunk in extras.chunks.items():
        for key, block in chunk.items():
            y, x, z = (key >> 8) - 64, cx * 16 + (key & 15) - extras.x0, cz * 16 + ((key >> 4) & 15) - extras.z0
            if 0 <= z < top.shape[0] and 0 <= x < top.shape[1] and y >= zbuf[z, x] and block != AIR:
                top[z, x], zbuf[z, x] = block, y
    dy, dx = np.gradient(elevation)
    shade = np.clip(.88 - dx * .045 - dy * .035, .52, 1.16)
    rgb = np.clip(colors[top] * shade[:, :, None], 0, 255).astype("uint8")
    im = Image.fromarray(rgb)
    ratio = min(3., 1100 / max(im.size))
    im = im.resize((max(1, int(im.width * ratio)), max(1, int(im.height * ratio))), Image.Resampling.NEAREST)
    draw = ImageDraw.Draw(im)
    label = "DEMO: synthetische Landschaft" if demo else "EPSG:2056 | Norden oben"
    draw.rectangle((8, 8, 8 + len(label) * 7, 30), fill=(19, 42, 39))
    draw.text((14, 14), label, fill=(240, 246, 233))
    im.save(path)
    return im


def process_project(project: dict, data_dir: Path, output_dir: Path,
                    progress=None, cancelled=None) -> dict:
    """Create a complete, independently usable Java world in an atomic run folder."""
    import numpy as np
    from shapely import force_2d, make_valid
    from shapely.geometry import box

    progress = progress or (lambda value, message: None)
    cancelled = cancelled or (lambda: False)
    started = time.time()
    warnings = []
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
    if nx < 2 or ny < 2 or nx * ny > 1_048_576 or max(nx, ny) > 4096:
        raise ValueError("Ausschnitt muss mindestens 2 × 2 und höchstens 1.048.576 Oberflächenblöcke umfassen.")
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
        progress(2, "Höhenmodell vorbereiten")
        if demo:
            from .demo import demo_scene
            elevation, scene = demo_scene(bounds, resolution)
        else:
            scene = None
            elevation = _read_dem(paths.get("dem", []), bounds, resolution, (ny, nx), warnings, cancelled)
        zref = float(elevation.min())
        heights_float = np.floor(base_y + (elevation.astype("float64") - zref) / resolution * vertical_scale)
        if not np.isfinite(heights_float).all() or heights_float.min() < -64:
            raise ValueError("Ungültige oder nicht darstellbare Höhen im Eingabedatensatz.")
        if heights_float.max() > max_height - 8:
            raise ValueError(f"Das Relief benötigt bis Y={int(heights_float.max())}, verfügbar bis {max_height - 8}. "
                             "Bitte größere Blockgröße oder kleineren Höhenfaktor wählen.")
        heights = heights_float.astype("int16")
        del heights_float
        surfaces = np.full((ny, nx), GRASS, dtype="uint8")
        extras = VoxelExtras(nx, ny)
        aoi = box(*bounds)
        counts = Counter()
        forest_mask = np.zeros((ny, nx), dtype=bool)
        categories = ["landcover", "water", "structures", "roads", "railways", "trees", "buildings"]
        for category_index, category in enumerate(categories):
            _check(cancelled)
            progress(12 + category_index * 7, f"{category}: Geometrien verarbeiten")
            if category == "buildings":
                # Add forest after roads and before buildings: no tree trunks in roads,
                # and real building faces take precedence over generated vegetation.
                spacing = max(2, int(round(7 / resolution)))
                for iz in range(0, ny, spacing):
                    _check(cancelled)
                    for ix in range(0, nx, spacing):
                        if forest_mask[iz, ix] and surfaces[iz, ix] == GRASS:
                            _tree(extras, ix, iz, heights[iz, ix], resolution, vertical_scale)
                            counts["forest_trees"] += 1
            if scene is not None:
                features = scene.get(category, [])
            else:
                features = _vector_features(list(paths.get(category, [])) + (generic if category != "buildings" else []),
                                            category, bounds, warnings, cancelled, generic)
            for n, feature in enumerate(features):
                if n % 100 == 0:
                    _check(cancelled)
                geometry = feature["geometry"]
                name = _class_name(feature, warnings, category)
                attrs = feature["properties"]
                counts[category] += 1
                if category == "buildings":
                    counts["building_triangles"] += _add_building(feature, extras, elevation, bounds, resolution,
                                                                  zref, base_y, vertical_scale, warnings, cancelled)
                    continue
                geometry = force_2d(geometry)
                if not geometry.is_valid:
                    geometry = make_valid(geometry)
                    counts["repaired_geometries"] += 1
                if category == "trees":
                    points = list(geometry.geoms) if geometry.geom_type == "MultiPoint" else [geometry.representative_point()]
                    for point in points:
                        ix, iz = int((point.x - bounds[0]) / resolution), int((bounds[3] - point.y) / resolution)
                        if 0 <= ix < nx and 0 <= iz < ny:
                            _tree(extras, ix, iz, heights[iz, ix], resolution, vertical_scale, spruce=True)
                    continue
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
                    block = WATER if "staubaute" in kind else DIRT_PATH if "sport" in kind else STONE_BRICKS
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
                geometry = geometry.intersection(aoi)
                result = _mask(geometry, bounds, resolution, (ny, nx))
                if result:
                    rs, cs, mask = result
                    surfaces[rs, cs][mask] = block
                    if category == "landcover" and ("wald" in name or "forest" in name):
                        forest_mask[rs, cs][mask] = True
        if extras.clipped_vertical:
            raise ValueError(f"{extras.clipped_vertical:,} Gebäudepunkte/Baumblöcke liegen außerhalb Y=-64…319. "
                             "Bitte Höhenfaktor verringern oder größere Blockgröße wählen.")
        highest_detail = max(((k >> 8) - 64 for chunk in extras.chunks.values() for k in chunk), default=base_y)
        if highest_detail > max_height:
            raise ValueError(f"Gebäude/Bäume reichen bis Y={highest_detail}; das eingestellte Maximum ist {max_height}.")
        if not demo and not any(counts.get(k, 0) for k in categories):
            _warn(warnings, "Nur Gelände erzeugt: keine ergänzenden Vektorobjekte im Ausschnitt vorhanden.")
        progress(65, "Minecraft-Welt schreiben")
        world_slug = re.sub(r"[^a-z0-9_-]+", "-", _normal(project.get("name", "Welt"))).strip("-_")[:64] or "welt"
        world_folder = f"GeoCraft-{world_slug}-{token}"
        world = staging / world_folder
        world_info = write_world(world, str(project.get("name", "GeoCraft-Welt")), heights, surfaces, extras,
                                 terrain_depth=depth, progress=lambda f, m: progress(65 + f * 27, m), cancelled=cancelled)
        progress(93, "Vorschau und Metadaten erzeugen")
        im = _preview(staging / "preview.png", elevation, surfaces, extras, heights, demo)
        from PIL import Image
        im.resize((64, 64), Image.Resampling.LANCZOS).save(world / "icon.png")
        metadata = {
            "name": str(project.get("name", "GeoCraft-Welt")), "demo": demo,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "bbox_lv95": list(bounds), "crs": "EPSG:2056", "shape": [ny, nx],
            "resolution_m": resolution, "vertical_scale": vertical_scale,
            "elevation_min_m": zref, "elevation_max_m": float(elevation.max()),
            "base_y": base_y, "terrain_depth": depth,
            "coordinate_mapping": {"x": "(E - xmin) / resolution - floor(width / 2)",
                                   "z": "(ymax - N) / resolution - floor(height / 2)",
                                   "y": "base_y + (H - elevation_min_m) / resolution * vertical_scale"},
            "features": dict(counts), "detail_blocks": extras.count, "warnings": warnings,
            "world": world_info, "source_paths": paths if not demo else {},
            "world_folder": world_folder,
            "method": "FME-independent raster and 3-D surface voxelisation; not a bit-identical FME export",
            "limitations": ["Ohne FME-Referenzausgabe keine bestätigte Ergebnisgleichheit.",
                "Gebäudeflächen werden voxelisiert; reine 2D-Grundrisse werden dokumentiert extrudiert.",
                "Wasser folgt dem DTM; keine zusätzliche hydrologische Nivellierung.",
                "TLM-Straßen und Bahnlinien werden auf das DTM gelegt; keine eigenständige Tunnel-/Brückenmodellierung.",
                "Untergrund bis zu einer ebenen Bedrock-Basis; Bäume im 7-m-Raster.",
                "Kein direkter DWG-/ACIS-Import. Java Edition 1.20.4, keine Bedrock-Welt."],
            "elapsed_seconds": round(time.time() - started, 2),
        }
        source_products = [
            ("swissalti3d", "swissALTI3D", "https://www.swisstopo.admin.ch/de/hoehenmodell-swissalti3d"),
            ("swissbuildings3d", "swissBUILDINGS3D", "https://www.swisstopo.admin.ch/de/3d-gebaeude-swissbuildings3d"),
            ("swisstlm3d", "swissTLM3D", "https://www.swisstopo.admin.ch/de/landschaftsmodell-swisstlm3d"),
        ]
        path_text = " ".join(str(p).lower() for values in paths.values() for p in values)
        sources = [] if demo else [
            {"dataset": name, "provider": "Bundesamt für Landestopografie swisstopo",
             "attribution": "Quelle: Bundesamt für Landestopografie swisstopo", "url": url}
            for marker, name, url in source_products if marker in path_text]
        metadata["sources"] = sources
        metadata["data_provider"] = "GeoCraft: synthetische Demonstrationsdaten" if demo else (
            "Bundesamt für Landestopografie swisstopo; zusätzliche lokale Importe siehe source_paths"
            if sources else "Lokal bereitgestellte Geodaten; Quellenangaben durch den Nutzer")
        source_text = ("GeoCraft Studio – Datenquellen\n\n" + metadata["data_provider"] + "\n\n" +
                       "\n\n".join(s["dataset"] + "\n" + s["attribution"] + "\n" + s["url"] for s in sources) +
                       ("\n\nNutzungsbedingungen: https://www.geo.admin.ch/en/terms-of-use\n" if sources else "") +
                       "\nVerwendete Dateien und Methode: geocraft-metadata.json.\n" +
                       ("Dies ist eine frei erzeugte Demo, keine Vermessung eines realen Ortes.\n" if demo else
                        "Bei Weitergabe der Welt sind zusätzlich die Quellenangaben lokal importierter Dateien zu erhalten.\n"))
        (world / "SOURCES.txt").write_text(source_text, encoding="utf-8")
        (staging / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        (world / "geocraft-metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        (world / "IMPORT.txt").write_text("Minecraft Java Edition 1.20.4 oder eine neuere kompatible Java-Version.\n"
            "Diesen Ordner in %APPDATA%\\.minecraft\\saves kopieren.\n"
            "Vorhandene Welten werden von GeoCraft nicht verändert.\n"
            "Das Gebiet endet an der gewählten Ausdehnung; außerhalb liegt eine leere Welt.\n", encoding="utf-8")
        progress(97, "Welt als ZIP verpacken")
        with zipfile.ZipFile(staging / "world.zip", "w", compression=zipfile.ZIP_DEFLATED, compresslevel=4) as archive:
            for path in sorted(world.rglob("*")):
                _check(cancelled)
                if path.is_file():
                    archive.write(path, Path(world_folder) / path.relative_to(world))
        _check(cancelled)
        staging.rename(committed)
        result = {"world_dir": str(committed / world_folder), "world_zip": str(committed / "world.zip"),
                  "preview": str(committed / "preview.png"), "metadata_path": str(committed / "metadata.json"),
                  "metadata": metadata, "warnings": warnings, "features": dict(counts),
                  "demo": demo, "elapsed_seconds": round(time.time() - started, 2)}
        progress(100, "Welt erfolgreich erstellt")
        return result
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
