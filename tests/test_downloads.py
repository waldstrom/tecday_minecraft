import hashlib
import json
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

from geocraft.catalog import CatalogError
from geocraft.downloads import (DownloadCancelled, _download_one, _safe_filename,
    classify_paths, download_assets, safe_extract_zip)


class Response:
    def __init__(self, body, status=200, headers=None):
        self.body = body
        self.status_code = status
        self.headers = headers or {"Content-Length": str(len(body))}
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def iter_content(self, chunk_size):
        yield self.body


def asset(body):
    return {"id": "example", "dataset": "dem", "filename": "terrain.tif",
        "url": "https://data.geo.admin.ch/terrain.tif", "size_bytes": len(body),
        "checksum_sha256": hashlib.sha256(body).hexdigest()}


def test_download_verifies_then_reuses_cache(tmp_path):
    body = b"actual terrain contents"
    a = asset(body)
    with patch("geocraft.downloads._request", return_value=Response(body)) as request:
        result = download_assets([a], tmp_path)
        again = download_assets([a], tmp_path)
    assert request.call_count == 1
    assert Path(result["paths"]["dem"][0]).read_bytes() == body
    assert again["files"][0]["cached"] is True
    assert Path(result["manifest_path"]).is_file()


def test_resume_validates_content_range_and_final_hash(tmp_path):
    body = b"abcdef0123456789"
    a = asset(body)
    target = tmp_path / _safe_filename(a)
    target.with_name(target.name + ".part").write_bytes(body[:5])
    target.with_name(target.name + ".part.json").write_text(json.dumps({
        "url": a["url"], "checksum_sha256": a["checksum_sha256"]}))
    response = Response(body[5:], 206, {"Content-Range": f"bytes 5-{len(body)-1}/{len(body)}"})
    with patch("geocraft.downloads._request", return_value=response) as request:
        path, record = _download_one(a, tmp_path, lambda *a: None, lambda: False)
    assert request.call_args.kwargs["headers"]["Range"] == "bytes=5-"
    assert path.read_bytes() == body
    assert record["sha256"] == a["checksum_sha256"]


def test_ignored_range_restarts_without_appending(tmp_path):
    body = b"0123456789"
    a = asset(body)
    target = tmp_path / _safe_filename(a)
    target.with_name(target.name + ".part").write_bytes(body[:3])
    target.with_name(target.name + ".part.json").write_text(json.dumps({
        "url": a["url"], "checksum_sha256": a["checksum_sha256"]}))
    with patch("geocraft.downloads._request", return_value=Response(body)):
        path, _ = _download_one(a, tmp_path, lambda *a: None, lambda: False)
    assert path.read_bytes() == body


def test_hash_failure_never_promotes_output(tmp_path):
    a = asset(b"correct")
    with patch("geocraft.downloads._request", return_value=Response(b"corrupt")):
        with pytest.raises(CatalogError, match="SHA256"):
            _download_one(a, tmp_path, lambda *a: None, lambda: False)
    assert not (tmp_path / _safe_filename(a)).exists()


@pytest.mark.parametrize("name", ["../escape.txt", "/absolute.txt", "C:/escape.txt", "dir/CON.txt", "dir/file."])
def test_zip_rejects_unsafe_windows_paths(tmp_path, name):
    archive = tmp_path / "test.zip"
    with zipfile.ZipFile(archive, "w") as f:
        f.writestr(name, "bad")
    with pytest.raises(CatalogError):
        safe_extract_zip(archive, tmp_path / "out")
    assert not (tmp_path / "out").exists()
    assert not (tmp_path / "escape.txt").exists()


def test_zip_size_limit(tmp_path):
    archive = tmp_path / "test.zip"
    with zipfile.ZipFile(archive, "w") as f:
        f.writestr("x.txt", "123456789")
    with pytest.raises(CatalogError, match="Größe"):
        safe_extract_zip(archive, tmp_path / "out", max_unpacked_bytes=5)


def test_classification_preserves_filegdb_root(tmp_path):
    gdb = tmp_path / "swissbuildings3d.gdb"
    gdb.mkdir()
    internal = gdb / "a00000001.gdbtable"
    internal.write_text("gdb")
    result = classify_paths([internal], "buildings")
    assert result["buildings"] == [str(gdb.resolve())]
    assert not result["landcover"]


def test_multilayer_tlm_is_assigned_to_thematic_reader(tmp_path):
    path = tmp_path / "swisstlm3d.gpkg"
    result = classify_paths([path], "tlm")
    assert all(result[k] == [str(path.resolve())] for k in ("roads", "water", "trees", "railways", "landcover"))
    assert not result["buildings"]


def test_cancel_before_network(tmp_path):
    with patch("geocraft.downloads._request") as request:
        with pytest.raises(DownloadCancelled):
            download_assets([asset(b"x")], tmp_path, cancelled=lambda: True)
    request.assert_not_called()


@pytest.mark.parametrize("dataset,name", [
    ("orthophoto", "swissimage.tif"),
    ("surface", "swisssurface3d.tif"),
    ("bathymetry", "swissbathy3d.asc"),
])
def test_additional_rasters_are_never_misclassified_as_ground_dem(tmp_path, dataset, name):
    file = tmp_path / name
    result = classify_paths([file], dataset)
    assert result[dataset] == [str(file.resolve())]
    assert result["dem"] == []


def test_incremental_imagery_download_preserves_terrain_provenance(tmp_path):
    terrain = asset(b"terrain")
    imagery = {**asset(b"rgb"), "id": "image", "dataset": "orthophoto",
               "filename": "swissimage.tif", "url": "https://data.geo.admin.ch/swissimage.tif",
               "acquisition_year": 2025}
    with patch("geocraft.downloads._request", side_effect=[Response(b"terrain"), Response(b"rgb")]):
        first = download_assets([terrain], tmp_path)
        second = download_assets([imagery], tmp_path)
    manifest = json.loads(Path(second["manifest_path"]).read_text())
    assert {file["dataset"] for file in manifest["files"]} == {"dem", "orthophoto"}
    assert manifest["paths"]["dem"] == first["paths"]["dem"]
    assert len(manifest["paths"]["orthophoto"]) == 1
    assert second["paths"]["dem"] == []
    assert second["paths"]["orthophoto"]
