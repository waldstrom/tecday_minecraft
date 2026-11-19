from unittest.mock import patch

import pytest

from geocraft.catalog import (CatalogError, _checksum, _select_assets,
    build_download_plan, search_place, validate_official_url, validate_bbox)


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
