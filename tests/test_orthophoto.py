"""Georeferenced fixture and independent Minecraft roundtrip regression tests."""
import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from PIL import Image
from rasterio.enums import ColorInterp
from rasterio.transform import from_origin
from rasterio.warp import transform_bounds

from geocraft.minecraft import PALETTE, PHOTO_PALETTES, GRASS, WATER, BEDROCK
from geocraft.orthophoto import match_materials, read_orthophoto, rgb_to_lab
from geocraft.processing import _read_dem, _class_name, _matches_layer, process_project


BOUNDS = (2630000, 1268000, 2630032, 1268032)


def image_tif(path, rgb, *, origin=None, resolution=1, crs=2056, alpha=False,
              mask=None, nodata=None):
    values = np.asarray(rgb)
    options = {"photometric": "RGB", "ALPHA": "YES" if alpha else "NO"} if values.shape[0] >= 3 else {}
    with rasterio.open(path, "w", driver="GTiff", height=values.shape[1], width=values.shape[2],
                       count=values.shape[0], dtype=str(values.dtype), crs=crs,
                       transform=from_origin(*(origin or (BOUNDS[0], BOUNDS[3])), resolution, resolution),
                       nodata=nodata, **options) as dst:
        dst.write(values)
        if values.shape[0] == 4:
            dst.colorinterp = (ColorInterp.red, ColorInterp.green, ColorInterp.blue,
                               ColorInterp.alpha if alpha else ColorInterp.undefined)
        if mask is not None:
            dst.write_mask(mask)
    return path


def solid_rgb(rgb, size=32):
    return np.broadcast_to(np.asarray(rgb, dtype=np.uint8)[:, None, None], (3, size, size)).copy()


def terrain(path, values=None):
    values = np.full((32, 32), 350, dtype=np.float32) if values is None else np.asarray(values, dtype=np.float32)
    return image_tif(path, values[None], nodata=-9999)


def config(**updates):
    value = {"name": "Photoworld", "bbox_lv95": BOUNDS, "resolution": 1,
             "vertical_scale": 1, "base_y": 16, "terrain_depth": 10,
             "color_mode": "orthophoto", "material_palette": "balanced"}
    value.update(updates)
    return value


def read(paths, warnings=None, **kwargs):
    return read_orthophoto(paths, BOUNDS, 1, (32, 32), warnings if warnings is not None else [], **kwargs)


def test_north_west_orientation_and_valid_black_pixels(tmp_path):
    rgb = solid_rgb((0, 0, 0))
    rgb[:, 0, 0] = (255, 0, 0)
    rgb[:, 0, -1] = (0, 255, 0)
    rgb[:, -1, 0] = (0, 0, 255)
    grid = read([image_tif(tmp_path / "photo.tif", rgb)])
    assert grid.valid.all()
    assert tuple(grid.rgb[0, 0]) == (255, 0, 0)
    assert tuple(grid.rgb[0, -1]) == (0, 255, 0)
    assert tuple(grid.rgb[-1, 0]) == (0, 0, 255)
    assert tuple(grid.rgb[16, 16]) == (0, 0, 0)


def test_partial_coverage_internal_mask_and_zero_coverage_are_explicit(tmp_path):
    mask = np.full((16, 16), 255, dtype=np.uint8)
    mask[:4] = 0
    path = image_tif(tmp_path / "partial.tif", solid_rgb((42, 81, 33), 16), mask=mask)
    warnings = []
    grid = read([path], warnings)
    assert grid.valid.sum() == 12 * 16
    assert not grid.valid[:4].any()
    assert not grid.valid[:, 16:].any()
    assert any("18.8%" in message for message in warnings)
    outside = image_tif(tmp_path / "outside.tif", solid_rgb((5, 6, 7)), origin=(2500000, 1200000))
    warnings = []
    assert not read([outside], warnings).valid.any()
    assert any("Keine gültige Orthofoto-Abdeckung" in message for message in warnings)


