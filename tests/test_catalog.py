from unittest.mock import patch

import pytest

from geocraft.catalog import (CatalogError, _checksum, _select_assets,
    _fetch_items, build_download_plan, search_place, validate_official_url, validate_bbox)


def item(year, tile="2630-1267", resolutions=(0.5, 2)):
    name = f"swissalti3d_{year}_{tile}"
    return {"id": name, "properties": {"datetime": f"{year}-01-01T00:00:00Z"},
        "assets": {f"{name}_{r}_2056_5728.tif": {"href": f"https://data.geo.admin.ch/{name}_{r}_2056_5728.tif",
                    "gsd": r, "proj:epsg": 2056} for r in resolutions}}


def test_latest_per_tile_and_resolution():
    assets = _select_assets([item(2021), item(2024), item(2022, "2631-1267")], "dem", 2)
    assert len(assets) == 2
    assert assets[0]["item_id"] == "swissalti3d_2024_2630-1267"
    assert all(a["gsd"] == 2 for a in assets)
    assert _select_assets([item(2024)], "dem", 1)[0]["gsd"] == 0.5


def test_building_filegdb_not_dwg():
    base = "https://data.geo.admin.ch/"
    entry = {"id": "swissbuildings3d_3_0_2024_1048-43", "assets": {
        "dwg": {"href": base + "buildings_2056.dwg.zip"},
        "gdb": {"href": base + "buildings_2056.gdb.zip", "geoadmin:variant": "tiled"}}}
    selected = _select_assets([entry], "buildings", 2)
    assert len(selected) == 1
    assert selected[0]["format"] == "FileGDB ZIP"


def test_national_tlm_is_explicit():
    entry = {"id": "swisstlm3d_2026-02", "assets": {
        "gpkg": {"href": "https://data.geo.admin.ch/tlm_2056.gpkg.zip", "file:size": 999}}}
    with patch("geocraft.catalog._fetch_items", return_value=[entry]):
        plan = build_download_plan([2630000, 1267000, 2630200, 1267200], ["tlm"])
    assert len(plan["assets"]) == 1
    assert plan["assets"][0]["requires_confirmation"] is True
    assert plan["assets"][0]["scope"] == "national"
    assert plan["known_size_bytes"] == 999
    assert any("gesamtschweizerisch" in w for w in plan["warnings"])


def test_geocoder_normalizes_x_y_axis_order():
    result = {"results": [{"attrs": {"label": "<b>Möhlin</b>", "lon": 7.852945,
        "lat": 47.560764, "x": 1267865.75, "y": 2631182.5}}]}
    with patch("geocraft.catalog._get_json", return_value=result):
        place = search_place("Möhlin")[0]
    assert place["label"] == "Möhlin"
    assert 2_600_000 < place["x"] < 2_700_000
    assert 1_200_000 < place["y"] < 1_300_000


@pytest.mark.parametrize("url", ["http://data.geo.admin.ch/test", "https://data.geo.admin.ch.evil.org/x",
    "https://localhost/x", "https://user:password@data.geo.admin.ch/x", "https://data.geo.admin.ch:8443/x"])
def test_reject_nonofficial_download_urls(url):
    with pytest.raises(CatalogError):
        validate_official_url(url)


def test_checksum_multihash():
    assert _checksum("1220" + "AB" * 32) == "ab" * 32
    assert _checksum("sha256-nonsense") is None


@pytest.mark.parametrize("bbox", [[0, 0, 1, 1], [2630000, 1267000, 2629000, 1268000],
    [2630000, float("nan"), 2631000, 1268000], [2630000, 1267000, 2660000, 1268000]])
def test_bbox_rejects_wrong_system_and_excessive_extent(bbox):
    with pytest.raises(CatalogError):
        validate_bbox(bbox)


def image_item(year, tile="2630-1267", created="2026-11-18T10:00:00Z"):
    name = f"swissimage-dop10_{year}_{tile}"
    return {"id": name, "properties": {"datetime": f"{year}-01-01T00:00:00Z", "created": created},
            "assets": {str(gsd): {"href": f"https://data.geo.admin.ch/{name}_{gsd}_2056.tif",
                        "proj:epsg": 2056, "gsd": gsd, "file:size": 1234}
                       for gsd in (0.1, 2.0)}}


def test_orthophoto_uses_latest_per_tile_and_not_publication_year():
    entries = [image_item(2021, created="2026-11-19T00:00:00Z"), image_item(2024),
               image_item(2023, "2631-1267"), image_item(2026, "2631-1267")]
    selected = _select_assets(entries, "orthophoto", 2, orthophoto_year=2024)
    assert {a["tile"]: a["acquisition_year"] for a in selected} == {"2630-1267": 2024, "2631-1267": 2023}
    assert all(a["gsd"] == 2 and a["season_verified"] is False for a in selected)
    assert all(a["acquisition_datetime"] is None for a in selected)  # Jan 1 is not a flight date.
    assert selected[0]["publication_datetime"].startswith("2026-")
    assert "Planet" in selected[0]["attribution"]
    assert _select_assets(entries, "orthophoto", 1)[0]["gsd"] == 0.1


def test_orthophoto_cutoff_excludes_unknown_image_year():
    unknown = image_item(2024)
    unknown["id"] = "unversioned_image"
    unknown["properties"] = {"created": "2024-01-01T00:00:00Z"}
    assert _select_assets([unknown], "orthophoto", 2, orthophoto_year=2024) == []
    assert _select_assets([unknown], "orthophoto", 2)[0]["acquisition_year"] is None


