"""Local dashboard contracts, persistent jobs and protected output access.

These tests exercise the real FastAPI routes and background job manager.
Geodata processing/downloads are replaced with tiny deterministic fixtures;
the separate processing tests cover real raster and Minecraft generation.
"""
from __future__ import annotations

import base64
import io
import json
import mimetypes
import threading
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from geocraft.models import ProjectSettings
from geocraft.server import create_app
from geocraft.store import Store, now


BASE_URL = "http://127.0.0.1:8765"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
    "/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
)


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path / "workspace")
    with TestClient(app, base_url=BASE_URL) as test_client:
        yield test_client


def create_project(client, **overrides):
    values = {
        "name": "Prüfgebiet Möhlin",
        "bbox_lv95": [2630000, 1267000, 2630256, 1267256],
        "resolution": 2,
        "datasets": ["dem", "buildings"],
    }
    values.update(overrides)
    response = client.post("/api/projects", json=values)
    assert response.status_code == 201, response.text
    return response.json()


def wait_for_terminal(client, job_id, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/jobs/{job_id}")
        assert response.status_code == 200
        job = response.json()
        if job["status"] not in ("queued", "running", "cancelling"):
            return job
        time.sleep(0.01)
    pytest.fail(f"Job {job_id} did not reach a terminal state")


def fake_world(project, data_dir, output_dir, progress, cancelled):
    """A real tiny artifact set for testing HTTP delivery, not Minecraft validity."""
    assert project["demo"] is True
    assert project["datasets"] == []
    progress(30, "API-Test: synthetische Ausgabe")
    output = Path(output_dir) / "test-run"
    world = output / "world"
    world.mkdir(parents=True)
    (world / "level.dat").write_bytes(b"api-fixture-level-data")
    preview = output / "preview.png"
    preview.write_bytes(PNG)
    metadata = output / "metadata.json"
    metadata.write_text(json.dumps({"demo": True, "name": project["name"]}), encoding="utf-8")
    archive = output / "world.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.write(world / "level.dat", "GeoCraft-World/level.dat")
    progress(95, "API-Test: ZIP bereit")
    return {
        "world_dir": str(world), "world_zip": str(archive),
        "preview": str(preview), "metadata_path": str(metadata),
        "warnings": ["API-Testfixture, keine echte Minecraft-Welt."],
        "demo": True,
    }


def test_dashboard_assets_ignore_host_mime_types(client, monkeypatch):
    # Simulate file associations that cause browsers to reject the dashboard.
    host_types = mimetypes.MimeTypes()
    for extension in (".html", ".css", ".js"):
        host_types.add_type("text/plain", extension)
    monkeypatch.setattr(mimetypes, "_db", host_types)

    for path, content_type in [
        ("/", "text/html"),
        ("/static/styles.css", "text/css"),
        ("/static/app.js", "text/javascript"),
    ]:
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["content-type"] == f"{content_type}; charset=utf-8"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["cache-control"] == "no-cache"
        cached = client.get(path, headers={"If-None-Match": response.headers["etag"]})
        assert cached.status_code == 304
        assert cached.headers["cache-control"] == "no-cache"


def test_dashboard_status_and_project_persistence(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "GeoCraft Studio" in page.text
    assert 'id="download-button"' in page.text
    assert client.get("/static/app.js").status_code == 200
    status = client.get("/api/status")
    assert status.status_code == 200
    assert status.json()["active_job"] is None
    assert status.json()["minecraft_target"] == "Java 1.20.4"
    assert status.headers["cache-control"] == "no-store"
    assert status.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in status.headers["content-security-policy"]

    project = create_project(client)
    assert len(project["id"]) == 32
    assert project["paths"]["dem"] == []
    assert client.get(f"/api/projects/{project['id']}").json()["name"] == project["name"]
    assert client.get("/api/projects").json()[0]["id"] == project["id"]
    root = client.app.state.store.root
    restarted = Store(root)
    assert restarted.get("projects", project["id"])["bbox_lv95"] == project["bbox_lv95"]


def test_new_projects_have_imagery_defaults_and_optional_raster_paths(client):
    project = client.post("/api/projects", json={"name": "Luftbildwelt"}).json()
    assert project["datasets"] == ["dem", "orthophoto", "buildings", "vegetation", "forest_mix", "habitat"]
    assert project["export_formats"] == ["bedrock", "java"]
    assert project["color_mode"] == "orthophoto"
    assert project["material_palette"] == "balanced"
    assert project["color_roofs"] is True
    assert project["orthophoto_year"] is None
    assert all(key in project["paths"] for key in ("orthophoto", "surface", "bathymetry"))


def test_legacy_project_upgrade_preserves_existing_appearance(tmp_path):
    root = tmp_path / "workspace"
    old_store = Store(root)
    project = old_store.create_project(ProjectSettings(name="Legacy").model_dump())
    for field in ("color_mode", "material_palette", "color_roofs", "orthophoto_year"):
        project.pop(field)
    for category in ("orthophoto", "surface", "bathymetry"):
        project["paths"].pop(category)
    old_store.put("projects", project)
    upgraded = Store(root).get("projects", project["id"])
    assert upgraded["color_mode"] == "semantic"
    assert upgraded["color_roofs"] is False
    assert upgraded["paths"]["orthophoto"] == []
    with TestClient(create_app(root), base_url=BASE_URL) as client:
        response = client.patch(f"/api/projects/{project['id']}", json={"name": "Still editable"})
        assert response.status_code == 200
        assert response.json()["color_mode"] == "semantic"


def test_imagery_year_replans_and_is_passed_to_catalog(client, monkeypatch):
    project = create_project(client, datasets=["dem", "orthophoto"])
    project["plan"] = {"assets": []}
    client.app.state.store.put("projects", project)
    response = client.patch(f"/api/projects/{project['id']}", json={"orthophoto_year": 2023})
    assert response.status_code == 200
    assert response.json()["plan"] is None
    seen = {}
    def plan(bbox, datasets, resolution, **kwargs):
        seen.update(kwargs)
        return {"assets": [], "warnings": []}
    monkeypatch.setattr("geocraft.catalog.build_download_plan", plan)
    assert client.post(f"/api/projects/{project['id']}/plan").status_code == 200
    assert seen == {"orthophoto_year": 2023}


def test_map_endpoint_distinguishes_input_and_service_errors(client, monkeypatch):
    def invalid(*args):
        raise ValueError("Ungültige Koordinaten")
    monkeypatch.setattr("geocraft.maps.map_preview", invalid)
    assert client.get("/api/map/preview", params={"bbox": "invalid"}).status_code == 422
    def unavailable(*args):
        raise RuntimeError("WMS unavailable")
    monkeypatch.setattr("geocraft.maps.map_preview", unavailable)
    assert client.get("/api/map/preview", params={"bbox": "invalid"}).status_code == 502
    monkeypatch.setattr("geocraft.maps.map_preview", lambda *args: PNG)
    success = client.get("/api/map/preview", params={"bbox": "2630000,1267000,2630256,1267256"})
    assert success.status_code == 200
    assert success.headers["content-type"] == "image/png"
    assert success.headers["x-map-crs"] == "EPSG:2056"


@pytest.mark.parametrize("overrides", [
    {"name": "   "},
    {"bbox_lv95": [2631000, 1267000, 2630000, 1267256]},
    {"bbox_lv95": [7.5, 47.5, 7.6, 47.6]},
    {"bbox_lv95": [2630000, 1267000, 2635000, 1270000], "resolution": 1},
    {"resolution": 0},
    {"terrain_depth": 65},
    {"base_y": -48, "terrain_depth": 64},
    {"datasets": ["invented-provider"]},
])
def test_invalid_settings_rejected_without_creating_projects(client, overrides):
    response = client.post("/api/projects", json={
        "name": "Test", "bbox_lv95": [2630000, 1267000, 2630256, 1267256],
        **overrides,
    })
    assert response.status_code == 422
    assert client.get("/api/projects").json() == []


def test_paths_accept_existing_local_data_and_reject_unsupported_inputs(client, tmp_path):
    project = create_project(client)
    dem = tmp_path / "Terrain mit Leerzeichen.tif"
    dem.write_bytes(b"The API checks existence; raster validity belongs to processing.")
    gdb = tmp_path / "buildings.gdb"
    gdb.mkdir()
    endpoint = f"/api/projects/{project['id']}/paths"
    response = client.post(endpoint, json={"paths": {"dem": [str(dem)], "buildings": [str(gdb)]}})
    assert response.status_code == 200
    paths = client.get(f"/api/projects/{project['id']}/files").json()["paths"]
    assert paths["dem"] == [str(dem.resolve())]
    assert paths["buildings"] == [str(gdb.resolve())]
    for invalid in (
        {"dem": ["relative.tif"]},
        {"dem": [str(tmp_path / "missing.tif")]},
        {"unknown_category": [str(dem)]},
    ):
        assert client.post(endpoint, json={"paths": invalid}).status_code == 422
    dwg = tmp_path / "proprietary.dwg"
    dwg.write_bytes(b"test")
    rejected = client.post(endpoint, json={"paths": {"buildings": [str(dwg)]}})
    assert rejected.status_code == 422
    assert "DWG" in rejected.text
    assert client.get(f"/api/projects/{project['id']}/files").json()["paths"]["dem"] == [str(dem.resolve())]


def test_plan_selection_uses_only_catalog_assets_and_area_changes_invalidate_plan(client, monkeypatch):
    project = create_project(client)
    endpoint = f"/api/projects/{project['id']}"
    assert client.post(endpoint + "/download", json={"asset_ids": ["dem-1"]}).status_code == 409
    assets = [
        {"id": "dem-1", "dataset": "dem", "url": "https://data.geo.admin.ch/test.tif", "filename": "test.tif"},
        {"id": "tlm-1", "dataset": "tlm", "url": "https://data.geo.admin.ch/test.zip", "filename": "test.zip", "requires_confirmation": True},
    ]
    monkeypatch.setattr("geocraft.catalog.build_download_plan", lambda *_: {"assets": assets, "warnings": []})
    planned = client.post(endpoint + "/plan", json={})
    assert planned.status_code == 200
    assert planned.json()["assets"][1]["requires_confirmation"] is True
    assert client.post(endpoint + "/download", json={"asset_ids": []}).status_code == 422
    assert client.post(endpoint + "/download", json={"asset_ids": ["unplanned"]}).status_code == 422

    selected = []
    def fake_download(chosen, destination, progress, cancelled):
        selected.extend(chosen)
        dem = Path(destination) / "downloaded.tif"
        dem.write_bytes(b"download fixture")
        return {"paths": {"dem": [str(dem)]}, "warnings": [], "manifest_path": None}
    monkeypatch.setattr("geocraft.downloads.download_assets", fake_download)
    submitted = client.post(endpoint + "/download", json={"asset_ids": ["dem-1", "dem-1"]})
    assert submitted.status_code == 200
    finished = wait_for_terminal(client, submitted.json()["id"])
    assert finished["status"] == "completed"
    assert [asset["id"] for asset in selected] == ["dem-1"]
    assert client.get(endpoint + "/files").json()["paths"]["dem"]
    changed = client.patch(endpoint, json={"bbox_lv95": [2631000, 1267000, 2631256, 1267256]})
    assert changed.status_code == 200
    assert changed.json()["plan"] is None
    assert client.post(endpoint + "/download", json={"asset_ids": ["dem-1"]}).status_code == 409
    assert client.patch(endpoint, json={"paths": {"dem": []}}).status_code == 422


def test_demo_outputs_are_available_through_actual_routes(client, monkeypatch):
    monkeypatch.setattr("geocraft.processing.process_project", fake_world)
    submitted = client.post("/api/demo", json={})
    assert submitted.status_code == 200
    project, job = submitted.json()["project"], submitted.json()["job"]
    assert project["demo"] is True
    assert project["datasets"] == []
    finished = wait_for_terminal(client, job["id"])
    assert finished["status"] == "completed"
    assert finished["progress"] == 100
    assert finished["error"] is None
    assert finished["logs"]
    assert finished["result"]["warnings"]
    endpoint = f"/api/projects/{project['id']}"
    archive = client.get(endpoint + "/download-world")
    assert archive.status_code == 200
    assert archive.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(archive.content)) as zf:
        assert zf.read("GeoCraft-World/level.dat") == b"api-fixture-level-data"
    preview = client.get(endpoint + "/preview")
    assert preview.status_code == 200
    assert preview.headers["content-type"] == "image/png"
    assert preview.content == PNG
    metadata = next(item for item in finished["result"]["artifacts"] if item["name"] == "metadata.json")
    exported = client.get(f"/api/artifacts/{project['id']}/{metadata['path']}")
    assert exported.status_code == 200
    assert exported.json()["demo"] is True
    assert client.post(endpoint + "/plan", json={}).status_code == 422


def test_background_cancellation_and_single_worker_contract(client, monkeypatch):
    started = threading.Event()
    def waiting_process(project, data_dir, output_dir, progress, cancelled):
        progress(12, "Wartet auf Abbruch")
        started.set()
        deadline = time.monotonic() + 5
        while not cancelled() and time.monotonic() < deadline:
            time.sleep(0.01)
        if cancelled():
            raise RuntimeError("cancelled fixture")
        raise RuntimeError("Test did not request cancellation")
    monkeypatch.setattr("geocraft.processing.process_project", waiting_process)
    submitted = client.post("/api/demo", json={}).json()
    assert started.wait(2), "Background worker did not start"
    project, job = submitted["project"], submitted["job"]
    try:
        assert client.get("/api/status").json()["active_job"]["id"] == job["id"]
        assert client.post("/api/demo", json={}).status_code == 409
        assert client.patch(f"/api/projects/{project['id']}", json={"name": "Changed"}).status_code == 409
        assert client.post(f"/api/projects/{project['id']}/paths", json={"paths": {"dem": []}}).status_code == 409
        assert client.post(f"/api/projects/{project['id']}/process", json={}).status_code == 409
    finally:
        response = client.post(f"/api/jobs/{job['id']}/cancel", json={})
        assert response.status_code == 200
    finished = wait_for_terminal(client, job["id"])
    assert finished["status"] == "cancelled"
    assert finished["error"] is None
    assert finished["finished_at"]
    assert finished["result"] is None
    assert client.get("/api/status").json()["active_job"] is None


def test_failed_processing_is_not_reported_as_completed(client, monkeypatch):
    def failed_process(*_args, **_kwargs):
        raise ValueError("No valid terrain in this fixture")
    monkeypatch.setattr("geocraft.processing.process_project", failed_process)
    response = client.post("/api/demo", json={}).json()
    job = wait_for_terminal(client, response["job"]["id"])
    assert job["status"] == "failed"
    assert "No valid terrain" in job["error"]
    assert job["result"] is None
    assert client.get(f"/api/projects/{response['project']['id']}/download-world").status_code == 404


def test_restart_marks_only_unfinished_jobs_interrupted(tmp_path):
    first = Store(tmp_path / "catalog")
    project = first.create_project(ProjectSettings().model_dump())
    for index, status in enumerate(("queued", "running", "cancelling", "completed", "failed", "cancelled")):
        first.put("jobs", {"id": f"job-{index}", "project_id": project["id"], "status": status,
                           "created_at": now(), "message": "original", "result": None})
    second = Store(first.root)
    for index in range(3):
        job = second.get("jobs", f"job-{index}")
        assert job["status"] == "interrupted"
        assert job["finished_at"]
        assert "erneut starten" in job["message"]
    assert [second.get("jobs", f"job-{i}")["status"] for i in range(3,6)] == ["completed", "failed", "cancelled"]
    assert second.get("projects", project["id"])["name"] == project["name"]


@pytest.mark.parametrize("headers", [
    {"Origin": "https://external.example"},
    {"Origin": "null"},
    {"Origin": "http://localhost:9999"},
    {"Sec-Fetch-Site": "cross-site"},
])
def test_cross_origin_mutations_are_blocked(client, headers):
    rejected = client.post("/api/projects", json={"name": "Blocked"}, headers=headers)
    assert rejected.status_code == 403
    assert client.get("/api/projects").json() == []


def test_same_origin_allowed_untrusted_host_rejected(client):
    assert client.post("/api/projects", json={"name": "Allowed"}, headers={"Origin": BASE_URL}).status_code == 201
    assert client.get("/api/status", headers={"Host": "external.example"}).status_code == 400


def test_artifact_traversal_and_result_escape_are_blocked(client, tmp_path):
    project = create_project(client)
    store = client.app.state.store
    directory = store.project_dir(project["id"])
    output = directory / "output"
    output.mkdir()
    (output / "visible.txt").write_text("public output", encoding="utf-8")
    (directory / "secret.txt").write_text("outside output", encoding="utf-8")
    root = f"/api/artifacts/{project['id']}"
    assert client.get(root + "/visible.txt").text == "public output"
    for traversal in ("%2e%2e%2fsecret.txt", "%2e%2e/secret.txt", "%2fetc%2fpasswd"):
        response = client.get(root + "/" + traversal)
        assert response.status_code == 404
        assert "outside output" not in response.text
    external = tmp_path / "private.zip"
    external.write_bytes(b"private archive")
    project["result"] = {"world_zip": str(external), "preview": str(external)}
    store.put("projects", project)
    assert client.get(f"/api/projects/{project['id']}/download-world").status_code == 404
    assert client.get(f"/api/projects/{project['id']}/preview").status_code == 404


def test_artifact_symlink_cannot_escape_output(client, tmp_path):
    project = create_project(client)
    output = client.app.state.store.project_dir(project["id"]) / "output"
    output.mkdir()
    external = tmp_path / "outside.txt"
    external.write_text("not an artifact", encoding="utf-8")
    try:
        (output / "link.txt").symlink_to(external)
    except OSError:
        pytest.skip("Symlink creation is not permitted on this platform")
    assert client.get(f"/api/artifacts/{project['id']}/link.txt").status_code == 404


def test_shutdown_requires_the_launcher_token(tmp_path):
    stopped = threading.Event()
    app = create_app(tmp_path / "shutdown", shutdown_callback=stopped.set, shutdown_token="test-token")
    with TestClient(app, base_url=BASE_URL) as client:
        assert client.post("/api/shutdown", json={}).status_code == 403
        assert not stopped.is_set()
        assert client.post("/api/shutdown", json={}, headers={"X-GeoCraft-Token": "wrong-token"}).status_code == 403
        assert not stopped.is_set()
        assert client.post("/api/shutdown", json={}, headers={"X-GeoCraft-Token": "test-token"}).status_code == 200
        assert stopped.is_set()
