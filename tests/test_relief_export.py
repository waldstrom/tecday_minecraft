"""Regression tests for Swiss relief, compact foundations and the dual-edition path."""
import struct

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import MultiPolygon, Polygon, box

from geocraft import worldgen
from geocraft.export import export_worlds
from geocraft.minecraft import AIR, BEDROCK, GRASS, SNOW, STONE, VoxelExtras, WATER
from geocraft.processing import building_footprint, preview_relief, process_project, relief_transform
from test_bedrock import decode_subchunk, read_database_copy
from test_minecraft import block_at, region_chunks
from test_processing import config


@pytest.mark.parametrize("span,expected_base,expected_scale", [(20, 48, 1.), (310, 1, 1.), (1000, -56, .367)])
def test_relief_translates_before_scaling(span, expected_base, expected_scale):
    heights = np.array([1200, 1200 + span])
    low, base, scale = relief_transform(heights, 1, 1., 48, 40, 319, "auto")
    assert low == 1200 and base == expected_base and scale == pytest.approx(expected_scale)


def test_reported_failure_full_pipeline_preflight_and_strict_mode(tmp_path, monkeypatch):
    grid = np.broadcast_to(np.linspace(500, 821.48, 32, dtype=np.float32), (32, 32))
    dem = tmp_path / "alti.tif"
    with rasterio.open(dem, "w", driver="GTiff", width=32, height=32, count=1,
                       dtype="float32", crs=2056, transform=from_origin(2630000, 1268032, 1, 1)) as dst:
        dst.write(grid, 1)
    project = config(vertical_scale=1.2, terrain_depth=40, base_y=48, paths={"dem":[str(dem)]})
    actual = preview_relief(project)
    assert actual["height_range_m"] == pytest.approx(321.48, abs=.001)
    with pytest.raises(ValueError, match="Y=433"):
        process_project(dict(project, relief_mode="fixed", paths={**project["paths"], "orthophoto":["missing"]}),
                        tmp_path, tmp_path / "fixed")
    original = worldgen.fill_chunk
    calls = []
    def counted(cx, cz, *args):
        calls.append((cx, cz))
        return original(cx, cz, *args)
    monkeypatch.setattr(worldgen, "fill_chunk", counted)
    result = process_project(project, tmp_path, tmp_path / "auto")
    info = result["metadata"]
    assert actual["effective_vertical_scale"] == info["vertical_scale"] < 1.2
    assert actual["base_y"] == info["base_y"] == -56
    assert actual["surface_max_y"] == info["relief"]["surface_max_y"] <= 311
    assert info["bedrock"]["spawn"] == info["java"]["spawn"]
    assert len(calls) == len(set(calls)) == info["java"]["chunks"] == info["bedrock"]["chunks"]


def test_flat_lowland_ridge_cliff_and_lake_have_local_floors():
    heights = np.full((128, 128), 48, np.int16)
    heights[:, 64:] = 168
    depths = np.zeros_like(heights, np.uint8)
    depths[5:8, 5:8] = 25
    floors = worldgen.terrain_floors(heights, 40, depths)
    assert floors[64, 0] == 40
    assert floors[64, 127] == 160
    assert floors[64, 64] <= 47  # complete visible cliff
    assert floors[64, 65] == 128
    assert floors[6, 6] == floors[6, 4] == 21  # lake protected on both sides of shoreline
    surfaces = np.full_like(heights, GRASS, dtype=np.uint8)
    surfaces[depths > 0] = WATER
    extras = VoxelExtras(128, 128)
    detail = worldgen.DetailSettings(water_depths=depths, floors=floors)
    blocks = worldgen.fill_chunk(-4, -4, heights, surfaces, extras, 21, 16, 64, detail)
    assert blocks[21-16, 6, 6] == BEDROCK and blocks[20-16, 6, 6] == AIR
    assert blocks[48-16, 6, 6] == WATER
    assert blocks[48-16, 12, 12] == GRASS
    assert not worldgen.add_cave_entrance(extras, heights[:, :64], surfaces[:, :64],
        np.zeros((128, 64), bool), 40, floors=floors[:, :64])


def test_cave_dressing_never_repaints_functional_surface():
    heights = np.full((32, 32), 48, np.int16)
    surface = np.full((32, 32), STONE, np.uint8)
    detail = worldgen.DetailSettings()
    extras = VoxelExtras(32, 32)
    for cx in (-1, 0):
        for cz in (-1, 0):
            chunk = worldgen.fill_chunk(cx, cz, heights, surface, extras, 8, 0, 64, detail)
            assert (chunk[48] == STONE).all()


def test_dense_section_retains_air_writes_and_explicit_budget():
    extras = VoxelExtras(32, 32, max_blocks=600)
    for key in range(600):
        extras.set(key & 15, key >> 8, (key >> 4) & 15, STONE)
    extras.set(0, 0, 0, AIR)
    assert extras.count == 600
    chunk = extras.chunks[0, 0]
    keys, blocks = chunk.arrays()
    assert len(keys) == 600 and blocks[keys == 64 << 8].item() == AIR
    with pytest.raises(ValueError, match="Detailblöcke"):
        extras.set(0, 3, 0, STONE)
    assert len(chunk) == 600


def test_native_solid_projections_preserve_courtyard():
    outline = [(0, 0), (10, 0), (10, 10), (0, 10)]
    hole = [(4, 4), (6, 4), (6, 6), (4, 6)]
    def face(z):
        return Polygon([(x, y, z) for x, y in outline], [[(x, y, z) for x, y in hole]])
    wall = Polygon([(0,0,0), (10,0,0), (10,0,10), (0,0,10)])
    footprint = building_footprint(MultiPolygon([face(0), face(10), wall]))
    assert footprint.is_valid and footprint.area == 96
    assert not footprint.intersects(box(4.5, 4.5, 5.5, 5.5))