def test_alpha_is_honored_but_fourth_nir_band_is_ignored(tmp_path):
    bands = np.concatenate([solid_rgb((20, 100, 30)), np.zeros((1, 32, 32), dtype=np.uint8)])
    nir = read([image_tif(tmp_path / "rgbn.tif", bands)])
    assert nir.valid.all()
    assert nir.sources[0]["ignored_bands"] == [4]
    bands[3, :, :16] = 255
    rgba = read([image_tif(tmp_path / "rgba.tif", bands, alpha=True)])
    assert rgba.valid[:, :16].all()
    assert not rgba.valid[:, 16:].any()
    assert tuple(rgba.rgb[4, 5]) == (20, 100, 30)


def test_declared_nodata_not_used_as_a_color(tmp_path):
    rgb = solid_rgb((40, 80, 40))
    rgb[:, :8, :] = 255
    grid = read([image_tif(tmp_path / "nodata.tif", rgb, nodata=255)])
    assert not grid.valid[:8].any()
    assert grid.valid[8:].all()


def test_rgb_values_are_averaged_to_block_footprint_without_contrast_stretch(tmp_path):
    rgb = solid_rgb((0, 0, 0))
    rgb[:, :, ::2] = 200
    path = image_tif(tmp_path / "average.tif", rgb)
    grid = read_orthophoto([path], BOUNDS, 2, (16, 16), [])
    assert grid.valid.all()
    assert np.all(grid.rgb == 100)


def test_other_crs_is_reprojected_to_same_lv95_grid(tmp_path):
    from rasterio.transform import from_bounds
    extents = transform_bounds(2056, 3857, *BOUNDS)
    path = tmp_path / "mercator.tif"
    with rasterio.open(path, "w", driver="GTiff", height=64, width=64, count=3,
                       dtype="uint8", crs=3857, transform=from_bounds(*extents, 64, 64)) as dst:
        dst.write(solid_rgb((170, 80, 60), 64))
    grid = read([path])
    assert grid.valid.mean() > .95
    assert np.all(grid.rgb[grid.valid] == (170, 80, 60))


def test_newer_valid_pixels_win_independent_of_input_order_and_year_filter(tmp_path):
    old = image_tif(tmp_path / "swissimage_2022_2630-1268_0.1_2056.tif", solid_rgb((50, 100, 50)))
    mask = np.full((32, 32), 255, dtype=np.uint8)
    mask[:, 16:] = 0
    new = image_tif(tmp_path / "swissimage_2025_2630-1268_0.1_2056.tif", solid_rgb((200, 80, 50)), mask=mask)
    grid = read([new, old])
    assert np.all(grid.rgb[:, :16] == (200, 80, 50))
    assert np.all(grid.rgb[:, 16:] == (50, 100, 50))
    assert grid.metadata()["acquisition_years"] == [2022, 2025]
    cutoff = read([new, old], year_cutoff=2023)
    assert np.all(cutoff.rgb == (50, 100, 50))
    assert len(cutoff.excluded_sources) == 1
    assert cutoff.metadata()["acquisition_years"] == [2022]


def test_catalog_receipt_dates_take_precedence_over_filenames(tmp_path):
    a = image_tif(tmp_path / "a.tif", solid_rgb((90, 100, 40)))
    b = image_tif(tmp_path / "b.tif", solid_rgb((180, 60, 20)))
    manifest = tmp_path / "download-manifest.json"
    manifest.write_text(json.dumps({"files": [
        {"local_path": str(a), "datetime": "2026-01-01T00:00:00Z", "collection": "ch.swisstopo.swissimage-dop10"},
        {"local_path": str(b), "datetime": "2024-01-01T00:00:00Z"}]}))
    grid = read([a, b], manifest_path=manifest)
    assert np.all(grid.rgb == (90, 100, 40))
    assert grid.metadata()["acquisition_years"] == [2026]
    assert grid.metadata()["season"] == "not_verified"


