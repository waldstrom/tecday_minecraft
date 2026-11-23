"""Exercise browser GIS adapters against real raster and vector datasets."""
import io
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import rasterio
import shapely
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from shapely.geometry import Polygon, box, mapping
from shapely.ops import unary_union

from geocraft import browser_cog, browser_geometry, browser_vectors, parallel


def memory_ranges(monkeypatch, data):
    calls = []

    def load(self, number):
        calls.append(number)
        return data[number * 262144:(number + 1) * 262144]

    monkeypatch.setattr(browser_cog.RangeFile, "_load", load)
    return calls


def test_cog_reader_crosses_cached_blocks_and_obeys_file_contract(monkeypatch):
    data = bytes(range(251)) * 2200
    calls = memory_ranges(monkeypatch, data)
    with browser_cog.RangeFile("https://example.invalid/test.tif", len(data)) as source:
        source.seek(262140)
        assert source.read(12) == data[262140:262152]
        source.seek(-10, io.SEEK_END)
        result = bytearray(20)
        assert source.readinto(result) == 10
        assert result[:10] == data[-10:]
        assert source.read() == b""
        source.seek(262140)
        assert source.read(12) == data[262140:262152]
        assert calls == [0, 1, 2]
        with pytest.raises(ValueError):
            source.seek(0, -1)
        with pytest.raises(TypeError):
            source.seek(.5)
        with pytest.raises(OSError):
            source.seek(-1)
    for operation in (source.read, source.tell, source.readable, source.seekable):
        with pytest.raises(ValueError, match="closed"):
            operation()


def test_cog_short_reads_and_oversize_reads_fail_without_hanging(monkeypatch):
    monkeypatch.setattr(browser_cog.RangeFile, "_load", lambda *_: b"")
    with browser_cog.RangeFile("https://example.invalid/test.tif", 128) as source:
        with pytest.raises(OSError, match="Unvollständig"):
            source.read(4)
    with browser_cog.RangeFile("https://example.invalid/test.tif", 64 * 1024**2) as source:
        with pytest.raises(OSError, match="Zu großer"):
            source.read()
    for size in (None, 0, -1, True, "128"):
        with pytest.raises(ValueError, match="Dateigröße"):
            browser_cog.open_cog("https://example.invalid/test.tif", size)


def test_cog_opener_reads_real_geotiff_window(monkeypatch):
    expected = np.arange(64 * 64, dtype=np.float32).reshape(64, 64)
    with MemoryFile() as memory:
        with memory.open(driver="GTiff", width=64, height=64, count=1, dtype="float32",
                         crs="EPSG:2056", transform=from_origin(2600000, 1200064, 1, 1)) as output:
            output.write(expected, 1)
        data = memory.read()
    memory_ranges(monkeypatch, data)
    with browser_cog.open_cog("https://example.invalid/test.tif", len(data)) as source:
        assert source.crs.to_epsg() == 2056
        assert source.transform.a == 1
        np.testing.assert_array_equal(source.read(1, window=((12, 20), (7, 15))), expected[12:20, 7:15])


@pytest.mark.parametrize("fallback", [False, True])
def test_constrained_triangulation_preserves_concavity_and_holes(monkeypatch, fallback):
    polygon = Polygon([(0, 0), (12, 0), (12, 5), (8, 5), (8, 12), (0, 12)],
                      [[(2, 2), (2, 4), (4, 4), (4, 2)]])
    if fallback:
        monkeypatch.delattr(shapely, "constrained_delaunay_triangles", raising=False)
        if sys.platform == "win32":
            pytest.skip("WASM GEOS fallback uses .so libraries; public API is tested on Windows")
    triangles = browser_geometry.constrained_delaunay_triangles(polygon)
    assert len(triangles.geoms) > 2
    assert all(len(t.exterior.coords) == 4 for t in triangles.geoms)
    assert unary_union(triangles.geoms).symmetric_difference(polygon).area < 1e-9


@pytest.fixture
def fiona():
    return pytest.importorskip("fiona", reason="Browser vector adapter validation requires Fiona")


def write_layer(fiona, path, layer, geometry, *, crs="EPSG:2056", properties=None, driver="GPKG"):
    schema = {"geometry": "3D Polygon" if geometry.has_z else "Polygon", "properties": {"code": "float"}}
    with fiona.open(path, "w", driver=driver, layer=layer, crs=crs, schema=schema) as output:
        output.write({"geometry": mapping(geometry), "properties": properties or {"code": 1.}})


def read(path, category="buildings", *, generic=(), cancelled=None, bounds=(2600000, 1200000, 2600100, 1200100)):
    return list(browser_vectors.read_features([path], category, bounds, [], cancelled, generic, False, False))


