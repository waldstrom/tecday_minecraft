"""Keep mapped rivers open in real serialized chunks and protect their beds."""
import json
import struct
from pathlib import Path

import numpy as np
import pytest
from shapely.geometry import LineString, Point, Polygon, box, mapping, shape

from geocraft import minecraft as mc, osm
from geocraft.passages import apply_plan, draw_tunnels
from geocraft.processing import process_project
from geocraft.semantics import classify_feature
from geocraft.workflow import prepare_semantic_sources
from test_minecraft import block_at, region_chunks
from test_processing import config, dem


def element(kind, geometry, **properties):
    return {"geometry": geometry, "properties": dict(properties, _osm_kind=kind, _semantic_source=osm.SOURCE)}


def test_split_multipolygon_assembled_before_clipping_preserves_island():
    def coords(points):
        return [dict(zip(("lon", "lat"), osm.TO_WGS.transform(x, y))) for x, y in points]

    bounds = config()["bbox_lv95"]
    outside = list(box(2629990, 1267990, 2630042, 1268042).exterior.coords)
    island = box(2630010, 1268010, 2630015, 1268015)
    members = [{"type": "way", "role": role, "geometry": coords(ring)}
               for role, ring in (("outer", outside[:3]), ("outer", outside[2:]), ("inner", island.exterior.coords))]
    item = dict(type="relation", id=11, tags={"type": "multipolygon", "natural": "water"}, members=members)
    features, skipped = osm.features_from_elements([item], bounds)
    water = shape(features[0]["geometry"])
    assert not skipped and water.area == pytest.approx(32 ** 2 - 25, abs=.005)
    assert not water.covers(island.centroid) and water.covers(Point(2630001, 1268001))
    incomplete = dict(item, members=members[1:])
    assert osm.features_from_elements([incomplete], bounds) == ([], {"surface_water": 1})


