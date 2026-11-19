"""Classroom export and measured vegetation, tested through the actual writer."""
from pathlib import Path
import io
import struct
import zipfile

import nbtlib
import numpy as np
import rasterio
from rasterio.transform import from_origin

from geocraft.processing import process_project
from test_orthophoto import BOUNDS, config, image_tif, solid_rgb, terrain
from test_minecraft import block_at, region_chunks


def scalar(path, data):
    with rasterio.open(path, "w", driver="GTiff", width=32, height=32, count=1,
        dtype="float32", crs=2056, transform=from_origin(BOUNDS[0], BOUNDS[3], 1, 1), nodata=-9999) as out:
        out.write(np.asarray(data, dtype=np.float32), 1)
    return str(path)


def exported_names(result):
    names = set()
    for path in (Path(result["world_dir"]) / "region").glob("*.mca"):
        for chunk in region_chunks(path):
            for section in chunk["sections"]:
                if "block_states" in section:
                    names.update(str(p["Name"]) for p in section["block_states"]["palette"])
    return names


def test_default_process_exports_importable_bedrock_structure_and_java(tmp_path):
    dem = terrain(tmp_path / "dem.tif")
    result = process_project(config(paths={"dem": [str(dem)]}), tmp_path / "data", tmp_path / "out")
    assert Path(result["world_zip"]).is_file()
    assert Path(result["world_mcworld"]).suffix == ".mcworld"
    with zipfile.ZipFile(result["world_mcworld"]) as archive:
        assert archive.testzip() is None
        assert {"level.dat", "levelname.txt", "db/CURRENT", "SOURCES.txt", "IMPORT.txt"} <= set(archive.namelist())
        level = archive.read("level.dat")
        version, length = struct.unpack("<II", level[:8])
        assert version == 10 and length == len(level) - 8
        root = nbtlib.File.parse(io.BytesIO(level[8:]), byteorder="little")
        assert str(root["LevelName"]) == config()["name"]
        assert int(root["GameType"]) == 1
        assert int(root["Difficulty"]) == 0
    assert result["metadata"]["bedrock"]["chunks"] == result["metadata"]["world"]["chunks"]


def test_lfi_chm_controls_canopy_height_and_preserves_measured_clearings(tmp_path):
    dem = terrain(tmp_path / "dem.tif")
    chm = np.full((32, 32), 18, dtype=np.float32)
    chm[:, :16] = 0
    chm_path = scalar(tmp_path / "lfi-chm.tif", chm)
    mix_path = scalar(tmp_path / "forest-mix.tif", np.full((32, 32), 100))
    result = process_project(config(paths={"dem": [str(dem)], "vegetation": [chm_path], "forest_mix": [mix_path]}),
        tmp_path / "data", tmp_path / "out")
    assert result["metadata"]["vegetation"]["coverage_fraction"] == 1
    assert result["metadata"]["vegetation"]["tree_columns"] == 512
    # Seeded jitter intentionally replaces the old 7-m lattice, while
    # canopy-free columns must still remain entirely tree-free.
    assert 6 <= result["features"]["forest_trees"] <= 15
    assert result["features"]["trees_with_forest_mix"] == result["features"]["forest_trees"]
    assert result["metadata"]["forest_mix"]["smoothing_metres"] >= 40
    names = exported_names(result)
    assert "minecraft:oak_log" in names
    assert "minecraft:spruce_log" not in names
    assert result["metadata"]["world"]["ceiling_y"] >= 16 + 18


def test_optional_data_failures_remain_in_final_metadata(tmp_path):
    dem = terrain(tmp_path / "dem.tif")
    settings = config(paths={"dem": [str(dem)]})
    settings.update(download_warnings=["LFI-Dienst im Test nicht erreichbar"],
        plan={"warnings": ["Quelle ohne Kacheln"], "workflow_warnings": ["TLM lokal referenzieren"]})
    result = process_project(settings, tmp_path / "data", tmp_path / "out")
    assert {"LFI-Dienst im Test nicht erreichbar", "Quelle ohne Kacheln", "TLM lokal referenzieren"} <= set(result["warnings"])


def test_bedrock_only_choice_publishes_only_requested_format(tmp_path):
    dem = terrain(tmp_path / "dem.tif")
    settings = config(paths={"dem": [str(dem)]})
    settings["export_formats"] = ["bedrock"]
    result = process_project(settings, tmp_path / "data", tmp_path / "out")
    assert result["world_dir"] is None and result["world_zip"] is None
    assert Path(result["world_mcworld"]).is_file()
    assert not (Path(result["world_mcworld"]).parent / "world.zip").exists()
    assert result["metadata"]["java"] is None


def test_fallback_water_over_habitat_vegetation_survives_final_photo_matching(tmp_path):
    """A local functional polygon must clear the inherited photo-material family."""
    import geopandas as gpd
    from shapely.geometry import box

    dem = terrain(tmp_path / "dem.tif")
    photo = image_tif(tmp_path / "photo.tif", solid_rgb((180, 35, 110)))
    habitat = scalar(tmp_path / "habitat.tif", np.full((32, 32), 45))  # Published meadow/pasture group.
    water = tmp_path / "local-water.gpkg"
    x, y = BOUNDS[:2]
    gpd.GeoDataFrame({"name": ["User-assigned lake"]},
        geometry=[box(x, y + 16, x + 16, y + 32)], crs=2056).to_file(
            water, layer="local_water", driver="GPKG")
    result = process_project(config(paths={"dem": [str(dem)], "orthophoto": [str(photo)],
        "habitat": [habitat], "water": [str(water)]}), tmp_path / "data", tmp_path / "out")

    chunks = {(int(chunk["xPos"]), int(chunk["zPos"])): chunk
        for path in (Path(result["world_dir"]) / "region").glob("*.mca") for chunk in region_chunks(path)}
    assert block_at(chunks[-1, -1], -8, 16, -8) == "minecraft:water"
    assert block_at(chunks[0, 0], 8, 16, 8) != "minecraft:water"
    assert result["metadata"]["coloring"]["protected_columns"] == 256
    assert result["metadata"]["coloring"]["colored_terrain_columns"] == 768