def test_browser_gpkg_layer_selection_matches_desktop_and_keeps_z(tmp_path, fiona):
    path = tmp_path / "layers.gpkg"
    roof = Polygon([(2600010, 1200010, 500), (2600020, 1200010, 500),
                    (2600020, 1200020, 510), (2600010, 1200020, 510)])
    write_layer(fiona, path, "buildings", roof)
    write_layer(fiona, path, "unrelated", box(2600030, 1200030, 2600040, 1200040))
    found = read(path)
    assert [f["layer"] for f in found] == ["buildings"]
    assert found[0]["geometry"].has_z
    assert list(found[0]["geometry"].exterior.coords) == list(roof.exterior.coords)
    # Named semantic layers must also match when the GPKG is assigned as TLM.
    assert len(read(path, generic=[path])) == 1


def test_explicit_single_layer_and_generic_layer_are_distinct(tmp_path, fiona):
    path = tmp_path / "custom.gpkg"
    write_layer(fiona, path, "my_shapes", box(2600010, 1200010, 2600020, 1200020))
    assert len(read(path)) == 1
    assert read(path, generic=[path]) == []


def test_browser_gpkg_decodes_float_domain_codes(tmp_path, fiona):
    path = tmp_path / "codes.gpkg"
    write_layer(fiona, path, "buildings", box(2600010, 1200010, 2600020, 1200020))
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE gpkg_data_columns (table_name TEXT, column_name TEXT, constraint_name TEXT)")
        db.execute("CREATE TABLE gpkg_data_column_constraints (constraint_name TEXT, constraint_type TEXT, value TEXT, description TEXT)")
        db.execute("INSERT INTO gpkg_data_columns VALUES ('buildings','code','building_type')")
        db.execute("INSERT INTO gpkg_data_column_constraints VALUES ('building_type','enum','1','Wohnhaus')")
    assert read(path)[0]["properties"]["code"] == "Wohnhaus"


def test_browser_geojson_reprojects_wgs84_and_filters_outside_features(tmp_path, fiona):
    from pyproj import Transformer
    from shapely.ops import transform
    path = tmp_path / "footprint.geojson"
    original = box(2600010, 1200010, 2600020, 1200020)
    wgs84 = transform(Transformer.from_crs(2056, 4326, always_xy=True).transform, original)
    write_layer(fiona, path, "footprint", wgs84, crs="EPSG:4326", driver="GeoJSON")
    found = read(path)
    assert len(found) == 1
    assert found[0]["geometry"].hausdorff_distance(original) < .01
    assert read(path, bounds=(2601000, 1201000, 2601100, 1201100)) == []


def test_browser_vector_errors_and_cancellation(tmp_path, fiona):
    missing = tmp_path / "missing.gpkg"
    with pytest.raises(ValueError, match="Eingabedatei fehlt"):
        read(missing)
    with pytest.raises(InterruptedError):
        read(missing, cancelled=lambda: True)
    path = tmp_path / "no_crs.shp"
    write_layer(fiona, path, "no_crs", box(2600010, 1200010, 2600020, 1200020), crs=None, driver="ESRI Shapefile")
    with pytest.raises(ValueError, match="Koordinatensystem"):
        read(path)
    unsupported = tmp_path / "model.dxf"
    unsupported.write_text("not opened as generic Fiona geometry")
    with pytest.raises(ValueError, match="DXF/DWG"):
        read(unsupported)


@pytest.mark.skipif(sys.platform == "win32", reason="Browser GDAL C API uses WASM/Linux shared-library naming")
def test_browser_filegdb_reader_preserves_3d_roof(tmp_path, fiona):
    if "w" not in fiona.supported_drivers.get("OpenFileGDB", ""):
        pytest.skip("GDAL build cannot create the FileGDB fixture")
    path = tmp_path / "buildings.gdb"
    roof = Polygon([(2600010, 1200010, 500), (2600020, 1200010, 500),
                    (2600020, 1200020, 510), (2600010, 1200020, 510)])
    write_layer(fiona, path, "building_solid", roof, driver="OpenFileGDB")
    found = read(path)
    assert len(found) == 1
    assert found[0]["geometry"].has_z
    assert found[0]["surface_3d"]
    assert found[0]["geometry"].hausdorff_distance(roof) < 1e-9


def test_browser_io_map_does_not_load_thread_pool(monkeypatch):
    monkeypatch.setattr(parallel, "sys", SimpleNamespace(platform="emscripten"))
    with parallel.io_map(4) as map_items:
        assert list(map_items(lambda n: n * n, [3, 1, 2])) == [9, 1, 4]
