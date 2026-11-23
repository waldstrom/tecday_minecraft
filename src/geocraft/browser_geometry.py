"""Constrained triangulation for the pinned WASM Shapely 2.0 runtime."""
from functools import lru_cache
from pathlib import Path
import sys


@lru_cache(maxsize=1)
def _geos():
    import ctypes as c
    import shapely

    # Pyodide wheels and native wheels use different library filenames. Importing
    # Shapely first ensures its bundled GEOS dependency has already been loaded.
    roots = [Path(shapely.__file__).resolve().parent.parent / "shapely.libs",
             Path(sys.prefix) / "lib"]
    candidates = [str(path) for root in roots for path in sorted(root.glob("libgeos_c*.so*"))]
    candidates.extend(["libgeos_c.so", None])
    pointer = c.c_void_p
    signatures = [
        ("GEOS_init_r", pointer, []), ("GEOS_finish_r", None, [pointer]),
        ("GEOSGeomFromWKB_buf_r", pointer, [pointer, pointer, c.c_size_t]),
        ("GEOSConstrainedDelaunayTriangulation_r", pointer, [pointer, pointer]),
        ("GEOSGeomToWKB_buf_r", pointer, [pointer, pointer, c.POINTER(c.c_size_t)]),
        ("GEOSGeom_destroy_r", None, [pointer, pointer]), ("GEOSFree_r", None, [pointer, pointer]),
    ]
    for candidate in candidates:
        try:
            dll = c.CDLL(candidate)
            for name, result, args in signatures:
                fn = getattr(dll, name)
                fn.restype, fn.argtypes = result, args
            return dll
        except (OSError, AttributeError):
            continue
    raise RuntimeError("GEOS-Triangulierung ist in dieser Browser-Laufzeit nicht verfügbar.")


def constrained_delaunay_triangles(polygon):
    import ctypes as c
    import shapely

    # Use the public API when the runtime provides Shapely 2.1 or newer.
    native = getattr(shapely, "constrained_delaunay_triangles", None)
    if native is not None:
        return native(polygon)
    dll = _geos()
    ctx = dll.GEOS_init_r()
    if not ctx:
        raise RuntimeError("GEOS-Kontext konnte nicht angelegt werden.")
    source = result = buffer = None
    try:
        # Never pass Shapely's private _geom pointer to a separately loaded GEOS
        # library. A WKB round-trip gives each library ownership of its objects.
        wkb = polygon.wkb
        data = c.create_string_buffer(wkb)
        source = dll.GEOSGeomFromWKB_buf_r(ctx, data, len(wkb))
        if not source:
            raise ValueError("Polygon kann nicht für die Triangulierung gelesen werden.")
        result = dll.GEOSConstrainedDelaunayTriangulation_r(ctx, source)
        if not result:
            raise ValueError("Polygon lässt sich nicht triangulieren.")
        size = c.c_size_t()
        buffer = dll.GEOSGeomToWKB_buf_r(ctx, result, c.byref(size))
        if not buffer:
            raise ValueError("Triangulierte Geometrie kann nicht gelesen werden.")
        return shapely.from_wkb(c.string_at(buffer, size.value))
    finally:
        if buffer:
            dll.GEOSFree_r(ctx, buffer)
        if result:
            dll.GEOSGeom_destroy_r(ctx, result)
        if source:
            dll.GEOSGeom_destroy_r(ctx, source)
        dll.GEOS_finish_r(ctx)
