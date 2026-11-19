import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from shapely.geometry import box, mapping

from geocraft import habitat
from geocraft._habitat_codes import HABITAT_CODES
from geocraft.minecraft import PALETTE


BOUNDS = [2630000, 1268000, 2630008, 1268008]


def feature(identifier, code, bounds=BOUNDS, **properties):
    return {"type": "Feature", "featureId": identifier, "layerBodId": habitat.COLLECTION,
            "properties": {"typoch_num": code, **properties}, "geometry": mapping(box(*bounds))}


def snapshot(monkeypatch, records):
    monkeypatch.setattr(habitat, "_fetch_features", lambda bounds, cancelled: (records, "verified-response-hash"))


def test_published_codebook_and_rendering_materials_are_explicit():
    assert len(HABITAT_CODES) == 330
    assert HABITAT_CODES[40002][:2] == (4, 40)
    assert "Brunnen" in HABITAT_CODES[1112][2]
    # The publication duplicates 9221 for stable/green roof. Both are buildings;
    # the renderer must not invent a measured roof height or water class.
    assert "Gründach" in HABITAT_CODES[9221][2]
    assert habitat.habitat_rule(9221).class_name == "building_footprint"
    assert habitat.habitat_rule(9221).height_m is None
    materials = {"minecraft:" + name for name, _, _ in PALETTE}
    for code in HABITAT_CODES:
        rule = habitat.habitat_rule(code)
        assert rule is not None and rule.material in materials, code
        assert rule.priority < 80  # Precise TLM functional features have priority.
    assert habitat.habitat_rule(816).tree_kind == "vineyard"
    assert habitat.habitat_rule(814).tree_kind == "orchard"
    assert habitat.habitat_rule(62).tree_kind == "oak"
    assert habitat.habitat_rule(66).tree_kind == "spruce"
    assert habitat.habitat_rule(54).class_name == "heath"
    assert habitat.habitat_rule(44).material == "minecraft:grass_block"  # Snowbed vegetation is not ice.
    assert habitat.habitat_rule(14).skip  # Underground water cannot flood the surface.
    assert habitat.habitat_rule(99999) is None
    assert habitat.habitat_rule(float("nan")) is None
    assert habitat.habitat_rule(True) is None


@pytest.mark.parametrize("properties,expected", [
    ({"typoch_de": "8.2.3 Hackfruchtacker (Sommerkultur), Garten"}, 823),
    ({"TypoCH_FR": "9.3.4 Voie ferrée"}, 934),
    ({"typoch_de": "1.1.1.2 Brunnen"}, 1112),
    ({"TypoCH_NUM": 40002.0}, 40002),
    ({"typoch": "6000.1"}, 60001),
    ({"typoch": "6.3a"}, None),
    ({"typoch_de": "unbekannt 4.1"}, None),
    ({"typoch_de": "9.9.9.9 Unbekannt"}, None),
    ({"typoch_num": 6.3}, None),
])
def test_only_published_numeric_or_label_prefix_codes_are_accepted(properties, expected):
    assert habitat.habitat_code(properties) == expected