@pytest.mark.parametrize("mode", ["classic", "adventure"])
@pytest.mark.parametrize("edition", ["java", "bedrock"])
def test_river_is_water_beneath_crossing_even_on_dark_imagery(tmp_path, mode, edition):
    import rasterio
    from rasterio.transform import from_origin

    terrain, photo = tmp_path / "dem.tif", tmp_path / "dark.tif"
    dem(terrain)
    with rasterio.open(photo, "w", driver="GTiff", width=32, height=32, count=3,
                       dtype="uint8", crs="EPSG:2056", transform=from_origin(2630000, 1268032, 1, 1)) as ds:
        ds.write(np.full((3, 32, 32), 52, "uint8"))
    west, south = 2630000, 1268000
    river = Polygon(box(west + 4, south, west + 25, south + 32).exterior.coords,
                    [box(west + 7, south + 6, west + 11, south + 11).exterior.coords])
    crossing = LineString([(west + 1, south + 18.5), (west + 30, south + 18.5)])
    dry = LineString([(west + 28, south + 3), (west + 28, south + 12)])
    features = [element("surface_water", river), element("road_bridge", crossing, width="2"),
                element("road_bridge", dry, width="2")]
    path = tmp_path / "features.json"
    path.write_text(json.dumps({"features": [dict(f, geometry=mapping(f["geometry"])) for f in features]}))
    source = {"id": osm.SOURCE, "status": "available"}
    project = config(paths={"dem": [str(terrain)], "orthophoto": [str(photo)]},
                     semantic_sources=[osm.SOURCE], semantic_data=dict(path=str(path), sources=[source]),
                     color_mode="orthophoto", detail_mode=mode)
    result = process_project(project, tmp_path / "data", tmp_path / "out")
    assert result["metadata"]["procedural"]["osm_water_columns"] == 21 * 32 - 4 * 5
    assert result["features"]["bridge_spans"] == 1
    world = Path(result["world_dir"])
    if edition == "java":
        chunks = {(int(c["xPos"]), int(c["zPos"])): c
                  for f in (world / "region").glob("*.mca") for c in region_chunks(f)}

        def at(col, row, y):
            x, z = col - 16, row - 16
            return block_at(chunks[x // 16, z // 16], x, y, z)
    else:
        from test_bedrock import decode_subchunk, read_database_copy
        database = read_database_copy(next(world.parent.glob("*-Bedrock/db")), tmp_path / "native-db")

        def at(col, row, y):
            x, z = col - 16, row - 16
            key = struct.pack("<ii", x // 16, z // 16) + b"/" + struct.pack("b", y // 16)
            _, blocks, palette = decode_subchunk(database[key])
            return str(palette[blocks[y % 16, z % 16, x % 16]]["name"])

    # A full water block, several blocks of river depth, and dry land on the island.
    for row in [3, 13, 27]:
        assert at(16, row, 20) == at(16, row, 19) == "minecraft:water"
    assert at(8, 23, 18) != "minecraft:water"
    assert at(16, 13, 21) == "minecraft:air"
    assert "minecraft:cobblestone" in {at(16, 13, y) for y in range(22, 32)}


def overlay(extras, col, row, y):
    x, z = col + extras.x0, row + extras.z0
    chunk = extras.chunks.get((x // 16, z // 16), {})
    return chunk.get(((y - mc.MIN_Y) << 8) | ((z & 15) << 4) | (x & 15))


@pytest.mark.parametrize(("kind", "floor", "inside"), [
    ("road_tunnel", mc.COBBLE, mc.AIR), ("rail_tunnel", mc.GRAVEL, mc.RAIL_EW),
    ("culvert", mc.STONE_BRICKS, mc.WATER)])
def test_tunnel_keeps_bed_cover_and_buried_segment_joint(kind, floor, inside):
    routes = [element(kind, LineString([(a, 20), (b, 20)]), width="3")
              for a, b in ((2, 20), (20, 38))]
    rules = [(f, classify_feature("OSM", f["properties"])) for f in routes]
    heights = np.full((40, 40), 55)
    surfaces = np.full_like(heights, mc.GRASS)
    surfaces[:, 12:16] = mc.WATER
    extras = mc.VoxelExtras(40, 40)
    counts = draw_tunnels(rules, extras, heights, surfaces, np.full_like(heights, 6), (0, 0, 40, 40),
                          1, 0, 0, 1, None)
    assert counts[kind] == 2
    for col in (14, 20):
        floors = [y for y in range(20, 53) if overlay(extras, col, 20, y) == floor and
                  overlay(extras, col, 20, y + 1) == inside]
        assert floors and overlay(extras, col, 20, floors[0] + 2) == mc.AIR
        assert all(overlay(extras, col, 20, y) is None for y in range(49 if col == 14 else 54, 56))


def test_room_plan_keeps_shell_and_only_carves_matching_storey():
    extras = mc.VoxelExtras(16, 16)
    mask = np.ones((12, 12), dtype=bool)
    room = element("indoor_room", box(2, 2, 10, 12), level="1")
    door = element("indoor_door", Point(9.5, 7.5), level="1")
    skipped = element("indoor_room", box(6, 2, 11, 7), level="6")
    counts = apply_plan([room, door, skipped], (slice(2, 14), slice(2, 14), mask),
                        20, 32, extras, (0, 0, 16, 16), 1, 3)
    assert counts == {"indoor_room": 1, "indoor_door": 1}
    assert overlay(extras, 2, 8, 24) is None
    assert overlay(extras, 6, 8, 24) == mc.AIR
    assert overlay(extras, 9, 8, 24) == mc.AIR
    assert overlay(extras, 9, 6, 24) == mc.STONE_BRICKS
    assert overlay(extras, 6, 8, 21) is None


def test_refresh_failure_keeps_water_snapshot_and_offline_reuse(tmp_path, monkeypatch):
    project = config(semantic_sources=[osm.SOURCE])
    result = {"features": {"features": [element("surface_water", mapping(box(*project["bbox_lv95"])))]},
              "sources": [{"id": osm.SOURCE, "title": "OSM", "status": "available", "fetched_at": "yesterday"}],
              "warnings": []}
    monkeypatch.setattr("geocraft.semantic_sources.fetch_semantic_features", lambda *a, **k: result)
    first = prepare_semantic_sources(project, tmp_path)
    failure = {"features": {"features": []}, "sources": [{"id": osm.SOURCE, "title": "OSM", "status": "unavailable"}],
               "warnings": ["offline"]}
    monkeypatch.setattr("geocraft.semantic_sources.fetch_semantic_features", lambda *a, **k: failure)
    fallback = prepare_semantic_sources(project, tmp_path, reuse_local=False)
    assert fallback["path"] == first["path"] and fallback["feature_count"] == 1
    assert fallback["sources"][0]["fetched_at"] == "yesterday"
    assert "yesterday" in fallback["warnings"][-1]
    assert prepare_semantic_sources(project, tmp_path)["reused"]


def test_overlapping_tiles_use_one_full_element_and_cover_large_aoi(monkeypatch):
    bounds = [2630000, 1268000, 2639000, 1269000]
    tiles = []
    lake = box(*bounds)
    way = dict(type="way", id=7, tags={"natural": "water"},
               geometry=[dict(zip(("lon", "lat"), osm.TO_WGS.transform(x, y))) for x, y in lake.buffer(1, join_style="mitre").exterior.coords])

    def download(tile, cancelled):
        tiles.append(tile)
        return {"elements": [way]}, "test endpoint"

    monkeypatch.setattr(osm, "_request_tile", download)
    features, receipt, warnings = osm.fetch(bounds, lambda: False)
    assert len(tiles) == receipt["queries"] == 2 and tiles[0][2] == tiles[1][0]
    assert not warnings and len(features) == 1
    assert shape(features[0]["geometry"]).area == pytest.approx(lake.area, abs=.01)


@pytest.mark.parametrize(("label", "area", "height", "spacing"), [
    ("Haus", 150, 14, 4), ("Werkstatt", 600, 12, 5), ("Kapelle", 150, 19, 6)])
def test_mapped_upper_rooms_share_floors_and_stair_headroom(label, area, height, spacing):
    from geocraft.architecture import decorate_footprint, infer_building

    grammar = infer_building(area, height, label)
    assert grammar.floor_height == spacing
    extras = mc.VoxelExtras(18, 18)
    window = (slice(1, 17), slice(1, 17), np.ones((16, 16), dtype=bool))
    room = element("indoor_room", box(1, 1, 16, 17), level="2")
    ground = 10
    counts = decorate_footprint(extras, window, ground, ground + 4 * spacing, grammar,
                                mapped_layout=[room], bounds=(0, 0, 18, 18), resolution=1)
    upper = ground + 2 * spacing
    assert counts["indoor_room"] == 1 and counts["stairs"] >= 2 * spacing
    assert overlay(extras, 8, 8, upper) == mc.SPRUCE_PLANKS
    assert overlay(extras, 8, 8, upper + 1) == mc.AIR
    assert overlay(extras, 8, 8, upper + spacing) == mc.SPRUCE_PLANKS
    # Two flights arrive and depart on the mapped floor; keep two blocks of headroom.
    for level in (upper - spacing, upper):
        for step in range(spacing):
            y, col, row = level + step + 1, 2, 2 + step
            assert [overlay(extras, col, row, y + dy) for dy in (0, 1, 2)] == [
                mc.STONE_BRICKS, mc.AIR, mc.AIR]


def test_low_river_tunnel_retries_and_exports_all_floor_columns(tmp_path):
    import rasterio
    from rasterio.transform import from_origin

    terrain = tmp_path / "valley.tif"
    values = np.full((32, 32), 400, dtype="float32")
    values[:, 29:] = 810
    with rasterio.open(terrain, "w", driver="GTiff", width=32, height=32, count=1, dtype="float32",
                       crs="EPSG:2056", transform=from_origin(2630000, 1268032, 1, 1)) as ds:
        ds.write(values, 1)
    west, south = 2630000, 1268000
    features = [element("surface_water", box(west+4, south, west+24, south+32)),
                element("road_tunnel", LineString([(west+2.5, south+16.5), (west+26.5, south+16.5)]), width=2)]
    cache = tmp_path / "water.json"
    cache.write_text(json.dumps({"features": [dict(f, geometry=mapping(f["geometry"])) for f in features]}))
    steps = []
    result = process_project(config(paths={"dem":[str(terrain)]}, terrain_depth=40, detail_mode="adventure",
        semantic_data={"path":str(cache)}), tmp_path/"data", tmp_path/"out", lambda progress, text: steps.append(text))
    assert any("an die gemessenen Bauwerkshöhen" in s for s in steps)
    assert result["features"]["road_tunnel"] == 1
    chunks = {(int(c["xPos"]), int(c["zPos"])): c for f in (Path(result["world_dir"])/"region").glob("*.mca")
              for c in region_chunks(f)}
    surface = result["metadata"]["base_y"]
    for col in range(4,24):
        x, z = col-16, -1
        chunk = chunks[x//16, z//16]
        assert block_at(chunk,x,surface,z) == "minecraft:water"
        assert any(block_at(chunk,x,y,z)=="minecraft:cobblestone"
                   and block_at(chunk,x,y+1,z)=="minecraft:air" and block_at(chunk,x,y+2,z)=="minecraft:air"
                   for y in range(mc.MIN_Y+1, surface))
