"""Regression coverage for GeoCraft's reproducible Swiss Adventure worlds."""
import gzip
import io
import json
import zipfile

import numpy as np
import pytest
from PIL import Image
import nbtlib
from shapely.geometry import LineString, Polygon

from geocraft.architecture import decorate_footprint, decorate_vertical_wall, infer_building
from geocraft.bedrock import _chunk_blocks, write_bedrock_level
from geocraft.minecraft import (
    AIR, BOOKSHELF, COBBLE, DEEPSLATE_DIAMOND_ORE, DIAMOND_ORE,
    GLASS, GRASS, IRON_ORE, KELP, KELP_PLANT, PALETTE, SEAGRASS, SEA_LANTERN,
    STONE_BRICKS, VoxelExtras, WATER, write_level,
)
from geocraft.models import ProjectSettings
from geocraft.processing import _add_bridge, _tree
from geocraft.rtx import TEXTURES, build_rtx_pack, package_mcpack
from geocraft.semantics import classify_feature
from geocraft.worldgen import DetailSettings, fill_chunk, water_depth_grid, world_floor


def extra_at(extras, x, y, z):
    key = ((y + 64) << 8) | ((z & 15) << 4) | (x & 15)
    return extras.chunks.get((x // 16, z // 16), {}).get(key)


def test_huge_world_is_available_but_4097_cells_are_rejected():
    bbox = [2600000, 1200000, 2604096, 1204096]
    settings = ProjectSettings(bbox_lv95=bbox, resolution=1)
    assert settings.detail_mode == "adventure"
    assert settings.terrain_depth == 40
    assert settings.export_formats == ["bedrock", "java"]
    with pytest.raises(ValueError, match="4096"):
        ProjectSettings(bbox_lv95=[*bbox[:2], bbox[2] + 1, bbox[3]], resolution=1)
    with pytest.raises(ValueError, match="RTX"):
        ProjectSettings(bbox_lv95=bbox, export_formats=["java"], rtx_export=True)


def test_water_depth_uses_distance_from_shore_and_optional_bathymetry():
    grid = np.full((24, 24), GRASS, dtype=np.uint8)
    grid[3:21, 3:21] = WATER
    depth = water_depth_grid(grid)
    assert depth[0, 0] == 0
    assert depth[3, 3] < depth[12, 12] <= 32
    measured = np.full((24, 24), np.nan)
    measured[12, 12] = 23
    with_bathy = water_depth_grid(grid, bathymetry_depths=measured)
    assert with_bathy[12, 12] == 23
    assert with_bathy[5, 5] == depth[5, 5]


def test_underwater_has_actual_water_column_and_mineral_seabed():
    heights = np.full((16, 16), 55, dtype=np.int16)
    surfaces = np.full((16, 16), GRASS, dtype=np.uint8)
    surfaces[3:13, 3:13] = WATER
    depths = water_depth_grid(surfaces)
    extras = VoxelExtras(16, 16)
    detail = DetailSettings(mode="adventure", water_depths=depths,
                            forest_mask=np.zeros_like(surfaces, bool),
                            exclusion_mask=np.zeros_like(surfaces, bool))
    floor = world_floor(heights, surfaces, 40, detail)
    floor_aligned = floor // 16 * 16
    first = fill_chunk(-1, -1, heights, surfaces, extras, floor, floor_aligned, 80, detail)
    second = _chunk_blocks(-1, -1, heights, surfaces, extras, floor, floor_aligned, 80, detail)
    assert np.array_equal(first, second)
    x, z = 5, 5
    top = 55 - floor_aligned
    bottom = top - int(depths[z, x])
    assert depths[z, x] >= 5
    assert first[top, z + 8, x + 8] == WATER
    assert first[bottom, z + 8, x + 8] in {
        next(i for i, (name, _, _) in enumerate(PALETTE) if name == "sand"),
        next(i for i, (name, _, _) in enumerate(PALETTE) if name == "gravel"),
        next(i for i, (name, _, _) in enumerate(PALETTE) if name == "clay"),
        SEA_LANTERN,
        next(i for i, (name, _, _) in enumerate(PALETTE) if name == "moss_block"),
    }
    assert first[bottom + 1, z + 8, x + 8] in {WATER, SEAGRASS, KELP, KELP_PLANT}


def test_forest_crowns_are_seeded_diverse_and_chm_sized():
    a = VoxelExtras(64, 64)
    b = VoxelExtras(64, 64)
    _tree(a, 12, 13, 60, 1, 1, height_m=19, seed=1234)
    _tree(b, 12, 13, 60, 1, 1, height_m=19, seed=1234)
    assert a.chunks == b.chunks
    c = VoxelExtras(64, 64)
    _tree(c, 12, 13, 60, 1, 1, height_m=19, seed=91832)
    assert a.chunks != c.chunks
    assert any(value != AIR for chunk in a.chunks.values() for value in chunk.values())
    short = VoxelExtras(64, 64)
    _tree(short, 12, 13, 60, 1, 1, height_m=5, seed=1234)
    assert short.count < a.count


def test_facade_grammar_responds_to_footprint_and_height():
    assert infer_building(18, 3).archetype == "chalet"
    assert infer_building(110, 9).archetype == "house"
    assert infer_building(800, 8).archetype == "workshop"
    assert infer_building(500, 32).archetype == "tower"
    assert infer_building(100, 13, "TLM Sakralbau").archetype == "chapel"
    extras = VoxelExtras(32, 32)
    mask = np.ones((12, 14), dtype=bool)
    stats = decorate_footprint(extras, (slice(4, 16), slice(4, 18), mask), 48, 60,
                               infer_building(130, 12), seed=62)
    assert stats["windows"] >= 4
    assert stats["doors"] == 1 and stats["rooms"] > 0
    assert stats["stairs"] >= 4
    values = {value for chunk in extras.chunks.values() for value in chunk.values()}
    assert {GLASS, AIR, BOOKSHELF} <= values


def test_small_building_has_reachable_underground_cellar():
    extras = VoxelExtras(32, 32)
    stats = decorate_footprint(extras, (slice(4, 16), slice(4, 18),
            np.ones((12, 14), dtype=bool)), 48, 61, infer_building(130, 13),
            terrain_depth=40)
    assert stats["cellars"] == 1
    # First descending step behind the south-facing entrance.
    assert extra_at(extras, -5, 47, -2) == STONE_BRICKS
    assert extra_at(extras, -5, 48, -2) == AIR
    assert SEA_LANTERN in {value for chunk in extras.chunks.values() for value in chunk.values()}


def test_seeded_mineable_ores_generate_only_inside_rock():
    heights = np.full((64, 64), 77, dtype=np.int16)
    surface = np.full((64, 64), GRASS, dtype=np.uint8)
    extras = VoxelExtras(64, 64)
    detail = DetailSettings(mode="adventure", seed=1234)
    floor = world_floor(heights, surface, 48, detail)
    y0 = floor // 16 * 16
    ore_ids = {IRON_ORE, DIAMOND_ORE, DEEPSLATE_DIAMOND_ORE,
               next(i for i, (name, _, _) in enumerate(PALETTE) if name == "coal_ore")}
    found = set()
    for cz in range(-2, 2):
        for cx in range(-2, 2):
            generated = fill_chunk(cx, cz, heights, surface, extras, floor, y0, 96, detail)
            assert np.array_equal(generated, fill_chunk(cx, cz, heights, surface, extras,
                                                         floor, y0, 96, detail))
            found.update(np.unique(generated).tolist())
    assert found & ore_ids
    classic = DetailSettings(mode="classic", seed=1234)
    assert not set(np.unique(fill_chunk(-1, -1, heights, surface, extras, floor,
                                        y0, 96, classic)).tolist()) & ore_ids


def test_survival_levels_enable_gameplay_in_both_editions(tmp_path):
    java = tmp_path / "java"
    java.mkdir()
    write_level(java, "Survival", (0, 80, 0), game_mode="survival")
    with gzip.open(java / "level.dat", "rb") as file:
        parsed = nbtlib.File.parse(file)
    settings = parsed["Data"]
    assert int(settings["GameType"]) == 0
    assert int(settings["Difficulty"]) == 1
    assert str(settings["GameRules"]["doMobSpawning"]) == "true"
    assert str(settings["GameRules"]["randomTickSpeed"]) == "3"
    bedrock = tmp_path / "bedrock"
    bedrock.mkdir()
    write_bedrock_level(bedrock, "Survival", (0, 80, 0), game_mode="survival")
    level = (bedrock / "level.dat").read_bytes()
    b = nbtlib.File.parse(io.BytesIO(level[8:]), byteorder="little")
    assert int(b["GameType"]) == 0
    assert int(b["Difficulty"]) == 1
    assert int(b["spawnMobs"]) == 1
    assert int(b["randomtickspeed"]) == 3


def test_facade_windows_on_measured_vertical_wall():
    extras = VoxelExtras(64, 64)
    bounds = (2600000, 1200000, 2600064, 1200064)
    wall = Polygon([(2600005, 1200030, 410), (2600025, 1200030, 410),
                    (2600025, 1200030, 422), (2600005, 1200030, 422)])
    panes = decorate_vertical_wall(extras, wall, bounds, 1, 400, 48, 1,
                                   infer_building(150, 12))
    assert panes >= 4
    assert GLASS in {value for chunk in extras.chunks.values() for value in chunk.values()}


def test_2d_tlm_bridge_keeps_water_below_and_supports_a_rail_deck():
    bounds = (2600000, 1200000, 2600064, 1200064)
    h = np.full((64, 64), 48, dtype=np.int16)
    s = np.full((64, 64), GRASS, dtype=np.uint8)
    s[:, 24:41] = WATER
    segment = LineString([(2600010, 1200032), (2600054, 1200032)])
    extras = VoxelExtras(64, 64)
    rule = classify_feature("TLM_STRASSE", {"OBJEKTART": 8, "KUNSTBAUTE": 200})
    assert rule.class_name == "road_bridge" and rule.preserve_z
    count = _add_bridge({"geometry": segment}, rule, extras, h, s, bounds, 1, 400, 48, 1, None)
    assert count >= 30 and s[32, 32] == WATER
    assert extra_at(extras, 0, 52, 0) == COBBLE
    assert extra_at(extras, 0, 53, 0) == AIR
    assert extra_at(extras, 0, 51, 0) == STONE_BRICKS


def test_rtx_resource_pack_is_embedded_and_valid_png(tmp_path):
    world = tmp_path / "world"
    world.mkdir()
    (world / "level.dat").write_bytes(b"Bedrock test placeholder")
    result = build_rtx_pack(world, seed=42)
    pack_dir = world / "resource_packs" / "GeoCraft-RTX-PBR"
    manifest = json.loads((pack_dir / "manifest.json").read_text())
    assert {"pbr", "raytraced"} <= set(manifest["capabilities"])
    links = json.loads((world / "world_resource_packs.json").read_text())
    assert links[0]["pack_id"] == result["pack_id"]
    assert len(list((pack_dir / "textures/blocks").glob("*.texture_set.json"))) == len(TEXTURES)
    for item in (pack_dir / "textures/blocks").glob("*.png"):
        with Image.open(item) as image:
            image.verify()
    pack_path = package_mcpack(pack_dir, tmp_path / "rtx.mcpack")
    with zipfile.ZipFile(pack_path) as archive:
        assert "manifest.json" in archive.namelist()
        assert archive.testzip() is None


def test_narrow_diagonal_bridge_lights_are_flush_and_leave_track_clear():
    bounds = (0, 0, 64, 64)
    heights = np.full((64, 64), 48, dtype=np.int16)
    surfaces = np.full_like(heights, WATER, dtype=np.uint8)
    # This diagonal has a constant x+z in the world grid.
    segment = LineString([(12, 12), (50, 50)])
    rule = classify_feature("TLM_EISENBAHN", {"OBJEKTART": "Normalspur", "KUNSTBAUTE": 200})
    extras = VoxelExtras(64, 64)
    _add_bridge({"geometry": segment}, rule, extras, heights, surfaces, bounds, 1, 400, 48, 1,
                None, detail=4)
    lights = [(key >> 8) - 64 for chunk in extras.chunks.values() for key, v in chunk.items()
              if v == SEA_LANTERN]
    assert len(lights) > 2 and set(lights) == {52}