def test_palette_matching_is_perceptual_opaque_stable_and_exportable(tmp_path):
    from test_minecraft import region_chunks, block_at
    from geocraft.minecraft import VoxelExtras, write_world
    indexes = PHOTO_PALETTES["balanced"]
    forbidden = ("leaves", "glass", "powder")
    assert len(PALETTE) <= 256
    assert all(not any(word in PALETTE[i][0] for word in forbidden) for i in indexes)
    assert not {"water", "air", "lava", "sand", "gravel", "grass_block"} & {PALETTE[i][0] for i in indexes}
    rgb = np.asarray([PALETTE[i][2] for i in indexes[:64]], dtype=np.uint8).reshape(8, 8, 3)
    materials, error = match_materials(rgb)
    assert np.all(error < 1e-6)
    assert np.all(rgb_to_lab(np.zeros((1, 3))) == 0)
    assert rgb_to_lab(np.full((1, 3), 255))[0, 0] == pytest.approx(100, abs=1e-4)
    write_world(tmp_path / "world", "palette", np.full((8, 8), 16), materials, VoxelExtras(8, 8))
    chunks = {(int(c["xPos"]), int(c["zPos"])): c
              for p in (tmp_path / "world" / "region").glob("*.mca") for c in region_chunks(p)}
    assert block_at(chunks[-1, -1], -4, 16, -4) == "minecraft:" + PALETTE[int(materials[0, 0])][0]


def test_invalid_rgb_range_missing_crs_and_cancellation_are_actionable(tmp_path):
    high = image_tif(tmp_path / "uint16.tif", np.full((3, 32, 32), 10000, dtype=np.uint16))
    with pytest.raises(ValueError, match="RGB-Werte außerhalb"):
        read([high])
    no_crs = image_tif(tmp_path / "unknown-crs.tif", solid_rgb((20, 30, 40)), crs=None)
    with pytest.raises(ValueError, match="kein Koordinatensystem"):
        read([no_crs])
    with pytest.raises(InterruptedError):
        read([high], cancelled=lambda: True)


def test_semantic_water_roads_railways_and_trees_survive_photo_coloring(tmp_path):
    import geopandas as gpd
    from shapely.geometry import box, LineString
    from test_minecraft import region_chunks, block_at

    dem = terrain(tmp_path / "dem.tif")
    photo = image_tif(tmp_path / "swissimage_2025_2630-1268.tif", solid_rgb((180, 35, 110)))
    vector = tmp_path / "tlm.gpkg"
    x, y = BOUNDS[:2]
    gpd.GeoDataFrame({"OBJEKTART": [10, 12]},
        geometry=[box(x, y + 24, x + 7, y + 32), box(x, y, x + 7, y + 7)],
        crs=2056).to_file(vector, layer="TLM_BODENBEDECKUNG", driver="GPKG")
    gpd.GeoDataFrame({"OBJEKTART": [11]}, geometry=[LineString([(x, y + 16), (x + 32, y + 16)])],
        crs=2056).to_file(vector, layer="TLM_STRASSE", driver="GPKG")
    gpd.GeoDataFrame({"OBJEKTART": ["Normalspur"]}, geometry=[LineString([(x + 24, y), (x + 24, y + 32)])],
        crs=2056).to_file(vector, layer="TLM_EISENBAHN", driver="GPKG")
    gpd.GeoDataFrame({"OBJEKTART": [3, 5]}, geometry=[
        box(x + 10, y + 25, x + 14, y + 31), box(x + 16, y + 25, x + 20, y + 31)],
        crs=2056).to_file(vector, layer="TLM_VERKEHRSAREAL", driver="GPKG")
    result = process_project(config(paths={"dem": [str(dem)], "orthophoto": [str(photo)], "tlm": [str(vector)]}),
                             tmp_path / "data", tmp_path / "output")
    chunks = {(int(c["xPos"]), int(c["zPos"])): c
              for p in (Path(result["world_dir"]) / "region").glob("*.mca") for c in region_chunks(p)}
    assert block_at(chunks[-1, -1], -14, 16, -14) == "minecraft:water"
    assert block_at(chunks[0, 0], 7, 16, 7) == "minecraft:gravel"
    assert block_at(chunks[0, 0], 0, 16, 0) == "minecraft:gray_concrete"
    assert block_at(chunks[-1, -1], -4, 16, -14) == "minecraft:gravel"
    assert block_at(chunks[0, -1], 2, 16, -14) == "minecraft:gray_concrete"
    assert result["features"]["forest_trees"] > 0
    assert result["metadata"]["coloring"]["protected_columns"] > 0
    assert result["metadata"]["coloring"]["colored_terrain_columns"] > 0
    assert result["metadata"]["orthophoto"]["coverage_fraction"] == 1
    assert result["metadata"]["orthophoto"]["acquisition_years"] == [2025]
    assert "Planet" in (Path(result["world_dir"]) / "SOURCES.txt").read_text(encoding="utf-8")
    folder = Path(result["preview"]).parent
    assert {"orthophoto.png", "materials.png", "isometric.png"} <= {p.name for p in folder.iterdir()}
    with Image.open(folder / "isometric.png") as image:
        assert image.size == (1200, 820)