def test_rasterized_orientation_priority_clipping_and_source_sidecar(tmp_path, monkeypatch):
    records = [
        feature(1, 4, [2629998, 1267998, 2630010, 1268010]),
        feature(2, 11, [2630000, 1268004, 2630004, 1268008], prob_de="hoch"),
        feature(3, 934, [2630004, 1268000, 2630008, 1268004]),
        feature(4, 23),  # Lower priority wet meadow must not overwrite water/rail.
        feature(2, 11),  # Duplicate source feature is ignored.
    ]
    snapshot(monkeypatch, records)
    asset = habitat.discover_habitat_asset(BOUNDS, 2)
    result = habitat.download_habitat_window(asset, tmp_path / "habitat.tif")
    with rasterio.open(result["path"]) as source:
        data = source.read(1)
        assert source.crs.to_epsg() == 2056 and source.nodata == 0
        assert source.transform.a == 2 and source.transform.e == -2
        assert source.tags()["classification"] == "TypoCH_NUM"
    assert np.array_equal(data[:2, :2], np.full((2, 2), 11))
    assert np.array_equal(data[2:, 2:], np.full((2, 2), 934))
    assert np.array_equal(data[:2, 2:], np.full((2, 2), 23))
    receipt = result["receipt"]
    assert receipt["status"] == "available" and receipt["valid_fraction"] == 1
    assert receipt["feature_count"] == 4
    assert receipt["class_counts"]["934"]["columns"] == 4
    assert receipt["license_url"] == "https://creativecommons.org/licenses/by/4.0/"
    assert receipt["response_sha256"] == "verified-response-hash"
    saved = json.loads(Path(receipt["source_features_path"]).read_text())
    assert saved["bbox"] == BOUNDS
    assert saved["crs"]["properties"]["name"].endswith("2056")
    assert saved["features"][1]["properties"]["prob_de"] == "hoch"
    for item in saved["features"]:
        from shapely.geometry import shape
        assert box(*BOUNDS).covers(shape(item["geometry"]))
    sidecar = json.loads(Path(result["path"] + ".asset.json").read_text())
    assert sidecar["sha256"] == receipt["sha256"]


def test_unknown_classes_and_missing_coverage_remain_nodata(tmp_path, monkeypatch):
    snapshot(monkeypatch, [feature(1, 816, [2630000, 1268004, 2630004, 1268008]),
                           feature(2, 123456), feature(3, 11, [2630100, 1268100, 2630108, 1268108])])
    result = habitat.download_habitat_window(habitat.discover_habitat_asset(BOUNDS, 2), tmp_path / "partial.tif")
    with rasterio.open(result["path"]) as source:
        data = source.read(1, masked=True)
        assert data.count() == 4
        assert np.all(data.compressed() == 816)
    receipt = result["receipt"]
    assert receipt["valid_fraction"] == .25 and receipt["status"] == "partial_coverage"
    assert receipt["unknown_class_count"] == 1 and receipt["rejected_geometry_count"] == 1
    assert len(receipt["warnings"]) == 3
    assert "25.0%" in receipt["warnings"][-1]


def test_unresolved_feature_limit_fails_closed_even_if_cells_look_covered(tmp_path, monkeypatch):
    snapshot(monkeypatch, [feature(i, 4) for i in range(habitat.MAX_FEATURES + 1)])
    with pytest.raises(ValueError, match="Vollständigkeit nicht belegbar"):
        habitat.download_habitat_window(habitat.discover_habitat_asset(BOUNDS, 2), tmp_path / "limited.tif")
    assert not (tmp_path / "limited.tif").exists()


def test_saturated_habitat_window_is_subdivided_and_mosaicked(tmp_path, monkeypatch):
    calls = []

    def fetch(bounds, cancelled):
        calls.append(bounds)
        if bounds[2] - bounds[0] > 4:
            return [feature(i, 4, bounds) for i in range(habitat.MAX_FEATURES)], "saturated"
        code = 11 if bounds[0] == BOUNDS[0] else 934
        return [feature(f"{int(bounds[0])}-{int(bounds[1])}", code, bounds)], "checked"

    monkeypatch.setattr(habitat, "_fetch_features", fetch)
    result = habitat.download_habitat_window(habitat.discover_habitat_asset(BOUNDS, 2), tmp_path / "split.tif")
    receipt = result["receipt"]
    assert receipt["chunk_count"] == 4 and receipt["query_count"] == 5
    assert receipt["subdivided_queries"] == 1 and len(calls) == 5
    assert receipt["status"] == "available" and receipt["feature_count"] == 4
    with rasterio.open(result["path"]) as ds:
        data = ds.read(1)
        assert np.all(data[:, :2] == 11) and np.all(data[:, 2:] == 934)
    saved = json.loads(Path(receipt["source_features_path"]).read_text())
    assert not saved["source"]["possibly_truncated"]


