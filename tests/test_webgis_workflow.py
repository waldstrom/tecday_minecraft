"""Integration checks for real local map data and the one-action workflow.

All rasters/vectors are tiny georeferenced fixtures. External catalog/services are
replaced at their boundary; HTTP delivery, path containment, cache decisions,
background jobs and (in the workflow test) both world exporters run for real.
"""
from __future__ import annotations

import io
import json
import time
import zipfile
from pathlib import Path

import geopandas as gpd
import numpy as np
import pytest
import rasterio
from fastapi.testclient import TestClient
from PIL import Image
from rasterio.enums import ColorInterp
from rasterio.transform import from_origin
from shapely.geometry import box, shape

from geocraft.server import create_app

BBOX = [2630000, 1267000, 2630064, 1267064]


@pytest.fixture
def client(tmp_path, monkeypatch):
    def no_network(*args, **kwargs):
        pytest.fail("WebGIS/workflow tests must not access the network")
    monkeypatch.setattr("requests.request", no_network)
    with TestClient(create_app(tmp_path / "workspace"), base_url="http://127.0.0.1:8765") as value:
        yield value


def project(client, **updates):
    settings = dict(name="WebGIS fixture", bbox_lv95=BBOX, resolution=2,
                    datasets=[], semantic_sources=[], color_mode="semantic")
    settings.update(updates)
    response = client.post("/api/projects", json=settings)
    assert response.status_code == 201, response.text
    return response.json()


def attach(client, identity, **paths):
    response = client.post(f"/api/projects/{identity}/paths", json={
        "paths": {category: [str(path) for path in values] for category, values in paths.items()}
    })
    assert response.status_code == 200, response.text
    return response.json()


def height_grid(path, bounds=BBOX):
    values = np.full((8, 8), 350, dtype="float32")
    with rasterio.open(path, "w", driver="GTiff", count=1, dtype="float32",
                       width=8, height=8, crs="EPSG:2056", nodata=-9999,
                       transform=from_origin(bounds[0], bounds[3],
                                             (bounds[2]-bounds[0])/8, (bounds[3]-bounds[1])/8)) as dst:
        dst.write(values, 1)
    return path


def water_file(path):
    gpd.GeoDataFrame({"name": ["Fixture lake", "Outside lake"]},
        geometry=[box(2630004, 1267040, 2630020, 1267056),
                  box(2630100, 1267100, 2630110, 1267110)], crs=2056).to_file(
            path, layer="TLM_STEHENDES_GEWAESSER", driver="GPKG")
    return path