def test_no_photo_coverage_has_fallback_and_transparent_source_preview(tmp_path):
    dem = terrain(tmp_path / "dem.tif")
    photo = image_tif(tmp_path / "outside.tif", solid_rgb((100, 60, 40)), origin=(2500000, 1200000))
    result = process_project(config(paths={"dem": [str(dem)], "orthophoto": [str(photo)]}),
                             tmp_path / "data", tmp_path / "output")
    assert result["metadata"]["coloring"]["mode"] == "semantic"
    assert result["metadata"]["coloring"]["colored_terrain_columns"] == 0
    with Image.open(Path(result["preview"]).parent / "orthophoto.png") as image:
        assert not np.asarray(image)[:, :, 3].any()


@pytest.mark.parametrize("color_mode", ["orthophoto", "semantic"])
def test_photo_colors_roof_faces_but_preserves_walls_and_glass(tmp_path, color_mode):
    import geopandas as gpd
    from shapely.geometry import box
    from geocraft.processing import _add_building
    from geocraft.minecraft import VoxelExtras, STONE, GLASS
    purple = next(i for i, entry in enumerate(PALETTE) if entry[0] == "purple_concrete")
    materials = np.full((32, 32), purple, dtype=np.uint8)
    x, y = BOUNDS[:2]
    feature = {"geometry": box(x + 4, y + 4, x + 12, y + 12), "properties": {"height": 8}, "layer": "buildings"}
    extras = VoxelExtras(32, 32)
    _add_building(feature, extras, np.full((32, 32), 350.), BOUNDS, 1, 350, 16, 1, [], lambda: False,
                  materials, np.ones((32, 32), dtype=bool))
    assert {STONE, purple} <= {value for chunk in extras.chunks.values() for value in chunk.values()}
    feature["properties"]["type"] = "greenhouse"
    glass = VoxelExtras(32, 32)
    _add_building(feature, glass, np.full((32, 32), 350.), BOUNDS, 1, 350, 16, 1, [], lambda: False,
                  materials, np.ones((32, 32), dtype=bool))
    assert {value for chunk in glass.chunks.values() for value in chunk.values()} == {GLASS}
    # The exported comparison must show visible roofs, not the hidden terrain
    # below them, in both orthophoto and semantic modes.
    dem = terrain(tmp_path / "dem.tif")
    photo = image_tif(tmp_path / "photo.tif", solid_rgb((20, 120, 30)))
    buildings = tmp_path / "buildings.gpkg"
    gpd.GeoDataFrame({"height": [8]}, geometry=[feature["geometry"]], crs=2056).to_file(
        buildings, layer="buildings", driver="GPKG")
    result = process_project(config(color_mode=color_mode, color_roofs=False,
        paths={"dem": [str(dem)], "orthophoto": [str(photo)], "buildings": [str(buildings)]}),
        tmp_path / "data", tmp_path / "output")
    from geocraft.minecraft import BRICKS
    with Image.open(Path(result["preview"]).parent / "materials.png") as image:
        pixels = np.asarray(image)
        # E=x+8, N=y+8 lies in the roof interior; array rows run north to south.
        assert tuple(pixels[24, 8]) == PALETTE[BRICKS][2]
        assert tuple(pixels[0, 0]) != PALETTE[BRICKS][2]


def test_bathymetry_only_fills_missing_terrain_never_overwrites_valid_dtm(tmp_path):
    values = np.full((32, 32), 350.)
    values[:, :8] = -9999
    dem = terrain(tmp_path / "dem.tif", values)
    bathy = terrain(tmp_path / "bathy.tif", np.full((32, 32), 345.))
    diagnostics, warnings = {}, []
    result = _read_dem([dem], BOUNDS, 1, (32, 32), warnings, lambda: False,
                       [bathy], diagnostics=diagnostics)
    assert np.all(result[:, :8] == 345)
    assert np.all(result[:, 8:] == 350)
    assert diagnostics["bathymetry_infill_columns"] == 256
    assert diagnostics["dtm_columns"] == 768