def test_high_alpine_fallback_and_exact_measured_altitudes():
    height = np.broadcast_to(np.arange(6, dtype=float) * 2 + 3000, (6, 6)).copy()
    assert (worldgen.relief_materials(height, 1) == STONE).all()
    assert (worldgen.relief_materials(height, 10) == SNOW).all()


def test_measured_structure_above_headroom_is_refitted(tmp_path):
    import geopandas as gpd
    from test_processing import dem
    tif, footprint = tmp_path / "base.tif", tmp_path / "tower.gpkg"
    dem(tif)
    gpd.GeoDataFrame({"height":[160]}, geometry=[box(2630008,1268008,2630016,1268016)],
                     crs=2056).to_file(footprint, layer="building", driver="GPKG")
    project = config(paths={"dem":[str(tif)], "buildings":[str(footprint)]}, max_height=100)
    result = process_project(project, tmp_path, tmp_path / "out")
    meta = result["metadata"]
    assert meta["relief"]["effective_vertical_scale"] < 1.
    assert result["features"]["building_triangles"] > 0
    assert meta["java"]["ceiling_y"] <= 111  # aligned 16³ section
    assert not list((tmp_path / "out").glob(".building-*"))

def test_section_boundary_plants_and_water_in_both_editions(tmp_path):
    from geocraft.bedrock import bedrock_block_state
    from geocraft.minecraft import KELP, KELP_PLANT, SEAGRASS, SHORT_GRASS
    heights = np.full((19, 33), 47, np.int16)
    surfaces = np.full(heights.shape, GRASS, np.uint8)
    extras = VoxelExtras(33, 19)
    patches = [(0, 48, -1, SEAGRASS), (0, 48, 0, KELP_PLANT), (0, 49, 0, KELP)]
    for x, y, z, block in patches:
        extras.set(x, y, z, block)
    floors = worldgen.terrain_floors(heights, 40)
    detail = worldgen.DetailSettings(floors=floors)
    java, bed = tmp_path / "java", tmp_path / "bed"
    export_worlds(java, bed, "Flussufer", heights, surfaces, extras, 40, detail, "survival")
    chunks = {(int(c["xPos"]), int(c["zPos"])): c for path in (java / "region").glob("*.mca")
              for c in region_chunks(path)}
    db = read_database_copy(bed / "db", tmp_path / "check")
    x, z = next((x, z) for z in range(-8, 9) for x in range(-16, 17)
                if x != 0 and worldgen.hash2(x, z) % 7 == 0 and not (worldgen.hash2(x, z) & 32))
    patches.extend([(x, 48, z, SHORT_GRASS), (17, 47, -8, AIR), (16, 39, 9, BEDROCK)])
    for x, y, z, block in patches:
        assert block_at(chunks[x // 16, z // 16], x, y, z) == "minecraft:" + worldgen.PALETTE[block][0]
        data = db[struct.pack("<ii", x // 16, z // 16) + b"/" + struct.pack("b", y // 16)]
        _, ids, palette = decode_subchunk(data)
        assert str(palette[ids[y % 16, z % 16, x % 16]]["name"]) == bedrock_block_state(block)["name"][1]
        if block in (SEAGRASS, KELP, KELP_PLANT):
            _, wet_ids, wet_palette = decode_subchunk(data, layer=1)
            assert str(wet_palette[wet_ids[y % 16, z % 16, x % 16]]["name"]) == "minecraft:water"
            assert str(wet_palette[wet_ids[y % 16, z % 16, 1]]["name"]) == "minecraft:air"

def test_aerial_color_cache_matches_direct_queries_and_nodata():
    from geocraft.orthophoto import match_materials
    rng = np.random.default_rng(10)
    colors = rng.integers(0, 256, (1, 65, 3), dtype=np.uint8)
    rgb = np.tile(colors, (1024, 16, 1))
    valid = np.ones(rgb.shape[:2], dtype=bool)
    valid[::31, ::7] = False
    expected, expected_distance = match_materials(colors)
    actual, distance = match_materials(rgb, valid)
    assert np.array_equal(actual[valid], np.tile(expected, (1024, 16))[valid])
    assert np.array_equal(distance[valid], np.tile(expected_distance, (1024, 16))[valid])
    assert np.isnan(distance[~valid]).all()

def test_swissbuildings_body_and_surveyed_roof_overhang_are_distinct():
    from collections import Counter
    from geocraft.processing import _add_building, _gdb_layer_order
    layers = ["Roof_solid", "Building_solid", "Roof", "Floor", "Wall"]
    assert _gdb_layer_order(layers, "buildings", False) == [1, 2]
    assert _gdb_layer_order(layers, "buildings", True) == [1]
    assert _gdb_layer_order(layers[:2], "buildings", False) == [1, 0]
    roof = Polygon([(1, 1, 8), (9, 1, 10), (9, 9, 10), (1, 9, 8)])
    extras, counts = VoxelExtras(16, 16), Counter()
    n = _add_building({"geometry":roof, "layer":"Roof", "properties":{}},
                      extras, np.zeros((16, 16)), (0, 0, 16, 16), 1, 0, 48, 1, [], None,
                      facade_details=True, decorations=counts, terrain_depth=40)
    assert n == 2 and extras.count > 50 and not counts
    assert all((chunk.low_key >> 8) - 64 >= 56 for chunk in extras.chunks.values())
