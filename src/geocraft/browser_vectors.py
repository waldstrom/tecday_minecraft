"""GDAL/Fiona readers for the single-worker WebAssembly runtime."""
import ctypes
import math
import sys
from functools import lru_cache
from pathlib import Path

from pyproj import CRS, Transformer
from shapely.geometry import shape, box
from shapely.ops import transform


@lru_cache(maxsize=1)
def _gdal():
    import fiona

    roots = [Path(fiona.__file__).resolve().parent.parent / "fiona.libs", Path(sys.prefix) / "lib"]
    # Reuse the symbols already initialized by Rasterio/Fiona before opening a
    # bundled library by its path; WASM may otherwise create a second GDAL copy.
    candidates = [None, *[str(path) for root in roots for path in sorted(root.glob("libgdal*.so*"))], "libgdal.so"]
    for candidate in candidates:
        try:
            dll = ctypes.CDLL(candidate)
            for symbol in ("GDALAllRegister", "OGR_G_ExportToIsoWkb", "GDALDatasetGetFieldDomain",
                           "OGR_CodedFldDomain_GetEnumeration"):
                getattr(dll, symbol)
            # GDAL invoked through ctypes does not inherit the Python extension's
            # PROJ context. Configure this handle explicitly before GDALOpenEx.
            projection_data = Path(fiona.__file__).resolve().parent / "proj_data"
            if (projection_data / "proj.db").is_file():
                set_paths = dll.OSRSetPROJSearchPaths
                set_paths.argtypes, set_paths.restype = [ctypes.POINTER(ctypes.c_char_p)], None
                set_paths((ctypes.c_char_p * 2)(str(projection_data).encode(), None))
            return dll
        except (OSError, AttributeError):
            continue
    raise ValueError("GDAL-FileGDB-Treiber im Browser nicht verfügbar. GeoPackage oder CityGML wählen.")


def read_features(paths, category, bounds, warnings, cancelled, generic_paths, overview, footprints_only):
    from . import processing as p
    import fiona

    generic = {str(Path(item).expanduser().resolve()) for item in generic_paths}
    aoi = box(*bounds)
    for path in dict.fromkeys(Path(item).expanduser().resolve() for item in paths):
        p._check(cancelled)
        if not path.exists():
            raise ValueError(f"Eingabedatei fehlt: {path}")
        suffix = path.suffix.lower()
        if category == "buildings" and suffix in (".gml", ".citygml", ".xml"):
            yield from p._building_file_features(path, bounds, warnings, cancelled)
            continue
        if suffix in (".dxf", ".dwg"):
            # The pinned Pyodide distribution has no ezdxf. Fiona's generic DXF
            # reader does not preserve the desktop reader's 3-D face semantics.
            raise ValueError("DXF/DWG wird in dieser Browser-Laufzeit nicht unterstützt. "
                             "Bitte FileGDB, GeoPackage oder CityGML verwenden.")
        if suffix == ".gdb":
            # The direct OGR C API bypasses Fiona.open(), which normally enters
            # this environment and configures the bundled GDAL/PROJ data paths.
            with fiona.Env():
                yield from p._gdb_features_capi(path, category, bounds, cancelled, str(path) in generic,
                                                overview, footprints_only, dll=_gdal())
            continue
        try:
            layers = fiona.listlayers(path)
        except Exception as exc:
            raise ValueError(f"Vektordatei kann nicht gelesen werden: {path.name}: {exc}") from exc
        matches = [name for name in layers if p._matches_layer(name, category)]
        if not matches and str(path) not in generic and (len(layers) == 1 or category == "buildings"):
            matches = layers
        for name in matches:
            p._check(cancelled)
            try:
                with fiona.open(path, layer=name) as source:
                    if source.schema.get("geometry") in (None, "None"):
                        continue
                    source_crs = source.crs_wkt or source.crs
                    if not source_crs:
                        raise ValueError(f"Layer {name} hat kein Koordinatensystem; bitte EPSG:2056 im Datensatz definieren.")
                    crs = CRS.from_user_input(source_crs)
                    area = Transformer.from_crs(2056, crs, always_xy=True).transform_bounds(*bounds)
                    mapper = Transformer.from_crs(crs, 2056, always_xy=True) if crs.to_2d().to_epsg() != 2056 else None
                    domains = p._gpkg_domains(path, name)
                    for feature in source.filter(bbox=area):
                        p._check(cancelled)
                        if not feature.geometry:
                            continue
                        geom = shape(feature.geometry)
                        if mapper:
                            geom = transform(mapper.transform, geom)
                        if geom.is_empty or not geom.intersects(aoi):
                            continue
                        attrs = dict(feature.properties)
                        for key, lookup in domains.items():
                            if key in attrs:
                                value = attrs[key]
                                fallback = str(int(value)) if isinstance(value, (float, int)) and math.isfinite(value) else str(value)
                                attrs[key] = lookup.get(str(value), lookup.get(fallback, value))
                        yield {"geometry": box(*geom.bounds) if overview else geom, "properties": attrs, "layer": name}
            except InterruptedError:
                raise
            except Exception as exc:
                raise ValueError(f"Fehler beim Lesen von {path.name}, Layer {name}: {exc}") from exc