def test_optional_catalog_failure_preserves_available_dem():
    def fetch(collection, bbox):
        if collection.endswith("swissalti3d"):
            return [item(2024)]
        raise CatalogError("HTTP 503")
    with patch("geocraft.catalog._fetch_items", side_effect=fetch), \
            patch("geocraft.catalog._enrich_size", side_effect=lambda asset: asset):
        plan = build_download_plan([2630000, 1267000, 2630200, 1267200], ["dem", "orthophoto"])
    assert [a["dataset"] for a in plan["assets"]] == ["dem"]
    assert plan["dataset_status"]["orthophoto"]["status"] == "unavailable"
    assert any("SWISSIMAGE" in warning and "HTTP 503" in warning for warning in plan["warnings"])


def test_large_lfi_and_habitat_plan_no_longer_disables_optional_sources():
    from geocraft import habitat, vegetation
    bounds = [2630000, 1268000, 2635000, 1273000]

    def metadata(dataset):
        return {"id": dataset, "dataset": dataset, "url": "https://data.geo.admin.ch/test_2056.tif",
                "download_mode": "cog_window", "size_bytes": None,
                "chunk_count_estimate": 4, "output_cells": [1250, 1250], "acquisition_year": None}

    with patch.object(vegetation, "discover_vegetation_asset", side_effect=lambda *a: metadata("vegetation")), \
         patch.object(vegetation, "discover_forest_mix_asset", side_effect=lambda *a: metadata("forest_mix")):
        plan = build_download_plan(bounds, ["vegetation", "forest_mix", "habitat"], 4)
    assert len(plan["assets"]) == 3
    assert all(plan["dataset_status"][s]["status"] == "available" for s in
               ("vegetation", "forest_mix", "habitat"))
    habitat_asset = next(asset for asset in plan["assets"] if asset["dataset"] == "habitat")
    assert habitat_asset["chunk_count_estimate"] == 4
    assert habitat_asset["output_cells"] == [1250, 1250]


def test_dem_failure_is_actionable():
    with patch("geocraft.catalog._fetch_items", side_effect=CatalogError("HTTP 503")):
        with pytest.raises(CatalogError, match="Geländemodell swissALTI3D"):
            build_download_plan([2630000, 1267000, 2630200, 1267200], ["dem", "orthophoto"])


def test_empty_bathymetry_is_explicit_and_not_an_error():
    with patch("geocraft.catalog._fetch_items", return_value=[]):
        plan = build_download_plan([2630000, 1267000, 2630200, 1267200], ["bathymetry"])
    assert plan["assets"] == []
    assert plan["dataset_status"]["bathymetry"]["status"] == "empty"
    assert any("ausgewählte Seen" in warning for warning in plan["warnings"])


def test_bathymetry_ascii_grid_is_supported_but_xyz_is_not():
    entry = {"id": "swissbathy3d_rotsee", "properties": {"datetime": "2026-01-01T00:00:00Z"},
             "assets": {"grid": {"href": "https://data.geo.admin.ch/rotsee_2056_5728.esriasciigrid.zip", "proj:epsg": 2056},
                        "xyz": {"href": "https://data.geo.admin.ch/rotsee_2056_5728.xyz.zip", "proj:epsg": 2056}}}
    selected = _select_assets([entry], "bathymetry", 2)
    assert len(selected) == 1 and selected[0]["format"] == "ESRI ASCII Grid ZIP"
    assert selected[0]["scope"] == "lake" and selected[0]["epsg"] == 2056
    entry["assets"]["grid"]["href"] = "https://untrusted.example/lake.esriasciigrid.zip"
    assert _select_assets([entry], "bathymetry", 2) == []


def test_surface_raster_and_building_variant_selection():
    assert len(_select_assets([item(2024, resolutions=(0.5,))], "surface", 2)) == 1
    full = {"id": "fullcoverage", "properties": {"geoadmin:variant": "fullcoverage"},
            "assets": {"gdb": {"href": "https://data.geo.admin.ch/switzerland_2056.gdb.zip"}}}
    assert _select_assets([full], "buildings", 2) == []


def test_stac_follows_all_pages_for_mixed_year_tiles():
    next_url = "https://data.geo.admin.ch/api/stac/v1/collections/ch.swisstopo.swissimage-dop10/items?cursor=next"
    with patch("geocraft.catalog._get_json", side_effect=[
            {"features": [image_item(2024)], "links": [{"rel": "next", "href": next_url}]},
            {"features": [image_item(2023, "2631-1267")], "links": []}]) as get_json:
        result = _fetch_items("ch.swisstopo.swissimage-dop10", [7.6, 47.5, 7.61, 47.51])
    assert len(result) == 2
    assert get_json.call_args_list[0].kwargs["params"]["sortby"] == "-properties.datetime"
    assert get_json.call_args_list[1].args[0] == next_url
    assert get_json.call_args_list[1].kwargs["params"] is None


@pytest.mark.parametrize("year", [True, 2024.5, "2024", 1899, 3000])
def test_invalid_orthophoto_year_rejected(year):
    with pytest.raises(CatalogError, match="Bildjahr"):
        build_download_plan([2630000, 1267000, 2630200, 1267200], ["orthophoto"], orthophoto_year=year)