def test_more_than_four_kilometres_use_bounded_cached_queries(tmp_path, monkeypatch):
    bounds = [2630000, 1268000, 2634200, 1272200]
    calls = []

    def fetch(tile, cancelled):
        calls.append(tile)
        return [feature(int(tile[0] + tile[1]), 11, tile)], "checked"

    monkeypatch.setattr(habitat, "_fetch_features", fetch)
    a = habitat.discover_habitat_asset(bounds, 4)
    assert a["chunk_count_estimate"] == 4 and a["output_cells"] == [1050, 1050]
    destination = tmp_path / "large-habitat.tif"
    result = habitat.download_habitat_window(a, destination)
    assert len(calls) == 4
    assert max(t[2] - t[0] for t in calls) <= habitat.MAX_AOI_METRES
    assert max(t[3] - t[1] for t in calls) <= habitat.MAX_AOI_METRES
    assert result["receipt"]["valid_fraction"] == 1.0
    with rasterio.open(destination) as ds:
        assert ds.shape == (1050, 1050)
        assert np.all(ds.read(1) == 11)
    reused = habitat.download_habitat_window(a, destination)
    assert reused["reused"] and len(calls) == 4


def test_habitat_restart_skips_downloaded_query_chunks(tmp_path, monkeypatch):
    bounds = [2630000, 1268000, 2634200, 1272200]
    a = habitat.discover_habitat_asset(bounds, 4)
    calls = []

    def fetch(tile, cancelled):
        calls.append(tile)
        return [feature(int(tile[0] + tile[1]), 11, tile)], "checked"

    monkeypatch.setattr(habitat, "_fetch_features", fetch)
    destination = tmp_path / "resume.tif"
    with pytest.raises(InterruptedError):
        habitat.download_habitat_window(a, destination, cancelled=lambda: len(calls) >= 2)
    assert not destination.exists()
    assert len(calls) == 2
    result = habitat.download_habitat_window(a, destination)
    assert result["receipt"]["network_query_count"] == 3
    assert len(calls) == 5  # One completed query was reused from disk.
    assert not list(tmp_path.glob("resume.tif.chunks-*"))


def test_fetch_is_single_bounded_polygon_request(monkeypatch):
    from geocraft import catalog
    calls = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def iter_content(self, size):
            yield json.dumps({"results": [feature(1, 4)]}).encode()

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return Response()

    monkeypatch.setattr(catalog, "_request", request)
    records, checksum = habitat._fetch_features(BOUNDS, None)
    assert len(records) == 1 and len(checksum) == 64 and len(calls) == 1
    params = calls[0][2]["params"]
    assert params["limit"] == 200 and params["geometryFormat"] == "geojson"
    assert params["layers"] == "all:" + habitat.COLLECTION and params["sr"] == 2056
    assert "offset" not in params and "page" not in params
    monkeypatch.setattr(habitat, "MAX_BYTES", 8)
    with pytest.raises(ValueError, match="12 MB"):
        habitat._fetch_features(BOUNDS, None)


def test_untrusted_sources_bounds_empty_data_and_cancellation(tmp_path, monkeypatch):
    asset = habitat.discover_habitat_asset(BOUNDS, 2)
    with pytest.raises(ValueError, match="verifizierte"):
        habitat.download_habitat_window({**asset, "url": "http://localhost/private"}, tmp_path / "bad.tif")
    assert habitat.discover_habitat_asset([2630000, 1268000, 2635000, 1273000], 20)["chunk_count_estimate"] == 4
    with pytest.raises(ValueError, match="Sicherheitsbudget"):
        habitat.discover_habitat_asset([2630000, 1268000, 2645000, 1283000], 0.5)
    with pytest.raises(ValueError, match="Auflösung"):
        habitat.discover_habitat_asset(BOUNDS, float("nan"))
    snapshot(monkeypatch, [])
    with pytest.raises(ValueError, match="keine nutzbaren"):
        habitat.download_habitat_window(asset, tmp_path / "empty.tif")
    snapshot(monkeypatch, [feature(1, 4)])
    stopped = False

    def progress(percent, message):
        nonlocal stopped
        stopped = percent >= 75

    with pytest.raises(InterruptedError):
        habitat.download_habitat_window(asset, tmp_path / "cancel.tif", progress=progress, cancelled=lambda: stopped)
    assert not (tmp_path / "cancel.tif").exists()
    assert list(tmp_path.glob("cancel.tif.chunks-*/*.json"))
