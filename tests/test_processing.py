import json
import zipfile
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import Polygon, box

from geocraft.processing import _add_building, _class_name, _matches_layer, _triangles, process_project
from geocraft.minecraft import VoxelExtras


def dem(path, size=32, origin=(2630000,1268032)):
    values = 350 + np.arange(size, dtype="float32")[None,:] * .25 + np.zeros((size,1),dtype="float32")
    with rasterio.open(path, "w", driver="GTiff", height=size, width=size,
                       count=1, dtype="float32", crs="EPSG:2056", nodata=-9999,
                       transform=from_origin(*origin,1,1)) as dst:
        dst.write(values,1)


def config(**updates):
    value = {"name":"Testwelt", "bbox_lv95":[2630000,1268000,2630032,1268032],
             "resolution":1,"vertical_scale":1,"base_y":16,"terrain_depth":10}
    value.update(updates)
    return value


def test_demo_creates_real_world_zip_and_explicit_provenance(tmp_path):
    result = process_project(config(demo=True), tmp_path/"data",tmp_path/"output")
    assert Path(result["world_zip"]).is_file()
    assert (Path(result["world_dir"])/"level.dat").is_file()
    assert list((Path(result["world_dir"])/"region").glob("*.mca"))
    assert result["metadata"]["demo"] is True
    assert result["features"]["buildings"] == 12
    with zipfile.ZipFile(result["world_zip"]) as archive:
        assert all(n.startswith(result["metadata"]["world_folder"] + "/") for n in archive.namelist())
        assert any(n.endswith("/SOURCES.txt") for n in archive.namelist())
    assert not list((tmp_path/"output").glob(".building-*"))


def test_demo_experimental_rtx_survival_is_additive(tmp_path):
    project = config(demo=True, terrain_depth=40, game_mode="survival",
                     rtx_export=True, world_seed=4412, detail_mode="adventure")
    result = process_project(project, tmp_path / "data", tmp_path / "output")
    assert Path(result["world_zip"]).is_file()
    assert Path(result["world_mcworld"]).is_file()
    assert Path(result["world_rtx_mcworld"]).is_file()
    assert Path(result["rtx_mcpack"]).is_file()
    with zipfile.ZipFile(result["world_mcworld"]) as normal:
        assert "world_resource_packs.json" not in normal.namelist()
        assert normal.testzip() is None
    with zipfile.ZipFile(result["world_rtx_mcworld"]) as rtx:
        assert "world_resource_packs.json" in rtx.namelist()
        assert any(name.endswith(".texture_set.json") for name in rtx.namelist())
        assert rtx.testzip() is None
    assert result["metadata"]["game_mode"] == "survival"
    assert result["metadata"]["rtx"]["experimental"]


def test_real_geotiff_and_numeric_tlm_gpkg(tmp_path):
    import geopandas as gpd
    raster = tmp_path/"terrain.tif"
    dem(raster)
    vector = tmp_path/"tlm.gpkg"
    gpd.GeoDataFrame({"OBJEKTART":[12]}, geometry=[box(2630000,1268010,2630016,1268032)],
                    crs=2056).to_file(vector,layer="TLM_BODENBEDECKUNG",driver="GPKG")
    result = process_project(config(paths={"dem":[str(raster)],"tlm":[str(vector)]}),
                             tmp_path/"data",tmp_path/"output")
    assert result["demo"] is False
    assert result["metadata"]["elevation_min_m"] == 350
    assert result["features"]["landcover"] == 1
    assert result["features"]["forest_trees"] > 0
    assert not any("Objektart" in w for w in result["warnings"])


def test_missing_coverage_fails_without_replacing_previous_run(tmp_path):
    output = tmp_path/"output"
    earlier = process_project(config(demo=True), tmp_path/"data",output)
    raster = tmp_path/"outside.tif"
    dem(raster,origin=(2600000,1200000))
    with pytest.raises(ValueError,match="nicht vollständig"):
        process_project(config(paths={"dem":[str(raster)]}),tmp_path/"data",output)
    assert Path(earlier["world_zip"]).is_file()
    assert not list(output.glob(".building-*"))
    assert len(list(output.glob("run-*"))) == 1


