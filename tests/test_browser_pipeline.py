"""Regression tests for the browser entry point and its shared GIS exporter."""
import importlib.util
import io
import json
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
import zipfile

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import box, mapping

from geocraft import browser_run, processing
from geocraft.models import ProjectSettings
from test_minecraft import region_chunks


def project(**changes):
    result = {"name": "Browser Parität", "bbox_lv95": [2630000, 1268000, 2630033, 1268020],
              "resolution": 1, "base_y": 24, "terrain_depth": 12,
              "datasets": ["dem", "buildings"], "color_mode": "semantic",
              "semantic_sources": ["osm_waterways"], "creature_mode": "peaceful", "creature_density": 8,
              "world_seed": 4321, "building_detail": 2, "floor_height": 3}
    result.update(changes)
    return result


def terrain(path):
    data = 350 + np.arange(33, dtype="float32")[None, :] * .125 + np.zeros((20, 1), dtype="float32")
    with rasterio.open(path, "w", driver="GTiff", width=33, height=20, count=1,
                       dtype="float32", crs="EPSG:2056", nodata=-9999,
                       transform=from_origin(2630000, 1268020, 1, 1)) as output:
        output.write(data, 1)
    return path


def chunks(directory):
    result = {}
    for path in directory.glob("*.mca"):
        for chunk in region_chunks(path):
            encoded = io.BytesIO()
            chunk.write(encoded)
            key = tuple(map(int, chunk["Position"])) if "Position" in chunk else (int(chunk["xPos"]), int(chunk["zPos"]))
            result[key] = encoded.getvalue()
    return result


def test_browser_local_pipeline_matches_desktop_terrain_entities_and_bedrock(tmp_path, monkeypatch):
    fiona = pytest.importorskip("fiona")
    import requests
    monkeypatch.setenv("GEOCRAFT_BUILDING_WORKERS", "1")
    monkeypatch.setattr(requests.sessions.Session, "request", lambda *a, **k: pytest.fail("Local job attempted a network request"))
    raster = terrain(tmp_path / "terrain.tif")
    vector = tmp_path / "building.gpkg"
    with fiona.open(vector, "w", driver="GPKG", layer="buildings", crs="EPSG:2056",
                    schema={"geometry": "Polygon", "properties": {"height": "float"}}) as output:
        output.write({"geometry": mapping(box(2630005, 1268004, 2630015, 1268014)), "properties": {"height": 12.}})
    paths = {"dem": [str(raster)], "buildings": [str(vector)]}
    settings = project()
    desktop_project = ProjectSettings.model_validate(settings).model_dump()
    desktop_project.update(paths=paths, semantic_sources=[])
    desktop = processing.process_project(desktop_project, tmp_path / "desktop-data", tmp_path / "desktop-output")

    # Execute the browser's actual Fiona reader, raster thread choice and GEOS
    # adapter, while retaining native libraries for this deterministic test.
    monkeypatch.setattr(processing, "sys", SimpleNamespace(platform="emscripten"))
    progress = []
    files = [Path(p) for p in json.loads(browser_run.run(json.dumps({
        "source": "local", "project": {**settings, "demo": True}, "paths": paths,
    }), lambda value, message: progress.append((value, message)), work_dir=tmp_path / "browser"))]
    metadata_path = next(p for p in files if p.name == "metadata.json")
    metadata = json.loads(metadata_path.read_text(encoding="utf8"))
    assert metadata["demo"] is False
    assert metadata["shape"] == [20, 33]
    assert metadata["features"]["buildings"] == 1
    assert metadata["source_paths"] == paths
    for key in ("relief", "procedural", "features", "java", "bedrock", "coordinate_mapping"):
        assert metadata[key] == desktop["metadata"][key]
    assert metadata["java"]["creatures"]
    assert metadata["java"]["creatures"] == metadata["bedrock"]["creatures"]
    java_dir = metadata_path.parent / metadata["world_folder"]
    terrain_chunks = chunks(java_dir / "region")
    assert set(terrain_chunks) == {(x, z) for x in (-1, 0, 1) for z in (-1, 0)}
    assert terrain_chunks == chunks(Path(desktop["world_dir"]) / "region")
    assert chunks(java_dir / "entities") == chunks(Path(desktop["world_dir"]) / "entities")
    browser_mcworld = next(p for p in files if p.suffix == ".mcworld")
    with zipfile.ZipFile(browser_mcworld) as actual, zipfile.ZipFile(desktop["world_mcworld"]) as expected:
        assert actual.testzip() is None
        assert actual.read("db/000002.log") == expected.read("db/000002.log")
    assert all(p.is_file() and p.parent == metadata_path.parent for p in files)
    assert progress and max(p for p, _ in progress) == 100
    assert all(0 <= p <= 100 for p, _ in progress)


def fake_processor(tmp_path, observed):
    def process(settings, data_dir, output_dir, progress):
        observed.append(settings)
        output_dir.mkdir(parents=True, exist_ok=True)
        preview = output_dir / "preview.png"
        preview.write_bytes(b"preview")
        return {"preview": str(preview), "warnings": []}
    return process


@pytest.mark.parametrize("extent", [(1025, 32), (32, 1025), (1024.01, 32)])
def test_browser_rejects_over_1024_blocks_before_processing(tmp_path, monkeypatch, extent):
    monkeypatch.setattr(browser_run, "process_project", lambda *a, **k: pytest.fail("Oversized project reached processing"))
    width, height = extent
    settings = project(bbox_lv95=[2630000, 1268000, 2630000 + width, 1268000 + height])
    with pytest.raises(ValueError, match="1024"):
        browser_run.run(json.dumps({"source": "demo", "project": settings}), lambda *args: None, work_dir=tmp_path)
    assert not (tmp_path / "data").exists()