def terminal(client, identity, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = client.get(f"/api/jobs/{identity}").json()
        if value["status"] not in ("queued", "running", "cancelling"):
            return value
        time.sleep(.01)
    pytest.fail("The small workflow fixture did not complete")


def test_map_endpoints_render_actual_rgba_and_north_up_vector_data(client, tmp_path):
    image = tmp_path / "rgba.tif"
    pixels = np.zeros((4, 4, 4), dtype="uint8")
    pixels[0], pixels[1], pixels[2] = 200, 80, 40
    pixels[3, :, :2] = 255
    with rasterio.open(image, "w", driver="GTiff", count=4, dtype="uint8",
                       width=4, height=4, crs="EPSG:2056",
                       transform=from_origin(BBOX[0], BBOX[3], 8, 8)) as dst:
        dst.write(pixels)
        dst.colorinterp = (ColorInterp.red, ColorInterp.green, ColorInterp.blue, ColorInterp.alpha)
    vector = water_file(tmp_path / "water.gpkg")
    current = project(client)
    endpoint = f"/api/projects/{current['id']}"
    attach(client, current["id"], orthophoto=[image], water=[vector])

    layers = {item["id"]: item for item in client.get(endpoint + "/map-layers").json()["layers"]}
    assert layers["orthophoto"]["available"] is True
    assert layers["water"]["type"] == "vector"
    assert layers["water"]["path_count"] == 1
    assert layers["dem"]["available"] is False

    params = {"bbox": ",".join(map(str, BBOX)), "size": 256, "layer": "orthophoto"}
    response = client.get(endpoint + "/map-data", params=params)
    assert response.status_code == 200, response.text[:250] if response.status_code != 200 else ""
    assert response.headers["content-type"] == "image/png"
    assert response.headers["x-map-crs"] == "EPSG:2056"
    rendered = np.asarray(Image.open(io.BytesIO(response.content)))
    assert rendered.shape == (256, 256, 4)
    assert rendered[32, 32, :3].tolist() == [200, 80, 40]
    assert rendered[32, 32, 3] > 0
    assert rendered[32, 96, 3] == 0  # Source alpha, not a black painted pixel.
    assert rendered[224, 224, 3] == 0  # Outside the source footprint.

    response = client.get(endpoint + "/map-data", params={**params, "layer": "water"})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/geo+json")
    features = response.json()
    assert "2056" in features["crs"]["properties"]["name"]
    assert len(features["features"]) == 1
    assert features["features"][0]["properties"]["name"] == "Fixture lake"
    assert shape(features["features"][0]["geometry"]).bounds == pytest.approx(
        (2630004, 1267040, 2630020, 1267056))
    assert client.get(endpoint + "/map-data", params={**params, "layer": "dem"}).status_code == 404


def test_local_tlm_reference_skips_catalog_and_stays_in_place(client, tmp_path, monkeypatch):
    vector = water_file(tmp_path / "already_present_tlm.gpkg")
    before = vector.read_bytes()
    current = project(client, datasets=["tlm"])
    endpoint = f"/api/projects/{current['id']}"
    attach(client, current["id"], tlm=[vector])
    monkeypatch.setattr("geocraft.catalog.build_download_plan",
        lambda *args, **kwargs: pytest.fail("A valid local TLM must not be rediscovered or downloaded"))
    response = client.post(endpoint + "/plan", json={})
    assert response.status_code == 200, response.text
    plan = response.json()
    assert plan["assets"] == []
    assert plan["local_sources"]["tlm"] == [str(vector.resolve())]
    assert plan["dataset_status"]["tlm"]["status"] == "local"
    assert vector.read_bytes() == before
    assert not (client.app.state.store.project_dir(current["id"]) / "data").exists()


def test_moving_aoi_beyond_cached_raster_replans_only_missing_data(client, tmp_path, monkeypatch):
    dem = height_grid(tmp_path / "cached_dem.tif")
    current = project(client, datasets=["dem"])
    endpoint = f"/api/projects/{current['id']}"
    attach(client, current["id"], dem=[dem])
    calls = []
    def discover(bounds, datasets, resolution, **options):
        calls.append((bounds, datasets, resolution))
        return {"assets": [{"id": "new-dem", "dataset": "dem"}], "warnings": []}
    monkeypatch.setattr("geocraft.catalog.build_download_plan", discover)
    initial = client.post(endpoint + "/plan", json={}).json()
    assert initial["local_sources"]["dem"] == [str(dem.resolve())]
    assert calls == []
    moved = [BBOX[0] + 64, BBOX[1], BBOX[2] + 64, BBOX[3]]
    changed = client.patch(endpoint, json={"bbox_lv95": moved})
    assert changed.status_code == 200, changed.text
    assert changed.json()["plan"] is None
    planned = client.post(endpoint + "/plan", json={}).json()
    assert calls == [(moved, ["dem"], 2)]
    assert "dem" not in planned["local_sources"]
    assert planned["assets"][0]["id"] == "new-dem"
    assert dem.is_file()


def test_semantic_snapshot_invalidates_only_for_spatial_or_source_changes(client, tmp_path):
    current = project(client, semantic_sources=["wetlands"])
    identity = current["id"]
    snapshot = tmp_path / "semantic-snapshot.geojson"
    snapshot.write_text(json.dumps({"type": "FeatureCollection", "features": []}), encoding="utf-8")
    current["semantic_data"] = {"path": str(snapshot), "sources": ["wetlands"]}
    client.app.state.store.put("projects", current)
    endpoint = f"/api/projects/{identity}"
    renamed = client.patch(endpoint, json={"name": "Renamed only"})
    assert renamed.status_code == 200
    assert renamed.json()["semantic_data"]["path"] == str(snapshot)
    deselected = client.patch(endpoint, json={"semantic_sources": []})
    assert deselected.status_code == 200
    assert deselected.json()["semantic_data"] is None
    fresh = client.app.state.store.get("projects", identity)
    fresh["semantic_data"] = {"path": str(snapshot)}
    client.app.state.store.put("projects", fresh)
    moved = client.patch(endpoint, json={"bbox_lv95": [2630000, 1267000, 2630096, 1267064]})
    assert moved.status_code == 200
    assert moved.json()["semantic_data"] is None
    assert snapshot.exists()  # Invalidation does not destructively remove source data.


def test_bedrock_download_serves_only_project_output_and_defaults_to_both_formats(client, tmp_path):
    current = project(client)
    assert current["export_formats"] == ["bedrock", "java"]
    identity = current["id"]
    endpoint = f"/api/projects/{identity}/download-bedrock"
    assert client.get(endpoint).status_code == 404
    output = client.app.state.store.project_dir(identity) / "output" / "fixture-run"
    output.mkdir(parents=True)
    archive = output / "world.mcworld"
    with zipfile.ZipFile(archive, "w") as fixture:
        fixture.writestr("level.dat", b"HTTP delivery fixture; not a game-format test")
        fixture.writestr("db/fixture", b"fixture")
    current["result"] = {"world_mcworld": str(archive)}
    client.app.state.store.put("projects", current)
    response = client.get(endpoint)
    assert response.status_code == 200
    assert response.content == archive.read_bytes()
    assert "world.mcworld" in response.headers["content-disposition"]
    outside = tmp_path / "outside.mcworld"
    outside.write_bytes(b"Must not be served by a project artifact route")
    current["result"]["world_mcworld"] = str(outside)
    client.app.state.store.put("projects", current)
    refused = client.get(endpoint)
    assert refused.status_code == 404
    assert outside.read_bytes() not in refused.content


def test_one_action_workflow_reuses_dem_omits_unapproved_tlm_and_surfaces_warnings(client, tmp_path, monkeypatch):
    dem = height_grid(tmp_path / "local_dem.tif")
    current = project(client, datasets=["dem", "tlm", "habitat"], semantic_sources=["wetlands"])
    current = attach(client, current["id"], dem=[dem])
    current["download_warnings"] = ["Earlier optional raster fixture unavailable"]
    client.app.state.store.put("projects", current)
    seen = []
    def discover(bounds, datasets, resolution, **options):
        seen.append(datasets)
        return {"assets": [{"id": "national-tlm", "dataset": "tlm", "requires_confirmation": True,
            "filename": "national.gpkg.zip", "url": "https://data.geo.admin.ch/not-requested.zip"}],
            "warnings": ["Habitat fixture unavailable"]}
    def semantics(bounds, selections, **options):
        assert selections == ["wetlands"]
        return {"features": {"type": "FeatureCollection", "features": []},
                "sources": [], "warnings": ["Semantic service fixture unavailable"]}
    monkeypatch.setattr("geocraft.catalog.build_download_plan", discover)
    monkeypatch.setattr("geocraft.semantic_sources.fetch_semantic_features", semantics)
    monkeypatch.setattr("geocraft.downloads.download_assets",
        lambda *args, **kwargs: pytest.fail("The unapproved national archive must not be downloaded"))
    response = client.post(f"/api/projects/{current['id']}/workflow", json={
        "asset_ids": [], "reuse_local": True, "allow_national_download": False})
    assert response.status_code == 200, response.text
    result = terminal(client, response.json()["id"])
    assert result["status"] == "completed", result.get("error")
    assert seen == [["tlm", "habitat"]]
    payload = result["result"]
    assert Path(payload["world_zip"]).is_file()
    assert Path(payload["world_mcworld"]).is_file()
    warnings = " ".join(payload["warnings"])
    assert "Habitat fixture unavailable" in warnings
    assert "Earlier optional raster fixture unavailable" in warnings
    assert "Semantic service fixture unavailable" in warnings
    assert "swissTLM3D" in warnings and "ausgelassen" in warnings
    saved = client.get(f"/api/projects/{current['id']}").json()
    assert saved["paths"]["dem"] == [str(dem.resolve())]
    assert saved["paths"]["tlm"] == []
    assert Path(saved["semantic_data"]["path"]).is_file()