def test_cancelled_run_leaves_no_partial_success(tmp_path):
    with pytest.raises(InterruptedError):
        process_project(config(demo=True),tmp_path/"data",tmp_path/"output",cancelled=lambda:True)
    assert not list((tmp_path/"output").glob("*"))


def test_numeric_catalog_and_vertical_face_triangulation():
    warnings = []
    assert _class_name({"layer":"TLM_BODENBEDECKUNG","properties":{"OBJEKTART":12}}, warnings, "landcover") == "wald"
    assert _class_name({"layer":"TLM_STRASSE","properties":{"OBJEKTART":20.}}, warnings, "roads") == "8m strasse"
    face = Polygon([(2630000,1268000,350),(2630010,1268000,350),
                    (2630010,1268000,360),(2630000,1268000,360)])
    triangles = list(_triangles(face))
    assert len(triangles) == 2
    area = sum(np.linalg.norm(np.cross(t[1]-t[0],t[2]-t[0]))/2 for t in triangles)
    assert area == pytest.approx(100)
    assert warnings == []
    assert _matches_layer("TLM_STEHENDES_GEWAESSER", "water")
    assert not _matches_layer("TLM_STRASSENROUTE", "roads")


def test_true_3d_roof_is_preserved_even_with_height_attribute():
    face = Polygon([(2630005,1268005,355),(2630015,1268005,360),
                    (2630015,1268015,360),(2630005,1268015,355)])
    extras = VoxelExtras(32,32)
    warnings = []
    count = _add_building({"geometry":face,"properties":{"height":500},
                           "layer":"Building_solid","surface_3d":True},
                         extras,np.full((32,32),350.),[2630000,1268000,2630032,1268032],
                         1,350,16,1,warnings,lambda:False)
    assert count == 2
    assert extras.count > 50
    assert max((k>>8)-64 for chunk in extras.chunks.values() for k in chunk) <= 26
    assert warnings == []


def test_large_elevation_range_is_rejected_before_integer_overflow(tmp_path):
    raster = tmp_path / "high-relief.tif"
    values = np.zeros((32,32), dtype="float32")
    values[:,16:] = 65536
    with rasterio.open(raster,"w",driver="GTiff",height=32,width=32,count=1,dtype="float32",
                       crs=2056,transform=from_origin(2630000,1268032,1,1)) as dst:
        dst.write(values,1)
    with pytest.raises(ValueError,match="Relief benötigt"):
        process_project(config(relief_mode="fixed", paths={"dem":[str(raster)]}),tmp_path/"data",tmp_path/"output")


def test_constrained_triangulation_preserves_concave_area_and_holes():
    points = [(6.727,1.519),(4.5004,3.7728),(1.5229,3.9302),(.1068,.695),
              (-3.3447,6.5288),(-2.9213,.4687),(-1.3458,.1267),(-7.9979,.3682),
              (-2.0014,-.7123),(.6469,-8.7924)]
    polygon = Polygon([(x,y,100) for x,y in points])
    triangles = list(_triangles(polygon))
    area = sum(np.linalg.norm(np.cross(t[1]-t[0],t[2]-t[0]))/2 for t in triangles)
    assert area == pytest.approx(polygon.area)
    courtyard = Polygon([(0,0,100),(10,0,100),(10,10,100),(0,10,100)],
                        [[(3,3,100),(3,7,100),(7,7,100),(7,3,100)]])
    triangles = list(_triangles(courtyard))
    area = sum(np.linalg.norm(np.cross(t[1]-t[0],t[2]-t[0]))/2 for t in triangles)
    assert area == pytest.approx(84)


def test_offline_export_reports_missing_selected_buildings_even_with_other_vectors(tmp_path):
    import geopandas as gpd
    raster = tmp_path / "terrain.tif"
    dem(raster)
    wet = tmp_path / "water.gpkg"
    gpd.GeoDataFrame({"type": ["lake"]}, geometry=[box(2630000,1268000,2630010,1268010)],
                     crs=2056).to_file(wet,layer="water",driver="GPKG")
    result = process_project(config(datasets=["buildings"], paths={"dem":[str(raster)], "water":[str(wet)]}),
                             tmp_path/"data",tmp_path/"out")
    assert result["features"]["water"] and not result["features"].get("building_triangles")
    assert result["warnings"][0].startswith("Keine 3D-Gebäude")