def test_browser_limit_is_in_blocks_and_accepts_exact_boundary(tmp_path, monkeypatch):
    observed = []
    monkeypatch.setattr(browser_run, "process_project", fake_processor(tmp_path, observed))
    settings = project(resolution=2, bbox_lv95=[2630000, 1268000, 2632048, 1270048])
    browser_run.run(json.dumps({"source": "demo", "project": settings}), lambda *args: None, work_dir=tmp_path)
    assert observed[0]["resolution"] == 2
    assert observed[0]["bbox_lv95"] == settings["bbox_lv95"]


def test_browser_sources_are_explicit_and_local_requires_dem(tmp_path, monkeypatch):
    monkeypatch.setattr(browser_run, "process_project", lambda *a, **k: pytest.fail("Invalid source reached processing"))
    with pytest.raises(ValueError, match="Datenquelle"):
        browser_run.run(json.dumps({"source": "unexpected", "project": {}}), lambda *args: None, work_dir=tmp_path)
    with pytest.raises(ValueError, match="Höhenmodell"):
        browser_run.run(json.dumps({"source": "local", "project": project()}), lambda *args: None, work_dir=tmp_path)


def test_demo_discards_local_paths_and_remote_semantics(tmp_path, monkeypatch):
    observed = []
    monkeypatch.setattr(browser_run, "process_project", fake_processor(tmp_path, observed))
    browser_run.run(json.dumps({"source": "demo", "project": project(demo=False),
                                "paths": {"dem": [str(tmp_path / "missing.zip")]}}),
                    lambda *args: None, work_dir=tmp_path)
    assert observed[0]["demo"] is True
    assert observed[0]["paths"] == {}
    assert observed[0]["semantic_sources"] == []


def test_local_zip_is_extracted_once_and_classified_as_dem(tmp_path, monkeypatch):
    raster = terrain(tmp_path / "terrain.tif")
    archive = tmp_path / "terrain.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as output:
        output.write(raster, "anonymous.tif")
    observed = []
    monkeypatch.setattr(browser_run, "process_project", fake_processor(tmp_path, observed))
    browser_run.run(json.dumps({"source": "local", "project": project(),
                                "paths": {"dem": [str(archive), str(archive)]}}),
                    lambda *args: None, work_dir=tmp_path / "work")
    names = observed[0]["paths"]["dem"]
    assert len(names) == 1
    with rasterio.open(names[0]) as source:
        assert source.crs.to_epsg() == 2056 and source.shape == (20, 33)
    assert not (tmp_path / "work/data/dem-1").exists()


@pytest.mark.parametrize("limit", ["bytes", "files"])
def test_local_zip_budget_covers_all_archives_before_extraction(tmp_path, monkeypatch, limit):
    paths = []
    for index in range(2):
        path = tmp_path / f"{index}.zip"
        with zipfile.ZipFile(path, "w") as output:
            output.writestr("tile.tif", b"12345678")
        paths.append(str(path))
    monkeypatch.setattr(browser_run, "MAX_LOCAL_ZIP_BYTES", 12 if limit == "bytes" else 512 * 1024**2)
    monkeypatch.setattr(browser_run, "MAX_LOCAL_ZIP_FILES", 1 if limit == "files" else 20000)
    monkeypatch.setattr(browser_run, "process_project", lambda *a, **k: pytest.fail("Over-budget archive reached processing"))
    with pytest.raises(ValueError, match="zusammen"):
        browser_run.run(json.dumps({"source": "local", "project": project(), "paths": {"dem": paths}}),
                        lambda *args: None, work_dir=tmp_path / "work")
    assert not (tmp_path / "work/data").exists()


def test_browser_bundle_contains_exact_shared_engine_and_unique_controls():
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("geocraft_browser_builder", root / "scripts/build_browser.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    artifacts = dict(build.artifacts())
    with zipfile.ZipFile(io.BytesIO(artifacts["geocraft.zip"])) as package:
        engine = root / "src/geocraft"
        sources = list(engine.glob("*.py")) + list((engine / "fonts").glob("*.ttf")) + list((engine / "fonts").glob("*.txt"))
        assert set(package.namelist()) == {"geocraft/" + p.relative_to(engine).as_posix() for p in sources}
        for source in sources:
            assert package.read("geocraft/" + source.relative_to(engine).as_posix()) == source.read_bytes()

    class Controls(HTMLParser):
        def __init__(self):
            super().__init__()
            self.ids = []
        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if "id" in attrs:
                self.ids.append(attrs["id"])
    parser = Controls()
    parser.feed(artifacts["index.html"].decode())
    assert len(parser.ids) == len(set(parser.ids))
    assert {"creature-mode", "creature-density", "full-depth", "cave-density", "floor-height", "width", "height"} <= set(parser.ids)
    assert "<!-- world-controls -->" not in artifacts["index.html"].decode()


def test_engine_zip_is_independent_of_zipfile_host_platform(monkeypatch):
    """The tracked distribution must rebuild identically on Windows and Linux."""
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("geocraft_browser_builder", root / "scripts/build_browser.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    # Reassign zipfile's sys reference rather than changing the real process's
    # sys.platform, which would affect unrelated pathlib and native extensions.
    monkeypatch.setattr(builder.zipfile, "sys", SimpleNamespace(platform="linux"))
    linux = dict(builder.artifacts())["geocraft.zip"]
    monkeypatch.setattr(builder.zipfile, "sys", SimpleNamespace(platform="win32"))
    windows = dict(builder.artifacts())["geocraft.zip"]
    assert linux == windows