def test_numeric_tlm_domains_are_layer_specific_not_generic_numbers():
    warnings = []
    assert _class_name({"layer": "TLM_NUTZUNGSAREAL", "properties": {"OBJEKTART": 5}}, warnings, "landcover") == "5"
    assert _class_name({"layer": "custom_layer", "properties": {"OBJEKTART": 10}}, warnings, "landcover") == "10"
    assert not _matches_layer("TLM_NUTZUNGSAREAL", "landcover")
    assert _class_name({"layer": "TLM_VERKEHRSAREAL", "properties": {"OBJEKTART": 3}}, warnings, "railways") == "gleisareal"
    assert len(warnings) == 2


def test_surface_model_only_changes_tree_heights_not_terrain(tmp_path):
    import geopandas as gpd
    from shapely.geometry import box
    dem = terrain(tmp_path / "dem.tif")
    surface = terrain(tmp_path / "surface.tif", np.full((32, 32), 362.))
    forest = tmp_path / "forest.gpkg"
    gpd.GeoDataFrame({"OBJEKTART": [12]}, geometry=[box(*BOUNDS)], crs=2056).to_file(
        forest, layer="TLM_BODENBEDECKUNG", driver="GPKG")
    result = process_project(config(color_mode="semantic", paths={"dem": [str(dem)],
        "surface": [str(surface)], "tlm": [str(forest)]}), tmp_path / "data", tmp_path / "output")
    assert result["metadata"]["elevation_min_m"] == 350
    assert result["metadata"]["elevation_max_m"] == 350
    assert result["features"]["trees_with_surface_height"] > 0
    assert result["metadata"]["elevation_sources"]["plausible_canopy_columns"] == 1024


@pytest.mark.parametrize("sport,large", [(True, False), (False, True)])
def test_photo_overrides_in_actual_export(tmp_path, sport, large):
    import geopandas as gpd
    from shapely.geometry import box, LineString
    from test_minecraft import region_chunks, block_at

    x, y = BOUNDS[:2]
    dem = terrain(tmp_path / "dem.tif")
    rgb = solid_rgb((180, 35, 110))
    valid = np.full((32, 32), 255, np.uint8)
    valid[5, 5] = 0
    photo = image_tif(tmp_path / "photo.tif", rgb, mask=valid)
    vector = tmp_path / "areas.gpkg"
    for layer, codes, geometries in (
        ("TLM_SPORTBAUTE_PLY", [0], [box(x+1, y+17, x+15, y+31)]),
        ("TLM_VERKEHRSAREAL", [3], [box(x+16, y+1, x+32, y+31)]),
        ("TLM_EISENBAHN", ["Normalspur"], [LineString([(x+27, y), (x+27, y+32)])]),
    ):
        gpd.GeoDataFrame({"OBJEKTART": codes}, geometry=geometries, crs=2056).to_file(
            vector, layer=layer, driver="GPKG")
    cfg = config(paths={"dem": [str(dem)], "orthophoto": [str(photo)], "tlm": [str(vector)]},
                 export_formats=["java"], photo_sports=sport, photo_large_areas=large, photo_area_m2=100)
    result = process_project(cfg, tmp_path / "data", tmp_path / "out")
    chunks = {(int(c["xPos"]), int(c["zPos"])): c for p in (Path(result["world_dir"]) / "region").glob("*.mca")
              for c in region_chunks(p)}
    def surface(col, row):
        wx, wz = col - 16, row - 16
        return block_at(chunks[wx // 16, wz // 16], wx, 16, wz)
    matched, _ = match_materials(np.moveaxis(rgb, 0, -1))
    photo_name = "minecraft:" + PALETTE[matched[0, 0]][0]
    assert surface(4, 5) == (photo_name if sport else "minecraft:grass_block")
    assert surface(5, 5) == "minecraft:grass_block"  # no imagery at this pixel
    assert surface(20, 5) == (photo_name if large else "minecraft:gravel")
    assert surface(27, 5) == "minecraft:gravel"  # surveyed track inside the yard
    assert bool(result["metadata"]["coloring"]["sports_photo_columns"]) == sport
    assert bool(result["metadata"]["coloring"]["large_area_photo_columns"]) == large
