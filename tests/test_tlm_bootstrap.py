"""First-run TLM setup: local discovery, one download, recovery and reuse."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from geocraft.models import ProjectSettings
from geocraft.jobs import JobManager
from geocraft.server import create_app
from geocraft.store import Store
from geocraft.tlm_bootstrap import TlmBootstrap


def vector_container(path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    # The connection context commits; closing also releases Windows file locks.
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE gpkg_contents (table_name TEXT, data_type TEXT)")
        db.execute("CREATE TABLE TLM_STRASSE (id INTEGER PRIMARY KEY)")
        db.execute("INSERT INTO gpkg_contents VALUES ('TLM_STRASSE', 'features')")
    return str(path.resolve())


@pytest.fixture
def manager(tmp_path):
    value = TlmBootstrap(Store(tmp_path / "data"))
    yield value
    value.shutdown()
    if value.future:
        value.future.result(timeout=5)


def finish(manager, timeout=5):
    manager.future.result(timeout=timeout)
    return manager.status()


def fake_plan(monkeypatch):
    calls = []
    def plan(bbox, datasets, resolution):
        calls.append((bbox, datasets, resolution))
        return {"assets": [{"id": "national", "dataset": "tlm", "size_bytes": 42,
                            "url": "https://data.geo.admin.ch/example.zip"}]}
    monkeypatch.setattr("geocraft.catalog.build_download_plan", plan)
    return calls


def test_status_is_local_and_reuses_readable_reference(manager, tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Availability must not start network requests")
    monkeypatch.setattr("geocraft.catalog.build_download_plan", forbidden)
    assert manager.status()["status"] == "missing"
    reference = vector_container(tmp_path / "external" / "swisstlm3d.gpkg")
    source = manager.store.create_project(ProjectSettings().model_dump())
    source["paths"]["tlm"] = [reference]
    manager.store.put("projects", source)
    manager.checked_at = float("-inf")
    status = manager.status()
    assert status["status"] == "ready" and status["available"]
    assert status["paths"] == [reference]
    assert manager.start()["status"] == "ready"
    assert manager.future is None


def test_bad_and_incomplete_containers_do_not_count_as_available(manager, tmp_path):
    broken = tmp_path / "broken.gpkg"
    broken.write_text("not a geopackage", encoding="utf8")
    empty_gdb = tmp_path / "empty.gdb"
    empty_gdb.mkdir()
    pending = vector_container(tmp_path / "packet.extracting" / "swisstlm3d.gpkg")
    project = manager.store.create_project(ProjectSettings().model_dump())
    project["paths"]["tlm"] = [str(broken), str(empty_gdb), pending]
    manager.store.put("projects", project)
    assert manager.status()["status"] == "missing"


def test_disconnected_reference_is_no_longer_ready(manager, tmp_path):
    reference = vector_container(tmp_path / "swisstlm3d.gpkg")
    project = manager.store.create_project(ProjectSettings().model_dump())
    project["paths"]["tlm"] = [reference]
    manager.store.put("projects", project)
    assert manager.status()["available"]
    Path(reference).unlink()
    assert manager.status()["status"] == "missing"
    assert not manager.status()["available"]


def test_download_is_single_flight_and_survives_restart(manager, monkeypatch):
    calls = fake_plan(monkeypatch)
    entered, release = threading.Event(), threading.Event()
    destinations = []
    def download(assets, destination, progress, cancelled):
        destinations.append(destination)
        entered.set()
        assert release.wait(timeout=5)
        progress(50, "Halfway")
        path = vector_container(destination / "tlm" / "swisstlm3d.gpkg")
        return {"paths": {"tlm": [path]}}
    monkeypatch.setattr("geocraft.downloads.download_assets", download)
    assert manager.start()["status"] in {"queued", "downloading"}
    assert entered.wait(timeout=5)
    for _ in range(5):
        assert manager.start()["status"] == "downloading"
    release.set()
    status = finish(manager)
    assert status["available"] and status["progress"] == 100
    assert status["size_bytes"] == 42
    assert len(calls) == len(destinations) == 1
    project = manager.store.create_project(ProjectSettings().model_dump())
    assert manager.attach(project)
    assert project["paths"]["tlm"] == status["paths"]
    restored = TlmBootstrap(manager.store)
    try:
        assert restored.status()["paths"] == status["paths"]
        assert restored.start()["available"]
        assert restored.future is None
    finally:
        restored.shutdown()


def test_existing_download_manifest_is_discovered_without_reference(manager):
    project = manager.store.create_project(ProjectSettings().model_dump())
    directory = manager.store.project_dir(project["id"]) / "data"
    path = vector_container(directory / "tlm" / "swisstlm3d.gpkg")
    (directory / "download-manifest.json").write_text(json.dumps({"paths": {"tlm": [path]}}))
    assert manager.status()["paths"] == [path]


def test_cancel_and_retry_keep_download_destination(manager, monkeypatch):
    fake_plan(monkeypatch)
    entered = threading.Event()
    destinations = []
    def download(assets, destination, progress, cancelled):
        from geocraft.downloads import DownloadCancelled
        destinations.append(destination)
        if len(destinations) == 1:
            destination.mkdir(parents=True, exist_ok=True)
            (destination / "retained.part").write_bytes(b"partial")
            entered.set()
            deadline = time.monotonic() + 5
            while not cancelled() and time.monotonic() < deadline:
                time.sleep(.005)
            assert cancelled()
            raise DownloadCancelled("Paused")
        assert (destination / "retained.part").read_bytes() == b"partial"
        return {"paths": {"tlm": [vector_container(destination / "model.gpkg")]}}
    monkeypatch.setattr("geocraft.downloads.download_assets", download)
    manager.start()
    assert entered.wait(timeout=5)
    manager.cancel()
    assert finish(manager)["status"] == "interrupted"
    manager.start()
    assert finish(manager)["status"] == "ready"
    assert destinations[0] == destinations[1]


def test_missing_catalog_or_invalid_download_exposes_failure(manager, monkeypatch):
    monkeypatch.setattr("geocraft.catalog.build_download_plan", lambda *args: {"assets": []})
    manager.start()
    failed = finish(manager)
    assert failed["status"] == "failed" and not failed["available"]
    assert "swisstopo" in failed["error"]
    fake_plan(monkeypatch)
    monkeypatch.setattr("geocraft.downloads.download_assets", lambda *args: {"paths": {"tlm": []}})
    manager.start()
    assert "lesbaren" in finish(manager)["error"]


def test_restart_of_unfinished_download_is_interrupted(tmp_path):
    root = tmp_path / "shared" / "swisstlm3d"
    root.mkdir(parents=True)
    (root / "status.json").write_text('{"status":"downloading"}')
    manager = TlmBootstrap(Store(tmp_path))
    try:
        assert manager.status()["status"] == "interrupted"
        assert manager.future is None
    finally:
        manager.shutdown()


def test_explicit_input_and_demo_are_preserved(manager, tmp_path):
    shared = vector_container(tmp_path / "shared.gpkg")
    reference = manager.store.create_project(ProjectSettings().model_dump())
    reference["paths"]["tlm"] = [shared]
    manager.store.put("projects", reference)
    custom = vector_container(tmp_path / "custom.gpkg")
    project = {"paths": {"tlm": [custom]}}
    assert not manager.attach(project)
    assert project["paths"]["tlm"] == [custom]
    demo = {"demo": True, "paths": {"tlm": []}}
    assert not manager.attach(demo)
    assert demo["paths"]["tlm"] == []


def test_api_download_does_not_reserve_world_job_and_attaches_before_run(tmp_path, monkeypatch):
    fake_plan(monkeypatch)
    entered, release = threading.Event(), threading.Event()
    def download(assets, destination, progress, cancelled):
        entered.set()
        assert release.wait(timeout=5)
        return {"paths": {"tlm": [vector_container(destination / "national.gpkg")]}}
    monkeypatch.setattr("geocraft.downloads.download_assets", download)
    app = create_app(tmp_path / "app")
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        old = client.post("/api/projects", json={"name": "Before setup"}).json()
        assert client.get("/api/tlm/status").json()["status"] == "missing"
        assert client.post("/api/tlm/download").status_code == 200
        assert entered.wait(timeout=5)
        assert client.get("/api/status").json()["active_job"] is None
        # A normal world job remains possible while national TLM downloads.
        submitted = []
        monkeypatch.setattr(app.state.jobs, "submit", lambda project, kind, assets: submitted.append(project) or {"kind": kind})
        old["plan"] = {"assets": [{"id": "tlm-1", "dataset": "tlm"}, {"id": "dem-1", "dataset": "dem"}]}
        app.state.store.put("projects", old)
        duplicate = client.post(f"/api/projects/{old['id']}/download", json={"asset_ids": ["tlm-1"]})
        assert duplicate.status_code == 409
        assert not submitted
        response = client.post(f"/api/projects/{old['id']}/workflow", json={"allow_national_download": True})
        assert response.status_code == 200
        assert submitted[-1]["_workflow_options"]["allow_national_download"] is False
        release.set()
        finish(app.state.tlm)
        ready = client.get("/api/tlm/status")
        assert ready.json()["available"] and ready.headers["cache-control"] == "no-store"
        new = client.post("/api/projects", json={"name": "After setup"}).json()
        assert new["paths"]["tlm"] == ready.json()["paths"]
        response = client.post(f"/api/projects/{old['id']}/workflow", json={"asset_ids": ["dem-1"]})
        assert response.status_code == 200
        assert submitted[-1]["paths"]["tlm"] == ready.json()["paths"]
        assert submitted[-1]["plan"]["assets"][1]["id"] == "dem-1"
        saved = app.state.store.get("projects", old["id"])
        assert saved["paths"]["tlm"] == ready.json()["paths"]
        assert "_workflow_options" not in saved
        rejected = client.post("/api/tlm/download", headers={"Origin": "https://example.com"})
        assert rejected.status_code == 403


@pytest.mark.parametrize("options,local,expected", [
    ({"allow_national_download": True}, False, True),
    ({"allow_national_download": False}, False, False),
    ({"allow_national_download": True, "asset_ids": []}, False, False),
    ({"asset_ids": ["tlm-1"]}, False, True),
    ({"asset_ids": ["dem-1"]}, False, False),
    ({"allow_national_download": True}, True, False),
    ({"allow_national_download": True, "reuse_local": False}, True, True),
])
def test_workflow_national_intent_is_recorded_before_worker_runs(manager, monkeypatch, tmp_path, options, local, expected):
    jobs = JobManager(manager.store)
    monkeypatch.setattr(jobs.pool, "submit", lambda *args: None)
    try:
        project = manager.store.create_project(ProjectSettings(datasets=["tlm"]).model_dump())
        project["plan"] = {"assets": [{"id": "tlm-1", "dataset": "tlm"}, {"id": "dem-1", "dataset": "dem"}]}
        project["_workflow_options"] = options
        if local:
            project["paths"]["tlm"] = [vector_container(tmp_path / "existing.gpkg")]
        queued = jobs.submit(project, "workflow")
        assert queued["national_tlm_download"] is expected
        assert jobs.active()["national_tlm_download"] is expected
    finally:
        jobs.shutdown()


def test_project_first_and_simultaneous_bootstrap_do_not_duplicate_tlm(tmp_path, monkeypatch):
    app = create_app(tmp_path / "app")
    checked, release = threading.Event(), threading.Event()
    original_status = app.state.tlm.status
    def delayed_status():
        state = original_status()
        checked.set()
        assert release.wait(timeout=5)
        return state
    # Keep the project job queued to inspect the race without network or disk IO.
    monkeypatch.setattr(app.state.jobs.pool, "submit", lambda *args: None)
    monkeypatch.setattr(app.state.tlm, "_download", lambda: None)
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        project = client.post("/api/projects", json={"name": "Expert download"}).json()
        project["plan"] = {"assets": [{"id": "tlm-1", "dataset": "tlm"}]}
        app.state.store.put("projects", project)
        monkeypatch.setattr(app.state.tlm, "status", delayed_status)
        with ThreadPoolExecutor(max_workers=2) as requests:
            first = requests.submit(client.post, f"/api/projects/{project['id']}/download", json={"asset_ids": ["tlm-1"]})
            try:
                assert checked.wait(timeout=5)
                simultaneous = requests.submit(client.post, "/api/tlm/download")
            finally:
                release.set()
            assert first.result(timeout=5).status_code == 200
            assert simultaneous.result(timeout=5).status_code == 409
        assert app.state.jobs.active()["national_tlm_download"] is True
        assert app.state.tlm.future is None
        # The opposite kind of project job must not block background setup.
        job = app.state.jobs.active()
        job["national_tlm_download"] = False
        app.state.store.put("jobs", job)
        assert client.post("/api/tlm/download").status_code == 200
